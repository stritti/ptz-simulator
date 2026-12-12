# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""Tests for the Pelco-D protocol (7-byte serial frames on the shared camera)."""

import asyncio
import json
import os

import pytest

from ptzsim import state as st
from ptzsim.pelco import (FOCUS_FAR, PAN_LEFT, PAN_RIGHT, PelcoCamera, TILT_DOWN, TILT_UP,
                          ZOOM_TELE, ZOOM_WIDE, checksum, make_frame, split_frames)
from ptzsim.testing import serve
from ptzsim.visca import ViscaCamera


def make(address: int = 1):
    camera = ViscaCamera(instant=True)
    return PelcoCamera(camera, address), camera


def run(pelco: PelcoCamera, frame: bytes):
    replies = []
    pelco.process(frame, replies.append)
    return replies


# ------------------------------------------------------------- frame format
def test_checksum_is_sum_of_bytes_2_to_6():
    # FF 01 00 02 20 00 23: 01+00+02+20+00 = 0x23
    assert checksum(make_frame(1, 0x00, 0x02, 0x20, 0x00)[:-1]) == 0x23
    assert make_frame(1, 0x00, 0x02, 0x20, 0x00) == bytes.fromhex("FF 01 00 02 20 00 23")


def test_split_frames_resyncs_on_the_sync_byte():
    buffer = bytearray(b"\x00\x11" + make_frame(1, 0x00, 0x00, 0x00, 0x00))
    assert split_frames(buffer) == [make_frame(1, 0x00, 0x00, 0x00, 0x00)]
    assert not buffer  # garbage without a sync byte is dropped
    buffer.extend(b"\x42" + make_frame(2, 0x00, 0x03, 0x00, 0x05))
    assert split_frames(buffer) == [make_frame(2, 0x00, 0x03, 0x00, 0x05)]
    # an incomplete frame stays buffered until the rest arrives
    buffer.extend(make_frame(3, 0x00, 0x00, 0x00, 0x00)[:4])
    assert split_frames(buffer) == []
    buffer.extend(make_frame(3, 0x00, 0x00, 0x00, 0x00)[4:])
    assert split_frames(buffer) == [make_frame(3, 0x00, 0x00, 0x00, 0x00)]


def test_split_frames_resyncs_after_a_stray_sync_byte():
    # a stray 0xFF before a valid frame must not swallow it: the invalid
    # 7-byte candidate is dropped byte by byte, the real frame survives
    valid = make_frame(1, 0x00, PAN_RIGHT, 0x20, 0x00)  # FF 01 00 02 20 00 23
    buffer = bytearray(b"\xFF" + valid)
    assert split_frames(buffer) == [valid]
    assert not buffer


def test_wrong_checksum_gets_no_reply():
    pelco, camera = make()
    frame = bytearray(make_frame(1, 0x00, PAN_RIGHT, 0x20, 0x00))
    frame[-1] ^= 0xFF
    assert run(pelco, bytes(frame)) == []
    assert pelco.state.pan_velocity == 0.0
    assert not camera.log[-1].ok


def test_frame_for_another_address_stays_silent():
    pelco, camera = make(address=1)
    assert run(pelco, make_frame(2, 0x00, PAN_RIGHT, 0x20, 0x00)) == []
    assert pelco.state.pan_velocity == 0.0
    assert not camera.log  # not even logged: on the bus nobody answers


# ------------------------------------------------------------------- driving
def test_general_response_is_4_bytes_with_the_request_checksum():
    # SX400 Pelco-D spec 3.2.1: FF, address, ALARMS = 0x00, received CKSM + ALARMS
    pelco, _ = make(address=7)
    frame = make_frame(7, 0x00, PAN_RIGHT, 0x20, 0x00)  # FF 07 00 02 20 00 29
    assert pelco.ack(frame) == bytes([0xFF, 7, 0x00, 0x29])
    # the alarm byte stays 0x00 also when command 1 is set (focus near)
    assert pelco.ack(make_frame(7, 0x01, 0x00, 0x00, 0x00)) == bytes([0xFF, 7, 0x00, 0x08])


def test_pan_right_at_medium_speed():
    pelco, camera = make()
    frame = make_frame(1, 0x00, PAN_RIGHT, 0x20, 0x00)
    assert run(pelco, frame) == [pelco.ack(frame)]  # FF 01 00 23
    # 0x20 = 32 of 0x3F -> round(32 * 24 / 63) = 12 VISCA speed steps
    assert pelco.state.pan_velocity == 12 * st.PAN_TILT_UNITS_PER_SPEED_STEP
    assert pelco.state.tilt_velocity == 0.0
    assert "pan right" in camera.log[-1].description


def test_tilt_down_turbo_and_combined_move():
    pelco, _ = make()
    run(pelco, make_frame(1, 0x00, TILT_DOWN | PAN_LEFT, 0x40, 0x3F))  # 0x40 = turbo (D 5.0.1 3.1.2)
    assert pelco.state.tilt_velocity == -st.TILT_SPEED_MAX * st.PAN_TILT_UNITS_PER_SPEED_STEP
    assert pelco.state.pan_velocity == -st.PAN_SPEED_MAX * st.PAN_TILT_UNITS_PER_SPEED_STEP


def test_speed_zero_is_the_slowest_motion_not_a_stop():
    # Pelco manual 3.1.2: 0x00 is a valid but slow speed; stopping needs cleared bits.
    pelco, _ = make()
    run(pelco, make_frame(1, 0x00, PAN_RIGHT, 0x00, 0x00))
    assert pelco.state.pan_velocity == 1 * st.PAN_TILT_UNITS_PER_SPEED_STEP


def test_cleared_direction_bits_stop_their_axis():
    pelco, _ = make()
    run(pelco, make_frame(1, 0x00, PAN_RIGHT | ZOOM_TELE, 0x20, 0x00))
    assert pelco.state.pan_velocity > 0.0 and pelco.state.zoom_velocity > 0.0
    # a zoom-only frame stops the pan: the frame describes the whole motion state
    run(pelco, make_frame(1, 0x00, ZOOM_TELE, 0x3F, 0x00))
    assert pelco.state.pan_velocity == 0.0
    assert pelco.state.zoom_velocity > 0.0
    # ... and a pan-only frame stops the zoom
    run(pelco, make_frame(1, 0x00, PAN_RIGHT, 0x20, 0x00))
    assert pelco.state.zoom_velocity == 0.0
    assert pelco.state.pan_velocity > 0.0


def test_stop_all():
    pelco, camera = make()
    run(pelco, make_frame(1, 0x00, PAN_RIGHT, 0x20, 0x00))
    run(pelco, make_frame(1, 0x00, ZOOM_TELE, 0x3F, 0x00))
    frame = make_frame(1, 0x00, 0x00, 0x00, 0x00)
    assert run(pelco, frame) == [pelco.ack(frame)]
    assert not pelco.state.moving
    assert camera.log[-1].description == "stop all"


def test_zoom_tele_and_wide():
    pelco, _ = make()
    run(pelco, make_frame(1, 0x00, ZOOM_TELE, 0x3F, 0x00))
    assert pelco.state.zoom_velocity > 0.0
    run(pelco, make_frame(1, 0x00, ZOOM_WIDE, 0x3F, 0x00))
    assert pelco.state.zoom_velocity < 0.0


def test_zoom_speed_comes_from_set_zoom_speed_not_from_data1():
    # data 1 is the pan speed (5.1.1); the zoom speed is set with 00 25 00 <0..3> (5.2.1)
    pelco, _ = make()
    run(pelco, make_frame(1, 0x00, ZOOM_TELE, 0x00, 0x00))
    fast = pelco.state.zoom_velocity
    assert fast == (7 + 1) * st.ZOOM_UNITS_PER_SPEED_STEP  # default: highest speed
    frame = make_frame(1, 0x00, 0x25, 0x00, 0x00)  # slowest
    assert run(pelco, frame) == [pelco.ack(frame)]
    run(pelco, make_frame(1, 0x00, ZOOM_TELE, 0x3F, 0x00))
    assert 0.0 < pelco.state.zoom_velocity < fast
    run(pelco, make_frame(1, 0x00, 0x25, 0x00, 0x09))  # out of range: low medium
    run(pelco, make_frame(1, 0x00, ZOOM_TELE, 0x00, 0x00))
    assert pelco.state.zoom_velocity == (2 + 1) * st.ZOOM_UNITS_PER_SPEED_STEP


def test_set_focus_speed():
    pelco, _ = make()
    pelco.state.autofocus = False
    frame = make_frame(1, 0x00, 0x27, 0x00, 0x03)
    assert run(pelco, frame) == [pelco.ack(frame)]
    run(pelco, make_frame(1, 0x00, FOCUS_FAR, 0x00, 0x00))
    assert pelco.state.focus_velocity == -(7 + 1) * st.FOCUS_UNITS_PER_SPEED_STEP


@pytest.mark.parametrize("cmd1, cmd2", [
    (0x00, PAN_LEFT | PAN_RIGHT), (0x00, TILT_UP | TILT_DOWN), (0x00, ZOOM_TELE | ZOOM_WIDE),
    (0x01, FOCUS_FAR), (0x06, 0x00),
])
def test_contradicting_directions_are_invalid(cmd1, cmd2):
    # SX400 Pelco-D spec 5.1.1 note 4: inconsistent combinations are invalid
    pelco, camera = make()
    pelco.state.autofocus = False
    assert run(pelco, make_frame(1, cmd1, cmd2, 0x20, 0x20)) == []
    assert not pelco.state.moving
    assert "contradicting" in camera.log[-1].description and not camera.log[-1].ok


def test_iris_open_close_is_acknowledged():
    pelco, camera = make()
    frame = make_frame(1, 0x02, 0x00, 0x00, 0x00)
    assert run(pelco, frame) == [pelco.ack(frame)]
    assert "iris open" in camera.log[-1].description


def test_standard_command_stops_after_runaway_timeout(monkeypatch):
    # section 4: standard commands stop after 15 s; a new drive restarts the timer
    import ptzsim.pelco as pelco_module
    monkeypatch.setattr(pelco_module, "RUNAWAY_TIMEOUT", 0.05)

    async def scenario():
        pelco, camera = make()
        run(pelco, make_frame(1, 0x00, PAN_RIGHT | ZOOM_TELE, 0x20, 0x00))
        await asyncio.sleep(0.03)
        run(pelco, make_frame(1, 0x00, PAN_RIGHT | ZOOM_TELE, 0x20, 0x00))  # restarts the timer
        await asyncio.sleep(0.03)
        still_moving = pelco.state.pan_velocity > 0.0
        await asyncio.sleep(0.05)
        return pelco, camera, still_moving

    pelco, camera, still_moving = asyncio.run(scenario())
    assert still_moving
    assert pelco.state.pan_velocity == 0.0 and pelco.state.zoom_velocity == 0.0
    assert "runaway" in camera.log[-1].description


def test_runaway_timer_does_not_abort_a_preset_recall(monkeypatch):
    import ptzsim.pelco as pelco_module
    monkeypatch.setattr(pelco_module, "RUNAWAY_TIMEOUT", 0.02)

    async def scenario():
        pelco = PelcoCamera(ViscaCamera(instant=False))
        pelco.state.pan = 500.0
        run(pelco, make_frame(1, 0x00, 0x03, 0x00, 0x02))  # set preset 2
        pelco.state.pan = 0.0
        run(pelco, make_frame(1, 0x00, PAN_LEFT, 0x20, 0x00))  # drive, arms the timer
        run(pelco, make_frame(1, 0x00, 0x07, 0x00, 0x02))  # call preset 2
        await asyncio.sleep(0.05)
        return pelco

    pelco = asyncio.run(scenario())
    assert pelco.state.pan_target is not None and pelco.state.pan_target[0] == 500.0


def test_runaway_timer_leaves_a_newer_move_of_another_protocol_alone(monkeypatch):
    import ptzsim.pelco as pelco_module
    monkeypatch.setattr(pelco_module, "RUNAWAY_TIMEOUT", 0.02)

    async def scenario():
        pelco, _ = make()
        run(pelco, make_frame(1, 0x00, PAN_RIGHT | ZOOM_TELE, 0x20, 0x00))
        pelco.state.drive_pan_tilt(-1, 0, 5, 1)  # e.g. ONVIF ContinuousMove takes over pan
        await asyncio.sleep(0.05)
        return pelco

    pelco = asyncio.run(scenario())
    assert pelco.state.pan_velocity < 0.0  # the newer move keeps running
    assert pelco.state.zoom_velocity == 0.0  # the Pelco zoom drive was stopped


def test_runaway_stop_keeps_position_targets(monkeypatch):
    # a move to a target started elsewhere (e.g. ONVIF AbsoluteMove) is not a Pelco drive
    pelco, _ = make()
    pelco.state.move_pan_tilt_to(100.0, 0.0, 5, 5)
    pelco._runaway_stop()
    assert pelco.state.pan_target is not None


def test_stop_cancels_the_runaway_timer(monkeypatch):
    import ptzsim.pelco as pelco_module
    monkeypatch.setattr(pelco_module, "RUNAWAY_TIMEOUT", 0.02)

    async def scenario():
        pelco, camera = make()
        run(pelco, make_frame(1, 0x00, PAN_RIGHT, 0x20, 0x00))
        run(pelco, make_frame(1, 0x00, 0x00, 0x00, 0x00))
        await asyncio.sleep(0.05)
        return camera

    camera = asyncio.run(scenario())
    assert camera.log[-1].description == "stop all"


def test_focus_is_ignored_while_autofocus_is_on():
    pelco, camera = make()
    assert pelco.state.autofocus
    frame = make_frame(1, 0x00, FOCUS_FAR, 0x00, 0x00)
    assert run(pelco, frame) == [pelco.ack(frame)]  # the command is acked ...
    assert pelco.state.focus_velocity == 0.0  # ... but focus does not move
    assert any("autofocus" in e.description and not e.ok for e in camera.log)


def test_focus_far_in_cmd2_and_focus_near_in_cmd1_bit0():
    pelco, _ = make()
    pelco.state.autofocus = False
    run(pelco, make_frame(1, 0x00, FOCUS_FAR, 0x00, 0x00))  # FF 01 00 80 00 00 81
    assert pelco.state.focus_velocity < 0.0
    run(pelco, make_frame(1, 0x01, 0x00, 0x00, 0x00))  # FF 01 01 00 00 00 02
    assert pelco.state.focus_velocity > 0.0


def test_commands_are_ignored_in_standby():
    pelco, camera = make()
    pelco.state.power = False
    assert run(pelco, make_frame(1, 0x00, PAN_RIGHT, 0x20, 0x00)) == []
    assert pelco.state.pan_velocity == 0.0
    assert not camera.log[-1].ok


# ------------------------------------------------------------------- presets
def test_preset_set_call_clear():
    pelco, camera = make()
    pelco.state.pan, pelco.state.tilt = 100.0, -50.0
    # extended command: opcode in cmd2, preset number in data2
    assert run(pelco, make_frame(1, 0x00, 0x03, 0x00, 0x05)) == [bytes.fromhex("FF 01 00 09")]
    pelco.state.pan = pelco.state.tilt = 0.0
    assert run(pelco, make_frame(1, 0x00, 0x07, 0x00, 0x05)) == [bytes.fromhex("FF 01 00 0D")]
    # instant mode (the test camera has instant=True): the recall jumps at once
    assert (pelco.state.pan, pelco.state.tilt) == (100.0, -50.0)
    assert not pelco.state.busy
    assert run(pelco, make_frame(1, 0x00, 0x05, 0x00, 0x05)) == [bytes.fromhex("FF 01 00 0B")]
    assert 5 not in pelco.state.presets


def test_preset_frames_do_not_trigger_motion():
    pelco, _ = make()
    run(pelco, make_frame(1, 0x00, 0x03, 0x00, 0x05))  # set preset 5: cmd2 0x03 has bit 1 set
    assert not pelco.state.moving


def test_preset_recall_without_instant_mode_moves_at_motor_speed():
    camera = ViscaCamera(instant=False)
    pelco = PelcoCamera(camera)
    pelco.state.pan = 500.0
    run(pelco, make_frame(1, 0x00, 0x03, 0x00, 0x02))  # set preset 2
    pelco.state.pan = 0.0
    run(pelco, make_frame(1, 0x00, 0x07, 0x00, 0x02))  # call preset 2
    assert pelco.state.busy  # still moving towards the target, not jumped
    assert pelco.state.pan == 0.0


def test_call_of_an_unset_preset_gets_no_reply():
    pelco, camera = make()
    assert run(pelco, make_frame(1, 0x00, 0x07, 0x00, 0x09)) == []
    assert "not set" in camera.log[-1].description


def test_preset_number_above_99_gets_no_reply():
    pelco, camera = make()
    assert run(pelco, make_frame(1, 0x00, 0x03, 0x00, 200)) == []
    assert "out of range" in camera.log[-1].description


def test_unsupported_extended_commands_get_no_reply():
    pelco, camera = make()
    assert run(pelco, make_frame(1, 0x00, 0x45, 0x00, 0x00)) == []  # cmd2 opcode unknown
    assert run(pelco, make_frame(1, 0x10, 0x00, 0x00, 0x00)) == []  # cmd1 autoscan
    assert run(pelco, make_frame(1, 0x88, 0x00, 0x00, 0x00)) == []  # sense + camera on
    assert all(camera.log[i].ok is False for i in (-3, -2, -1))


# ------------------------------------------------------------ end to end pty
@pytest.mark.skipif(not hasattr(os, "openpty"), reason="pty needs POSIX")
def test_pelco_d_over_pty(tmp_path):
    link = tmp_path / "ttyPelcoD"

    async def run():
        async with serve("--pelco-d", str(link), "--pelco-d-address", "7") as ctx:
            assert [str(e) for e in ctx.endpoints] == [f"Pelco-D serial {link}"]
            fd = os.open(str(link), os.O_RDWR | os.O_NOCTTY)
            try:
                os.write(fd, make_frame(7, 0x00, PAN_RIGHT, 0x20, 0x00))  # ... 29
                data = b""
                for _ in range(50):
                    await asyncio.sleep(0.02)
                    os.set_blocking(fd, False)
                    try:
                        data += os.read(fd, 64)
                    except BlockingIOError:
                        pass
                    if len(data) >= 4:
                        break
                return ctx, data
            finally:
                os.close(fd)

    ctx, data = asyncio.run(run())
    assert data == bytes([0xFF, 7, 0x00, 0x29])  # 4-byte general response
    assert ctx.state.pan_velocity > 0.0


async def _pelco_exchange(link, frame: bytes, wait: float = 0.5) -> bytes:
    """Write one frame to the Pelco-D pty and collect what comes back within ``wait`` seconds."""
    fd = os.open(str(link), os.O_RDWR | os.O_NOCTTY)
    try:
        os.set_blocking(fd, False)
        os.write(fd, frame)
        data = b""
        for _ in range(int(wait / 0.02)):
            await asyncio.sleep(0.02)
            try:
                data += os.read(fd, 64)
            except BlockingIOError:
                pass
        return data
    finally:
        os.close(fd)


@pytest.mark.skipif(not hasattr(os, "openpty"), reason="pty needs POSIX")
def test_pelco_d_over_pty_is_captured(tmp_path):
    link, capture = tmp_path / "ttyPelcoD", tmp_path / "capture.jsonl"
    frame = make_frame(1, 0x00, PAN_RIGHT, 0x20, 0x00)

    async def run():
        async with serve("--pelco-d", str(link), "--capture", str(capture)):
            return await _pelco_exchange(link, frame, wait=0.2)

    ack = bytes([0xFF, 1, 0x00, frame[-1]])  # general response: request checksum + alarms 0x00
    assert asyncio.run(run()) == ack
    records = [json.loads(line) for line in capture.read_text().splitlines()]
    assert [(r["dir"], r["transport"], r["data"]) for r in records] == [
        ("rx", "Pelco-D/serial", frame.hex()), ("tx", "Pelco-D/serial", ack.hex())]
    assert records[0]["replay"] is False  # --script replays VISCA only


@pytest.mark.skipif(not hasattr(os, "openpty"), reason="pty needs POSIX")
def test_pelco_d_over_pty_honours_fault_injection(tmp_path):
    link = tmp_path / "ttyPelcoD"

    async def run():
        async with serve("--pelco-d", str(link), "--loss", "100") as ctx:
            data = await _pelco_exchange(link, make_frame(1, 0x00, PAN_RIGHT, 0x20, 0x00), wait=0.2)
            return ctx, data

    ctx, data = asyncio.run(run())
    assert data == b""  # the general response was dropped
    assert ctx.faults.dropped == 1
    assert ctx.state.pan_velocity > 0.0  # the command itself was executed


@pytest.mark.skipif(not hasattr(os, "openpty"), reason="pty needs POSIX")
def test_pelco_d_plugin_releases_the_pty(tmp_path):
    link = tmp_path / "ttyPelcoD"

    async def run():
        async with serve("--pelco-d", str(link)) as ctx:
            port = ctx.plugins[0].servers[0]
            assert link.is_symlink()
            return port

    port = asyncio.run(run())
    assert (port.master, port.slave) == (-1, -1)
    assert not link.exists()


# ------------------------------------------------- positions (D 5.0.1 5.38-5.47)
def _value(reply: bytes) -> int:
    return (reply[4] << 8) | reply[5]


@pytest.mark.parametrize("opcode, resp", [(0x51, 0x59), (0x53, 0x5B), (0x55, 0x5D)])
def test_queries_answer_with_an_extended_response(opcode, resp):
    pelco, _ = make(address=3)
    [reply] = run(pelco, make_frame(3, 0x00, opcode, 0x00, 0x00))
    assert len(reply) == 7 and reply[:4] == bytes([0xFF, 3, 0x00, resp])
    assert reply[6] == sum(reply[1:6]) & 0xFF  # checksum over bytes 2..6


def test_query_pan_and_tilt_use_hundredths_of_a_degree():
    pelco, _ = make()
    pelco.state.pan = 45 * st.UNITS_PER_DEGREE  # 45 deg right
    pelco.state.tilt = -45 * st.UNITS_PER_DEGREE / 3  # 15 deg down
    assert _value(run(pelco, make_frame(1, 0x00, 0x51, 0x00, 0x00))[0]) == 4500
    assert _value(run(pelco, make_frame(1, 0x00, 0x53, 0x00, 0x00))[0]) == 1500
    pelco.state.pan = -90 * st.UNITS_PER_DEGREE  # 90 deg left = 270 deg
    pelco.state.tilt = 45 * st.UNITS_PER_DEGREE  # 45 deg up reads 31500 (5.46.2)
    assert _value(run(pelco, make_frame(1, 0x00, 0x51, 0x00, 0x00))[0]) == 27000
    assert _value(run(pelco, make_frame(1, 0x00, 0x53, 0x00, 0x00))[0]) == 31500


def test_query_zoom_is_magnification_over_zoom_limit():
    pelco, _ = make()
    pelco.state.zoom = st.ZOOM_MAX  # 20x of 20x
    assert _value(run(pelco, make_frame(1, 0x00, 0x55, 0x00, 0x00))[0]) == 0xFFFF
    pelco.state.zoom = st.ZOOM_MIN  # 1x of 20x
    assert _value(run(pelco, make_frame(1, 0x00, 0x55, 0x00, 0x00))[0]) == round(65535 / 20)


def test_set_pan_tilt_zoom_position_round_trip():
    pelco, _ = make()
    for opcode, value in ((0x4B, 4500), (0x4D, 31500), (0x4F, 0x8000)):
        frame = make_frame(1, 0x00, opcode, value >> 8, value & 0xFF)
        assert run(pelco, frame) == [pelco.ack(frame)]  # general reply
    assert round(pelco.state.pan_degrees) == 45
    assert round(pelco.state.tilt_degrees) == 45  # 31500 = 45 deg up
    assert abs(pelco.pelco_position("zoom") - 0x8000) <= 2
    # 33000 = 330 deg = 30 deg left
    run(pelco, make_frame(1, 0x00, 0x4B, 33000 >> 8, 33000 & 0xFF))
    assert round(pelco.state.pan_degrees) == -30


def test_set_position_out_of_range_gets_no_reply():
    pelco, camera = make()
    assert run(pelco, make_frame(1, 0x00, 0x4B, 36000 >> 8, 36000 & 0xFF)) == []
    assert "out of range" in camera.log[-1].description


def test_set_position_moves_at_motor_speed_without_instant():
    pelco = PelcoCamera(ViscaCamera(instant=False))
    run(pelco, make_frame(1, 0x00, 0x4B, 4500 >> 8, 4500 & 0xFF))
    assert pelco.state.pan == 0.0 and pelco.state.pan_target is not None


def test_set_position_keeps_runaway_protection_for_other_driven_axes(monkeypatch):
    import ptzsim.pelco as pelco_module
    monkeypatch.setattr(pelco_module, "RUNAWAY_TIMEOUT", 0.02)

    async def scenario():
        pelco = PelcoCamera(ViscaCamera(instant=False))
        run(pelco, make_frame(1, 0x00, PAN_RIGHT, 0x01, 0x00))  # slow continuous pan
        run(pelco, make_frame(1, 0x00, 0x4F, 0x80, 0x00))  # set zoom position
        await asyncio.sleep(0.05)
        return pelco

    pelco = asyncio.run(scenario())
    assert pelco.state.pan_velocity == 0.0  # the pan drive still timed out
    assert pelco.state.zoom_target is not None  # the zoom position move keeps going


def test_set_pan_position_leaves_the_tilt_drive_alone():
    pelco = PelcoCamera(ViscaCamera(instant=False))
    run(pelco, make_frame(1, 0x00, TILT_UP, 0x00, 0x20))  # continuous tilt
    run(pelco, make_frame(1, 0x00, 0x4B, 0x23, 0x28))  # set pan position 90.00 deg
    assert pelco.state.tilt_velocity != 0.0 and pelco.state.tilt_target is None
    assert pelco.state.pan_target is not None and pelco.state.pan_velocity == 0.0
