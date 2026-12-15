# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""ONVIF PTZ service (``tptz``): node, spaces, moves, presets."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple
from xml.sax.saxutils import escape

from . import state as st
from .camera import call_later_if_running
from .onvif_common import (DEFAULT_CONTINUOUS_TIMEOUT, PT_POSITION_SPACE, PT_SPEED_SPACE, PT_TRANSLATION_SPACE,
                           PT_VELOCITY_SPACE, PTZ_CONFIG_TOKEN, PTZ_NODE_TOKEN, SUPPORTED_SPACES, TIMEOUT_RANGE,
                           ZOOM_POSITION_SPACE, ZOOM_SPEED_SPACE, ZOOM_TRANSLATION_SPACE, ZOOM_VELOCITY_SPACE, Action,
                           OnvifFault, OnvifServiceBase, xml_float, action_failed, find, invalid_arg, pan_from_onvif,
                           pan_to_onvif, parse_duration, response, text_of, tilt_from_onvif, tilt_to_onvif,
                           zoom_from_onvif, zoom_to_onvif)


def _check_range(values: Tuple[Optional[float], ...], low: float, high: float, subcode: str, reason: str) -> None:
    """env:Sender / ter:InvalidArgVal / ``subcode`` when a given value lies outside [low, high].

    Each operation passes its own subcode, as the PTZ specification defines it.
    """
    if any(v is not None and not low <= v <= high for v in values):
        raise invalid_arg(subcode, reason)


class PtzService(OnvifServiceBase):
    """PTZ service operations (``tptz`` namespace): node, spaces, moves, presets."""

    def ptz_actions(self) -> Dict[str, Action]:
        return {
            "GetNodes": self.get_nodes,
            "GetNode": self.get_node,
            "GetConfigurations": self.get_configurations,
            "GetConfiguration": self.get_configuration,
            "GetConfigurationOptions": self.get_configuration_options,
            "SetConfiguration": self.set_configuration,
            "GetStatus": self.get_status,
            "ContinuousMove": self.continuous_move,
            "AbsoluteMove": self.absolute_move,
            "RelativeMove": self.relative_move,
            "Stop": self.stop,
            "GotoHomePosition": self.goto_home,
            "SetHomePosition": self.set_home,
            "GetPresets": self.get_presets,
            "SetPreset": self.set_preset,
            "GotoPreset": self.goto_preset,
            "RemovePreset": self.remove_preset,
            "GetCompatibleConfigurations": self.get_compatible_ptz_configurations,
        }

    def get_compatible_ptz_configurations(self, request, host) -> str:
        self._check_profile(request)
        return response("tptz", "GetCompatibleConfigurations", ""
                f"{self._configuration_xml('tptz:PTZConfiguration')}")

    def _spaces_xml(self) -> str:
        def space2d(tag, uri, low, high):
            return (f"<tt:{tag}><tt:URI>{uri}</tt:URI><tt:XRange><tt:Min>{low}</tt:Min><tt:Max>{high}"
                    f"</tt:Max></tt:XRange><tt:YRange><tt:Min>{low}</tt:Min><tt:Max>{high}</tt:Max>"
                    f"</tt:YRange></tt:{tag}>")

        def space1d(tag, uri, low, high):
            return (f"<tt:{tag}><tt:URI>{uri}</tt:URI><tt:XRange><tt:Min>{low}</tt:Min>"
                    f"<tt:Max>{high}</tt:Max></tt:XRange></tt:{tag}>")

        absolute = (space2d("AbsolutePanTiltPositionSpace", PT_POSITION_SPACE, -1, 1)
                    + space1d("AbsoluteZoomPositionSpace", ZOOM_POSITION_SPACE, 0, 1)) if self.absolute else ""
        return (absolute
                + space2d("RelativePanTiltTranslationSpace", PT_TRANSLATION_SPACE, -1, 1)
                + space1d("RelativeZoomTranslationSpace", ZOOM_TRANSLATION_SPACE, -1, 1)
                + space2d("ContinuousPanTiltVelocitySpace", PT_VELOCITY_SPACE, -1, 1)
                + space1d("ContinuousZoomVelocitySpace", ZOOM_VELOCITY_SPACE, -1, 1)
                + space1d("PanTiltSpeedSpace", PT_SPEED_SPACE, 0, 1)
                + space1d("ZoomSpeedSpace", ZOOM_SPEED_SPACE, 0, 1))

    def _node_xml(self, tag: str) -> str:
        return (f'<{tag} token="{PTZ_NODE_TOKEN}" FixedHomePosition="false"><tt:Name>{self._name_xml}</tt:Name>'
                f"<tt:SupportedPTZSpaces>{self._spaces_xml()}</tt:SupportedPTZSpaces>"
                f"<tt:MaximumNumberOfPresets>{st.PRESET_COUNT}</tt:MaximumNumberOfPresets>"
                f"<tt:HomeSupported>true</tt:HomeSupported></{tag}>")

    def _configuration_xml(self, tag: str) -> str:
        absolute = (f"<tt:DefaultAbsolutePantTiltPositionSpace>{PT_POSITION_SPACE}</tt:DefaultAbsolutePantTiltPositionSpace>"
                    f"<tt:DefaultAbsoluteZoomPositionSpace>{ZOOM_POSITION_SPACE}</tt:DefaultAbsoluteZoomPositionSpace>"
                    if self.absolute else "")
        return (f'<{tag} token="{PTZ_CONFIG_TOKEN}"><tt:Name>PTZ</tt:Name>'
                f"<tt:UseCount>{int(self.profile_configs['ptz'])}</tt:UseCount>"
                f"<tt:NodeToken>{PTZ_NODE_TOKEN}</tt:NodeToken>"
                + absolute
                + f"<tt:DefaultRelativePanTiltTranslationSpace>{PT_TRANSLATION_SPACE}</tt:DefaultRelativePanTiltTranslationSpace>"
                f"<tt:DefaultRelativeZoomTranslationSpace>{ZOOM_TRANSLATION_SPACE}</tt:DefaultRelativeZoomTranslationSpace>"
                f"<tt:DefaultContinuousPanTiltVelocitySpace>{PT_VELOCITY_SPACE}</tt:DefaultContinuousPanTiltVelocitySpace>"
                f"<tt:DefaultContinuousZoomVelocitySpace>{ZOOM_VELOCITY_SPACE}</tt:DefaultContinuousZoomVelocitySpace>"
                f'<tt:DefaultPTZSpeed><tt:PanTilt x="1" y="1" space="{PT_SPEED_SPACE}"/>'
                f'<tt:Zoom x="1" space="{ZOOM_SPEED_SPACE}"/></tt:DefaultPTZSpeed>'
                f"<tt:DefaultPTZTimeout>PT5S</tt:DefaultPTZTimeout></{tag}>")

    def get_nodes(self, request, host) -> str:
        return response("tptz", "GetNodes", self._node_xml('tptz:PTZNode'))

    def get_node(self, request, host) -> str:
        token = text_of(request, "NodeToken")
        if token != PTZ_NODE_TOKEN:
            raise invalid_arg("ter:NoEntity", f"unknown node {token}")
        return response("tptz", "GetNode", self._node_xml('tptz:PTZNode'))

    def get_configurations(self, request, host) -> str:
        return response("tptz", "GetConfigurations", f"{self._configuration_xml('tptz:PTZConfiguration')}"
                "")

    @staticmethod
    def _check_config(request: ET.Element, tag: str) -> None:
        token = text_of(request, tag)
        if token != PTZ_CONFIG_TOKEN:
            raise invalid_arg("ter:NoConfig", f"unknown configuration {token}")

    def get_configuration(self, request, host) -> str:
        self._check_config(request, "PTZConfigurationToken")
        return response("tptz", "GetConfiguration", f"{self._configuration_xml('tptz:PTZConfiguration')}"
                "")

    def set_configuration(self, request, host) -> str:
        config = find(request, "PTZConfiguration")
        token = config.get("token") if config is not None else None
        if token != PTZ_CONFIG_TOKEN:
            raise invalid_arg("ter:NoConfig", f"unknown configuration {token}")
        self.camera.record("ONVIF", "SetConfiguration (accepted, not changed)")
        return response("tptz", "SetConfiguration")

    def get_configuration_options(self, request, host) -> str:
        self._check_config(request, "ConfigurationToken")
        return response("tptz", "GetConfigurationOptions", "<tptz:PTZConfigurationOptions>"
                f"<tt:Spaces>{self._spaces_xml()}</tt:Spaces>"
                "<tt:PTZTimeout><tt:Min>PT0.1S</tt:Min><tt:Max>PT60S</tt:Max></tt:PTZTimeout>"
                "</tptz:PTZConfigurationOptions>")

    def _vector_xml(self, pan: float, tilt: float, zoom: float) -> str:
        return (f'<tt:PanTilt x="{xml_float(pan_to_onvif(pan))}" y="{xml_float(tilt_to_onvif(tilt))}" '
                f'space="{PT_POSITION_SPACE}"/>'
                f'<tt:Zoom x="{xml_float(zoom_to_onvif(zoom))}" space="{ZOOM_POSITION_SPACE}"/>')

    def get_status(self, request, host) -> str:
        self._check_ptz_profile(request)
        s = self.state
        pt_moving = s.pan_target or s.tilt_target or s.pan_velocity or s.tilt_velocity
        zoom_moving = s.zoom_target or s.zoom_velocity
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return response("tptz", "GetStatus", "<tptz:PTZStatus>"
                f"<tt:Position>{self._vector_xml(s.pan, s.tilt, s.zoom)}</tt:Position>"
                f"<tt:MoveStatus><tt:PanTilt>{'MOVING' if pt_moving else 'IDLE'}</tt:PanTilt>"
                f"<tt:Zoom>{'MOVING' if zoom_moving else 'IDLE'}</tt:Zoom></tt:MoveStatus>"
                f"<tt:UtcTime>{now}</tt:UtcTime></tptz:PTZStatus>")

    def _cancel_timer(self) -> None:
        if self._stop_timer is not None:
            self._stop_timer.cancel()
            self._stop_timer = None

    @staticmethod
    def _xy(elem: Optional[ET.Element]) -> Tuple[Optional[float], Optional[float]]:
        if elem is None:
            return None, None
        x, y = elem.get("x"), elem.get("y")
        return (float(x) if x is not None else None), (float(y) if y is not None else None)

    @staticmethod
    def _check_spaces(request: ET.Element, element: str, kind: str) -> None:
        """PTZ spec 5.3/5.4.3: only spaces the node supports may be referenced."""
        for axis, supported in SUPPORTED_SPACES[kind].items():
            vector = find(request, element, axis)
            space = vector.get("space") if vector is not None else None
            if space is not None and space != supported:
                raise invalid_arg("ter:SpaceNotSupported", f"{axis} space {space} is not supported")

    def _speed_values(self, request: ET.Element) -> Tuple[Optional[float], Optional[float], Optional[float]]:
        """Pan, tilt and zoom of <Speed> in the generic speed spaces [0, 1] (ter:InvalidSpeed outside)."""
        self._check_spaces(request, "Speed", "speed")
        sx, sy = self._xy(find(request, "Speed", "PanTilt"))
        sz, _ = self._xy(find(request, "Speed", "Zoom"))
        _check_range((sx, sy, sz), 0.0, 1.0, "ter:InvalidSpeed", "speed outside the generic speed space [0, 1]")
        return sx, sy, sz

    def _speeds(self, request: ET.Element) -> Tuple[float, float, float]:
        """Return pan speed step, tilt speed step and a zoom factor from <Speed>."""
        sx, sy, sz = self._speed_values(request)
        pan = st.PAN_SPEED_MAX * st.clamp(sx if sx is not None else 1.0, 0.0, 1.0)
        tilt = st.TILT_SPEED_MAX * st.clamp(sy if sy is not None else 1.0, 0.0, 1.0)
        return max(pan, 1.0), max(tilt, 1.0), st.clamp(sz if sz is not None else 1.0, st.MIN_SPEED_FACTOR, 1.0)

    def continuous_move(self, request, host) -> str:
        self._check_ptz_profile(request)
        self._require_power()
        s = self.state
        self._check_spaces(request, "Velocity", "velocity")
        vx, vy = self._xy(find(request, "Velocity", "PanTilt"))
        vz, _ = self._xy(find(request, "Velocity", "Zoom"))
        _check_range((vx, vy, vz), -1.0, 1.0, "ter:InvalidVelocity", "velocity outside the generic space [-1, 1]")
        timeout_text = text_of(request, "Timeout")
        timeout = parse_duration(timeout_text) if timeout_text else DEFAULT_CONTINUOUS_TIMEOUT
        if not TIMEOUT_RANGE[0] <= timeout <= TIMEOUT_RANGE[1]:
            raise invalid_arg("ter:TimeoutNotSupported", f"timeout {timeout:g}s outside PT0.1S..PT60S")
        vx, vy = vx or 0.0, vy or 0.0
        if find(request, "Velocity", "PanTilt") is not None:
            s.pan_target = s.tilt_target = None
            s.pan_velocity = vx * st.PAN_SPEED_MAX * st.PAN_TILT_UNITS_PER_SPEED_STEP
            s.tilt_velocity = vy * st.TILT_SPEED_MAX * st.PAN_TILT_UNITS_PER_SPEED_STEP
        if vz is not None:
            s.zoom_target = None
            s.zoom_velocity = vz * st.ZOOM_FULL_SPEED

        self._cancel_timer()
        self._stop_timer = call_later_if_running(timeout, self._timeout_stop)

        parts = [f"pan {vx:+.2f} tilt {vy:+.2f}"] if find(request, "Velocity", "PanTilt") is not None else []
        if vz is not None:
            parts.append(f"zoom {vz:+.2f}")
        self.camera.record("ONVIF", f"ContinuousMove {' '.join(parts)} ({timeout:g}s)")
        return response("tptz", "ContinuousMove")

    def _timeout_stop(self) -> None:
        self._stop_timer = None
        s = self.state
        s.pan_velocity = s.tilt_velocity = s.zoom_velocity = 0.0
        self.camera.record("ONVIF", "ContinuousMove timeout, stopped")

    def stop(self, request, host) -> str:
        self._check_ptz_profile(request)
        stop_pt = (text_of(request, "PanTilt") or "true").lower() == "true"
        stop_zoom = (text_of(request, "Zoom") or "true").lower() == "true"
        s = self.state
        if stop_pt:
            s.stop_pan_tilt()
        if stop_zoom:
            s.stop_axis("zoom")
        if stop_pt and stop_zoom:
            self._cancel_timer()
        what = " + ".join(n for n, f in (("pan/tilt", stop_pt), ("zoom", stop_zoom)) if f)
        self.camera.record("ONVIF", f"Stop {what or 'nothing'}")
        return response("tptz", "Stop")

    def _move_to(self, pan: Optional[float], tilt: Optional[float], zoom: Optional[float],
                 speeds: Tuple[float, float, float]) -> None:
        s = self.state
        pan_speed, tilt_speed, zoom_factor = speeds
        if pan is not None or tilt is not None:
            s.move_pan_tilt_to(pan if pan is not None else s.pan,
                               tilt if tilt is not None else s.tilt, pan_speed, tilt_speed)
        if zoom is not None:
            s.zoom_to(zoom, zoom_factor)
        if self.camera.instant:
            s.finish_moves()

    def absolute_move(self, request, host) -> str:
        if not self.absolute:
            raise OnvifFault("ter:ActionNotSupported/ter:OptionalActionNotSupported",
                             "AbsoluteMove is not supported", sender=False)
        self._check_ptz_profile(request)
        self._require_power()
        self._check_spaces(request, "Position", "position")
        speeds = self._speeds(request)
        x, y = self._xy(find(request, "Position", "PanTilt"))
        z, _ = self._xy(find(request, "Position", "Zoom"))
        _check_range((x, y), -1.0, 1.0, "ter:InvalidPosition", "position outside the generic space")
        _check_range((z,), 0.0, 1.0, "ter:InvalidPosition", "position outside the generic space")
        self._cancel_timer()
        self._move_to(pan_from_onvif(x) if x is not None else None,
                      tilt_from_onvif(y) if y is not None else None,
                      zoom_from_onvif(z) if z is not None else None, speeds)
        self.camera.record("ONVIF", "AbsoluteMove " + " ".join(
            f"{n} {v:+.3f}" for n, v in (("pan", x), ("tilt", y), ("zoom", z)) if v is not None))
        return response("tptz", "AbsoluteMove")

    def relative_move(self, request, host) -> str:
        self._check_ptz_profile(request)
        self._require_power()
        self._check_spaces(request, "Translation", "translation")
        speeds = self._speeds(request)
        s = self.state
        dx, dy = self._xy(find(request, "Translation", "PanTilt"))
        dz, _ = self._xy(find(request, "Translation", "Zoom"))
        # The generic translation spaces span [-1, 1]; a translation that leads past
        # the end stops are clipped at the border (5.3.2), larger values are faults.
        _check_range((dx, dy, dz), -1.0, 1.0, "ter:InvalidTranslation", "translation outside the generic space [-1, 1]")
        self._cancel_timer()
        base_pan = s.pan_target[0] if s.pan_target else s.pan
        base_tilt = s.tilt_target[0] if s.tilt_target else s.tilt
        base_zoom = s.zoom_target[0] if s.zoom_target else s.zoom
        self._move_to(
            base_pan + dx * st.PAN_MAX if dx is not None else None,
            tilt_from_onvif(tilt_to_onvif(base_tilt) + dy) if dy is not None else None,
            base_zoom + dz * (st.ZOOM_MAX - st.ZOOM_MIN) if dz is not None else None,
            speeds)
        self.camera.record("ONVIF", "RelativeMove " + " ".join(
            f"{n} {v:+.3f}" for n, v in (("pan", dx), ("tilt", dy), ("zoom", dz)) if v is not None))
        return response("tptz", "RelativeMove")

    def goto_home(self, request, host) -> str:
        self._check_ptz_profile(request)
        self._require_power()
        pan_speed, tilt_speed, _ = self._speeds(request)  # 5.5.1: Speed overrides the default
        self._cancel_timer()
        self.state.move_pan_tilt_to(*self.state.home_position, pan_speed, tilt_speed)
        if self.camera.instant:
            self.state.finish_moves()
        self.camera.record("ONVIF", "GotoHomePosition")
        return response("tptz", "GotoHomePosition")

    def set_home(self, request, host) -> str:
        self._check_ptz_profile(request)
        self.state.set_home()
        self.camera.record("ONVIF", "SetHomePosition")
        return response("tptz", "SetHomePosition")

    def get_presets(self, request, host) -> str:
        self._check_ptz_profile(request)
        items = "".join(
            f'<tptz:Preset token="{n}"><tt:Name>{escape(p.name or f"Preset {n}")}</tt:Name>'
            f"<tt:PTZPosition>{self._vector_xml(p.pan, p.tilt, p.zoom)}</tt:PTZPosition></tptz:Preset>"
            for n, p in sorted(self.state.presets.items()))
        return response("tptz", "GetPresets", items)

    def _preset_number(self, token: Optional[str]) -> int:
        if token is None:
            raise invalid_arg("ter:NoToken", "missing preset token")
        try:
            number = int(token)
        except ValueError as err:
            raise invalid_arg("ter:NoToken", f"unknown preset {token}") from err
        if not 0 <= number < st.PRESET_COUNT:
            raise invalid_arg("ter:NoToken", f"unknown preset {token}")
        return number

    def set_preset(self, request, host) -> str:
        self._check_ptz_profile(request)
        if self.state.moving:  # PTZ spec 5.4.1: fails while the unit moves
            raise action_failed("ter:MovingPTZ", "preset cannot be set while the camera moves")
        token = text_of(request, "PresetToken")
        if token is None:
            number = self.state.free_preset_number()
            if number is None:
                raise action_failed("ter:TooManyPresets", "no free preset slot")
        else:
            number = self._preset_number(token)
            if number not in self.state.presets:  # 5.4.1: the token must name an existing preset
                raise invalid_arg("ter:NoToken", f"preset {token} does not exist")
        self.state.save_preset(number, text_of(request, "PresetName"))
        self.camera.record("ONVIF", f"SetPreset {number}")
        return response("tptz", "SetPreset", f"<tptz:PresetToken>{number}</tptz:PresetToken>")

    def goto_preset(self, request, host) -> str:
        self._check_ptz_profile(request)
        self._require_power()
        number = self._preset_number(text_of(request, "PresetToken"))
        if number not in self.state.presets:
            raise invalid_arg("ter:NoToken", f"preset {number} not set")
        sx, _, sz = self._speed_values(request)
        speed = next((v for v in (sx, sz) if v is not None), None)
        self._cancel_timer()
        self.state.recall_preset(number, speed)
        if self.camera.instant:
            self.state.finish_moves()
        self.camera.record("ONVIF", f"GotoPreset {number}")
        return response("tptz", "GotoPreset")

    def remove_preset(self, request, host) -> str:
        self._check_ptz_profile(request)
        number = self._preset_number(text_of(request, "PresetToken"))
        if number not in self.state.presets:
            raise invalid_arg("ter:NoToken", f"preset {number} not set")
        self.state.clear_preset(number)
        self.camera.record("ONVIF", f"RemovePreset {number}")
        return response("tptz", "RemovePreset")
