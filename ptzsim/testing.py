# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""Helpers for testing protocol plugins end to end.

Example (see ``tests/test_protocol.py``)::

    def test_my_protocol():
        async def run():
            port = free_port()
            async with serve("--myproto", str(port)) as ctx:
                reply = await ctx.loop.run_in_executor(None, talk_to, port)
            return ctx, reply

        ctx, reply = asyncio.run(run())
        assert reply == b"OK"
        assert ctx.state.pan_degrees == 10

Client-side checks: drive ptzsim with the client under test, then assert on the
camera model with :func:`assert_stopped` and :func:`assert_no_errors`::

    async with serve("--onvif", str(port), instant=False) as ctx:
        await client.pan_left(); await client.stop()
        assert_stopped(ctx.state)   # no axis may keep moving after Stop
        assert_no_errors(ctx.camera)  # no syntax error, fault or control error

Presets: a save stores the exact current position; check that a recall by the
client returned there with :func:`assert_at_preset`. ``--preset-file FILE`` keeps
presets across runs, so a test can prepare them once and reuse them::

    async with serve("--visca", str(port), "--preset-file", str(tmp_path / "p.json")) as ctx:
        ...  # client stores preset 0, moves away, recalls preset 0
        assert_at_preset(ctx.state, 0)
"""

from __future__ import annotations

import asyncio
import socket
from contextlib import asynccontextmanager
from typing import AsyncIterator, Iterable, List, Optional

from .protocol import ServeContext
from .transports import Simulator
from .state import AXES, CameraState, Preset
from .camera import LogEntry, SimulatedCamera
from .visca import ViscaCamera


def free_port(kind: int = socket.SOCK_STREAM) -> int:
    """A port on 127.0.0.1 that is free right now (TCP by default, ``SOCK_DGRAM`` for UDP)."""
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@asynccontextmanager
async def serve(*argv: str, instant: bool = True, tick_interval: float = 0.01) -> AsyncIterator[ServeContext]:
    """Start the plugins that ``ptzsim serve <argv>`` would start, on 127.0.0.1.

    The motor physics run while the ``async with`` block is active; afterwards the
    plugins are stopped. ``instant`` (default True) makes moves finish at once.
    No dashboard is shown.
    """
    from .cli import build_parser
    from .faults import check_script, from_args, replay

    args = build_parser().parse_args(["serve", "--host", "127.0.0.1", *argv])
    args.instant = args.instant or instant
    if args.script:
        check_script(args)  # e.g. ONVIF captures need --onvif and replayable auth
    injector, capture = from_args(args)  # --latency/--capture/... work here too
    camera = SimulatedCamera(instant=args.instant)
    if args.preset_file:
        camera.state.use_preset_file(args.preset_file)
    visca = ViscaCamera(camera, address=args.address)
    sim = Simulator(visca, tick_interval=tick_interval, faults=injector, capture=capture)
    ctx = ServeContext(camera, sim, args, faults=injector, capture=capture)
    task = asyncio.ensure_future(ctx.simulator.run())
    replay_task = None
    try:
        await ctx.start_plugins()
        if args.script:
            from .faults import onvif_camera
            replay_task = asyncio.ensure_future(
                replay(sim, args.script, capture, onvif=onvif_camera(ctx)))
        yield ctx
    finally:
        if replay_task is not None:
            replay_task.cancel()
        task.cancel()
        ctx.stop_plugins()
        if injector is not None:
            injector.shutdown()  # cancel delayed replies before closing the capture
        if capture is not None:
            capture.close()
        # Transports close their sockets in a loop callback; let it run so the
        # ports are free again when the context is left.
        await asyncio.sleep(0)


def moving_axes(state: CameraState, axes: Iterable[str] = AXES) -> List[str]:
    """The ``axes`` that are still moving: a continuous velocity or a pending target."""
    return [
        axis for axis in axes
        if getattr(state, f"{axis}_velocity") != 0.0 or getattr(state, f"{axis}_target") is not None
    ]


def assert_stopped(state: CameraState, axes: Iterable[str] = AXES) -> None:
    """Fail when one of ``axes`` still moves.

    Use it after the client sent Stop, or after a move that set an axis to speed 0:
    a client that leaves an axis out of an ONVIF ContinuousMove (instead of sending
    velocity 0) keeps that axis running.
    """
    moving = moving_axes(state, axes)
    if moving:
        details = ", ".join(
            "%s (velocity %g, target %s)" % (
                axis, getattr(state, f"{axis}_velocity"), getattr(state, f"{axis}_target"))
            for axis in moving)
        raise AssertionError("still moving: " + details)


def rejected(camera: SimulatedCamera) -> List[LogEntry]:
    """Command log entries the camera rejected: VISCA errors, VISCA over IP control
    errors (``0F 01`` / ``0F 02``), ONVIF faults, invalid Pelco-D frames.

    Kept apart from the bounded command log, so successful commands after a
    rejection do not push it out (the last 200 rejections are kept)."""
    return list(camera.errors)


def assert_no_errors(camera: SimulatedCamera) -> None:
    """Fail when the camera rejected a command of the client (see :func:`rejected`)."""
    errors = rejected(camera)
    if errors:
        raise AssertionError("camera rejected: " + "; ".join(
            "%s: %s" % (entry.source, entry.description) for entry in errors))


def preset_position(state: CameraState, number: int) -> Preset:
    """The stored preset ``number`` (wire value 0..99); fails when it is not set."""
    preset = state.presets.get(number)
    if preset is None:
        raise AssertionError(f"preset {number} is not set (set: {sorted(state.presets)})")
    return preset


def assert_at_preset(state: CameraState, number: int, axes: Optional[Iterable[str]] = None,
                     tolerance: float = 1e-6) -> None:
    """Fail unless the camera stands still at preset ``number`` (wire value 0..99).

    ``axes`` defaults to pan, tilt and zoom, plus focus in manual focus mode (a
    recall leaves focus to the autofocus otherwise). ``tolerance`` is in the
    simulator's position units (VISCA units; 14.4 per degree for pan/tilt).
    """
    preset = preset_position(state, number)
    if axes is None:
        axes = ("pan", "tilt", "zoom") + (() if state.autofocus else ("focus",))
    axes = tuple(axes)
    assert_stopped(state, axes)
    off = [f"{axis} {getattr(state, axis):g} (preset {getattr(preset, axis):g})"
           for axis in axes if abs(getattr(state, axis) - getattr(preset, axis)) > tolerance]
    if off:
        raise AssertionError(f"not at preset {number}: " + ", ".join(off))
