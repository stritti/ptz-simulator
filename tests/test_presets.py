# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""Presets: a save keeps the exact position, a recall returns to it, a preset file
keeps presets across restarts, and the ptzsim.testing helpers check it."""

import asyncio
import json
import socket
import urllib.request

import pytest

from ptzsim import state as st
from ptzsim.cli import main
from ptzsim.pelco import PelcoCamera, make_frame
from ptzsim.presets import presets_from_json
from ptzsim.testing import assert_at_preset, free_port, preset_position, serve
from ptzsim.transports import SONY_HEADER, SONY_VISCA_COMMAND
from ptzsim.visca import ViscaCamera, parse_hex

SOAP = ('<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:tptz="http://www.onvif.org/ver20/ptz/wsdl" xmlns:tt="http://www.onvif.org/ver10/schema">'
        '<s:Body>{}</s:Body></s:Envelope>')
PROFILE = "<tptz:ProfileToken>Profile_1</tptz:ProfileToken>"


def soap(port, body):
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/onvif/ptz_service", SOAP.format(body).encode(),
        {"Content-Type": "application/soap+xml"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.read().decode()


def visca_ip(port, packets):
    """Send hex packets over Sony VISCA over IP, one after the other; return the replies."""
    replies = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.3)
        for sequence, packet in enumerate(packets, 1):
            data = parse_hex(packet)
            s.sendto(SONY_HEADER.pack(SONY_VISCA_COMMAND, len(data), sequence) + data, ("127.0.0.1", port))
            while True:
                try:
                    replies.append(s.recv(1024)[SONY_HEADER.size:])
                except socket.timeout:
                    break
    return replies


def place(state, pan, tilt, zoom, focus=0x8000):
    """Put the camera at a position between whole units, as a continuous move leaves it."""
    state.stop_all()
    state.pan, state.tilt, state.zoom, state.focus = pan, tilt, zoom, focus


# ------------------------------------------------------------------ state model
def test_save_keeps_the_exact_position_and_recall_returns_to_it():
    s = st.CameraState()
    place(s, 123.4, -56.7, 1000.25)
    s.save_preset(5)
    assert (s.presets[5].pan, s.presets[5].tilt, s.presets[5].zoom) == (123.4, -56.7, 1000.25)

    place(s, -900.0, 300.0, 9000.0)
    assert s.recall_preset(5)
    for _ in range(2000):  # at motor speed, not --instant
        s.tick(0.01)
    assert (s.pan, s.tilt, s.zoom) == (123.4, -56.7, 1000.25)
    assert_at_preset(s, 5)


def test_recall_drives_focus_only_in_manual_focus():
    s = st.CameraState(autofocus=False)
    place(s, 0, 0, 0, focus=0x3000)
    s.save_preset(1)
    s.focus = 0xA000
    s.recall_preset(1)
    s.finish_moves()
    assert s.focus == 0x3000
    assert_at_preset(s, 1)  # includes focus in manual focus mode


def test_assert_at_preset_names_the_axis_that_is_off_and_unset_presets():
    s = st.CameraState()
    place(s, 10.5, 0, 0)
    s.save_preset(0)
    s.pan = 11.0
    with pytest.raises(AssertionError, match=r"not at preset 0: pan 11 \(preset 10.5\)"):
        assert_at_preset(s, 0)
    assert_at_preset(s, 0, tolerance=1)
    with pytest.raises(AssertionError, match="preset 7 is not set"):
        preset_position(s, 7)


def test_assert_at_preset_fails_while_the_recall_still_moves():
    s = st.CameraState()
    s.save_preset(0)
    s.pan = 500
    s.recall_preset(0)
    with pytest.raises(AssertionError, match="still moving: pan"):
        assert_at_preset(s, 0)


def test_preset_file_survives_a_restart(tmp_path):
    path = tmp_path / "presets.json"
    first = st.CameraState()
    first.use_preset_file(str(path))
    place(first, 100.5, 20.25, 4096.5)
    first.save_preset(3, "Altar")
    first.save_preset(4)
    first.clear_preset(4)

    data = json.loads(path.read_text())
    assert data["version"] == 1 and list(data["presets"]) == ["3"]

    second = st.CameraState()
    second.use_preset_file(str(path))
    assert second.presets == {3: st.Preset(100.5, 20.25, 4096.5, 0x8000, "Altar")}


def test_missing_preset_file_starts_empty_and_is_created_on_first_save(tmp_path):
    path = tmp_path / "new.json"
    s = st.CameraState()
    s.use_preset_file(str(path))
    assert s.presets == {} and not path.exists()
    s.save_preset(0)
    assert path.exists()


@pytest.mark.parametrize("content", [
    "not json", '{"presets": []}', '{"presets": {"100": {"pan": 0, "tilt": 0, "zoom": 0, "focus": 0}}}',
    '{"presets": {"1": {"pan": 0}}}',
    '{"presets": {"1": {"pan": 0, "tilt": 0, "zoom": 0, "focus": 4096, "name": 123}}}',
])
def test_malformed_preset_file_is_rejected(tmp_path, content):
    with pytest.raises(ValueError):
        presets_from_json(content)
    path = tmp_path / "bad.json"
    path.write_text(content)
    with pytest.raises(SystemExit):  # argparse error before anything starts
        main(["serve", "--preset-file", str(path), "--no-tui"])


def test_preset_file_in_a_missing_directory_fails_at_start_up(tmp_path):
    path = tmp_path / "missing" / "presets.json"
    with pytest.raises(OSError, match="does not exist"):
        st.CameraState().use_preset_file(str(path))
    with pytest.raises(SystemExit):
        main(["serve", "--preset-file", str(path), "--no-tui"])


def test_a_failed_write_keeps_the_preset_and_logs_an_error(tmp_path, caplog):
    path = tmp_path / "presets.json"
    s = st.CameraState()
    s.use_preset_file(str(path))
    path.mkdir()  # the file can no longer be replaced
    s.save_preset(0)
    assert 0 in s.presets
    assert "cannot write preset file" in caplog.text


# ------------------------------------------------------------------- protocols
def test_pelco_set_and_call_preset_return_to_the_exact_position():
    camera = ViscaCamera(instant=True)
    pelco = PelcoCamera(camera, 1)
    place(camera.state, 777.7, -12.3, 5000.5)
    replies = []
    pelco.process(make_frame(1, 0x00, 0x03, 0x00, 0x02), replies.append)  # set preset 2
    place(camera.state, 0, 0, 0)
    pelco.process(make_frame(1, 0x00, 0x07, 0x00, 0x02), replies.append)  # call preset 2
    assert len(replies) == 2
    assert_at_preset(camera.state, 2)
    assert camera.state.pan == 777.7


def test_visca_and_onvif_presets_end_to_end_with_a_preset_file(tmp_path):
    path = str(tmp_path / "presets.json")

    async def first_run():
        visca, onvif = free_port(socket.SOCK_DGRAM), free_port()
        async with serve("--sony", str(visca), "--onvif", str(onvif), "--no-discovery",
                         "--preset-file", path) as ctx:
            loop = asyncio.get_running_loop()
            place(ctx.state, 333.3, 44.4, 2222.2)
            await loop.run_in_executor(None, visca_ip, visca, ["81 01 04 3F 01 00 FF"])  # set 0
            place(ctx.state, -1000, 0, 0)
            await loop.run_in_executor(None, soap, onvif,
                                       f"<tptz:GotoPreset>{PROFILE}<tptz:PresetToken>0</tptz:PresetToken>"
                                       "</tptz:GotoPreset>")
            assert_at_preset(ctx.state, 0)
            assert (ctx.state.pan, ctx.state.tilt, ctx.state.zoom) == (333.3, 44.4, 2222.2)

    async def second_run():
        visca, onvif = free_port(socket.SOCK_DGRAM), free_port()
        async with serve("--sony", str(visca), "--onvif", str(onvif), "--no-discovery",
                         "--preset-file", path) as ctx:
            loop = asyncio.get_running_loop()
            presets = await loop.run_in_executor(
                None, soap, onvif, f"<tptz:GetPresets>{PROFILE}</tptz:GetPresets>")
            assert 'token="0"' in presets
            await loop.run_in_executor(None, visca_ip, visca, ["81 01 04 3F 02 00 FF"])  # recall 0
            assert_at_preset(ctx.state, 0)
            assert ctx.state.pan == 333.3

    asyncio.run(first_run())
    asyncio.run(second_run())


def test_camera_state_saves_every_preset_change_to_its_store():
    saved = []

    class Store:
        def save(self, presets):
            saved.append(sorted(presets))

    s = st.CameraState()
    s.use_preset_store(Store())
    s.save_preset(3)
    s.save_preset(7)
    s.clear_preset(3)
    s.clear_preset(3)  # nothing to clear: no save
    assert saved == [[3], [3, 7], [7]]
