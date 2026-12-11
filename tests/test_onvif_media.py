# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""Media service: video source and encoder configurations (ONVIF Media spec 24.12, chapter 5)."""

import pytest

from ptzsim.onvif import find, text_of

from onvif_helpers import call, subcodes

M = "<trt:ProfileToken>Profile_1</trt:ProfileToken>"
SOURCE = "VideoSourceConfig_1"
ENCODER = "VideoEncoderConfig_1"
NO_CONFIG = ["ter:InvalidArgVal", "ter:NoConfig"]
NO_PROFILE = ["ter:InvalidArgVal", "ter:NoProfile"]
CONFIG_MODIFY = ["ter:InvalidArgVal", "ter:ConfigModify"]


def config_token(token):
    return f"<trt:ConfigurationToken>{token}</trt:ConfigurationToken>"


def fault(onvif, body):
    status, root = call(onvif, body)
    assert status == 400, body
    return subcodes(root)


def set_encoder(onvif, settings, token=ENCODER):
    return call(onvif, f'<trt:SetVideoEncoderConfiguration><trt:Configuration token="{token}">{settings}'
                       "</trt:Configuration><trt:ForcePersistence>true</trt:ForcePersistence>"
                       "</trt:SetVideoEncoderConfiguration>")


def get_encoder(onvif):
    status, root = call(onvif, f"<trt:GetVideoEncoderConfiguration>{config_token(ENCODER)}"
                               "</trt:GetVideoEncoderConfiguration>")
    assert status == 200
    return find(root, "Configuration")


# ------------------------------------------------------------------ profile
def test_get_profile_returns_the_profile_and_rejects_unknown_tokens(onvif):
    """5.2.3: GetProfile; ter:NoProfile for an unknown token."""
    status, root = call(onvif, f"<trt:GetProfile>{M}</trt:GetProfile>")
    assert status == 200 and find(root, "Profile").get("token") == "Profile_1"
    assert fault(onvif, "<trt:GetProfile><trt:ProfileToken>x</trt:ProfileToken></trt:GetProfile>") == NO_PROFILE


@pytest.mark.parametrize("kind, token", [("VideoSource", SOURCE), ("VideoEncoder", ENCODER), ("PTZ", "PTZConfig_1")])
def test_add_configuration_needs_an_existing_profile_and_configuration(onvif, kind, token):
    """5.2.4, 5.2.5, 5.2.8: ter:NoProfile and ter:NoConfig."""
    add = f"Add{kind}Configuration"
    assert fault(onvif, f"<trt:{add}><trt:ProfileToken>x</trt:ProfileToken>{config_token(token)}</trt:{add}>") \
        == NO_PROFILE
    assert fault(onvif, f"<trt:{add}>{config_token(token)}</trt:{add}>") == NO_PROFILE  # ProfileToken is required
    assert fault(onvif, f"<trt:{add}>{M}{config_token('x')}</trt:{add}>") == NO_CONFIG
    assert call(onvif, f"<trt:{add}>{M}{config_token(token)}</trt:{add}>")[0] == 200


def test_removed_video_source_configuration_leaves_the_profile_and_can_be_added_again(onvif):
    """5.2.13, 5.2.4: Remove/AddVideoSourceConfiguration; UseCount follows the profile."""
    assert call(onvif, f"<trt:RemoveVideoSourceConfiguration>{M}</trt:RemoveVideoSourceConfiguration>")[0] == 200
    _, root = call(onvif, f"<trt:GetProfile>{M}</trt:GetProfile>")
    assert find(root, "Profile", "VideoSourceConfiguration") is None
    _, root = call(onvif, "<trt:GetVideoSourceConfigurations/>")
    assert text_of(root, "Configurations", "UseCount") == "0"

    assert call(onvif, f"<trt:AddVideoSourceConfiguration>{M}{config_token(SOURCE)}"
                       "</trt:AddVideoSourceConfiguration>")[0] == 200
    _, root = call(onvif, f"<trt:GetProfile>{M}</trt:GetProfile>")
    assert find(root, "Profile", "VideoSourceConfiguration").get("token") == SOURCE


# ------------------------------------------------------------- video source
def test_video_source_configuration_points_at_the_video_source(onvif):
    """5.4.1, 5.4.2: a video source configuration always points at a real video source."""
    _, sources = call(onvif, "<trt:GetVideoSources/>")
    source_token = find(sources, "VideoSources").get("token")
    _, root = call(onvif, "<trt:GetVideoSourceConfigurations/>")
    assert find(root, "Configurations").get("token") == SOURCE
    status, root = call(onvif, f"<trt:GetVideoSourceConfiguration>{config_token(SOURCE)}"
                               "</trt:GetVideoSourceConfiguration>")
    assert status == 200 and text_of(root, "Configuration", "SourceToken") == source_token
    assert fault(onvif, f"<trt:GetVideoSourceConfiguration>{config_token('x')}"
                        "</trt:GetVideoSourceConfiguration>") == NO_CONFIG


def test_compatible_video_source_configurations_can_be_added_to_the_profile(onvif):
    """5.4.3: each returned configuration is valid input for AddVideoSourceConfiguration."""
    status, root = call(onvif, f"<trt:GetCompatibleVideoSourceConfigurations>{M}"
                               "</trt:GetCompatibleVideoSourceConfigurations>")
    assert status == 200
    token = find(root, "Configurations").get("token")
    assert call(onvif, f"<trt:AddVideoSourceConfiguration>{M}{config_token(token)}"
                       "</trt:AddVideoSourceConfiguration>")[0] == 200
    assert fault(onvif, "<trt:GetCompatibleVideoSourceConfigurations><trt:ProfileToken>x</trt:ProfileToken>"
                        "</trt:GetCompatibleVideoSourceConfigurations>") == NO_PROFILE


@pytest.mark.parametrize("tokens", ["", M, config_token(SOURCE), M + config_token(SOURCE)])
def test_video_source_options_with_any_token_combination(onvif, tokens):
    """5.4.4: both tokens are optional; without them the options are generic."""
    status, root = call(onvif, f"<trt:GetVideoSourceConfigurationOptions>{tokens}"
                               "</trt:GetVideoSourceConfigurationOptions>")
    assert status == 200
    assert text_of(root, "Options", "BoundsRange", "WidthRange", "Max") == "640"
    assert text_of(root, "Options", "VideoSourceTokensAvailable") == "VideoSource_1"


def test_video_source_options_reject_unknown_tokens(onvif):
    """5.4.4: ter:NoConfig and ter:NoProfile."""
    assert fault(onvif, f"<trt:GetVideoSourceConfigurationOptions>{config_token('x')}"
                        "</trt:GetVideoSourceConfigurationOptions>") == NO_CONFIG
    assert fault(onvif, "<trt:GetVideoSourceConfigurationOptions><trt:ProfileToken>x</trt:ProfileToken>"
                        "</trt:GetVideoSourceConfigurationOptions>") == NO_PROFILE


def set_source(onvif, token=SOURCE, body=""):
    return call(onvif, f'<trt:SetVideoSourceConfiguration><trt:Configuration token="{token}">'
                       f"<tt:Name>VideoSource</tt:Name><tt:UseCount>1</tt:UseCount>{body}</trt:Configuration>"
                       "<trt:ForcePersistence>true</trt:ForcePersistence></trt:SetVideoSourceConfiguration>")


def test_set_video_source_configuration_accepts_the_options(onvif):
    """5.4.4/5.4.5: values from the options are valid input for SetVideoSourceConfiguration."""
    status, _ = set_source(onvif, body='<tt:SourceToken>VideoSource_1</tt:SourceToken>'
                                        '<tt:Bounds x="0" y="0" width="640" height="360"/>')
    assert status == 200


@pytest.mark.parametrize("token, body, chain", [
    ("x", "", NO_CONFIG),
    (SOURCE, "<tt:SourceToken>VideoSource_9</tt:SourceToken>", CONFIG_MODIFY),
    (SOURCE, '<tt:Bounds x="0" y="0" width="1920" height="1080"/>', CONFIG_MODIFY),
])
def test_set_video_source_configuration_faults(onvif, token, body, chain):
    """5.4.5: ter:NoConfig for an unknown configuration, ter:ConfigModify for impossible values."""
    status, root = set_source(onvif, token, body)
    assert status == 400 and subcodes(root) == chain


# ------------------------------------------------------------ video encoder
def test_video_encoder_configuration_by_token(onvif):
    """5.5.1, 5.5.2: list and fetch by token; ter:NoConfig for an unknown token."""
    _, root = call(onvif, "<trt:GetVideoEncoderConfigurations/>")
    assert find(root, "Configurations").get("token") == ENCODER
    assert get_encoder(onvif).get("token") == ENCODER
    assert fault(onvif, f"<trt:GetVideoEncoderConfiguration>{config_token('x')}"
                        "</trt:GetVideoEncoderConfiguration>") == NO_CONFIG


def test_compatible_video_encoder_configurations(onvif):
    """5.5.3: compatible configurations of a profile; ter:NoProfile for an unknown one."""
    status, root = call(onvif, f"<trt:GetCompatibleVideoEncoderConfigurations>{M}"
                               "</trt:GetCompatibleVideoEncoderConfigurations>")
    assert status == 200 and find(root, "Configurations").get("token") == ENCODER
    assert fault(onvif, "<trt:GetCompatibleVideoEncoderConfigurations><trt:ProfileToken>x</trt:ProfileToken>"
                        "</trt:GetCompatibleVideoEncoderConfigurations>") == NO_PROFILE


def encoder_options(onvif, tokens=""):
    status, root = call(onvif, f"<trt:GetVideoEncoderConfigurationOptions>{tokens}"
                               "</trt:GetVideoEncoderConfigurationOptions>")
    assert status == 200
    return find(root, "Options")


def test_every_combination_of_encoder_options_is_accepted(onvif):
    """5.5.4/5.5.5: any combination of the returned options is valid input, and it is stored."""
    options = encoder_options(onvif, M + config_token(ENCODER))
    h264 = find(options, "H264")
    resolutions = [(text_of(r, "Width"), text_of(r, "Height"))
                   for r in h264 if r.tag.endswith("}ResolutionsAvailable")]
    profiles = [p.text for p in h264 if p.tag.endswith("}H264ProfilesSupported")]
    gov = (text_of(h264, "GovLengthRange", "Min"), text_of(h264, "GovLengthRange", "Max"))
    quality = (text_of(options, "QualityRange", "Min"), text_of(options, "QualityRange", "Max"))
    framerates = (text_of(h264, "FrameRateRange", "Min"), text_of(h264, "FrameRateRange", "Max"))
    assert len(resolutions) >= 2 and profiles
    for (width, height), profile, gov_length, q, fps in zip(
            resolutions * 3, profiles * 2, gov * 3, quality * 3, framerates * 3):
        status, _ = set_encoder(onvif, (
            f"<tt:Encoding>H264</tt:Encoding><tt:Resolution><tt:Width>{width}</tt:Width>"
            f"<tt:Height>{height}</tt:Height></tt:Resolution><tt:Quality>{q}</tt:Quality>"
            f"<tt:RateControl><tt:FrameRateLimit>{fps}</tt:FrameRateLimit></tt:RateControl>"
            f"<tt:H264><tt:GovLength>{gov_length}</tt:GovLength><tt:H264Profile>{profile}</tt:H264Profile>"
            "</tt:H264>"))
        assert status == 200
        stored = get_encoder(onvif)
        assert (text_of(stored, "Resolution", "Width"), text_of(stored, "Resolution", "Height")) == (width, height)
        assert text_of(stored, "H264", "H264Profile") == profile
        assert text_of(stored, "H264", "GovLength") == gov_length
        assert text_of(stored, "RateControl", "FrameRateLimit") == fps


def test_encoder_options_reject_unknown_tokens(onvif):
    """5.5.4: ter:NoConfig and ter:NoProfile."""
    assert fault(onvif, f"<trt:GetVideoEncoderConfigurationOptions>{config_token('x')}"
                        "</trt:GetVideoEncoderConfigurationOptions>") == NO_CONFIG
    assert fault(onvif, "<trt:GetVideoEncoderConfigurationOptions><trt:ProfileToken>x</trt:ProfileToken>"
                        "</trt:GetVideoEncoderConfigurationOptions>") == NO_PROFILE


@pytest.mark.parametrize("token, settings, chain", [
    ("x", "", NO_CONFIG),
    (ENCODER, "<tt:Encoding>JPEG</tt:Encoding>", CONFIG_MODIFY),
    (ENCODER, "<tt:Resolution><tt:Width>1920</tt:Width><tt:Height>1080</tt:Height></tt:Resolution>",
     CONFIG_MODIFY),
    (ENCODER, "<tt:Quality>11</tt:Quality>", CONFIG_MODIFY),
    (ENCODER, "<tt:RateControl><tt:FrameRateLimit>60</tt:FrameRateLimit></tt:RateControl>", CONFIG_MODIFY),
    (ENCODER, "<tt:H264><tt:GovLength>0</tt:GovLength></tt:H264>", CONFIG_MODIFY),
    (ENCODER, "<tt:H264><tt:H264Profile>Extended</tt:H264Profile></tt:H264>", CONFIG_MODIFY),
])
def test_set_video_encoder_configuration_faults(onvif, token, settings, chain):
    """5.5.5: ter:NoConfig for an unknown configuration, ter:ConfigModify outside the options."""
    before = get_encoder(onvif)
    status, root = set_encoder(onvif, settings, token)
    assert status == 400 and subcodes(root) == chain
    after = get_encoder(onvif)
    assert [e.text for e in after.iter()] == [e.text for e in before.iter()]  # nothing was changed


def test_guaranteed_number_of_encoder_instances(onvif):
    """5.5.6: per video source configuration; ter:NoConfig for an unknown token."""
    status, root = call(onvif, f"<trt:GetGuaranteedNumberOfVideoEncoderInstances>{config_token(SOURCE)}"
                               "</trt:GetGuaranteedNumberOfVideoEncoderInstances>")
    assert status == 200 and int(text_of(root, "TotalNumber")) >= 1
    assert fault(onvif, f"<trt:GetGuaranteedNumberOfVideoEncoderInstances>{config_token(ENCODER)}"
                        "</trt:GetGuaranteedNumberOfVideoEncoderInstances>") == NO_CONFIG


# --------------------------------------------------------------- stream URI
def test_stream_uri_is_valid_indefinitely(onvif):
    """5.15.1: InvalidAfterConnect and InvalidAfterReboot false, Timeout PT0S."""
    status, root = call(onvif, f"<trt:GetStreamUri>{M}</trt:GetStreamUri>")
    assert status == 200
    uri = find(root, "MediaUri")
    assert text_of(uri, "Uri").startswith("rtsp://127.0.0.1")
    assert text_of(uri, "InvalidAfterConnect") == "false" and text_of(uri, "InvalidAfterReboot") == "false"
    assert text_of(uri, "Timeout") == "PT0S"


@pytest.mark.parametrize("requested, stored", [("0", "1"), ("2048", "2048"), ("99999999", str(1 << 20))])
def test_out_of_range_bitrate_limit_is_adapted_not_rejected(onvif, requested, stored):
    """5.5.5: "A device shall adapt an out of range BitrateLimit instead of returning a fault." """
    status, _ = set_encoder(onvif, f"<tt:RateControl><tt:BitrateLimit>{requested}</tt:BitrateLimit></tt:RateControl>")
    assert status == 200
    assert text_of(get_encoder(onvif), "RateControl", "BitrateLimit") == stored
