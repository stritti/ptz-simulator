# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

import asyncio
from contextlib import suppress
import os
from pathlib import Path
import re
import select
import signal
import struct
import subprocess
import sys
import time

import pytest

from ptzsim import display, state as st
from ptzsim.tui import JOG_TIMEOUT, SPEED_LEVELS, TuiController
from ptzsim.visca import ViscaCamera


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def active_tab(tui):
    """Text of the highlighted header tab of the last layout()."""
    lines = tui._last_lines
    return next(lines[row][col:col + length].strip()
                for row, col, length, style in tui.spans if style == "accent")


def layout(tui, width, height):
    lines, box = tui.layout("test", width, height)
    tui._last_lines = lines
    return lines, box


def make(instant=False):
    clock = Clock()
    return TuiController(ViscaCamera(instant=instant), clock=clock), clock


def test_arrow_starts_jog_and_stops_after_key_repeat_ends():
    tui, clock = make()
    tui.handle_key("RIGHT")
    assert tui.state.pan_velocity > 0
    clock.now += JOG_TIMEOUT / 2
    tui.handle_key("RIGHT")  # key repeat keeps the jog alive
    clock.now += JOG_TIMEOUT / 2
    tui.tick()
    assert tui.state.pan_velocity > 0
    clock.now += JOG_TIMEOUT
    tui.tick()
    assert tui.state.pan_velocity == 0


def test_key_repeat_logs_one_entry():
    tui, _ = make()
    for _ in range(5):
        tui.handle_key("UP")
    entries = [e for e in tui.camera.log if e.source == "TUI"]
    assert [e.description for e in entries] == [f"pan/tilt up (speed {SPEED_LEVELS // 2})"]
    assert tui.state.tilt_velocity > 0


def test_speed_keys_change_jog_speed():
    tui, _ = make()
    tui.handle_key("]")
    tui.handle_key("d")
    fast = tui.state.pan_velocity
    tui.handle_key(" ")
    for _ in range(SPEED_LEVELS):
        tui.handle_key("[")
    assert tui.speed == 1
    tui.handle_key("d")
    assert 0 < tui.state.pan_velocity < fast


@pytest.mark.parametrize("down, up", [(",", "."), ("[", "]")])
def test_speed_keys_work_on_german_and_us_keyboards(down, up):
    tui, _ = make()
    tui.handle_key(up)
    assert tui.speed == SPEED_LEVELS // 2 + 1
    tui.handle_key(down)
    tui.handle_key(down)
    assert tui.speed == SPEED_LEVELS // 2 - 1


def test_zoom_jog_and_stop():
    tui, clock = make()
    tui.handle_key("+")
    assert tui.state.zoom_velocity > 0
    tui.handle_key("-")
    assert tui.state.zoom_velocity < 0
    tui.handle_key(" ")
    assert not tui.state.moving


def test_b_key_one_push_white_balance():
    tui, _ = make()
    tui.state.red_gain, tui.state.blue_gain = 0x40, 0xC0
    tui.handle_key("b")
    assert tui.state.white_balance == "manual" and (tui.state.red_gain, tui.state.blue_gain) == (0x80, 0x80)
    assert tui.camera.log[-1].description == "one push white balance"


def test_save_recall_and_clear_preset():
    tui, _ = make(instant=True)
    tui.state.pan, tui.state.tilt, tui.state.zoom = 500, 200, 0x2000
    tui.handle_key("P")
    tui.handle_key("3")
    assert 2 in tui.state.presets
    tui.handle_key("h")
    assert (tui.state.pan, tui.state.tilt) == (0, 0)
    tui.handle_key("3")
    assert tui.state.position()[:3] == (500, 200, 0x2000)
    tui.handle_key("n")
    tui.handle_key("c")
    assert 2 in tui.state.presets
    tui.handle_key("C")
    tui.handle_key("3")
    assert 2 not in tui.state.presets
    tui.handle_key("3")
    assert tui.message == "preset 3 is empty"


def test_standby_blocks_moves():
    tui, _ = make()
    tui.handle_key("o")
    assert not tui.state.power
    tui.handle_key("LEFT")
    assert tui.state.pan_velocity == 0
    assert "standby" in tui.message


def test_quit_and_frame():
    tui, _ = make()
    lines = tui.frame("test")
    assert lines[0].startswith("PTZ camera simulator")
    screen, _ = tui.layout("test", 120, 24)
    assert "[q]" in screen[-1] and "Quit" in screen[-1]
    assert not any(line.startswith("Ctrl+C") for line in lines)
    tui.handle_key("q")
    assert tui.quit


def test_network_and_camera_keys_switch_rendered_view():
    tui, _ = make()
    for key in ("n", "n"):
        tui.handle_key(key)
        lines = tui.frame("test")
        assert lines[0].startswith("Network Information")
        assert any(line.startswith("Hostname: ") for line in lines)
        assert any(line.startswith("FQDN: ") for line in lines)
        layout(tui, 120, 24)
        assert active_tab(tui) == "[n] Network"

    tui.handle_key("C")
    assert tui.pending == "clear"
    assert tui.frame("test")[0].startswith("Network Information")
    for key in ("c", "c"):
        tui.handle_key(key)
        lines = tui.frame("test")
        assert lines[0].startswith("PTZ camera simulator")
        layout(tui, 120, 24)
        assert active_tab(tui) == "[c] Camera"
        assert tui.pending is None


def test_serve_switches_views_in_a_terminal(tmp_path):
    pty = pytest.importorskip("pty")
    fcntl = pytest.importorskip("fcntl")
    termios = pytest.importorskip("termios")
    pytest.importorskip("curses")
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 160, 0, 0))
    env = dict(os.environ, TERM="xterm-256color",
               PYTHONPATH=str(Path(__file__).resolve().parents[1]))
    process = subprocess.Popen(
        [sys.executable, "-m", "ptzsim", "serve", "--host", "127.0.0.1",
         "--onvif", "0", "--no-discovery"],
        stdin=slave, stdout=slave, stderr=slave, cwd=tmp_path, env=env,
    )

    def expect_output(text, timeout=5):
        output = bytearray()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], max(0, deadline - time.monotonic()))
            if ready:
                output.extend(os.read(master, 65536))
                if text.encode() in output:
                    return
        pytest.fail(f"Terminal did not show {text!r}; last output: {bytes(output[-500:])!r}")

    try:
        expect_output("Last commands")
        os.write(master, b"f")
        expect_output("autofocus off")
        os.write(master, b"n")
        expect_output("Interfaces (")
        os.write(master, b"c")
        expect_output("Last commands")
        os.write(master, b"P")
        expect_output("save preset: press 1-9")
        os.write(master, b"\x1b")
        expect_output("preset action cancelled", timeout=0.5)
        os.write(master, b"?")
        expect_output("Keyboard commands")
        os.write(master, b"c")
        expect_output("Last commands")
        os.write(master, b"P")
        expect_output("save preset: press 1-9")
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 79, 0, 0))
        os.kill(process.pid, signal.SIGWINCH)
        expect_output("Minimum: 80 columns")
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        os.kill(process.pid, signal.SIGWINCH)
        expect_output("save preset: press 1-9")
        os.write(master, b"3")
        expect_output("save preset 3")
        os.write(master, b"q")
        assert process.wait(timeout=5) == 0
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)
        os.close(master)
        os.close(slave)


def test_position_limits_still_apply():
    tui, clock = make()
    tui.handle_key("LEFT")
    tui.state.tick(60)
    assert tui.state.pan == st.PAN_MIN


@pytest.mark.parametrize("width,height", [
    (160, 40), (120, 24), (120, 17), (120, 16), (120, 15), (120, 14), (120, 8),
])
@pytest.mark.parametrize("view", ["camera", "network"])
def test_layout_keeps_view_and_commands_visible_with_overflow(width, height, view):
    tui, _ = make()
    for number in range(9):
        tui.state.save_preset(number)
    for number in range(30):
        tui.camera.record("test", f"command {number}")
    tui.handle_key("n" if view == "network" else "c")
    lines, box = layout(tui, width, height)
    assert len(lines) == height
    assert all(len(line) <= width for line in lines)
    assert active_tab(tui) == {"camera": "[c] Camera", "network": "[n] Network"}[view]
    assert "[q]" in lines[-1] and "Quit" in lines[-1]
    assert "[?]" in "\n".join(lines[-2:])
    assert "Space" in "\n".join(lines[-12:])
    if box:
        top, left, rows, cols = box
        assert top >= 2
        assert top + rows <= height - len(tui.shortcuts(width, height)) - 1
        assert left + cols <= width


def test_paging_reaches_hidden_content_without_moving_camera():
    tui, _ = make()
    for number in range(9):
        tui.state.save_preset(number)
    before, _ = tui.layout("test", 120, 24)
    tui.handle_key("PAGEDOWN")
    lines, _ = tui.layout("test", 120, 24)
    assert lines[2:-4] != before[2:-4]
    assert any("Last commands" in line for line in lines)
    assert not tui.state.moving
    tui.handle_key("PAGEUP")
    lines, _ = tui.layout("test", 120, 24)
    assert any("Power:" in line for line in lines)


def test_compact_help_can_be_paged_and_closed_without_losing_view():
    tui, _ = make()
    tui.handle_key("n")
    tui.handle_key("?")
    lines, box = layout(tui, 120, 12)
    assert active_tab(tui) == "[?] Help" and tui.current_view == "network"
    assert box is None
    seen = "\n".join(lines)
    for _ in range(12):
        tui.handle_key("PAGEDOWN")
        lines, _ = tui.layout("test", 120, 12)
        seen += "\n".join(lines)
    for command in ("autofocus", "white balance", "standby", "preset"):
        assert command in seen
    tui.handle_key("ESC")
    layout(tui, 120, 12)
    assert active_tab(tui) == "[n] Network"
    assert tui.current_view == "network"


def test_pending_preset_prompt_survives_overflow_and_escape_cancels():
    tui, _ = make()
    for number in range(9):
        tui.state.save_preset(number)
    tui.handle_key("P")
    lines, _ = tui.layout("test", 120, 24)
    status_row = len(lines) - len(tui.shortcuts(120, 24)) - 1
    assert "save preset: press 1-9" in lines[status_row]
    tui.handle_key("ESC")
    assert tui.pending is None
    assert "cancel" in tui.message


def test_help_cancels_pending_preset_and_keeps_emergency_stop_available():
    tui, _ = make()
    tui.handle_key("RIGHT")
    tui.handle_key("P")
    tui.handle_key("?")
    layout(tui, 120, 24)
    assert active_tab(tui) == "[?] Help"
    assert tui.pending is None
    tui.handle_key("3")
    assert not tui.state.presets
    tui.handle_key(" ")
    assert not tui.state.moving
    tui.handle_key("n")
    layout(tui, 120, 24)
    assert active_tab(tui) == "[n] Network"


def test_compact_status_keeps_scroll_range_visible_after_long_feedback():
    tui, _ = make()
    tui.handle_key("RIGHT")
    tui.message = "status " * 25
    lines, _ = tui.layout("test", 120, 10)
    assert any(re.search(r"\d+-\d+/\d+$", line) for line in lines[-4:])


def test_compact_status_does_not_repeat_the_separator_when_truncated():
    tui, _ = make()
    tui.message = "x" * 109 + " | pending"
    lines, _ = tui.layout("test", 120, 10)
    status = next(line for line in lines[-4:] if re.search(r"\d+-\d+/\d+$", line))
    assert "| |" not in status


@pytest.mark.parametrize("width,height", [(160, 40), (120, 24), (120, 17), (120, 15)])
@pytest.mark.parametrize("view_key", ["c", "n"])
def test_footer_groups_and_labels_all_available_commands(width, height, view_key):
    tui, _ = make()
    tui.handle_key(view_key)
    lines, _ = tui.layout("test", width, height)
    footer = lines[-4:]
    groups = [
        ("MOVE", (("[Arrows/WASD]", "Pan/Tilt"), ("[+/-]", "Zoom"),
                  ("[Space]", "Stop"), ("[,/.]", "Speed"), ("[h]", "Home"))),
        ("PRESET", (("[1-9]", "Recall"), ("[P then 1-9]", "Save"),
                    ("[C then 1-9]", "Clear"))),
        ("CAMERA", (("[f]", "Autofocus"), ("[b]", "White balance"), ("[o]", "Power"))),
        ("VIEW", (("[c]", "Camera"), ("[n]", "Network"), ("[PgUp/PgDn]", "Scroll"),
                  ("[?]", "Help"), ("[q]", "Quit"))),
    ]
    for index, (group, commands) in enumerate(groups):
        start = footer[0].index(group)
        end = footer[0].index(groups[index + 1][0]) if index + 1 < len(groups) else width
        column = [line[start:end] for line in footer]
        for key, action in commands:
            assert any(re.search(re.escape(key) + r"\s+" + re.escape(action), line)
                       for line in column)
    assert "[?]" in "\n".join(lines[-2:])
    assert "[q]" in lines[-1] and "Quit" in lines[-1]


@pytest.mark.parametrize("width,height", [
    (120, 8), (120, 10), (120, 12), (120, 14), (160, 14),
])
def test_compact_footer_keeps_essential_actions_separate_and_readable(width, height):
    tui, _ = make()
    lines, _ = tui.layout("test", width, height)
    footer = "\n".join(lines[-4:])
    assert "[Space] Stop" in footer
    assert "PgUp" in footer and "Scroll" in footer
    assert "[?]" in lines[-1] and "Help" in lines[-1]
    assert "[q]" in lines[-1] and "Quit" in lines[-1]
    assert all(len(line) <= width for line in lines)


def test_help_footer_describes_only_available_actions():
    tui, _ = make()
    tui.handle_key("?")
    lines, _ = tui.layout("test", 120, 24)
    footer = "\n".join(lines[-2:])
    assert "[Space]" in footer and "Stop" in footer
    assert "[PgUp/PgDn]" in footer and "Scroll" in footer
    assert "[?/Esc]" in footer and "Back" in footer
    assert "[q]" in footer and "Quit" in footer
    assert "Pan/Tilt" not in footer


@pytest.mark.parametrize("use_color", [True, False])
def test_footer_keys_are_visually_distinct_from_actions(monkeypatch, use_color):
    mod = fake_curses(size=(24, 120))
    monkeypatch.setitem(sys.modules, "curses", mod)
    tui, _ = make()
    lines, _ = tui.layout("test", 120, 24)
    colors = tui_mod._init_colors() if use_color else {}
    tui_mod._draw(mod._screen, lines, None, colors, spans=tui.spans)
    cells = {}
    for call in mod._screen.calls:
        if call[0] == "addnstr":
            _, row, col, text, attr = call
            for offset, char in enumerate(text):
                cells[row, col + offset] = (char, attr)
    row = len(lines) - 1
    key = cells[row, lines[-1].index("[q]")]
    action = cells[row, lines[-1].index("Quit")]
    assert key[0] == "[" and action[0] == "Q"
    assert key[1] & mod.A_BOLD
    assert action[1] == mod.A_NORMAL
    if use_color:
        assert key[1] == tui_mod._style_attr(colors, "key")


def test_status_line_keeps_camera_state_and_fades_feedback():
    tui, clock = make()
    tui.handle_key("RIGHT")
    tui.camera.record("VISCA", "error: test", ok=False)
    lines, _ = tui.layout("test", 120, 24)
    status = lines[-5]
    assert "pan/tilt right" in status and "Speed 4/8" in status and "AF" in status
    assert "1 error" in status
    clock.now += tui_mod.MESSAGE_SECONDS + 1
    lines, _ = tui.layout("test", 120, 24)
    assert "pan/tilt right" not in lines[-5] and "Ready" in lines[-5]
    assert "Speed 4/8" in lines[-5]
    tui.handle_key("o")
    lines, _ = tui.layout("test", 120, 24)
    assert "STANDBY" in lines[-5]


def test_dashboard_colours_reach_the_screen():
    tui, _ = make()
    tui.camera.record("VISCA", "error: unknown command", ok=False)
    lines, _ = tui.layout("test", 160, 40)
    row = next(i for i, line in enumerate(lines) if "error: unknown command" in line)
    styles = {style for r, _, _, style in tui.spans if r == row}
    assert "red" in styles
    power = next(i for i, line in enumerate(lines) if line.startswith("Power: ON"))
    assert any(style == "green" for r, _, _, style in tui.spans if r == power)


def test_command_log_fills_the_free_rows():
    tui, _ = make()
    for number in range(60):
        tui.camera.record("test", f"command {number}")
    short, _ = tui.layout("test", 160, 30)
    tall, _ = tui.layout("test", 160, 50)
    count = lambda lines: sum("command " in line for line in lines)  # noqa: E731
    assert count(tall) > count(short) >= tui_mod.MIN_LOG_LINES
    assert any("command 59" in line for line in tall)  # newest entry visible


def test_picture_grows_with_the_terminal():
    tui, _ = make()
    _, small = tui.layout("test", 160, 40)
    _, large = tui.layout("test", 240, 70)
    assert large[3] > small[3] and large[2] > small[2]
    assert large[1] + large[3] <= 240


@pytest.mark.parametrize("view_key,view_name", [("c", "Camera"), ("n", "Network")])
def test_terminal_width_requires_80_columns_and_recovers_on_resize(view_key, view_name):
    tui, _ = make()
    tui.handle_key(view_key)
    lines, box = tui.layout("test", 79, 24)
    assert lines[0].startswith(view_name)
    assert any("80 columns" in line for line in lines)
    assert "[Space]" in lines[-1] and "[q]" in lines[-1]
    assert box is None

    lines, _ = layout(tui, 80, 24)
    assert view_name in active_tab(tui)
    assert "[q]" in lines[-1] and "[?]" in lines[-1]
    assert all(len(line) <= 80 for line in lines)
    assert not any("Terminal too small" in line for line in lines)


@pytest.mark.parametrize("width", [20, 60, 79])
def test_resize_notice_keeps_stop_and_quit_available(width):
    tui, _ = make()
    lines, box = tui.layout("test", width, 10)
    assert len(lines) == 10 and box is None
    assert any("80 columns" in line for line in lines)
    assert "[Space]" in "\n".join(lines[-2:])
    assert "[q]" in lines[-1]
    tui.handle_key("RIGHT")
    tui.handle_key(" ")
    assert not tui.state.moving
    tui.handle_key("q")
    assert tui.quit


def test_resize_notice_preserves_open_help():
    tui, _ = make()
    tui.handle_key("n")
    tui.handle_key("?")
    lines, _ = tui.layout("test", 79, 24)
    assert lines[0].startswith("Help |")
    lines, _ = layout(tui, 120, 24)
    assert active_tab(tui) == "[?] Help" and tui.current_view == "network"
    assert any("Keyboard commands" in line for line in lines)


@pytest.mark.parametrize("width", [120, 160])
def test_footer_uses_four_aligned_columns_in_four_rows(width):
    tui, _ = make()
    lines = tui.shortcuts(width, 24)
    assert len(lines) == 4
    for group, key in (("MOVE", "[Arrows/WASD]"), ("PRESET", "[1-9]"),
                       ("CAMERA", "[f]"), ("VIEW", "[c]")):
        assert lines[0].index(group) == lines[1].index(key)
    for group in ("PRESET", "CAMERA", "VIEW"):
        start = lines[0].index(group)
        assert all(line[start - 6:start] == " " * 6 for line in lines)
    assert lines[1].index("Pan/Tilt") == lines[2].index("Zoom") == lines[3].index("Stop")
    assert lines[2].index("[h]") == lines[3].index("[,/.]")
    assert lines[2].index("[?]") == lines[3].index("[q]")
    assert all(len(line) <= width for line in lines)


@pytest.mark.parametrize("width", [120, 160, 240])
def test_footer_commands_stay_compact_on_wide_terminals(width):
    tui, _ = make()
    lines = tui.shortcuts(width, 24)
    assert max(map(len, lines)) <= 120


def test_shorter_footer_leaves_more_room_for_content():
    tui, _ = make()
    for number in range(9):
        tui.state.save_preset(number)
    lines, _ = tui.layout("test", 120, 24)
    assert re.search(r"1-17/\d+$", lines[-5])


def test_resize_preserves_pending_preset_and_current_view():
    tui, _ = make()
    tui.handle_key("n")
    tui.handle_key("P")
    tui.handle_key("KEY_RESIZE")
    tui.layout("test", 119, 24)
    lines, _ = tui.layout("test", 120, 24)
    assert tui.pending == "save"
    assert tui.current_view == "network"
    assert any("save preset: press 1-9" in line for line in lines)


def test_cli_help_without_unix_terminal_modules(tmp_path):
    script = """\
import builtins
original_import = builtins.__import__
def import_without_terminal_modules(name, *args, **kwargs):
    if name in ("termios", "tty", "fcntl"):
        raise ModuleNotFoundError(name)
    return original_import(name, *args, **kwargs)
builtins.__import__ = import_without_terminal_modules
from ptzsim.cli import main
main(["serve", "--help"])
"""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=tmp_path, env=env,
        capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == 0, result.stderr
    assert "--no-tui" in result.stdout


@pytest.mark.skipif(sys.platform == "win32", reason="select monitors Unix file descriptors")
def test_dashboard_input_eof_does_not_request_shutdown(monkeypatch):
    state = display.DashboardState()

    async def run():
        await asyncio.wait_for(
            display.read_keyboard_input(state, asyncio.get_running_loop()), timeout=2,
        )
        assert not state.should_quit

    with open(os.devnull) as stream:
        monkeypatch.setattr(sys, "stdin", stream)
        asyncio.run(run())


@pytest.mark.parametrize("check", ["output-processing", "cancellation"])
def test_dashboard_input_preserves_terminal_modes(monkeypatch, check):
    pty = pytest.importorskip("pty")
    termios = pytest.importorskip("termios")
    master, slave = pty.openpty()
    before = termios.tcgetattr(slave)
    state = display.DashboardState()

    async def run():
        task = asyncio.create_task(
            display.read_keyboard_input(state, asyncio.get_running_loop())
        )

        async def wait_until(predicate):
            deadline = time.monotonic() + 2
            while not predicate():
                if task.done():
                    task.result()
                assert time.monotonic() < deadline, "dashboard input did not become ready"
                await asyncio.sleep(0.01)

        try:
            await wait_until(lambda: not termios.tcgetattr(slave)[3] & termios.ICANON)
            os.write(master, b"n")
            await wait_until(lambda: state.current_view == "network")
            if check == "output-processing":
                assert termios.tcgetattr(slave)[1] & termios.OPOST == before[1] & termios.OPOST
            else:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert termios.tcgetattr(slave) == before
        finally:
            state.should_quit = True
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            deadline = time.monotonic() + 2
            while termios.tcgetattr(slave) != before and time.monotonic() < deadline:
                await asyncio.sleep(0.01)

    try:
        with os.fdopen(os.dup(slave)) as stream:
            monkeypatch.setattr(sys, "stdin", stream)
            asyncio.run(run())
    finally:
        os.close(master)
        os.close(slave)


# ------------------------------------------------------- missing key handling
def test_autofocus_key_toggles_autofocus():
    tui, _ = make()
    assert tui.state.autofocus
    tui.handle_key("f")
    assert not tui.state.autofocus
    assert tui.camera.log[-1].description == "autofocus off"
    tui.handle_key("f")
    assert tui.state.autofocus
    assert tui.camera.log[-1].description == "autofocus on"


def test_zoom_jog_stops_when_the_key_repeat_ends():
    tui, clock = make()
    tui.handle_key("+")
    assert tui.state.zoom_velocity > 0
    clock.now += JOG_TIMEOUT + 0.01
    tui.tick()
    assert tui.state.zoom_velocity == 0


def test_zoom_jog_is_blocked_in_standby():
    tui, _ = make()
    tui.handle_key("o")
    tui.handle_key("+")
    assert tui.state.zoom_velocity == 0
    assert "standby" in tui.message


def test_zoom_key_repeat_keeps_a_single_log_entry():
    tui, _ = make()
    tui.handle_key("+")
    tui.handle_key("+")
    tui.handle_key("=")
    entries = [e for e in tui.camera.log if e.source == "TUI"]
    assert [e.description for e in entries] == [f"zoom tele (speed {SPEED_LEVELS // 2})"]


def test_tiny_terminal_shows_a_single_resize_hint():
    tui, _ = make()
    lines, box = tui.layout("t", 100, 2)
    assert box is None
    assert lines[0] == "Resize: 80x8"
    assert "[q]" in lines[1]


# ------------------------------------------- curses helpers with a fake module
import types

from ptzsim import tui as tui_mod


class FakeScreen:
    def __init__(self, keys=(), size=(24, 120)):
        self.keys = list(keys)
        self.size = size
        self.calls = []
        self.error = None  # set by fake_curses()

    def keypad(self, on):
        self.calls.append(("keypad", on))

    def nodelay(self, on):
        self.calls.append(("nodelay", on))

    def getmaxyx(self):
        return self.size

    def erase(self):
        self.calls.append(("erase",))

    def addnstr(self, row, col, text, count, attr):
        self.calls.append(("addnstr", row, col, text[:count], attr))

    def addstr(self, row, col, ch, attr):
        self.calls.append(("addstr", row, col, ch, attr))

    def refresh(self):
        self.calls.append(("refresh",))

    def getkey(self):
        if self.keys:
            return self.keys.pop(0)
        raise self.error()


def fake_curses(keys=(), size=(24, 120), **overrides):
    mod = types.ModuleType("curses")

    class error(Exception):
        pass

    mod.error = error
    mod.A_NORMAL, mod.A_BOLD, mod.A_REVERSE, mod.A_DIM = 0, 1, 2, 4
    for index, name in enumerate(("BLACK", "RED", "GREEN", "YELLOW", "BLUE", "MAGENTA", "CYAN", "WHITE")):
        setattr(mod, "COLOR_" + name, index)
    screen = FakeScreen(keys, size)
    screen.error = error
    mod._screen = screen
    mod.initscr = lambda: screen
    mod.noecho = mod.cbreak = mod.nocbreak = mod.echo = mod.endwin = lambda: None
    mod.curs_set = lambda visibility: None
    mod.has_colors = lambda: True
    mod.start_color = lambda: None
    mod.use_default_colors = lambda: None
    mod.init_pair = lambda number, fg, bg: None
    mod.color_pair = lambda number: 1000 + number
    for key, value in overrides.items():
        setattr(mod, key, value)
    return mod


def test_interactive_processes_keys_until_quit(monkeypatch):
    monkeypatch.delenv("ESCDELAY", raising=False)  # interactive() only sets the default
    mod = fake_curses(keys=["d", "\x1b", "[", "C", "q"])
    monkeypatch.setitem(sys.modules, "curses", mod)
    cam = ViscaCamera()
    asyncio.run(tui_mod.interactive(cam, "title", interval=0.01))
    screen = mod._screen
    assert os.environ.get("ESCDELAY") == "100"
    assert any(call[0] == "refresh" for call in screen.calls)
    assert any(call[0] == "addnstr" for call in screen.calls)
    assert ("keypad", False) in screen.calls  # terminal restored on exit
    descriptions = [e.description for e in cam.log]
    assert any("pan/tilt right" in d for d in descriptions)  # "d" and ESC [ C both jog right


def test_interactive_tolerates_curs_set_failure(monkeypatch):
    mod = fake_curses(keys=["q"])

    def broken_curs_set(visibility):
        raise mod.error()

    mod.curs_set = broken_curs_set
    monkeypatch.setitem(sys.modules, "curses", mod)
    asyncio.run(tui_mod.interactive(ViscaCamera(), "t", interval=0.01))
    assert ("keypad", False) in mod._screen.calls


@pytest.mark.parametrize("keys, expected", [
    (["[", "A"], "UP"), (["[", "B"], "DOWN"), (["[", "C"], "RIGHT"), (["[", "D"], "LEFT"),
    (["O", "A"], "UP"), (["O", "B"], "DOWN"), (["[", "5", "~"], "PAGEUP"), (["[", "6", "~"], "PAGEDOWN"),
])
def test_escape_sequence_maps_raw_arrow_keys(monkeypatch, keys, expected):
    mod = fake_curses(keys=keys)
    monkeypatch.setitem(sys.modules, "curses", mod)
    assert tui_mod._escape_sequence(mod._screen) == [expected]


@pytest.mark.parametrize("keys, expected", [(["c"], ["ESC", "c"]), ([], ["ESC"])])
def test_escape_keeps_a_key_typed_right_after_it(monkeypatch, keys, expected):
    mod = fake_curses(keys=keys)
    monkeypatch.setitem(sys.modules, "curses", mod)
    assert tui_mod._escape_sequence(mod._screen) == expected


def test_init_colors_without_color_support(monkeypatch):
    mod = fake_curses(has_colors=lambda: False)
    monkeypatch.setitem(sys.modules, "curses", mod)
    assert tui_mod._init_colors() == {}


def test_init_colors_when_start_color_fails(monkeypatch):
    mod = fake_curses(start_color=lambda: (_ for _ in ()).throw(mod.error()))
    monkeypatch.setitem(sys.modules, "curses", mod)
    assert tui_mod._init_colors() == {}


def test_init_colors_starts_without_pairs(monkeypatch):
    mod = fake_curses()
    monkeypatch.setitem(sys.modules, "curses", mod)
    assert tui_mod._init_colors() == {"_pairs": {}}


def test_style_attr_caches_and_combines_styles(monkeypatch):
    mod = fake_curses()
    monkeypatch.setitem(sys.modules, "curses", mod)
    colors = tui_mod._init_colors()
    assert tui_mod._style_attr(colors, None) == 0
    assert tui_mod._style_attr({}, "red") == 0  # no colour support: plain text
    attr = tui_mod._style_attr(colors, "red")
    assert attr == mod.color_pair(1)  # pairs are added on demand
    assert tui_mod._style_attr(colors, "red") == attr  # cached
    assert tui_mod._style_attr(colors, "bold") == mod.A_BOLD
    both = tui_mod._style_attr(colors, "white/blue+bold")
    assert both & mod.A_BOLD and both & mod.color_pair(2)
    assert tui_mod._style_attr(colors, "dim") == mod.A_DIM
    assert tui_mod._style_attr({}, "accent") == mod.A_BOLD | mod.A_REVERSE  # no colours


def test_style_attr_survives_exhausted_color_pairs(monkeypatch):
    mod = fake_curses()

    def init_pair(number, fg, bg):
        raise mod.error()

    mod.init_pair = init_pair
    monkeypatch.setitem(sys.modules, "curses", mod)
    colors = tui_mod._init_colors()
    assert tui_mod._style_attr(colors, "green") == 0


def test_draw_colours_the_picture_inside_the_view_box(monkeypatch):
    mod = fake_curses(size=(10, 40))
    monkeypatch.setitem(sys.modules, "curses", mod)
    colors = tui_mod._init_colors()
    lines = ["H" * 28 + " [c] Camera", "", "r2" + " " * 37, "r3" + " " * 37,
             "r4" + " " * 37, "status", "foot [q] Quit"]
    styles = [["red", None], ["bold", "white/blue"]]
    spans = [(0, 28, 11, "accent"), (6, 5, 3, "key"), (6, 99, 3, "key"), (40, 0, 1, "key")]
    tui_mod._draw(mod._screen, lines, (2, 5, 4, 10), colors, styles, spans)
    added = [call for call in mod._screen.calls if call[0] == "addstr"]
    assert added and all(call[1] > 2 for call in added)  # inside the box, below the header
    addnstr = [call for call in mod._screen.calls if call[0] == "addnstr" and call[4]]
    assert any(call[3] == " [c] Camera" for call in addnstr)  # active tab highlighted
    assert any(call[3] == "[q]" for call in addnstr)  # footer key highlighted


def test_draw_ignores_curses_write_errors(monkeypatch):
    mod = fake_curses(size=(6, 20))

    def broken(*args):
        raise mod.error()

    mod._screen.addnstr = broken
    mod._screen.addstr = broken
    monkeypatch.setitem(sys.modules, "curses", mod)
    colors = {"_pairs": {}}
    lines = ["H" * 20, "T" * 20, "body", "body2", "status", "foot [q]"]
    tui_mod._draw(mod._screen, lines, (2, 2, 3, 6), colors, [["red"]], [(0, 0, 1, "bold")])
    assert ("refresh",) in mod._screen.calls


@pytest.mark.parametrize("platform, resized", [("win32", [(0, 0)]), ("linux", [])])
def test_resize_is_adopted_on_windows_curses(monkeypatch, platform, resized):
    calls = []
    mod = fake_curses(keys=["KEY_RESIZE", "q"], resize_term=lambda rows, cols: calls.append((rows, cols)))
    monkeypatch.setitem(sys.modules, "curses", mod)
    monkeypatch.setattr(tui_mod.sys, "platform", platform)
    asyncio.run(tui_mod.interactive(ViscaCamera(), "t", interval=0.01))
    assert calls == resized


# ------------------------------------------------------------- mouse control
def test_click_regions_cover_tabs_and_single_key_shortcuts():
    tui, _ = make()
    lines, _ = tui.layout("test", 120, 24)
    regions = tui_mod.click_regions(lines, len(tui.shortcuts(120, 24)) + 1)
    tabs = {key: (row, col, length) for row, col, length, key in regions if row == 0}
    assert set(tabs) == {"c", "n", "?"}
    assert tabs["c"] == (0, lines[0].index("[c] Camera"), len("[c] Camera"))
    assert tabs["n"] == (0, lines[0].index("[n] Network"), len("[n] Network"))
    footer_keys = {key for row, _, _, key in regions if row > 0}
    assert {" ", "h", "f", "b", "o", "c", "n", "?", "q", "P", "C"} <= footer_keys
    assert (len(lines) - 1, lines[-1].index("[q]"), 3, "q") in regions


def test_click_regions_skip_multi_key_labels():
    tui, _ = make()
    lines, _ = tui.layout("test", 120, 24)
    regions = tui_mod.click_regions(lines, len(tui.shortcuts(120, 24)) + 1)
    covered = {(row, col) for row, col, length, _ in regions for col in range(col, col + length)}
    for label in ("[Arrows/WASD]", "[+/-]", "[1-9]", "[ / ]", "[,/.]", "[PgUp/PgDn]"):
        for row, line in enumerate(lines):
            col = line.find(label)
            if col >= 0:
                assert all((row, c) not in covered for c in range(col, col + len(label)))


def test_click_regions_in_tiny_terminal_keep_stop_and_quit_clickable():
    tui, _ = make()
    lines, _ = tui.layout("test", 100, 10)
    regions = tui_mod.click_regions(lines, len(tui.shortcuts(100, 10)) + 1)
    keys = {key for _, _, _, key in regions}
    assert " " in keys and "q" in keys


def test_handle_click_dispatches_the_region_key():
    tui, _ = make()
    lines, _ = tui.layout("test", 120, 24)
    regions = tui_mod.click_regions(lines, len(tui.shortcuts(120, 24)) + 1)
    tui.handle_click(lines[-1].index("[q]") + 1, len(lines) - 1, regions)
    assert tui.quit


def test_handle_click_on_a_tab_switches_the_view():
    tui, _ = make()
    lines, _ = tui.layout("test", 120, 24)
    regions = tui_mod.click_regions(lines, len(tui.shortcuts(120, 24)) + 1)
    tui.handle_click(lines[0].index("[n] Network") + 2, 0, regions)
    assert tui.current_view == "network"
    lines, _ = tui.layout("test", 120, 24)
    regions = tui_mod.click_regions(lines, len(tui.shortcuts(120, 24)) + 1)
    tui.handle_click(lines[0].index("[c] Camera") + 2, 0, regions)
    assert tui.current_view == "camera"


def test_handle_click_outside_all_regions_does_nothing():
    tui, _ = make()
    lines, _ = tui.layout("test", 120, 24)
    regions = tui_mod.click_regions(lines, len(tui.shortcuts(120, 24)) + 1)
    tui.handle_click(0, 0, regions)  # product name in the header
    tui.handle_click(5, 3, regions)  # content
    assert not tui.quit and tui.current_view == "camera" and not tui.state.moving


def test_interactive_mouse_click_switches_view_and_restores_mouse_mask(monkeypatch):
    probe = TuiController(ViscaCamera())
    lines, _ = probe.layout("title", 120, 24)
    net_col = lines[0].index("[n] Network") + 1
    masks = []
    mod = fake_curses(KEY_MOUSE="KEY_MOUSE", ALL_MOUSE_EVENTS=8,
                      BUTTON1_CLICKED=1, BUTTON1_PRESSED=2, BUTTON1_DOUBLE_CLICKED=4,
                      mousemask=masks.append,
                      getmouse=lambda: (0, net_col, 0, 0, 1))
    frames = [[], ["KEY_MOUSE"], ["q"]]  # first frame draws, so regions exist for the click

    def getkey():
        if frames[0]:
            return frames[0].pop(0)
        frames.pop(0)
        raise mod.error()

    mod._screen.getkey = getkey
    monkeypatch.setitem(sys.modules, "curses", mod)
    cam = ViscaCamera()
    asyncio.run(tui_mod.interactive(cam, "title", interval=0.01))
    assert masks == [8, 0]  # mouse events requested on start, mask restored on exit
    body = [call[3] for call in mod._screen.calls if call[0] == "addnstr" and call[1] > 0]
    assert any(text.startswith("Interfaces (") for text in body)  # the network view was drawn


def test_interactive_without_mouse_support_still_runs(monkeypatch):
    mod = fake_curses(keys=["q"])  # no mousemask/getmouse attributes
    monkeypatch.setitem(sys.modules, "curses", mod)
    asyncio.run(tui_mod.interactive(ViscaCamera(), "t", interval=0.01))
    assert ("keypad", False) in mod._screen.calls


def test_every_command_has_a_handler_and_no_key_is_bound_twice():
    for command in tui_mod.COMMANDS:
        if command.keys:
            assert callable(getattr(TuiController, f"_cmd_{command.name}", None)), command.name
    assert len(tui_mod.KEY_COMMANDS) == sum(len(c.keys) for c in tui_mod.COMMANDS)


def test_help_page_and_legend_come_from_the_command_table():
    help_keys = {key for _, commands in tui_mod.HELP for key, _ in commands}
    legend_keys = {key for _, rows in tui_mod.LEGEND for row in rows for key, _ in row}
    assert help_keys == {c.help_keys for c in tui_mod.COMMANDS if c.help_keys}
    assert legend_keys == {c.legend for c in tui_mod.COMMANDS if c.legend}


def test_preset_name_with_a_line_break_takes_two_screen_rows():
    tui, _ = make()
    tui.state.save_preset(0)
    tui.state.presets[0].name = "Gate\nNorth"
    lines = [text for text, _ in tui._content("test", 40)]
    assert not any("\n" in text for text in lines)
    assert "North" in lines
