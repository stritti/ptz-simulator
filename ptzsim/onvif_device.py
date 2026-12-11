# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""ONVIF Device service (``tds``): capabilities, scopes, network, hostname."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Dict
from xml.sax.saxutils import escape

from .onvif_common import (MAX_SCOPES, NS, Action, OnvifFault, OnvifServiceBase, local_name, action_failed, invalid_arg,
                           response, text_of)
from .onvif_discovery import DISCOVERY_GROUP, local_ip_for


class DeviceService(OnvifServiceBase):
    """Device service operations (``tds`` namespace): capabilities, scopes, network, hostname."""

    def device_actions(self) -> Dict[str, Action]:
        return {
            "GetSystemDateAndTime": self.get_system_date_and_time,
            "GetCapabilities": self.get_capabilities,
            "GetServices": self.get_services,
            "GetDeviceInformation": self.get_device_information,
            "GetWsdlUrl": self.get_wsdl_url,
            "GetScopes": self.get_scopes,
            "SetScopes": self.set_scopes,
            "AddScopes": self.add_scopes,
            "RemoveScopes": self.remove_scopes,
            "GetDiscoveryMode": self.get_discovery_mode,
            "SetDiscoveryMode": self.set_discovery_mode,
            "GetHostname": self.get_hostname,
            "SetHostname": self.set_hostname,
            "GetNetworkInterfaces": self.get_network_interfaces,
            "GetDNS": self.get_dns,
            "GetNTP": self.get_ntp,
            "GetNetworkProtocols": self.get_network_protocols,
            "GetNetworkDefaultGateway": self.get_network_default_gateway,
            "GetUsers": self.get_users,
            "GetEndpointReference": self.get_endpoint_reference,
            "SystemReboot": self.system_reboot,
            "SetNetworkInterfaces": self._accept("SetNetworkInterfaces",
                                                 "<tds:RebootNeeded>false</tds:RebootNeeded>"),
            "SetDNS": self._accept("SetDNS"),
            "SetNTP": self._accept("SetNTP"),
            "SetNetworkProtocols": self._accept("SetNetworkProtocols"),
            "SetNetworkDefaultGateway": self._accept("SetNetworkDefaultGateway"),
            "SetSystemDateAndTime": self._accept("SetSystemDateAndTime"),
            "SetSystemFactoryDefault": self._accept("SetSystemFactoryDefault"),
        }

    def get_system_date_and_time(self, request, host) -> str:
        now = datetime.now(timezone.utc)
        return response("tds", "GetSystemDateAndTime", "<tds:SystemDateAndTime>"
                "<tt:DateTimeType>Manual</tt:DateTimeType><tt:DaylightSavings>false</tt:DaylightSavings>"
                "<tt:TimeZone><tt:TZ>UTC0</tt:TZ></tt:TimeZone><tt:UTCDateTime>"
                f"<tt:Time><tt:Hour>{now.hour}</tt:Hour><tt:Minute>{now.minute}</tt:Minute>"
                f"<tt:Second>{now.second}</tt:Second></tt:Time>"
                f"<tt:Date><tt:Year>{now.year}</tt:Year><tt:Month>{now.month}</tt:Month>"
                f"<tt:Day>{now.day}</tt:Day></tt:Date>"
                "</tt:UTCDateTime></tds:SystemDateAndTime>")

    def get_capabilities(self, request, host) -> str:
        self.camera.record("ONVIF", "GetCapabilities")
        base = f"http://{host}/onvif"
        return response("tds", "GetCapabilities", "<tds:Capabilities>"
                f"<tt:Device><tt:XAddr>{base}/device_service</tt:XAddr></tt:Device>"
                f"<tt:Imaging><tt:XAddr>{base}/imaging_service</tt:XAddr></tt:Imaging>"
                f"<tt:Media><tt:XAddr>{base}/media_service</tt:XAddr><tt:StreamingCapabilities>"
                "<tt:RTPMulticast>false</tt:RTPMulticast><tt:RTP_TCP>true</tt:RTP_TCP>"
                "<tt:RTP_RTSP_TCP>true</tt:RTP_RTSP_TCP></tt:StreamingCapabilities></tt:Media>"
                f"<tt:PTZ><tt:XAddr>{base}/ptz_service</tt:XAddr></tt:PTZ>"
                "</tds:Capabilities>")

    def get_services(self, request, host) -> str:
        base = f"http://{host}/onvif"
        include = (text_of(request, "IncludeCapability") or "false").lower() == "true"
        services = [("tds", "device_service"), ("trt", "media_service"), ("tptz", "ptz_service"),
                    ("timg", "imaging_service")]
        items = "".join(
            f"<tds:Service><tds:Namespace>{NS[prefix]}</tds:Namespace><tds:XAddr>{base}/{path}</tds:XAddr>"
            + (f"<tds:Capabilities>{self._service_capabilities(prefix)}</tds:Capabilities>" if include else "")
            + "<tds:Version><tt:Major>2</tt:Major><tt:Minor>0</tt:Minor></tds:Version></tds:Service>"
            for prefix, path in services)
        return response("tds", "GetServices", items)

    def _service_capabilities(self, prefix: str) -> str:
        if prefix == "tds":
            return ('<tds:Capabilities><tds:Network/>'
                    f'<tds:Security UsernameToken="{str(self.auth != "digest").lower()}" '
                    f'HttpDigest="{str(self.auth != "wsse").lower()}"/>'
                    '<tds:System DiscoveryResolve="true" DiscoveryBye="true"/></tds:Capabilities>')
        if prefix == "trt":
            return ('<trt:Capabilities SnapshotUri="false"><trt:ProfileCapabilities MaximumNumberOfProfiles="1"/>'
                    '<trt:StreamingCapabilities RTP_TCP="true" RTP_RTSP_TCP="true"/></trt:Capabilities>')
        if prefix == "timg":
            return "<timg:Capabilities/>"
        return ('<tptz:Capabilities EFlip="false" Reverse="false" GetCompatibleConfigurations="true" '
                'MoveStatus="true" StatusPosition="true"/>')

    def _service_capabilities_handler(self, request: ET.Element):
        """GetServiceCapabilities exists in every service; the namespace says which one."""
        prefix = {v: k for k, v in NS.items()}.get(request.tag[1:].split("}")[0], "tds")
        if prefix not in ("tds", "trt", "tptz", "timg"):
            return None

        def handler(request, host) -> str:
            return response(prefix, "GetServiceCapabilities", self._service_capabilities(prefix))
        return handler

    def get_wsdl_url(self, request, host) -> str:
        return response("tds", "GetWsdlUrl", "<tds:WsdlUrl>http://www.onvif.org/</tds:WsdlUrl>"
                "")

    def get_device_information(self, request, host) -> str:
        return response("tds", "GetDeviceInformation", "<tds:Manufacturer>ptzsim</tds:Manufacturer>"
                f"<tds:Model>{self._name_xml}</tds:Model><tds:FirmwareVersion>0.1.0</tds:FirmwareVersion>"
                f"<tds:SerialNumber>{self.serial}</tds:SerialNumber><tds:HardwareId>ptzsim</tds:HardwareId>"
                "")

    @property
    def scopes(self) -> list:
        return self.fixed_scopes + self.configurable_scopes

    def get_scopes(self, request, host) -> str:
        items = "".join(f"<tds:Scopes><tt:ScopeDef>{kind}</tt:ScopeDef><tt:ScopeItem>{escape(scope)}</tt:ScopeItem>"
                        "</tds:Scopes>"
                        for kind, scopes in (("Fixed", self.fixed_scopes), ("Configurable", self.configurable_scopes))
                        for scope in scopes)
        return response("tds", "GetScopes", items)

    @staticmethod
    def _scope_items(request: ET.Element, tag: str) -> list:
        return [e.text.strip() for e in request.iter() if local_name(e.tag) == tag and e.text and e.text.strip()]

    def _check_scope_count(self, configurable: list) -> None:
        if len(self.fixed_scopes) + len(configurable) > MAX_SCOPES:
            raise action_failed("ter:TooManyScopes", f"more than {MAX_SCOPES} scopes")

    def set_scopes(self, request, host) -> str:
        """Core 8.3.15: replaces all configurable scopes, fixed ones stay."""
        scopes = self._scope_items(request, "Scopes")
        self._check_scope_count(scopes)
        self.configurable_scopes = scopes
        self.camera.record("ONVIF", f"SetScopes ({len(scopes)})")
        return response("tds", "SetScopes")

    def add_scopes(self, request, host) -> str:
        new = [s for s in self._scope_items(request, "ScopeItem") if s not in self.scopes]
        self._check_scope_count(self.configurable_scopes + new)
        self.configurable_scopes += new
        self.camera.record("ONVIF", f"AddScopes ({len(new)})")
        return response("tds", "AddScopes")

    def remove_scopes(self, request, host) -> str:
        items = self._scope_items(request, "ScopeItem")
        for scope in items:
            if scope in self.fixed_scopes:
                raise OnvifFault("ter:OperationProhibited/ter:FixedScope", f"{scope} is fixed")
            if scope not in self.configurable_scopes:
                raise invalid_arg("ter:NoScope", f"{scope} does not exist")
        self.configurable_scopes = [s for s in self.configurable_scopes if s not in items]
        self.camera.record("ONVIF", f"RemoveScopes ({len(items)})")
        removed = "".join(f"<tds:ScopeItem>{escape(s)}</tds:ScopeItem>" for s in items)
        return response("tds", "RemoveScopes", removed)

    def get_discovery_mode(self, request, host) -> str:
        mode = "Discoverable" if self.discoverable else "NonDiscoverable"
        return response("tds", "GetDiscoveryMode", f"<tds:DiscoveryMode>{mode}</tds:DiscoveryMode>")

    def set_discovery_mode(self, request, host) -> str:
        mode = text_of(request, "DiscoveryMode")
        if mode not in ("Discoverable", "NonDiscoverable"):
            raise OnvifFault("ter:InvalidArgVal", f"unknown discovery mode {mode}")
        self.discoverable = mode == "Discoverable"
        self.camera.record("ONVIF", f"SetDiscoveryMode {mode}")
        return response("tds", "SetDiscoveryMode")

    def get_hostname(self, request, host) -> str:
        return response("tds", "GetHostname", "<tds:HostnameInformation><tt:FromDHCP>false</tt:FromDHCP>"
                f"<tt:Name>{escape(self.hostname)}</tt:Name></tds:HostnameInformation>")

    def set_hostname(self, request, host) -> str:
        name = text_of(request, "Name") or ""
        # Core 8.2.2: RFC 1123 host names; anything else is ter:InvalidHostname
        if not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?", name):
            raise invalid_arg("ter:InvalidHostname", f"invalid host name {name!r}")
        self.hostname = name
        self.camera.record("ONVIF", f"SetHostname {name}")
        return response("tds", "SetHostname")

    @staticmethod
    def _host_ip(host: str) -> str:
        address = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
        if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", address) and not address.startswith("0."):
            return address
        return local_ip_for(DISCOVERY_GROUP)

    def get_network_interfaces(self, request, host) -> str:
        mac = ":".join(["02"] + [self.serial[i:i + 2].lower() for i in range(2, 12, 2)])
        return response("tds", "GetNetworkInterfaces",
                        '<tds:NetworkInterfaces token="eth0">'
                        "<tt:Enabled>true</tt:Enabled><tt:Info><tt:Name>eth0</tt:Name>"
                        f"<tt:HwAddress>{mac}</tt:HwAddress><tt:MTU>1500</tt:MTU></tt:Info>"
                        "<tt:IPv4><tt:Enabled>true</tt:Enabled><tt:Config><tt:Manual>"
                        f"<tt:Address>{self._host_ip(host)}</tt:Address><tt:PrefixLength>24</tt:PrefixLength></tt:Manual>"
                        "<tt:DHCP>false</tt:DHCP></tt:Config></tt:IPv4>"
                        "</tds:NetworkInterfaces>")

    def get_dns(self, request, host) -> str:
        return response("tds", "GetDNS", "<tds:DNSInformation><tt:FromDHCP>false</tt:FromDHCP>"
                "</tds:DNSInformation>")

    def get_ntp(self, request, host) -> str:
        return response("tds", "GetNTP", "<tds:NTPInformation><tt:FromDHCP>false</tt:FromDHCP>"
                "</tds:NTPInformation>")

    def get_network_protocols(self, request, host) -> str:
        port = host.rsplit(":", 1)[1] if host.count(":") == 1 else "80"
        return response("tds", "GetNetworkProtocols", "<tds:NetworkProtocols><tt:Name>HTTP</tt:Name>"
                f"<tt:Enabled>true</tt:Enabled><tt:Port>{escape(port)}</tt:Port></tds:NetworkProtocols>"
                "")

    def get_network_default_gateway(self, request, host) -> str:
        return response("tds", "GetNetworkDefaultGateway", "<tds:NetworkGateway/>"
                "")

    def get_users(self, request, host) -> str:
        user = (f"<tds:User><tt:Username>{escape(self.username)}</tt:Username>"
                "<tt:UserLevel>Administrator</tt:UserLevel></tds:User>") if self.username else ""
        return response("tds", "GetUsers", user)

    def get_endpoint_reference(self, request, host) -> str:
        return response("tds", "GetEndpointReference", f"<tds:GUID>urn:uuid:{self.endpoint_uuid}</tds:GUID>"
                "")

    def system_reboot(self, request, host) -> str:
        self.camera.record("ONVIF", "SystemReboot (simulated, nothing restarts)")
        return response("tds", "SystemReboot", "<tds:Message>Rebooting in 0 seconds</tds:Message>")

    def _accept(self, action: str, body: str = ""):
        """Settings a simulator cannot apply (network, clock, factory reset): accepted, unchanged."""
        def handler(request, host) -> str:
            self.camera.record("ONVIF", f"{action} (accepted, not changed)")
            return response("tds", action, body)
        return handler
