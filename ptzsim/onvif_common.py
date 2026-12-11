# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""ONVIF building blocks shared by the services: constants, coordinate mapping,
SOAP/XML helpers, faults and :class:`OnvifServiceBase`, the contract of the service mixins.
"""

from __future__ import annotations

import asyncio
import re
import uuid
import xml.etree.ElementTree as ET
from typing import Any, Callable, Dict, List, Optional
from xml.sax.saxutils import escape

from . import state as st
from .camera import SimulatedCamera


NS = {
    "s": "http://www.w3.org/2003/05/soap-envelope",
    "tds": "http://www.onvif.org/ver10/device/wsdl",
    "trt": "http://www.onvif.org/ver10/media/wsdl",
    "tptz": "http://www.onvif.org/ver20/ptz/wsdl",
    "timg": "http://www.onvif.org/ver20/imaging/wsdl",
    "tt": "http://www.onvif.org/ver10/schema",
    "ter": "http://www.onvif.org/ver10/error",
    "wsse": "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd",
    "wsu": "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd",
}
SPACE = "http://www.onvif.org/ver10/tptz"
PT_POSITION_SPACE = f"{SPACE}/PanTiltSpaces/PositionGenericSpace"
PT_TRANSLATION_SPACE = f"{SPACE}/PanTiltSpaces/TranslationGenericSpace"
PT_VELOCITY_SPACE = f"{SPACE}/PanTiltSpaces/VelocityGenericSpace"
PT_SPEED_SPACE = f"{SPACE}/PanTiltSpaces/GenericSpeedSpace"
ZOOM_POSITION_SPACE = f"{SPACE}/ZoomSpaces/PositionGenericSpace"
ZOOM_TRANSLATION_SPACE = f"{SPACE}/ZoomSpaces/TranslationGenericSpace"
ZOOM_VELOCITY_SPACE = f"{SPACE}/ZoomSpaces/VelocityGenericSpace"
ZOOM_SPEED_SPACE = f"{SPACE}/ZoomSpaces/ZoomGenericSpeedSpace"
# The one space per kind and axis the PTZ node supports (PTZ spec 5.3: a referenced
# space that the node does not support is ter:SpaceNotSupported).
SUPPORTED_SPACES = {
    "position": {"PanTilt": PT_POSITION_SPACE, "Zoom": ZOOM_POSITION_SPACE},
    "translation": {"PanTilt": PT_TRANSLATION_SPACE, "Zoom": ZOOM_TRANSLATION_SPACE},
    "velocity": {"PanTilt": PT_VELOCITY_SPACE, "Zoom": ZOOM_VELOCITY_SPACE},
    "speed": {"PanTilt": PT_SPEED_SPACE, "Zoom": ZOOM_SPEED_SPACE},
}

PROFILE_TOKEN = "Profile_1"
PTZ_CONFIG_TOKEN = "PTZConfig_1"
PTZ_NODE_TOKEN = "PTZNode_1"
IMAGING_SOURCE_TOKEN = "VideoSource_1"
VIDEO_SOURCE_CONFIG_TOKEN = "VideoSourceConfig_1"
VIDEO_ENCODER_CONFIG_TOKEN = "VideoEncoderConfig_1"
VIDEO_WIDTH, VIDEO_HEIGHT, VIDEO_FRAMERATE = 640, 360, 25
# Encoder settings a client may choose (GetVideoEncoderConfigurationOptions)
ENCODER_RESOLUTIONS = ((640, 360), (320, 180))
ENCODER_QUALITY_RANGE = (0, 10)
ENCODER_GOV_RANGE = (1, 250)
ENCODER_BITRATE_RANGE = (1, 1 << 20)  # kbit/s; out-of-range limits are clamped (Media 5.5.5)
ENCODER_H264_PROFILES = ("Baseline", "Main", "High")
MAX_SCOPES = 32
WB_ONVIF_UNIT = 128  # ONVIF gain 1.0 is VISCA 0x80

# Calls a client may make before authenticating (ONVIF core spec "PRE_AUTH").
PRE_AUTH = {"GetSystemDateAndTime", "GetCapabilities", "GetServices", "GetServiceCapabilities", "GetWsdlUrl",
            "GetHostname", "GetEndpointReference"}

DEFAULT_CONTINUOUS_TIMEOUT = 5.0  # seconds, used when ContinuousMove has no Timeout
TIMEOUT_RANGE = (0.1, 60.0)  # seconds, advertised in GetConfigurationOptions
# Focus move ranges of the imaging service (spec 5.3, advertised in GetMoveOptions).
FOCUS_POSITION_RANGE = (0.0, 1.0)  # unitless absolute position
FOCUS_DISTANCE_RANGE = (-1.0, 1.0)  # unitless relative distance, sign = direction
FOCUS_SPEED_RANGE = (0.0, 1.0)  # absolute/relative move speed
FOCUS_CONTINUOUS_SPEED_RANGE = (-1.0, 1.0)  # continuous speed, sign = direction
AUTH_MODES = ("both", "digest", "wsse")
DIGEST_REALM = "ptzsim"


class Unauthorized(Exception):
    """No credentials although the service needs them and HTTP digest is offered:
    answer HTTP 401 with a digest challenge (Core spec 5.9.1)."""


# ------------------------------------------------------------ coordinates
def pan_to_onvif(pan: float) -> float:
    return pan / st.PAN_MAX


def pan_from_onvif(x: float) -> float:
    return st.clamp(x, -1.0, 1.0) * st.PAN_MAX


# Tilt is mapped piecewise so that ONVIF 0 stays horizontal: [-1, 0] covers the
# range below the horizon, [0, 1] the (larger) range above it.
def tilt_to_onvif(tilt: float) -> float:
    return tilt / st.TILT_MAX if tilt >= 0 else tilt / -st.TILT_MIN


def tilt_from_onvif(y: float) -> float:
    y = st.clamp(y, -1.0, 1.0)
    return y * st.TILT_MAX if y >= 0 else y * -st.TILT_MIN


def zoom_to_onvif(zoom: float) -> float:
    return (zoom - st.ZOOM_MIN) / (st.ZOOM_MAX - st.ZOOM_MIN)


def zoom_from_onvif(z: float) -> float:
    return st.ZOOM_MIN + st.clamp(z, 0.0, 1.0) * (st.ZOOM_MAX - st.ZOOM_MIN)


# Focus is unitless 0..1 in the imaging service: 0 is infinity (VISCA FOCUS_MIN),
# 1 the closest distance (FOCUS_MAX).
def focus_to_onvif(focus: float) -> float:
    return (focus - st.FOCUS_MIN) / (st.FOCUS_MAX - st.FOCUS_MIN)


def focus_from_onvif(x: float) -> float:
    return st.FOCUS_MIN + st.clamp(x, 0.0, 1.0) * (st.FOCUS_MAX - st.FOCUS_MIN)


def parse_duration(text: str) -> float:
    """Parse an xs:duration such as ``PT2S``, ``PT0.5S`` or ``PT1M30S`` into seconds."""
    match = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?)?", text.strip())
    if not match:
        raise ValueError(f"bad duration {text!r}")
    days, hours, minutes, seconds = match.groups()
    return (int(days or 0) * 86400 + int(hours or 0) * 3600 + int(minutes or 0) * 60
            + float(seconds or 0))


# ------------------------------------------------------------------ XML
def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def find(elem: Optional[ET.Element], *path: str) -> Optional[ET.Element]:
    """Find a descendant by local names, ignoring namespaces."""
    for name in path:
        if elem is None:
            return None
        elem = next((e for e in elem.iter() if e is not elem and local_name(e.tag) == name), None)
    return elem


def text_of(elem: Optional[ET.Element], *path: str) -> Optional[str]:
    found = find(elem, *path)
    return found.text.strip() if found is not None and found.text else None


def xml_float(value: float) -> str:
    return f"{value:.6f}".rstrip("0").rstrip(".") if value else "0"


def envelope(body: str, header: str = "") -> str:
    xmlns = " ".join(f'xmlns:{k}="{v}"' for k, v in NS.items())
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<s:Envelope {xmlns}>'
            f"<s:Header>{header}</s:Header><s:Body>{body}</s:Body></s:Envelope>")


def response(prefix: str, action: str, body: str = "") -> str:
    """Wrap a SOAP body in its ``<prefix:ActionResponse>`` element (self-closing when empty)."""
    tag = f"{prefix}:{action}Response"
    return f"<{tag}/>" if not body else f"<{tag}>{body}</{tag}>"


class OnvifFault(Exception):
    """SOAP 1.2 fault. ``subcode`` is the ONVIF chain below env:Sender/env:Receiver,
    e.g. "ter:InvalidArgVal/ter:NoProfile" (Core spec 5.8.2, PTZ spec fault tables)."""

    def __init__(self, subcode: str, reason: str, sender: bool = True):
        super().__init__(reason)
        self.subcode = subcode
        self.reason = reason
        self.sender = sender

    def xml(self) -> str:
        code = "s:Sender" if self.sender else "s:Receiver"
        subcodes = [c for c in self.subcode.split("/") if c]
        nested = "".join(f"<s:Subcode><s:Value>{c}</s:Value>" for c in subcodes) + "</s:Subcode>" * len(subcodes)
        return (f"<s:Fault><s:Code><s:Value>{code}</s:Value>{nested}</s:Code>"
                f"<s:Reason><s:Text xml:lang=\"en\">{escape(self.reason)}</s:Text></s:Reason></s:Fault>")


def invalid_arg(subcode: str, reason: str) -> OnvifFault:
    """env:Sender / ter:InvalidArgVal / ``subcode``."""
    return OnvifFault(f"ter:InvalidArgVal/{subcode}", reason)


def action_failed(subcode: str, reason: str) -> OnvifFault:
    """env:Receiver / ter:Action / ``subcode``."""
    return OnvifFault(f"ter:Action/{subcode}", reason, sender=False)


# ------------------------------------------------------------- service
Action = Callable[[ET.Element, str], str]


class OnvifServiceBase:
    """What every service mixin may rely on; :class:`OnvifCamera` provides it.

    The mixins below only touch the camera through these attributes and helpers,
    so mypy can check them and a new service knows what it gets.
    """

    camera: SimulatedCamera
    name: str
    username: Optional[str]
    password: Optional[str]
    rtsp_uri: Optional[str]
    absolute: bool
    auth: str
    serial: str
    endpoint_uuid: uuid.UUID
    # Which configurations Profile_1 holds (Media Add*/Remove*Configuration)
    profile_configs: Dict[str, bool]
    encoder: Dict[str, Any]
    discoverable: bool
    hostname: str
    fixed_scopes: List[str]
    configurable_scopes: List[str]
    _stop_timer: Optional[asyncio.TimerHandle]

    @property
    def state(self) -> st.CameraState:
        return self.camera.state

    @property
    def _name_xml(self) -> str:
        return escape(self.name)

    def _check_profile(self, request: ET.Element, tag: str = "ProfileToken", required: bool = False) -> None:
        token = text_of(request, tag)
        if (token is not None or required) and token != PROFILE_TOKEN:
            raise invalid_arg("ter:NoProfile", f"unknown profile {token}")

    def _check_ptz_profile(self, request: ET.Element) -> None:
        """PTZ operations need a profile that holds the PTZ configuration (RemovePTZConfiguration)."""
        self._check_profile(request)
        if not self.profile_configs["ptz"]:
            raise invalid_arg("ter:NoPTZProfile", "profile has no PTZ configuration")

    def _require_power(self) -> None:
        if not self.state.power:
            raise OnvifFault("ter:Action", "camera in standby", sender=False)

    def _configuration_xml(self, tag: str) -> str:
        """The PTZ configuration; :class:`PtzService` provides it, the media profile embeds it."""
        raise NotImplementedError
