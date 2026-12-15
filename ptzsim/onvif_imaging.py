# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""ONVIF Imaging service (``timg``): white balance and focus."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Dict, Optional, Tuple

from . import state as st
from .onvif_common import (FOCUS_CONTINUOUS_SPEED_RANGE, FOCUS_DISTANCE_RANGE, FOCUS_POSITION_RANGE, FOCUS_SPEED_RANGE,
                           IMAGING_SOURCE_TOKEN, WB_ONVIF_UNIT, Action, OnvifFault, OnvifServiceBase, xml_float, find,
                           focus_from_onvif, focus_to_onvif, invalid_arg, response, text_of)


class ImagingService(OnvifServiceBase):
    """Imaging service operations (``timg`` namespace): white balance only."""

    def imaging_actions(self) -> Dict[str, Action]:
        return {
            "GetImagingSettings": self.get_imaging_settings,
            "SetImagingSettings": self.set_imaging_settings,
            "GetOptions": self.get_options,
            "GetMoveOptions": self.get_move_options,
            "GetStatus": self.get_imaging_status,
            "Move": self.imaging_move,
            "Stop": self.imaging_stop,
        }

    def _check_source(self, request: ET.Element) -> None:
        token = text_of(request, "VideoSourceToken")
        if token != IMAGING_SOURCE_TOKEN:
            raise invalid_arg("ter:NoSource", f"unknown video source {token}")

    def _white_balance_xml(self) -> str:
        s = self.state
        mode = "AUTO" if s.white_balance in st.WB_AUTO_MODES else "MANUAL"
        return ("<tt:WhiteBalance>"
                f"<tt:Mode>{mode}</tt:Mode>"
                f"<tt:CrGain>{xml_float(s.red_gain / WB_ONVIF_UNIT)}</tt:CrGain>"
                f"<tt:CbGain>{xml_float(s.blue_gain / WB_ONVIF_UNIT)}</tt:CbGain>"
                "</tt:WhiteBalance>")

    def get_imaging_settings(self, request, host) -> str:
        self._check_source(request)
        return response("timg", "GetImagingSettings", "<timg:ImagingSettings>"
                f"{self._white_balance_xml()}</timg:ImagingSettings>")

    @staticmethod
    def _gain(request: ET.Element, tag: str) -> Optional[int]:
        text = text_of(request, "WhiteBalance", tag)
        if text is None:
            return None
        value = float(text)
        if not 0 <= value <= st.WB_GAIN_MAX / WB_ONVIF_UNIT:
            raise invalid_arg("ter:SettingsInvalid", f"{tag} outside 0..{xml_float(st.WB_GAIN_MAX / WB_ONVIF_UNIT)}")
        return round(value * WB_ONVIF_UNIT)

    def set_imaging_settings(self, request, host) -> str:
        self._check_source(request)
        mode = text_of(request, "WhiteBalance", "Mode")
        if mode not in (None, "AUTO", "MANUAL"):
            raise invalid_arg("ter:SettingsInvalid", f"unknown white balance mode {mode}")
        red, blue = self._gain(request, "CrGain"), self._gain(request, "CbGain")
        s = self.state
        if mode == "AUTO" and s.white_balance not in st.WB_AUTO_MODES:
            s.set_white_balance("auto")
        if mode == "MANUAL" and s.white_balance != "manual":
            s.set_white_balance("manual")
        s.set_gains(red if red is not None else s.red_gain, blue if blue is not None else s.blue_gain)
        self.camera.record("ONVIF", f"SetImagingSettings white balance {s.white_balance}")
        return response("timg", "SetImagingSettings")

    # ------------------------------------------- imaging: focus (spec 5.3)
    @staticmethod
    def _focus_operation(request: ET.Element) -> Tuple[str, ET.Element]:
        """The one move kind inside <Focus>: ("Absolute"|"Relative"|"Continuous", element)."""
        focus = find(request, "Focus")
        if focus is None:
            raise OnvifFault("ter:InvalidArgVal", "Move without a Focus element")
        kinds = [(kind, elem) for kind in ("Absolute", "Relative", "Continuous")
                 if (elem := find(focus, kind)) is not None]
        if len(kinds) != 1:
            raise OnvifFault("ter:InvalidArgVal",
                             "Focus must hold exactly one of Absolute, Relative, Continuous")
        return kinds[0]

    @staticmethod
    def _focus_value(elem: ET.Element, tag: str) -> float:
        value = ImagingService._optional_focus_value(elem, tag)
        if value is None:
            raise OnvifFault("ter:InvalidArgVal", f"missing focus {tag}")
        return value

    @staticmethod
    def _optional_focus_value(elem: ET.Element, tag: str) -> Optional[float]:
        text = text_of(elem, tag)
        if text is None:
            return None
        try:
            return float(text)
        except ValueError as err:
            raise OnvifFault("ter:InvalidArgVal", f"bad focus {tag} {text!r}") from err

    @staticmethod
    def _check_focus_range(value: float, low: float, high: float, what: str) -> None:
        if not low <= value <= high:
            raise OnvifFault("ter:InvalidArgVal", f"focus {what} {value:g} outside {low:g}..{high:g}")

    def imaging_move(self, request, host) -> str:
        """Imaging spec 5.3.1: move the focus lens absolutely, relatively or continuously."""
        self._check_source(request)
        self._require_power()
        kind, elem = self._focus_operation(request)
        s = self.state
        if kind == "Continuous":
            speed = self._focus_value(elem, "Speed")
            self._check_focus_range(speed, *FOCUS_CONTINUOUS_SPEED_RANGE, "speed")
            s.autofocus = False  # 5.3.1: focus adjustments through Move turn off the autofocus
            if speed == 0:
                s.focus_velocity = 0.0
                s.focus_target = None
                what = "stop"
            else:
                # ONVIF speed 0..1 (sign = direction) onto the VISCA focus speed steps 0..7
                step = max(0, round(abs(speed) * st.ZOOM_FOCUS_SPEED_STEPS) - 1)
                s.drive_focus(1 if speed > 0 else -1, step)
                what = f"continuous {speed:+.2f}"
        else:
            if kind == "Absolute":
                value = self._focus_value(elem, "Position")
                self._check_focus_range(value, *FOCUS_POSITION_RANGE, "position")
                target = focus_from_onvif(value)
                what = f"absolute {value:.3f}"
            else:
                distance = self._focus_value(elem, "Distance")
                self._check_focus_range(distance, *FOCUS_DISTANCE_RANGE, "distance")
                # 5.3.1: a relative move starts from the current lens position
                target = st.clamp(s.focus + distance * (st.FOCUS_MAX - st.FOCUS_MIN),
                                  st.FOCUS_MIN, st.FOCUS_MAX)
                what = f"relative {distance:+.3f}"
            move_speed = self._optional_focus_value(elem, "Speed")
            if move_speed is not None:
                self._check_focus_range(move_speed, *FOCUS_SPEED_RANGE, "speed")
            s.autofocus = False  # everything validated: the request is executed now
            s.focus_to(target)
            if move_speed is not None and s.focus_target is not None:
                s.focus_target = (s.focus_target[0], s.focus_target[1] * st.clamp(move_speed, st.MIN_SPEED_FACTOR, 1.0))
            if self.camera.instant:
                s.finish_moves()
        self.camera.record("ONVIF", f"imaging Move {what}")
        return response("timg", "Move")

    def imaging_stop(self, request, host) -> str:
        """Imaging spec 5.3.3: stop ongoing focus movements; autofocus is not affected."""
        self._check_source(request)
        self.state.stop_axis("focus")
        self.camera.record("ONVIF", "imaging Stop focus")
        return response("timg", "Stop")

    def get_move_options(self, request, host) -> str:
        """Imaging spec 5.3.2: all three focus move kinds are supported."""
        self._check_source(request)

        def rng(low: float, high: float) -> str:
            return f"<tt:Min>{xml_float(low)}</tt:Min><tt:Max>{xml_float(high)}</tt:Max>"

        return response("timg", "GetMoveOptions",
                        "<timg:MoveOptions>"
                        f"<tt:Absolute><tt:Position>{rng(*FOCUS_POSITION_RANGE)}</tt:Position>"
                        f"<tt:Speed>{rng(*FOCUS_SPEED_RANGE)}</tt:Speed></tt:Absolute>"
                        f"<tt:Relative><tt:Distance>{rng(*FOCUS_DISTANCE_RANGE)}</tt:Distance>"
                        f"<tt:Speed>{rng(*FOCUS_SPEED_RANGE)}</tt:Speed></tt:Relative>"
                        f"<tt:Continuous><tt:Speed>{rng(*FOCUS_CONTINUOUS_SPEED_RANGE)}</tt:Speed></tt:Continuous>"
                        "</timg:MoveOptions>")

    def get_imaging_status(self, request, host) -> str:
        """Imaging spec 5.3.4: focus position (unitless 0..1) and move status."""
        self._check_source(request)
        s = self.state
        moving = s.focus_target is not None or s.focus_velocity != 0.0
        return response("timg", "GetStatus",
                        "<timg:Status><tt:FocusStatus20>"
                        f"<tt:Position>{xml_float(focus_to_onvif(s.focus))}</tt:Position>"
                        f"<tt:MoveStatus>{'MOVING' if moving else 'IDLE'}</tt:MoveStatus>"
                        "</tt:FocusStatus20></timg:Status>")

    def get_options(self, request, host) -> str:
        self._check_source(request)
        low, high = xml_float(0), xml_float(st.WB_GAIN_MAX / WB_ONVIF_UNIT)
        return response("timg", "GetOptions", "<timg:ImagingOptions><tt:WhiteBalance>"
                "<tt:Mode>AUTO</tt:Mode><tt:Mode>MANUAL</tt:Mode>"
                f"<tt:YrGain><tt:Min>{low}</tt:Min><tt:Max>{high}</tt:Max></tt:YrGain>"
                f"<tt:YbGain><tt:Min>{low}</tt:Min><tt:Max>{high}</tt:Max></tt:YbGain>"
                "</tt:WhiteBalance></timg:ImagingOptions>")
