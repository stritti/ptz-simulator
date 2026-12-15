# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""Command line entry point: ``ptzsim serve`` and ``ptzsim send`` (the client lives in ``client.py``)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from typing import Any, Awaitable, Coroutine, Dict, List, Optional

from . import faults, protocol
from .display import dashboard, log_printer
from .state import CameraState
from .client import send_packets
from .transports import Simulator
from .camera import SimulatedCamera
from .visca import ViscaCamera, hexdump, parse_hex
from .network import get_resolved_addresses, format_network_info_for_startup

log = logging.getLogger("ptzsim")
LOG_FILE = "ptzsim.log"

# Default ports of the port-based plugins, taken from the plugin registry.
DEFAULT_PORTS = {p.name: p.default_port for p in protocol.plugins()
                 if issubclass(p, protocol.PortPlugin) and p.default_port}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ptzsim", description="PTZ camera simulator (ONVIF, VISCA and NDI)")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run a simulated camera")
    serve.add_argument("--host", default="0.0.0.0", help="address to listen on (default 0.0.0.0)")
    serve.add_argument("--name", default="PTZ-Simulator", help="camera name (ONVIF scope/profile, NDI source name)")
    serve.add_argument("--address", type=int, default=1, choices=range(1, 8),
                       help="VISCA camera address (default 1)")
    serve.add_argument("--instant", action="store_true",
                       help="jump to target positions instead of moving at motor speed")
    serve.add_argument("--no-tui", action="store_true", help="print one line per command instead of a dashboard")
    serve.add_argument("--view-only", action="store_true",
                       help="show the dashboard without keyboard control")
    serve.add_argument("--preset-file", metavar="FILE",
                       help="load presets from FILE (JSON) and save every preset change to it, "
                            "so presets survive a restart")
    serve.add_argument("-v", "--verbose", action="store_true", help="log every packet sent and received")
    protocol.add_arguments(serve)  # one option group per protocol plugin
    faults.add_arguments(serve)  # fault injection, capture and replay (test tooling)

    send = sub.add_parser("send", help="send VISCA hex packets to a camera and print the replies")
    send.add_argument("packets", nargs="+", help='VISCA packets as hex, e.g. "81 01 06 04 FF"')
    send.add_argument("--host", default="127.0.0.1")
    send.add_argument("--port", type=int)
    send.add_argument("--proto", choices=("sony", "tcp", "udp"), default="sony")
    send.add_argument("--timeout", type=float, default=2.0, help="seconds to wait for replies")
    return parser


async def _serve(args: argparse.Namespace) -> None:
    injector, capture = faults.from_args(args)
    camera = SimulatedCamera(instant=args.instant)
    if args.preset_file:
        camera.state.use_preset_file(args.preset_file)
    sim = Simulator(ViscaCamera(camera, address=args.address), faults=injector, capture=capture)
    ctx = protocol.ServeContext(camera, sim, args, faults=injector, capture=capture)
    try:
        await ctx.start_plugins()
        title = " | ".join(str(e) for e in ctx.endpoints)
        log.info("listening: %s", title)
        await _log_startup_info(args.host)
        view = _choose_view(args, camera, title, ctx.ports())
        replay = faults.replay(sim, args.script, capture, onvif=faults.onvif_camera(ctx)) if args.script else None
        await _run_until_first_done(sim.run(), view, replay)
    finally:
        ctx.stop_plugins()
        if injector is not None:
            injector.shutdown()  # cancel delayed replies before closing the capture
        if capture is not None:
            capture.close()


async def _log_startup_info(host: str) -> None:
    """Log where clients can reach the camera (the lookups may block, so they run in an executor)."""
    loop = asyncio.get_running_loop()
    if host == "0.0.0.0":
        resolved = await loop.run_in_executor(None, get_resolved_addresses, host)
        if resolved:
            addr_str = ", ".join(resolved[:3])
            if len(resolved) > 3:
                addr_str += f", +{len(resolved) - 3} more"
            log.info("Available on: %s", addr_str)
    network_info = await loop.run_in_executor(None, format_network_info_for_startup, host)
    for line in network_info.split("\n"):
        if line:
            log.info(line)


def _choose_view(args: argparse.Namespace, camera: SimulatedCamera, title: str,
                 ports: Dict[str, int]) -> Coroutine[Any, Any, None]:
    """The log printer (--no-tui), the read-only dashboard, or the keyboard UI."""
    if args.no_tui:
        return log_printer(camera, bind_address=args.host, ports=ports)
    if args.view_only or not _interactive_terminal():
        notice = None if args.view_only else _curses_hint()
        if notice:
            log.warning(notice)
        return dashboard(camera, title, bind_address=args.host, ports=ports, notice=notice)
    from .tui import interactive

    return interactive(camera, title, bind_address=args.host)


async def _run_until_first_done(simulator: Awaitable[Any], view: Awaitable[Any],
                                replay: Optional[Awaitable[Any]] = None) -> None:
    """Run the simulator and the view until one of them ends; re-raise its error.

    The replay (--script) runs alongside; only the simulator and the view decide when to stop.
    """
    tasks = [asyncio.ensure_future(simulator), asyncio.ensure_future(view)]
    replay_task = asyncio.ensure_future(replay) if replay is not None else None
    done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    if replay_task is not None:
        replay_task.cancel()
    for task in pending:
        task.cancel()
    for task in done:
        task.result()  # re-raise errors from the simulator or the view


def _has_curses() -> bool:
    try:
        import curses  # noqa: F401
    except ImportError:
        return False
    return True


def _interactive_terminal() -> bool:
    """The keyboard UI needs curses (on Windows: windows-curses) and a terminal on stdin and stdout."""
    return _has_curses() and sys.stdin.isatty() and sys.stdout.isatty()


def _curses_hint() -> Optional[str]:
    """Why the keyboard UI is not shown although it was not switched off, or None."""
    if _has_curses():
        return None  # no terminal (e.g. output piped): nothing the user has to install
    install = "pip install windows-curses" if sys.platform == "win32" else "a Python built with curses"
    return (f"Keyboard control needs the curses module ({install}); "
            "showing the read-only dashboard instead.")


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "send":
        return _send(args)
    try:
        _check_serve_args(args)
    except (ValueError, OSError) as err:
        parser.error(str(err))
    level = logging.DEBUG if args.verbose else logging.INFO
    # With a dashboard on the terminal, log messages go to ptzsim.log (logging closes the file at exit).
    target: Dict[str, Any] = {"stream": sys.stderr} if args.no_tui else {"filename": LOG_FILE}
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(message)s", **target)
    try:
        asyncio.run(_serve(args))
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError) as err:
        print(f"ptzsim: {err}", file=sys.stderr)
        return 1
    return 0


def _check_serve_args(args: argparse.Namespace) -> None:
    """Validate the test-tooling options and the preset file before starting anything."""
    faults.config_from_args(args)
    if args.script:
        faults.check_script(args)
    if args.preset_file:  # a malformed preset file fails here, not after startup
        CameraState().use_preset_file(args.preset_file)


def _send(args: argparse.Namespace) -> int:
    """``ptzsim send``: send the packets and print every reply."""
    port = args.port or DEFAULT_PORTS[args.proto]
    packets = [parse_hex(p) for p in args.packets]
    for reply in send_packets(packets, args.host, port, args.proto, args.timeout):
        print(hexdump(reply))
    return 0


if __name__ == "__main__":
    sys.exit(main())
