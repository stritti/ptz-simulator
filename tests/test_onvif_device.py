# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""Device management (ONVIF Core spec 26.06, chapter 8) and PTZ configuration/preset edge cases
(PTZ service spec 25.12, chapter 5)."""

import pytest

from ptzsim import state as st
from ptzsim.onvif import find, text_of
from ptzsim.onvif_common import MAX_SCOPES

from onvif_helpers import call, subcodes

P = "<tptz:ProfileToken>Profile_1</tptz:ProfileToken>"


def scopes(onvif, kind):
    _, root = call(onvif, "<tds:GetScopes/>")
    return [text_of(s, "ScopeItem") for s in root.iter() if s.tag.endswith("}Scopes")
            and text_of(s, "ScopeDef") == kind]


# ------------------------------------------------------------------ scopes
def test_set_scopes_replaces_only_the_configurable_scopes(onvif):
    """8.3.15: SetScopes replaces all configurable scopes; fixed scopes stay."""
    fixed = scopes(onvif, "Fixed")
    body = "".join(f"<tds:Scopes>onvif://www.onvif.org/location/room{n}</tds:Scopes>" for n in (1, 2))
    assert call(onvif, f"<tds:SetScopes>{body}</tds:SetScopes>")[0] == 200
    assert scopes(onvif, "Fixed") == fixed
    assert scopes(onvif, "Configurable") == [f"onvif://www.onvif.org/location/room{n}" for n in (1, 2)]


@pytest.mark.parametrize("operation, tag", [("SetScopes", "Scopes"), ("AddScopes", "ScopeItem")])
def test_too_many_scopes_is_a_receiver_fault(onvif, operation, tag):
    """8.3.15, 8.3.16: env:Receiver - ter:Action - ter:TooManyScopes; nothing is changed."""
    before = scopes(onvif, "Configurable")
    body = "".join(f"<tds:{tag}>onvif://www.onvif.org/name/s{n}</tds:{tag}>" for n in range(MAX_SCOPES + 1))
    status, root = call(onvif, f"<tds:{operation}>{body}</tds:{operation}>")
    assert status == 500 and subcodes(root) == ["ter:Action", "ter:TooManyScopes"]
    assert scopes(onvif, "Configurable") == before


def test_remove_scopes_echoes_the_removed_items(onvif):
    """8.3.17: the response lists the removed scopes; a missing scope is ter:NoScope."""
    item = "onvif://www.onvif.org/location/simulator"
    status, root = call(onvif, f"<tds:RemoveScopes><tds:ScopeItem>{item}</tds:ScopeItem></tds:RemoveScopes>")
    assert status == 200 and text_of(root, "RemoveScopesResponse", "ScopeItem") == item
    assert item not in scopes(onvif, "Configurable")
    status, root = call(onvif, f"<tds:RemoveScopes><tds:ScopeItem>{item}</tds:ScopeItem></tds:RemoveScopes>")
    assert status == 400 and subcodes(root) == ["ter:InvalidArgVal", "ter:NoScope"]


# ------------------------------------------------------------ host settings
def test_set_discovery_mode_rejects_unknown_modes(onvif):
    """8.3.19: only Discoverable and NonDiscoverable exist."""
    status, root = call(onvif, "<tds:SetDiscoveryMode><tds:DiscoveryMode>Hidden</tds:DiscoveryMode>"
                               "</tds:SetDiscoveryMode>")
    assert status == 400 and subcodes(root) == ["ter:InvalidArgVal"]
    assert onvif.discoverable


def test_set_hostname_stores_a_valid_name(onvif):
    """8.2.2: SetHostname; GetHostname returns the new name."""
    assert call(onvif, "<tds:SetHostname><tds:Name>camera-7</tds:Name></tds:SetHostname>")[0] == 200
    _, root = call(onvif, "<tds:GetHostname/>")
    assert text_of(root, "HostnameInformation", "Name") == "camera-7"


def test_network_settings_report_the_http_port_and_static_configuration(onvif):
    """8.2.12: GetNetworkProtocols names the port the request came in on; DNS/NTP are static."""
    _, root = call(onvif, "<tds:GetNetworkProtocols/>")
    assert text_of(root, "NetworkProtocols", "Name") == "HTTP"
    assert text_of(root, "NetworkProtocols", "Port") == "8080"
    for operation, info in (("GetDNS", "DNSInformation"), ("GetNTP", "NTPInformation")):
        status, root = call(onvif, f"<tds:{operation}/>")
        assert status == 200 and text_of(root, info, "FromDHCP") == "false"
    status, root = call(onvif, "<tds:GetNetworkDefaultGateway/>")
    assert status == 200 and find(root, "NetworkGateway") is not None


def test_device_information_and_endpoint_reference(onvif):
    """8.3.1 GetDeviceInformation; 8.4.9 GetEndpointReference names the WS-Discovery address."""
    _, root = call(onvif, "<tds:GetDeviceInformation/>")
    assert text_of(root, "GetDeviceInformationResponse", "SerialNumber") == onvif.serial
    _, root = call(onvif, "<tds:GetEndpointReference/>")
    assert text_of(root, "GUID") == f"urn:uuid:{onvif.endpoint_uuid}"


def test_system_reboot_answers_before_rebooting(onvif):
    """8.3.13: the response carries a message; the simulator keeps its state."""
    onvif.state.save_preset(3)
    status, root = call(onvif, "<tds:SystemReboot/>")
    assert status == 200 and text_of(root, "Message")
    assert 3 in onvif.state.presets


@pytest.mark.parametrize("operation", ["SetDNS", "SetNTP", "SetNetworkDefaultGateway", "SetSystemFactoryDefault"])
def test_settings_the_simulator_cannot_apply_are_accepted(onvif, operation):
    status, _ = call(onvif, f"<tds:{operation}/>")
    assert status == 200
    assert onvif.camera.log[-1].description.startswith(operation)


# ---------------------------------------------------------- PTZ configuration
def test_ptz_node_and_configuration_lists(onvif):
    """5.1.2 GetNodes, 5.2.2 GetConfigurations, 5.2.3 GetConfiguration."""
    _, root = call(onvif, "<tptz:GetNodes/>")
    assert find(root, "PTZNode").get("token") == "PTZNode_1"
    _, root = call(onvif, "<tptz:GetConfigurations/>")
    token = find(root, "PTZConfiguration").get("token")
    status, root = call(onvif, f"<tptz:GetConfiguration><tptz:PTZConfigurationToken>{token}"
                               "</tptz:PTZConfigurationToken></tptz:GetConfiguration>")
    assert status == 200 and find(root, "PTZConfiguration").get("token") == token
    _, root = call(onvif, f"<tptz:GetCompatibleConfigurations>{P}</tptz:GetCompatibleConfigurations>")
    assert find(root, "PTZConfiguration").get("token") == token


def test_set_configuration_needs_an_existing_configuration(onvif):
    """5.2.5: SetConfiguration; ter:NoConfig for an unknown token."""
    body = ('<tptz:SetConfiguration><tptz:PTZConfiguration token="{}"><tt:Name>PTZ</tt:Name>'
            "<tt:NodeToken>PTZNode_1</tt:NodeToken></tptz:PTZConfiguration>"
            "<tptz:ForcePersistence>true</tptz:ForcePersistence></tptz:SetConfiguration>")
    assert call(onvif, body.format("PTZConfig_1"))[0] == 200
    status, root = call(onvif, body.format("x"))
    assert status == 400 and subcodes(root) == ["ter:InvalidArgVal", "ter:NoConfig"]


# ------------------------------------------------------------------ presets
def test_set_home_position_is_used_by_goto_home(onvif):
    """5.5.2 SetHomePosition, 5.5.1 GotoHomePosition."""
    onvif.state.pan, onvif.state.tilt = 500.0, 100.0
    assert call(onvif, f"<tptz:SetHomePosition>{P}</tptz:SetHomePosition>")[0] == 200
    onvif.state.pan = onvif.state.tilt = 0.0
    call(onvif, f"<tptz:GotoHomePosition>{P}</tptz:GotoHomePosition>")
    assert (onvif.state.pan, onvif.state.tilt) == (500.0, 100.0)


@pytest.mark.parametrize("token", ["abc", "-1", str(st.PRESET_COUNT)])
def test_preset_tokens_outside_the_range_are_unknown(onvif, token):
    """5.4.4: an unknown preset token is ter:NoToken."""
    status, root = call(onvif, f"<tptz:RemovePreset>{P}<tptz:PresetToken>{token}</tptz:PresetToken>"
                               "</tptz:RemovePreset>")
    assert status == 400 and subcodes(root) == ["ter:InvalidArgVal", "ter:NoToken"]


def test_set_preset_without_a_free_slot_is_too_many_presets(onvif):
    """5.4.1: env:Receiver - ter:Action - ter:TooManyPresets."""
    for number in range(st.PRESET_COUNT):
        onvif.state.save_preset(number)
    status, root = call(onvif, f"<tptz:SetPreset>{P}</tptz:SetPreset>")
    assert status == 500 and subcodes(root) == ["ter:Action", "ter:TooManyPresets"]


def test_remove_preset_deletes_it(onvif):
    """5.4.4: RemovePreset; GetPresets no longer lists it."""
    onvif.state.save_preset(4)
    assert call(onvif, f"<tptz:RemovePreset>{P}<tptz:PresetToken>4</tptz:PresetToken></tptz:RemovePreset>")[0] \
        == 200
    _, root = call(onvif, f"<tptz:GetPresets>{P}</tptz:GetPresets>")
    assert find(root, "Preset") is None
