# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""Terminal dashboard showing the simulated camera."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import re
import select
import sys
import threading
import time
from typing import Dict, List, Optional, Tuple

from . import state as st
from .camera import SimulatedCamera, hexdump
from .network import format_client_address, get_all_interfaces_detailed, get_hostname_and_fqdn, interface_sort_key

log = logging.getLogger("ptzsim")

CLEAR = "\x1b[H\x1b[2J"
HIDE_CURSOR, SHOW_CURSOR = "\x1b[?25l", "\x1b[?25h"
GREEN, RED, DIM, BOLD, RESET = "\x1b[32m", "\x1b[31m", "\x1b[2m", "\x1b[1m", "\x1b[0m"

# The views are built as styled lines: (text, style) segments, style "" for plain
# text or one of STYLE_CODES. to_text() turns them into ANSI text for the plain
# dashboard; the curses UI uses the segments directly (styled_spans).
Segment = Tuple[str, str]
StyledLine = List[Segment]
STYLE_CODES = {"green": GREEN, "red": RED, "dim": DIM, "bold": BOLD}


def plain(text: str) -> StyledLine:
    return [(text, "")]


def line_text(line: StyledLine) -> str:
    return "".join(text for text, _ in line)


def rstrip_line(line: StyledLine) -> StyledLine:
    """``line`` without trailing whitespace (like ``str.rstrip``)."""
    line = list(line)
    while line:
        text, style = line[-1]
        stripped = text.rstrip()
        if stripped:
            line[-1] = (stripped, style)
            break
        line.pop()
    return line


# The characters str.splitlines() breaks at; a preset name may carry one.
LINE_BREAK = re.compile("\r\n|[\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")


def split_lines(lines: List[StyledLine]) -> List[StyledLine]:
    """Break styled lines at embedded line breaks, like ``to_text(lines).splitlines()``."""
    result: List[StyledLine] = []
    for line in lines:
        current: StyledLine = []
        for text, style in line:
            parts = LINE_BREAK.split(text)
            for index, part in enumerate(parts):
                if index:
                    result.append(current)
                    current = []
                if part:
                    current.append((part, style))
        result.append(current)
    if lines and LINE_BREAK.fullmatch(line_text(lines[-1])[-1:]):
        result.pop()  # splitlines() drops the empty piece after a final line break
    return result


def to_text(lines: List[StyledLine], color: bool = True) -> str:
    """Join styled lines into text, with ANSI colour codes when ``color`` is set."""
    def segment(text: str, style: str) -> str:
        return f"{STYLE_CODES[style]}{text}{RESET}" if color and style and text else text
    return "\n".join("".join(segment(text, style) for text, style in line) for line in lines)


def styled_spans(line: StyledLine) -> Tuple[str, List[Tuple[int, int, str]]]:
    """The text of ``line`` (right-stripped) and its (column, length, style) spans."""
    line = rstrip_line(line)
    spans, col = [], 0
    for text, style in line:
        if style and text:
            spans.append((col, len(text), style))
        col += len(text)
    return line_text(line), spans


def bar(value: float, low: float, high: float, width: int = 30, center: bool = False) -> str:
    pos = round((value - low) / (high - low) * (width - 1))
    cells = ["─"] * width
    if center:
        zero = round((0 - low) / (high - low) * (width - 1))
        cells[zero] = "┼"
    cells[max(0, min(width - 1, pos))] = "●"
    return "[" + "".join(cells) + "]"


def camera_lines(camera: SimulatedCamera, title: str, log_lines: int = 10) -> List[StyledLine]:
    """The main camera control view as styled lines."""
    s = camera.state
    pan, tilt, zoom, focus = s.position()

    def motion(velocity: float, target) -> Segment:
        if target is not None:
            return f"→ {round(target[0])}", "green"
        if velocity:
            return f"{'▶' if velocity > 0 else '◀'} {abs(velocity):.0f}/s", "green"
        return "idle", "dim"

    power = ("ON", "green") if s.power else ("STANDBY", "red")
    status: StyledLine = [("Power: ", ""), power,
                          (f"   Address: {camera.address}   Commands: {camera.command_count}", "")]
    if camera.errors:
        status += [("   ", ""), (f"Errors: {_error_count(camera)}", "red")]
    lines: List[StyledLine] = [[("PTZ camera simulator", "bold"), ("  ", ""), (title, "dim")], status, []]

    lines += [
        [(f"Pan   {pan:6d}  {s.pan_degrees:+7.1f}°  "
          f"{bar(s.pan, st.PAN_MIN, st.PAN_MAX, center=True)}  ", ""), motion(s.pan_velocity, s.pan_target)],
        [(f"Tilt  {tilt:6d}  {s.tilt_degrees:+7.1f}°  "
          f"{bar(s.tilt, st.TILT_MIN, st.TILT_MAX, center=True)}  ", ""), motion(s.tilt_velocity, s.tilt_target)],
        [(f"Zoom  {zoom:#06x}  {s.zoom_ratio:7.1f}x  "
          f"{bar(s.zoom, st.ZOOM_MIN, st.ZOOM_MAX)}  ", ""), motion(s.zoom_velocity, s.zoom_target)],
        [(f"Focus {focus:#06x}  {'AF' if s.autofocus else 'MF':>8}  "
          f"{bar(s.focus, st.FOCUS_MIN, st.FOCUS_MAX)}  ", ""), motion(s.focus_velocity, s.focus_target)],
        plain(f"White balance  {s.white_balance:<12}  R {s.red_gain:#04x}  B {s.blue_gain:#04x}"),
        [],
    ]
    if s.presets:
        lines.append([("Presets", "bold")])
        for number, p in sorted(s.presets.items()):
            marker = "*" if number == s.last_preset else " "
            lines.append(plain(f" {marker}{number + 1:3d}: pan {round(p.pan):6d}  tilt {round(p.tilt):6d}  "
                               f"zoom {round(p.zoom):#06x}  focus {round(p.focus):#06x}"
                               + (f"  {p.name}" if p.name else "")))
    else:
        lines.append([("No presets stored", "dim")])
    lines += [[], [("Last commands", "bold")]]
    entries = list(camera.log)[-log_lines:] if log_lines > 0 else []
    if not camera.log:
        lines.append([("(waiting for commands)", "dim")])
    lines += [log_segments(entry) for entry in entries]
    return lines


def render_camera(camera: SimulatedCamera, title: str, color: bool = True, log_lines: int = 10) -> str:
    """Render the main camera control view."""
    return to_text(camera_lines(camera, title, log_lines), color)


LOG_WIDTH = 80  # a log line fits an 80-column terminal
LOG_SOURCE_WIDTH = 7  # "Pelco-D"
LOG_DESCRIPTION_WIDTH = 32


def _error_count(camera: SimulatedCamera) -> str:
    errors = len(camera.errors)
    return f"{errors}+" if errors == camera.errors.maxlen else str(errors)


def log_segments(entry) -> StyledLine:
    """One command log line: error mark, time, source, description, then the raw bytes.

    Errors carry a "!" as well as the colour, so they stand out without colour too.
    """
    stamp = time.strftime("%H:%M:%S", time.localtime(entry.time))
    source = (entry.label or "VISCA")[:LOG_SOURCE_WIDTH]
    prefix_width = 1 + len(stamp) + 2 + LOG_SOURCE_WIDTH + 2
    description = entry.description.ljust(LOG_DESCRIPTION_WIDTH)
    line: StyledLine = [("!", "red") if not entry.ok else (" ", ""), (stamp, "dim"), ("  ", ""),
                        (f"{source:<{LOG_SOURCE_WIDTH}}", "dim"), ("  ", ""),
                        (description, "" if entry.ok else "red")]
    raw = hexdump(entry.raw) if entry.raw else ""
    room = LOG_WIDTH - prefix_width - len(description) - 2
    if raw and room >= 8:
        if len(raw) > room:
            raw = raw[:room - 1].rstrip() + "…"
        line += [("  ", ""), (raw, "dim")]
    return rstrip_line(line)


def log_line(entry, color: bool = True) -> str:
    """:func:`log_segments` as text."""
    return to_text([log_segments(entry)], color)


def _ipv4_with_prefix(address: str, netmask: str) -> str:
    try:
        return ipaddress.IPv4Interface(f"{address}/{netmask}").with_prefixlen
    except ValueError:
        return address


def network_lines(title: str, bind_address: str = "0.0.0.0") -> List[StyledLine]:
    """The network information view as styled lines: hostname plus a table of all interfaces."""
    hostname, fqdn = get_hostname_and_fqdn()
    interfaces = sorted(get_all_interfaces_detailed().values(), key=interface_sort_key)
    name_width = max([len("Interface")] + [len(iface.name) for iface in interfaces])

    def row(name: str, state: Segment, ipv4: str, ipv6: str) -> StyledLine:
        text, style = state
        return rstrip_line([(f"  {name:<{name_width}}  ", ""), (text, style), (" " * (5 - len(text)), ""),
                            (f"  {ipv4:<18}  {ipv6}", "")])

    lines: List[StyledLine] = [
        [("Network Information", "bold"), ("  ", ""), (title, "dim")],
        [],
        [("Address for clients:", "bold"), (f" {format_client_address(hostname, bind_address)}", "")],
        [("Hostname:", "bold"), (f" {hostname}", "")],
        [("FQDN:", "bold"), (f"     {fqdn}", "")],
        [],
        [(f"Interfaces ({len(interfaces)})", "bold")],
        [(line_text(row("Interface", ("State", ""), "IPv4", "IPv6")), "bold")],
    ]
    if not interfaces:
        lines.append([("  ", ""), ("(no network interfaces found)", "dim")])
    for iface in interfaces:
        ipv4 = [_ipv4_with_prefix(addr, netmask) for addr, netmask in iface.ipv4_addresses]
        ipv6 = list(iface.ipv6_addresses)
        if not (ipv4 or ipv6):
            ipv4 = ["–"]
        state = {True: ("up", "green"), False: ("down", "red"), None: ("?", "")}[iface.up]
        for i in range(max(len(ipv4), len(ipv6))):
            lines.append(row(iface.name if i == 0 else "", state if i == 0 else ("", ""),
                             ipv4[i] if i < len(ipv4) else "", ipv6[i] if i < len(ipv6) else ""))
    return lines


def render_network(title: str, color: bool = True, bind_address: str = "0.0.0.0") -> str:
    """Render the network information view: hostname plus a table of all interfaces."""
    return to_text(network_lines(title, bind_address), color)


def shortcuts_line(current_view: str = "camera") -> StyledLine:
    """The bottom shortcuts bar; the active view's key is shown in brackets."""
    line: StyledLine = [("  ", "")]
    for index, (key, label, view) in enumerate((("n", "Network", "network"), ("c", "Camera", "camera"),
                                                ("q", "Quit", None))):
        if index:
            line.append(("   ", ""))
        line += [(f"[{key}]" if view == current_view else key, "bold"), (f":{label}", "")]
    return line + [("  ", "")]


def render_shortcuts(color: bool = True, current_view: str = "camera") -> str:
    """Render the bottom shortcuts bar with active view indicator."""
    return to_text([shortcuts_line(current_view)], color)


def render(camera: SimulatedCamera, title: str, color: bool = True, log_lines: int = 10,
          bind_address: str = "0.0.0.0", ports: Optional[Dict[str, int]] = None,
          view: str = "camera", notice: Optional[str] = None) -> str:
    """Render the appropriate view based on the current view mode."""
    if view == "network":
        lines = network_lines(title, bind_address)
    else:
        lines = camera_lines(camera, title, log_lines)
    lines += [[], plain("─" * 120), shortcuts_line(view)]
    if notice:  # e.g. why the keyboard UI is not available
        lines.append([("Note:", "bold"), (f" {notice}", "")])
    return to_text(lines, color)


class DashboardState:
    """Manage dashboard state including current view."""
    def __init__(self):
        self._lock = threading.Lock()
        self._current_view = "camera"  # "camera" or "network"
        self.should_quit = False

    @property
    def current_view(self):
        with self._lock:
            return self._current_view

    @current_view.setter
    def current_view(self, value):
        with self._lock:
            self._current_view = value

    def switch_view(self, view: str) -> None:
        """Switch to a specific view."""
        if view in ("camera", "network"):
            with self._lock:
                self._current_view = view

    def toggle_view(self) -> None:
        """Switch between views."""
        with self._lock:
            self._current_view = "network" if self._current_view == "camera" else "camera"


async def read_keyboard_input(state: DashboardState, loop) -> None:  # noqa: C901
    """Read keyboard input in a separate thread."""
    try:
        import termios
        import tty
    except ImportError:
        log.debug("Dashboard keyboard input is unavailable on this platform")
        return
    try:
        fd = sys.stdin.fileno()
    except (AttributeError, OSError, ValueError) as err:
        log.debug("Dashboard keyboard input is unavailable: %s", err)
        return
    stopped = threading.Event()

    def input_reader():
        old_settings = None
        try:
            if sys.stdin.isatty():
                old_settings = termios.tcgetattr(fd)
                tty.setcbreak(fd)
            while not stopped.is_set() and not state.should_quit:
                try:
                    ready, _, _ = select.select([fd], [], [], 0.1)
                except InterruptedError:
                    continue
                if not ready:
                    continue
                chunk = os.read(fd, 1024)
                if not chunk:
                    break
                for ch in chunk.decode("utf-8", errors="ignore").lower():
                    if ch == "n":
                        state.switch_view("network")
                    elif ch == "c":
                        state.switch_view("camera")
                    elif ch in ("q", "\x03"):
                        state.should_quit = True
                        return
        except (OSError, ValueError, termios.error) as err:
            log.warning("Dashboard keyboard input stopped: %s", err)
        finally:
            if old_settings is not None:
                try:
                    termios.tcsetattr(fd, termios.TCSANOW, old_settings)
                except termios.error as err:
                    log.warning("Could not restore dashboard terminal settings: %s", err)

    reader_thread = threading.Thread(target=input_reader, daemon=True)
    reader_thread.start()
    try:
        while reader_thread.is_alive() and not state.should_quit:
            await asyncio.sleep(0.1)
    finally:
        stopped.set()
        reader_thread.join()


async def dashboard(camera: SimulatedCamera, title: str, interval: float = 0.1,
                  bind_address: str = "0.0.0.0", ports: Optional[Dict[str, int]] = None,
                  notice: Optional[str] = None) -> None:
    out = sys.stdout
    out.write(HIDE_CURSOR)
    state = DashboardState()
    loop = asyncio.get_event_loop()

    # Start the keyboard input reader task
    keyboard_task = asyncio.create_task(read_keyboard_input(state, loop))

    try:
        while not state.should_quit:
            output = render(camera, title, bind_address=bind_address, ports=ports, view=state.current_view,
                            notice=notice)
            out.write(CLEAR + output + "\n")
            out.flush()
            await asyncio.sleep(interval)
    except KeyboardInterrupt:
        pass
    finally:
        state.should_quit = True
        keyboard_task.cancel()
        try:
            await keyboard_task
        except asyncio.CancelledError:
            pass
        out.write(SHOW_CURSOR)
        out.flush()


async def log_printer(camera: SimulatedCamera, interval: float = 0.1,
                     bind_address: str = "0.0.0.0", ports: Optional[Dict[str, int]] = None) -> None:
    """Plain line output for non-interactive use (``--no-tui``)."""
    seen = 0
    while True:
        total = camera.command_count
        new = list(camera.log)[-(total - seen):] if total > seen else []
        seen = total
        for entry in new:
            pan, tilt, zoom, _ = camera.state.position()
            print(f"{entry.source:<44} {entry.description:<36} "
                  f"pan={pan} tilt={tilt} zoom={zoom:#06x}", flush=True)
        await asyncio.sleep(interval)
