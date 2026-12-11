# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""ONVIF WS-Discovery target service (Core spec 7): Hello/Bye, Probe and Resolve."""

from __future__ import annotations

import asyncio
import io
import logging
import socket
import struct
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Dict, Optional
from xml.sax.saxutils import escape

from .onvif_common import NS, find, text_of

if TYPE_CHECKING:
    from .onvif import OnvifCamera

log = logging.getLogger("ptzsim")


# ------------------------------------------------------------ WS-Discovery
DISCOVERY_GROUP = "239.255.255.250"
DISCOVERY_PORT = 3702


def local_ip_for(peer_ip: str) -> str:
    """The address of this machine as seen from ``peer_ip``."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect((peer_ip, 9))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


WSA = "http://schemas.xmlsoap.org/ws/2004/08/addressing"
WSD = "http://schemas.xmlsoap.org/ws/2005/04/discovery"
WSD_TO = "urn:schemas-xmlsoap-org:ws:2005:04:discovery"
DEVICE_TYPES = {("http://www.onvif.org/ver10/network/wsdl", "NetworkVideoTransmitter"),
                (NS["tds"], "Device")}


def scope_matches(probe_scope: str, device_scope: str) -> bool:
    """rfc3986 matching rule: same scheme and authority, path segments as prefix."""
    def parts(uri: str):
        scheme, _, rest = uri.partition("://")
        authority, _, path = rest.partition("/")
        return scheme.lower(), authority.lower(), [seg for seg in path.split("/") if seg]
    ps, pa, pp = parts(probe_scope)
    ds, da, dp = parts(device_scope)
    return ps == ds and pa == da and dp[:len(pp)] == pp


class DiscoveryProtocol(asyncio.DatagramProtocol):
    """WS-Discovery target service: Hello/Bye, Probe and Resolve (ONVIF Core spec 7)."""

    def __init__(self, onvif: OnvifCamera, http_port: int, advertise_host: Optional[str] = None):
        self.onvif = onvif
        self.http_port = http_port
        self.advertise_host = advertise_host
        self.transport: Optional[asyncio.DatagramTransport] = None
        # AppSequence: InstanceId changes on every start, MessageNumber counts messages
        self.instance_id = int(datetime.now(timezone.utc).timestamp())
        self.message_number = 0

    @property
    def address(self) -> str:
        return f"urn:uuid:{self.onvif.endpoint_uuid}"

    @property
    def scopes(self) -> list:
        return self.onvif.scopes  # GetScopes/SetScopes change what discovery announces

    def connection_made(self, transport) -> None:
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:
        try:
            root = ET.fromstring(data)
            # ElementTree drops prefix declarations, but Types holds prefixed QNames
            nsmap: Dict[str, str] = {}
            for _, (prefix, uri) in ET.iterparse(io.BytesIO(data), events=("start-ns",)):
                nsmap.setdefault(prefix, uri)
        except ET.ParseError:
            return  # Core spec 7.3.6: silently discard broken packets
        if not self.onvif.discoverable:
            return  # NonDiscoverable (SetDiscoveryMode): no ProbeMatches
        message_id = text_of(root, "MessageID") or ""
        host = self.advertise_host or local_ip_for(addr[0])
        probe = find(root, "Body", "Probe")
        resolve = find(root, "Body", "Resolve")
        if probe is not None and self._matches(probe, nsmap):
            self._send(addr, "ProbeMatches", "ProbeMatch", message_id, host)
            self.onvif.camera.record("ONVIF", f"WS-Discovery probe from {addr[0]}")
        elif resolve is not None and text_of(resolve, "EndpointReference", "Address") == self.address:
            self._send(addr, "ResolveMatches", "ResolveMatch", message_id, host)
            self.onvif.camera.record("ONVIF", f"WS-Discovery resolve from {addr[0]}")

    def _matches(self, probe: ET.Element, nsmap: Dict[str, str]) -> bool:
        types_elem = find(probe, "Types")
        for qname in (types_elem.text or "").split() if types_elem is not None else []:
            prefix, _, local = qname.rpartition(":")
            if (nsmap.get(prefix), local) not in DEVICE_TYPES:
                return False
        scopes_elem = find(probe, "Scopes")
        rule = scopes_elem.get("MatchBy", f"{WSD}/rfc3986") if scopes_elem is not None else ""
        wanted = (scopes_elem.text or "").split() if scopes_elem is not None else []
        if wanted and not rule.endswith(("/rfc3986", "/rfc2396", "/strcmp0")):
            return False  # unsupported matching rule: no answer (Core spec 7.3.6)
        if rule.endswith("/strcmp0"):
            return all(w in self.scopes for w in wanted)
        return all(any(scope_matches(w, d) for d in self.scopes) for w in wanted)

    def _envelope(self, action: str, body: str, relates_to: Optional[str] = None,
                  to: str = f"{WSA}/role/anonymous") -> bytes:
        self.message_number += 1
        relates = f"<a:RelatesTo>{escape(relates_to)}</a:RelatesTo>" if relates_to is not None else ""
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<s:Envelope xmlns:s="{NS["s"]}" xmlns:a="{WSA}" xmlns:d="{WSD}" '
            f'xmlns:dn="http://www.onvif.org/ver10/network/wsdl" xmlns:tds="{NS["tds"]}">'
            f"<s:Header><a:MessageID>uuid:{uuid.uuid4()}</a:MessageID>{relates}"
            f"<a:To>{to}</a:To><a:Action>{WSD}/{action}</a:Action>"
            f'<d:AppSequence InstanceId="{self.instance_id}" MessageNumber="{self.message_number}"/>'
            f"</s:Header><s:Body>{body}</s:Body></s:Envelope>").encode()

    def _endpoint(self, host: Optional[str], with_xaddrs: bool = True) -> str:
        xaddrs = f"<d:XAddrs>http://{host}:{self.http_port}/onvif/device_service</d:XAddrs>" if with_xaddrs else ""
        return (f"<a:EndpointReference><a:Address>{self.address}</a:Address></a:EndpointReference>"
                "<d:Types>dn:NetworkVideoTransmitter tds:Device</d:Types>"
                f"<d:Scopes>{escape(' '.join(self.scopes))}</d:Scopes>{xaddrs}"
                "<d:MetadataVersion>1</d:MetadataVersion>")

    def _send(self, addr, action: str, item: str, relates_to: str, host: str) -> None:
        body = f"<d:{action}><d:{item}>{self._endpoint(host)}</d:{item}></d:{action}>"
        if self.transport is None:  # not bound yet (connection_made not called)
            return
        self.transport.sendto(self._envelope(action, body, relates_to), addr)

    def probe_match(self, relates_to: str, host: str) -> str:
        body = f"<d:ProbeMatches><d:ProbeMatch>{self._endpoint(host)}</d:ProbeMatch></d:ProbeMatches>"
        return self._envelope("ProbeMatches", body, relates_to).decode()

    def hello(self) -> None:
        """Multicast Hello when joining the network (Core spec 7.2)."""
        if not self.onvif.discoverable:
            return
        host = self.advertise_host or local_ip_for(DISCOVERY_GROUP)
        body = f"<d:Hello>{self._endpoint(host)}</d:Hello>"
        self._multicast(self._envelope("Hello", body, to=WSD_TO))

    def bye(self) -> None:
        """Multicast Bye when leaving the network (Core spec 7.3.5)."""
        body = (f"<d:Bye><a:EndpointReference><a:Address>{self.address}</a:Address>"
                "</a:EndpointReference></d:Bye>")
        self._multicast(self._envelope("Bye", body, to=WSD_TO))

    def _multicast(self, data: bytes) -> None:
        if self.transport is not None and not self.transport.is_closing():
            try:
                self.transport.sendto(data, (DISCOVERY_GROUP, DISCOVERY_PORT))
            except OSError as err:
                log.debug("WS-Discovery multicast failed: %s", err)


async def serve_discovery(onvif: OnvifCamera, http_port: int, port: int = DISCOVERY_PORT,
                          advertise_host: Optional[str] = None, multicast: bool = True):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except OSError:
            pass
    sock.bind(("", port))
    if multicast:
        membership = struct.pack("4s4s", socket.inet_aton(DISCOVERY_GROUP), socket.inet_aton("0.0.0.0"))
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, membership)
        except OSError as err:
            log.warning("could not join WS-Discovery multicast group: %s", err)
    loop = asyncio.get_running_loop()
    transport, protocol = await loop.create_datagram_endpoint(
        lambda: DiscoveryProtocol(onvif, http_port, advertise_host), sock=sock)
    if multicast:
        protocol.hello()
    return transport
