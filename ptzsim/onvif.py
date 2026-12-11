# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""ONVIF PTZ camera: SOAP services (Device, Media, PTZ) and a WS-Discovery responder.

All ONVIF positions use the generic spaces: pan/tilt in [-1, 1], zoom in [0, 1].
They are mapped linearly onto the same :class:`CameraState` the VISCA side uses,
so both protocols control one camera.

This module holds :class:`OnvifCamera` (authentication and SOAP dispatch) and the
HTTP server; the services and WS-Discovery live in the ``onvif_*`` modules.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from typing import Dict, Optional, Tuple
from urllib.parse import parse_qs

from .camera import SimulatedCamera
from .network import get_all_interfaces_detailed, get_hostname_and_fqdn, interface_sort_key
from .onvif_common import (AUTH_MODES, DIGEST_REALM, NS, PRE_AUTH, VIDEO_FRAMERATE, VIDEO_HEIGHT, VIDEO_WIDTH, Action,
                           OnvifFault, Unauthorized, local_name, envelope, find, focus_from_onvif, focus_to_onvif,
                           pan_from_onvif, pan_to_onvif, parse_duration, text_of, tilt_from_onvif, tilt_to_onvif,
                           zoom_from_onvif, zoom_to_onvif)
from .onvif_device import DeviceService
from .onvif_discovery import DISCOVERY_PORT, DiscoveryProtocol, scope_matches, serve_discovery
from .onvif_imaging import ImagingService
from .onvif_media import MediaService
from .onvif_ptz import PtzService


# The public API. The services live in onvif_device, onvif_media, onvif_ptz and
# onvif_imaging, discovery in onvif_discovery, shared pieces in onvif_common.
__all__ = ["DISCOVERY_PORT", "DiscoveryProtocol", "OnvifCamera", "OnvifFault", "Unauthorized", "find",
           "focus_from_onvif", "focus_to_onvif", "pan_from_onvif", "pan_to_onvif", "parse_duration", "scope_matches",
           "serve_discovery", "serve_onvif", "text_of", "tilt_from_onvif", "tilt_to_onvif", "zoom_from_onvif",
           "zoom_to_onvif"]


class OnvifCamera(DeviceService, MediaService, PtzService, ImagingService):
    """Answers ONVIF SOAP requests for one simulated camera.

    The operations live in the service mixins; this class holds the shared state,
    the authentication and the SOAP dispatch.
    """

    def __init__(self, camera: SimulatedCamera, name: str = "PTZ-Simulator",
                 username: Optional[str] = None, password: Optional[str] = None,
                 rtsp_uri: Optional[str] = None, absolute: bool = True, auth: str = "both"):
        if auth not in AUTH_MODES:
            raise ValueError(f"auth must be one of {AUTH_MODES}")
        self.camera = camera
        # "both": HTTP digest (RFC 2617) and WS-UsernameToken, "digest"/"wsse": only one of them
        self.auth = auth
        self._digest_nonces: Dict[str, None] = {}
        # False simulates a camera without AbsoluteMove (only continuous moves and presets)
        self.absolute = absolute
        self.name = name
        self.username = username
        self.password = password
        self.rtsp_uri = rtsp_uri
        self.serial = uuid.uuid5(uuid.NAMESPACE_DNS, name).hex[:12].upper()
        self.endpoint_uuid = uuid.uuid5(uuid.NAMESPACE_URL, f"ptzsim:{name}")
        self._stop_timer = None
        self.profile_configs = {"source": True, "encoder": True, "ptz": True}
        self.encoder = {"width": VIDEO_WIDTH, "height": VIDEO_HEIGHT, "quality": 5.0,
                        "framerate": VIDEO_FRAMERATE, "bitrate": 2048, "gov": VIDEO_FRAMERATE,
                        "profile": "Main"}
        # Device management (Core spec 8.2, 8.3): scopes, discovery mode, hostname
        self.discoverable = True
        self.hostname = "ptzsim-" + self.serial[-6:].lower()
        self.fixed_scopes = ["onvif://www.onvif.org/type/ptz", "onvif://www.onvif.org/type/video_encoder",
                             "onvif://www.onvif.org/Profile/Streaming", "onvif://www.onvif.org/hardware/ptzsim"]
        self.configurable_scopes = [f"onvif://www.onvif.org/name/{urllib.parse.quote(name)}",
                                    "onvif://www.onvif.org/location/simulator"]
        self._actions: Dict[str, Action] = {
            **self.device_actions(), **self.media_actions(), **self.ptz_actions()}
        # The imaging service reuses operation names of the PTZ service (GetStatus, Stop,
        # Move), so requests in its namespace are dispatched separately.
        self._imaging_actions: Dict[str, Action] = self.imaging_actions()

    def handle(self, xml_body: bytes, host: str, authorization: Optional[str] = None,
               method: str = "POST", uri: str = "/onvif/device_service") -> Tuple[int, str]:
        """Handle one SOAP request; returns (HTTP status, response XML).

        ``authorization`` is the HTTP Authorization header. Raises :class:`Unauthorized`
        when the HTTP layer has to answer 401 with a digest challenge.
        """
        if not xml_body.strip() and self._digest_offered(authorization):
            # e.g. curl --digest probes with an empty POST: answer with the challenge
            raise Unauthorized()
        try:
            root = ET.fromstring(xml_body)
        except ET.ParseError as err:
            self.camera.record("ONVIF", f"invalid XML: {err}", ok=False)
            return 400, envelope(OnvifFault("ter:WellFormed", "invalid XML").xml())
        body = find(root, "Body")
        request = next(iter(body), None) if body is not None else None
        if request is None:
            return 400, envelope(OnvifFault("ter:InvalidArgVal", "empty SOAP body").xml())
        action = local_name(request.tag)
        try:
            if action not in PRE_AUTH:
                self._check_auth(root, authorization, method, uri)
            if action == "GetServiceCapabilities":
                # exists in every service; the request namespace says which one
                handler = self._service_capabilities_handler(request)
            elif request.tag.startswith("{" + NS["timg"] + "}"):
                handler = self._imaging_actions.get(action)
            else:
                handler = self._actions.get(action)
            if handler is None:
                raise OnvifFault("ter:ActionNotSupported", f"{action} is not supported", sender=False)
            result = handler(request, host)
        except OnvifFault as fault:
            self.camera.record("ONVIF", f"{action}: {fault.reason}", ok=False)
            return (400 if fault.sender else 500), envelope(fault.xml())
        except (TypeError, ValueError) as err:
            self.camera.record("ONVIF", f"{action}: {err}", ok=False)
            return 400, envelope(OnvifFault("ter:InvalidArgVal", str(err)).xml())
        return 200, envelope(result)

    def _digest_offered(self, authorization: Optional[str]) -> bool:
        """Credentials are required, none were sent on the HTTP level and digest is offered."""
        return self.username is not None and self.auth != "wsse" and not authorization

    def _check_auth(self, root: ET.Element, authorization: Optional[str], method: str, uri: str) -> None:
        """Core spec 5.9.1, figure 4: HTTP digest first, then WS-UsernameToken."""
        if self.username is None:
            return
        token = find(root, "Security", "UsernameToken")
        http_digest = authorization if authorization and authorization.lower().startswith("digest ") else None
        if self.auth == "wsse":
            http_digest = None
        if self.auth == "digest":
            token = None
        if http_digest is None and token is None:
            if self.auth != "wsse":
                raise Unauthorized()
            raise OnvifFault("ter:NotAuthorized", "authentication required")
        if http_digest is not None:
            self._check_http_digest(http_digest, method, uri)
        if token is not None:
            self._check_username_token(token)

    def digest_challenge(self) -> str:
        """WWW-Authenticate header value for a 401 answer."""
        nonce = uuid.uuid4().hex
        self._digest_nonces[nonce] = None
        while len(self._digest_nonces) > 100:  # keep only recent challenges
            self._digest_nonces.pop(next(iter(self._digest_nonces)))
        return f'Digest realm="{DIGEST_REALM}", qop="auth", algorithm=MD5, nonce="{nonce}"'

    def _check_http_digest(self, header: str, method: str, uri: str) -> None:
        params = {k: a or b for k, a, b in re.findall(r'(\w+)=(?:"([^"]*)"|([^,\s]*))', header[7:])}
        # Core spec 5.9.1, figure 4: failed HTTP digest credentials get HTTP 401
        if params.get("username") != self.username or params.get("nonce") not in self._digest_nonces:
            self.camera.record("ONVIF", "HTTP digest: unknown user or nonce", ok=False)
            raise Unauthorized()
        def md5(text: str) -> str:
            return hashlib.md5(text.encode()).hexdigest()
        ha1 = md5(f"{self.username}:{params.get('realm', DIGEST_REALM)}:{self.password}")
        ha2 = md5(f"{method}:{params.get('uri', uri)}")
        if params.get("qop"):
            expected = md5(f"{ha1}:{params['nonce']}:{params.get('nc')}:{params.get('cnonce')}:"
                           f"{params['qop']}:{ha2}")
        else:  # RFC 2069 style
            expected = md5(f"{ha1}:{params['nonce']}:{ha2}")
        if params.get("response") != expected:
            self.camera.record("ONVIF", "HTTP digest: wrong password", ok=False)
            raise Unauthorized()

    def _check_username_token(self, token: ET.Element) -> None:
        user = text_of(token, "Username")
        password = find(token, "Password")
        nonce, created = text_of(token, "Nonce"), text_of(token, "Created")
        if user != self.username or password is None:
            raise OnvifFault("ter:NotAuthorized", "unknown user")
        supplied = (password.text or "").strip()
        if password.get("Type", "").endswith("#PasswordText"):
            ok = supplied == self.password
        else:
            if nonce is None or created is None:  # Core spec 5.9.5: both are required
                raise OnvifFault("ter:NotAuthorized", "digest without nonce/created")
            digest = hashlib.sha1(base64.b64decode(nonce) + created.encode() + (self.password or "").encode())
            ok = base64.b64encode(digest.digest()).decode() == supplied
        if not ok:
            raise OnvifFault("ter:NotAuthorized", "wrong password")

# ------------------------------------------------------------ HTTP server
async def serve_onvif(onvif: OnvifCamera, host: str, port: int, faults=None, capture=None  # noqa: C901
                       ) -> asyncio.AbstractServer:
    """Minimal HTTP/1.1 server (keep-alive capable) carrying the SOAP services.

    ``faults`` (a :class:`ptzsim.faults.FaultInjector`) mangles the HTTP responses
    like the VISCA transports; ``capture`` (a :class:`ptzsim.faults.TrafficCapture`)
    logs every request/response.
    """

    def detailed_health(local_ip: str, local_port: int) -> str:
        hostname, fqdn = get_hostname_and_fqdn()
        interfaces = get_all_interfaces_detailed()
        iface_list = []
        for iface in sorted(interfaces.values(), key=interface_sort_key):
            ipv4_addrs = [addr for addr, _ in iface.ipv4_addresses]
            if ipv4_addrs or iface.ipv6_addresses:
                iface_list.append({
                    "name": iface.name,
                    "ipv4": ipv4_addrs,
                    "ipv6": iface.ipv6_addresses,
                })
        return json.dumps({
            "status": "ok",
            "camera": onvif.name,
            "hostname": hostname,
            "fqdn": fqdn,
            "address": local_ip,
            "port": local_port,
            "interfaces": iface_list[:10],
        }) + "\n"

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:  # noqa: C901
        local_ip, local_port = writer.get_extra_info("sockname")[:2]
        peer = writer.get_extra_info("peername")
        peer_name = f"{peer[0]}:{peer[1]}"
        try:
            while True:
                request_line = await reader.readline()
                if not request_line:
                    break
                method, path, _ = request_line.decode("latin-1").split(" ", 2)
                headers: Dict[str, str] = {}
                while (line := await reader.readline()) not in (b"\r\n", b"\n", b""):
                    key, _, value = line.decode("latin-1").partition(":")
                    headers[key.strip().lower()] = value.strip()
                body = await reader.readexactly(int(headers.get("content-length", 0) or 0))
                if capture is not None:
                    capture.log("rx", "ONVIF", peer_name, body, note=f"{method} {path}")
                host_header = headers.get("host") or f"{local_ip}:{local_port}"

                extra = ""
                if method not in ("POST", "GET"):  # Core spec 5.8.2.4, table 5
                    status, payload = 405, ""
                    content_type = "text/plain; charset=utf-8"
                    extra = "Allow: GET, POST\r\n"
                elif method == "POST":
                    content_type = "application/soap+xml; charset=utf-8"
                    try:
                        status, payload = onvif.handle(body, host_header, headers.get("authorization"),
                                                       method, path)
                    except Unauthorized:
                        status, payload = 401, ""
                        content_type = "text/plain; charset=utf-8"
                        extra = f"WWW-Authenticate: {onvif.digest_challenge()}\r\n"
                else:
                    health_path, _, query = path.partition("?")
                    if health_path in ("/health", "/"):
                        content_type = "application/json; charset=utf-8"
                        status, health_data = 200, {"status": "ok"}
                        details = onvif.username is None
                        params = parse_qs(query, keep_blank_values=True)
                        request_details = params.get("details") == ["1"]
                        if "details" in params and not request_details:
                            status, health_data = 400, {"error": "details must be specified once as 1"}
                        elif onvif.username is not None and request_details:
                            if onvif.auth == "wsse":
                                status, health_data = 403, {
                                    "error": "Network details require HTTP Digest, disabled in WSSE-only mode",
                                }
                            else:
                                try:
                                    authorization = headers.get("authorization")
                                    if not authorization or not authorization.lower().startswith("digest "):
                                        raise Unauthorized()
                                    onvif._check_http_digest(authorization, method, path)
                                except (Unauthorized, OnvifFault):
                                    status, health_data = 401, {"error": "HTTP Digest authentication required"}
                                    extra = f"WWW-Authenticate: {onvif.digest_challenge()}\r\n"
                                else:
                                    details = True
                        if status == 200 and details:
                            payload = await asyncio.get_running_loop().run_in_executor(
                                None, detailed_health, local_ip, local_port,
                            )
                        else:
                            payload = json.dumps(health_data) + "\n"
                    else:
                        # Default response for other GET requests
                        status = 200
                        payload = f"ptzsim ONVIF camera '{onvif.name}'\n"
                        content_type = "text/plain; charset=utf-8"
                data = payload.encode()
                reason = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden",
                          405: "Method Not Allowed", 500: "Internal Server Error"}[status]
                close = headers.get("connection", "").lower() == "close"
                response = (f"HTTP/1.1 {status} {reason}\r\nContent-Type: {content_type}\r\n{extra}"
                            f"Content-Length: {len(data)}\r\nConnection: {'close' if close else 'keep-alive'}"
                            f"\r\n\r\n".encode() + data)

                def send_response(_resp: bytes = response, _status: int = status) -> None:
                    # logged when the reply actually leaves (after loss/delay/duplicate)
                    if capture is not None:
                        capture.log("tx", "ONVIF", peer_name, _resp, note=f"HTTP {_status}")
                    writer.write(_resp)

                if faults is not None:
                    faults.wrap("ONVIF", peer_name, send_response,
                                on_disconnect=writer.close)(response)
                else:
                    send_response()
                await writer.drain()
                if close:
                    if faults is not None:
                        # wait only for this connection's delayed replies before closing
                        await faults.wait_link("ONVIF", peer_name)
                        if faults.last_dropped("ONVIF", peer_name):
                            continue  # simulated loss: no answer, connection stays open
                    break
        except (ConnectionError, asyncio.IncompleteReadError, ValueError):
            pass
        finally:
            if faults is not None:
                # a half-closing client still gets this connection's delayed replies
                await faults.wait_link("ONVIF", peer_name)
                faults.release("ONVIF", peer_name)  # a reconnect gets a fresh allowance
            writer.close()

    return await asyncio.start_server(handle, host, port)
