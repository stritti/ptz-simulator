# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""The shared camera and how the protocol adapters use it."""

from ptzsim.camera import SimulatedCamera
from ptzsim.pelco import PelcoCamera, make_frame
from ptzsim.state import CameraState
from ptzsim.visca import ViscaCamera, parse_hex


def test_record_counts_and_keeps_failures_in_the_error_log():
    camera = SimulatedCamera()
    camera.record("TEST", "fine")
    camera.record("TEST", "rejected", ok=False)
    assert camera.command_count == 2
    assert [e.description for e in camera.log] == ["fine", "rejected"]
    assert [e.description for e in camera.errors] == ["rejected"]
    assert camera.log[0].source == "TEST"


def test_visca_and_pelco_drive_one_camera_without_depending_on_each_other():
    camera = SimulatedCamera(instant=True)
    visca = ViscaCamera(camera)
    pelco = PelcoCamera(camera)
    visca.handle(parse_hex("81 01 06 04 FF"))  # home
    pelco.process(make_frame(1, 0x00, 0x02, 0x20, 0x00), lambda reply: None)  # pan right
    assert camera.state.pan_velocity > 0
    assert camera.command_count == 2
    assert [e.source for e in camera.log] == ["81 01 06 04 FF", "Pelco-D"]


def test_visca_camera_alone_creates_its_own_camera():
    state = CameraState()
    visca = ViscaCamera(state, address=3, instant=True)
    assert visca.camera.state is visca.state is state
    assert visca.instant and visca.camera.address == 3
    visca.record("TEST", "x")
    assert visca.command_count == 1 and visca.log is visca.camera.log


def test_visca_address_set_updates_the_shared_camera():
    camera = SimulatedCamera()
    visca = ViscaCamera(camera, address=5)
    assert camera.address == 5
    visca.handle(parse_hex("88 30 02 FF"))  # address set: this camera becomes 2
    assert camera.address == visca.address == 2
