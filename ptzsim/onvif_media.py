# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""ONVIF Media service (``trt``): profile, video source and encoder configurations."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Dict
from xml.sax.saxutils import escape

from . import state as st
from .onvif_common import (ENCODER_BITRATE_RANGE, ENCODER_GOV_RANGE, ENCODER_H264_PROFILES, ENCODER_QUALITY_RANGE,
                           ENCODER_RESOLUTIONS, IMAGING_SOURCE_TOKEN, PROFILE_TOKEN, PTZ_CONFIG_TOKEN,
                           VIDEO_ENCODER_CONFIG_TOKEN, VIDEO_FRAMERATE, VIDEO_HEIGHT, VIDEO_SOURCE_CONFIG_TOKEN,
                           VIDEO_WIDTH, Action, OnvifServiceBase, xml_float, action_failed, find, invalid_arg, response,
                           text_of)


class MediaService(OnvifServiceBase):
    """Media service operations (``trt`` namespace): profile, video source and encoder configurations."""

    def media_actions(self) -> Dict[str, Action]:
        return {
            "GetProfiles": self.get_profiles,
            "GetProfile": self.get_profile,
            "GetStreamUri": self.get_stream_uri,
            "GetVideoSources": self.get_video_sources,
            "GetVideoSourceConfigurations": self.get_video_source_configurations,
            "GetVideoSourceConfiguration": self.get_video_source_configuration,
            "GetCompatibleVideoSourceConfigurations": self.get_compatible_video_source_configurations,
            "GetVideoSourceConfigurationOptions": self.get_video_source_configuration_options,
            "SetVideoSourceConfiguration": self.set_video_source_configuration,
            "GetVideoEncoderConfigurations": self.get_video_encoder_configurations,
            "GetVideoEncoderConfiguration": self.get_video_encoder_configuration,
            "GetCompatibleVideoEncoderConfigurations": self.get_compatible_video_encoder_configurations,
            "GetVideoEncoderConfigurationOptions": self.get_video_encoder_configuration_options,
            "SetVideoEncoderConfiguration": self.set_video_encoder_configuration,
            "GetGuaranteedNumberOfVideoEncoderInstances": self.get_guaranteed_encoder_instances,
            "AddVideoSourceConfiguration": self._add_config("source", VIDEO_SOURCE_CONFIG_TOKEN),
            "AddVideoEncoderConfiguration": self._add_config("encoder", VIDEO_ENCODER_CONFIG_TOKEN),
            "AddPTZConfiguration": self._add_config("ptz", PTZ_CONFIG_TOKEN),
            "RemoveVideoSourceConfiguration": self._remove_config("source"),
            "RemoveVideoEncoderConfiguration": self._remove_config("encoder"),
            "RemovePTZConfiguration": self._remove_config("ptz"),
        }

    def _profile_xml(self, tag: str = "trt:Profiles") -> str:
        c = self.profile_configs
        return (f'<{tag} token="{PROFILE_TOKEN}" fixed="true"><tt:Name>{self._name_xml}</tt:Name>'
                + (self._video_source_config_xml("tt:VideoSourceConfiguration") if c["source"] else "")
                + (self._video_encoder_config_xml("tt:VideoEncoderConfiguration") if c["encoder"] else "")
                + (self._configuration_xml("tt:PTZConfiguration") if c["ptz"] else "")
                + f"</{tag}>")

    def get_profiles(self, request, host) -> str:
        self.camera.record("ONVIF", "GetProfiles")
        return response("trt", "GetProfiles", self._profile_xml())

    def get_profile(self, request, host) -> str:
        self._check_profile(request)
        return response("trt", "GetProfile", self._profile_xml('trt:Profile'))

    def get_stream_uri(self, request, host) -> str:
        self._check_profile(request)
        if not (self.profile_configs["source"] and self.profile_configs["encoder"]):
            raise action_failed("ter:IncompleteConfiguration", "profile has no video source/encoder")
        uri = self.rtsp_uri or f"rtsp://{host.split(':')[0]}:554/stream"
        return response("trt", "GetStreamUri", "<trt:MediaUri>"
                f"<tt:Uri>{escape(uri)}</tt:Uri><tt:InvalidAfterConnect>false</tt:InvalidAfterConnect>"
                "<tt:InvalidAfterReboot>false</tt:InvalidAfterReboot><tt:Timeout>PT0S</tt:Timeout>"
                "</trt:MediaUri>")

    def _video_source_config_xml(self, tag: str) -> str:
        return (f'<{tag} token="{VIDEO_SOURCE_CONFIG_TOKEN}"><tt:Name>VideoSource</tt:Name>'
                f"<tt:UseCount>{int(self.profile_configs['source'])}</tt:UseCount>"
                f"<tt:SourceToken>{IMAGING_SOURCE_TOKEN}</tt:SourceToken>"
                f'<tt:Bounds x="0" y="0" width="{VIDEO_WIDTH}" height="{VIDEO_HEIGHT}"/></{tag}>')

    def _video_encoder_config_xml(self, tag: str) -> str:
        e = self.encoder
        return (f'<{tag} token="{VIDEO_ENCODER_CONFIG_TOKEN}"><tt:Name>H264</tt:Name>'
                f"<tt:UseCount>{int(self.profile_configs['encoder'])}</tt:UseCount>"
                "<tt:Encoding>H264</tt:Encoding>"
                f"<tt:Resolution><tt:Width>{e['width']}</tt:Width><tt:Height>{e['height']}</tt:Height></tt:Resolution>"
                f"<tt:Quality>{xml_float(e['quality'])}</tt:Quality>"
                f"<tt:RateControl><tt:FrameRateLimit>{e['framerate']}</tt:FrameRateLimit>"
                f"<tt:EncodingInterval>1</tt:EncodingInterval><tt:BitrateLimit>{e['bitrate']}</tt:BitrateLimit>"
                "</tt:RateControl>"
                f"<tt:H264><tt:GovLength>{e['gov']}</tt:GovLength><tt:H264Profile>{e['profile']}</tt:H264Profile></tt:H264>"
                "<tt:Multicast><tt:Address><tt:Type>IPv4</tt:Type><tt:IPv4Address>0.0.0.0</tt:IPv4Address>"
                "</tt:Address><tt:Port>0</tt:Port><tt:TTL>1</tt:TTL><tt:AutoStart>false</tt:AutoStart></tt:Multicast>"
                f"<tt:SessionTimeout>PT60S</tt:SessionTimeout></{tag}>")

    @staticmethod
    def _check_token(request: ET.Element, expected: str, tag: str = "ConfigurationToken",
                     optional: bool = False) -> None:
        token = text_of(request, tag)
        if token != expected and not (optional and token is None):
            raise invalid_arg("ter:NoConfig", f"unknown configuration {token}")

    def get_video_source_configurations(self, request, host) -> str:
        return response("trt", "GetVideoSourceConfigurations", ""
                f"{self._video_source_config_xml('trt:Configurations')}")

    def get_video_source_configuration(self, request, host) -> str:
        self._check_token(request, VIDEO_SOURCE_CONFIG_TOKEN)
        return response("trt", "GetVideoSourceConfiguration", ""
                f"{self._video_source_config_xml('trt:Configuration')}")

    def get_compatible_video_source_configurations(self, request, host) -> str:
        self._check_profile(request)
        return response("trt", "GetCompatibleVideoSourceConfigurations", ""
                f"{self._video_source_config_xml('trt:Configurations')}"
                "")

    def get_video_source_configuration_options(self, request, host) -> str:
        self._check_token(request, VIDEO_SOURCE_CONFIG_TOKEN, optional=True)
        self._check_profile(request)

        def rng(low, high):
            return f"<tt:Min>{low}</tt:Min><tt:Max>{high}</tt:Max>"
        return response("trt", "GetVideoSourceConfigurationOptions", "<trt:Options><tt:BoundsRange>"
                f"<tt:XRange>{rng(0, 0)}</tt:XRange><tt:YRange>{rng(0, 0)}</tt:YRange>"
                f"<tt:WidthRange>{rng(VIDEO_WIDTH, VIDEO_WIDTH)}</tt:WidthRange>"
                f"<tt:HeightRange>{rng(VIDEO_HEIGHT, VIDEO_HEIGHT)}</tt:HeightRange></tt:BoundsRange>"
                f"<tt:VideoSourceTokensAvailable>{IMAGING_SOURCE_TOKEN}</tt:VideoSourceTokensAvailable>"
                "</trt:Options>")

    def set_video_source_configuration(self, request, host) -> str:
        config = find(request, "Configuration")
        token = config.get("token") if config is not None else None
        if token != VIDEO_SOURCE_CONFIG_TOKEN:
            raise invalid_arg("ter:NoConfig", f"unknown configuration {token}")
        if text_of(config, "SourceToken") not in (None, IMAGING_SOURCE_TOKEN):
            raise invalid_arg("ter:ConfigModify", "unknown video source")
        bounds = find(config, "Bounds")
        if bounds is not None and (bounds.get("width"), bounds.get("height")) != (str(VIDEO_WIDTH), str(VIDEO_HEIGHT)):
            raise invalid_arg("ter:ConfigModify", f"bounds must be {VIDEO_WIDTH}x{VIDEO_HEIGHT}")
        self.camera.record("ONVIF", "SetVideoSourceConfiguration")
        return response("trt", "SetVideoSourceConfiguration")

    def get_video_encoder_configurations(self, request, host) -> str:
        return response("trt", "GetVideoEncoderConfigurations", ""
                f"{self._video_encoder_config_xml('trt:Configurations')}")

    def get_video_encoder_configuration(self, request, host) -> str:
        self._check_token(request, VIDEO_ENCODER_CONFIG_TOKEN)
        return response("trt", "GetVideoEncoderConfiguration", ""
                f"{self._video_encoder_config_xml('trt:Configuration')}")

    def get_compatible_video_encoder_configurations(self, request, host) -> str:
        self._check_profile(request)
        return response("trt", "GetCompatibleVideoEncoderConfigurations", ""
                f"{self._video_encoder_config_xml('trt:Configurations')}"
                "")

    def get_video_encoder_configuration_options(self, request, host) -> str:
        self._check_token(request, VIDEO_ENCODER_CONFIG_TOKEN, optional=True)
        self._check_profile(request)
        resolutions = "".join(f"<tt:ResolutionsAvailable><tt:Width>{w}</tt:Width><tt:Height>{h}</tt:Height>"
                              "</tt:ResolutionsAvailable>" for w, h in ENCODER_RESOLUTIONS)
        profiles = "".join(f"<tt:H264ProfilesSupported>{p}</tt:H264ProfilesSupported>"
                           for p in ENCODER_H264_PROFILES)
        return response("trt", "GetVideoEncoderConfigurationOptions", "<trt:Options>"
                f"<tt:QualityRange><tt:Min>{ENCODER_QUALITY_RANGE[0]}</tt:Min><tt:Max>{ENCODER_QUALITY_RANGE[1]}"
                f"</tt:Max></tt:QualityRange><tt:H264>{resolutions}"
                f"<tt:GovLengthRange><tt:Min>{ENCODER_GOV_RANGE[0]}</tt:Min><tt:Max>{ENCODER_GOV_RANGE[1]}</tt:Max>"
                f"</tt:GovLengthRange><tt:FrameRateRange><tt:Min>1</tt:Min><tt:Max>{VIDEO_FRAMERATE}</tt:Max>"
                "</tt:FrameRateRange><tt:EncodingIntervalRange><tt:Min>1</tt:Min><tt:Max>1</tt:Max>"
                f"</tt:EncodingIntervalRange>{profiles}</tt:H264></trt:Options>"
                "")

    def set_video_encoder_configuration(self, request, host) -> str:
        """Store the settings the options allow; anything else is ter:ConfigModify (Media 5.5.5)."""
        config = find(request, "Configuration")
        token = config.get("token") if config is not None else None
        if token != VIDEO_ENCODER_CONFIG_TOKEN:
            raise invalid_arg("ter:NoConfig", f"unknown configuration {token}")
        new = dict(self.encoder)

        def number(*path, cast=int):
            value = text_of(config, *path)
            return cast(value) if value is not None else None
        encoding = text_of(config, "Encoding")
        width, height = number("Resolution", "Width"), number("Resolution", "Height")
        quality = number("Quality", cast=float)
        framerate, bitrate = number("RateControl", "FrameRateLimit"), number("RateControl", "BitrateLimit")
        gov, profile = number("H264", "GovLength"), text_of(config, "H264", "H264Profile")
        if encoding not in (None, "H264"):
            raise invalid_arg("ter:ConfigModify", "only H264 is supported")
        if width is not None or height is not None:
            if (width, height) not in ENCODER_RESOLUTIONS:
                raise invalid_arg("ter:ConfigModify", f"resolution {width}x{height} not supported")
            new["width"], new["height"] = width, height
        if bitrate is not None:
            # 5.5.5: "A device shall adapt an out of range BitrateLimit instead of returning a fault."
            new["bitrate"] = int(st.clamp(bitrate, *ENCODER_BITRATE_RANGE))
        checks = (("quality", quality, ENCODER_QUALITY_RANGE), ("framerate", framerate, (1, VIDEO_FRAMERATE)),
                  ("gov", gov, ENCODER_GOV_RANGE))
        for key, value, (low, high) in checks:
            if value is not None:
                if not low <= value <= high:
                    raise invalid_arg("ter:ConfigModify", f"{key} {value} outside {low}..{high}")
                new[key] = value
        if profile is not None:
            if profile not in ENCODER_H264_PROFILES:
                raise invalid_arg("ter:ConfigModify", f"H264 profile {profile} not supported")
            new["profile"] = profile
        self.encoder = new
        self.camera.record("ONVIF", f"SetVideoEncoderConfiguration {new['width']}x{new['height']} "
                                    f"{new['framerate']} fps")
        return response("trt", "SetVideoEncoderConfiguration")

    def get_guaranteed_encoder_instances(self, request, host) -> str:
        self._check_token(request, VIDEO_SOURCE_CONFIG_TOKEN)
        return response("trt", "GetGuaranteedNumberOfVideoEncoderInstances", "<trt:TotalNumber>1</trt:TotalNumber>"
                "<trt:H264>1</trt:H264>")

    _CONFIG_ACTIONS = {"source": "VideoSourceConfiguration", "encoder": "VideoEncoderConfiguration",
                       "ptz": "PTZConfiguration"}

    def _add_config(self, kind: str, token: str):
        name = self._CONFIG_ACTIONS[kind]

        def handler(request, host) -> str:
            self._check_profile(request, required=True)
            self._check_token(request, token)
            self.profile_configs[kind] = True
            self.camera.record("ONVIF", f"Add{name}")
            return response("trt", f"Add{name}")
        return handler

    def _remove_config(self, kind: str):
        name = self._CONFIG_ACTIONS[kind]

        def handler(request, host) -> str:
            self._check_profile(request, required=True)
            self.profile_configs[kind] = False
            self.camera.record("ONVIF", f"Remove{name}")
            return response("trt", f"Remove{name}")
        return handler

    def get_video_sources(self, request, host) -> str:
        return response("trt", "GetVideoSources", ""
                f'<trt:VideoSources token="{IMAGING_SOURCE_TOKEN}"><tt:Framerate>{VIDEO_FRAMERATE}</tt:Framerate>'
                f"<tt:Resolution><tt:Width>{VIDEO_WIDTH}</tt:Width><tt:Height>{VIDEO_HEIGHT}</tt:Height></tt:Resolution>"
                "</trt:VideoSources>")
