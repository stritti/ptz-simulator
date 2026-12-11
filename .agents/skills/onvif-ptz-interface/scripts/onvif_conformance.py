#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""ONVIF Profile S/T PTZ conformance smoke test for a camera-side ONVIF endpoint.

Sends SOAP 1.2 requests (standard library only) and checks the responses and
faults a conformant PTZ service must produce:

- GetDeviceInformation, GetCapabilities (XAddrs for Device/Media/PTZ), GetServices
  (PTZ namespace), GetProfiles (profile with PTZ configuration), PTZ GetStatus
  (Position PanTilt/Zoom), ContinuousMove + Stop, presets
  (SetPreset without PresetToken so the camera allocates one, then
  GetPresets/GotoPreset/RemovePreset with the returned token — existing
  presets on the camera are preserved and only the new preset is removed),
- an out-of-range AbsoluteMove that must fault env:Sender/ter:InvalidArgVal,
- optionally (--discovery) a WS-Discovery Probe to 239.255.255.250:3702 expecting
  a ProbeMatches that identifies the target (sender address or XAddrs must match
  --host/--port; answers from other cameras on the LAN are ignored).

With --user/--password every request carries a WS-Security UsernameToken
(PasswordDigest); PRE_AUTH operations are also checked without credentials.

Usage:
    python3 onvif_conformance.py --host 192.168.1.50 --port 8080
    python3 onvif_conformance.py --host 127.0.0.1 --user admin --password secret --discovery

Exits 0 when every check passes, 1 otherwise. Standard library only, Python 3.8+.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import io
import os
import socket
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

SOAP = "http://www.w3.org/2003/05/soap-envelope"
TDS = "http://www.onvif.org/ver10/device/wsdl"
TRT = "http://www.onvif.org/ver10/media/wsdl"
TPTZ = "http://www.onvif.org/ver20/ptz/wsdl"
TT = "http://www.onvif.org/ver10/schema"
WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
WSU = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
DISCOVERY = "http://schemas.xmlsoap.org/ws/2005/04/discovery"
DN = "http://www.onvif.org/ver10/network/wsdl"
ONVIF_ERROR_NS = "http://www.onvif.org/ver10/error"  # namespace of ter: fault subcodes
# WS-Discovery 2005/04 uses the 2004/08 addressing namespace (not the 2005/08 one)
WSA = "http://schemas.xmlsoap.org/ws/2004/08/addressing"
PT_POSITION_SPACE = "http://www.onvif.org/ver10/tptz/PanTiltSpaces/PositionGenericSpace"
PT_VELOCITY_SPACE = "http://www.onvif.org/ver10/tptz/PanTiltSpaces/VelocityGenericSpace"
ZOOM_POSITION_SPACE = "http://www.onvif.org/ver10/tptz/ZoomSpaces/PositionGenericSpace"

PRESET_COUNT = 100  # preset tokens are decimal 0..99 in the reference


def localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def find_all(root, name: str):
    return [el for el in root.iter() if localname(el.tag) == name]


def envelope(body: str, security: str = "") -> str:
    header = "<s:Header>%s</s:Header>" % security if security else ""
    return (
        '<s:Envelope xmlns:s="%s" xmlns:tds="%s" xmlns:trt="%s" xmlns:tptz="%s" '
        'xmlns:tt="%s">%s<s:Body>%s</s:Body></s:Envelope>'
        % (SOAP, TDS, TRT, TPTZ, TT, header, body)
    )


def security_header(user: str, password: str) -> str:
    nonce = os.urandom(16)
    created = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    digest = base64.b64encode(hashlib.sha1(nonce + created.encode() + password.encode()).digest()).decode()
    return (
        '<Security xmlns="%s"><UsernameToken><Username>%s</Username>'
        '<Password Type="http://docs.oasis-open.org/wss/2004/01/'
        'oasis-200401-wss-username-token-profile-1.0#PasswordDigest">%s</Password>'
        '<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/'
        'oasis-200401-wss-soap-message-security-1.0#Base64Binary">%s</Nonce>'
        '<Created xmlns="%s">%s</Created></UsernameToken></Security>'
        % (WSSE, escape(user), digest, base64.b64encode(nonce).decode(), WSU, created)
    )


class OnvifClient:
    def __init__(self, host: str, port: int, base: str, user: str, password: str, timeout: float):
        self.host, self.port, self.base = host, port, base
        self.user, self.password = user, password
        self.timeout = timeout
        # service name -> full advertised XAddr URL, filled from GetCapabilities
        self.service_urls = {}

    def remember_service(self, capability: str, xaddr: str) -> None:
        """Route later calls for this service to the advertised XAddr (scheme/host/port/path)."""
        parts = urlsplit(xaddr.strip())
        if parts.scheme in ("http", "https") and parts.hostname and parts.path:
            self.service_urls[capability.lower()] = xaddr.strip()

    def post(self, path: str, body: str, host: str = None, port: int = None, scheme: str = "http"):
        # fresh UsernameToken (nonce/created/digest) for every request: cameras may
        # reject replayed nonces
        security = security_header(self.user, self.password) if self.user else ""
        host = host or self.host
        port = port or self.port
        if scheme == "https":
            conn = http.client.HTTPSConnection(host, port, timeout=self.timeout)
        else:
            conn = http.client.HTTPConnection(host, port, timeout=self.timeout)
        try:
            conn.request(
                "POST", path,
                body=envelope(body, security).encode(),
                headers={"Content-Type": "application/soap+xml; charset=utf-8"},
            )
            resp = conn.getresponse()
            return resp.status, resp.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def call(self, service: str, body: str):
        url = self.service_urls.get(service)
        if url:
            parts = urlsplit(url)  # IPv6-aware (bracketed hosts)
            scheme = parts.scheme
            host = parts.hostname
            port = parts.port or (443 if scheme == "https" else 80)
            target = parts.path or "/"
            if parts.query:
                target += "?" + parts.query  # keep query parameters of advertised XAddrs
            status, text = self.post(target, body, host=host, port=port, scheme=scheme)
        else:
            status, text = self.post("%s/%s_service" % (self.base, service), body)
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            root = None
        return status, text, root

    def _target_hosts(self) -> set:
        hosts = {self.host.lower()}
        try:
            hosts.add(socket.gethostbyname(self.host).lower())
        except OSError:
            pass
        return hosts

    def _identifies_target(self, addr, xaddrs) -> bool:
        """A ProbeMatches counts only if it comes from or advertises the target."""
        hosts = self._target_hosts()
        if addr[0].lower() in hosts:
            return True
        for xaddr in xaddrs:
            parts = urlsplit((xaddr or "").strip())
            if parts.scheme in ("http", "https") and parts.hostname \
                    and parts.hostname.lower() in hosts \
                    and (parts.port is None or parts.port == self.port):
                return True
        return False

    def discovery_probe(self, timeout: float):
        # WS-Discovery 5.2: the Probe carries WS-Addressing headers (Action,
        # MessageID, To = the multicast discovery destination)
        probe = (
            '<s:Envelope xmlns:s="%s" xmlns:d="%s" xmlns:dn="%s" '
            'xmlns:wsa="%s"><s:Header>'
            "<wsa:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</wsa:Action>"
            "<wsa:MessageID>urn:uuid:%s</wsa:MessageID>"
            "<wsa:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</wsa:To>"
            '</s:Header><s:Body><d:Probe>'
            "<d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></s:Body></s:Envelope>"
            % (SOAP, DISCOVERY, DN, WSA, uuid.uuid4())
        )
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(timeout)
        try:
            sock.sendto(probe.encode(), ("239.255.255.250", 3702))
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                try:
                    data, addr = sock.recvfrom(65535)
                except socket.timeout:
                    break
                try:
                    root = ET.fromstring(data.decode("utf-8", "replace"))
                except ET.ParseError:
                    continue
                if not find_all(root, "ProbeMatches"):
                    continue
                xaddrs = [el.text or "" for el in find_all(root, "XAddrs")]
                if self._identifies_target(addr, xaddrs):
                    return True, xaddrs
                # an unrelated camera answered; keep waiting for the target
            return False, []
        finally:
            sock.close()


def parse_xml(text: str):
    """Parse XML once, returning (root, scopes) with per-element in-scope
    prefix -> namespace URI maps keyed by id(element).

    Namespace declarations are scoped to the element that carries them, so a
    document-level map would misresolve e.g. a default namespace redeclared on a
    nested element.
    """
    scopes = {}
    stack = [{}]
    pending = []
    root = None
    try:
        for event, obj in ET.iterparse(io.StringIO(text), events=("start", "start-ns", "end")):
            if event == "start-ns":
                pending.append(obj)
            elif event == "start":
                ns = dict(stack[-1])
                for prefix, uri in pending:
                    ns[prefix] = uri
                pending = []
                stack.append(ns)
                scopes[id(obj)] = ns
                if root is None:
                    root = obj
            else:
                stack.pop()
    except ET.ParseError:
        return None, {}
    return root, scopes


def resolve_qname(value: str, prefixes: dict):
    """Resolve a QName string like 'ter:InvalidArgVal' to (namespace URI, local name).

    An unprefixed name is bound to the default namespace (prefix "" in the map),
    which may be empty.
    """
    prefix, _, local = value.rpartition(":")
    return prefixes.get(prefix, ""), (local or value)


def fault_subcodes(text: str) -> list:
    """Local names of ONVIF fault subcode values, whatever prefix the endpoint uses.

    Only `Value` elements inside `Subcode` are considered (SOAP 1.2 structure); each
    QName (e.g. `ter:InvalidArgVal` or a default-namespaced `InvalidArgVal`) is
    resolved against the namespace declarations in scope at that element, and the
    namespace must be exactly http://www.onvif.org/ver10/error.
    """
    root, scopes = parse_xml(text)
    if root is None:
        return []
    out = []
    for sub in find_all(root, "Subcode"):
        for child in list(sub):  # direct children only: nested Subcodes have their own Value
            if localname(child.tag) == "Value":
                uri, local = resolve_qname((child.text or "").strip(), scopes.get(id(child), {}))
                if uri == ONVIF_ERROR_NS:
                    out.append(local)
    return out


def fault_code(text: str):
    """Primary SOAP fault code as (namespace URI, local name), e.g. (SOAP, 'Sender')."""
    root, scopes = parse_xml(text)
    if root is None:
        return None
    for code in find_all(root, "Code"):
        for child in list(code):
            if localname(child.tag) == "Value":
                return resolve_qname((child.text or "").strip(), scopes.get(id(child), {}))
    return None


def main() -> int:  # noqa: C901
    parser = argparse.ArgumentParser(description="ONVIF PTZ conformance smoke test")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=80)
    parser.add_argument("--base", default="/onvif", help="service path prefix")
    parser.add_argument("--profile", default="Profile_1")
    parser.add_argument("--user", default="", help="WS-Security user (adds UsernameToken)")
    parser.add_argument("--password", default="")
    parser.add_argument("--discovery", action="store_true", help="also send a WS-Discovery probe")
    parser.add_argument("--timeout", type=float, default=5.0)
    args = parser.parse_args()

    client = OnvifClient(args.host, args.port, args.base, args.user, args.password, args.timeout)
    profile = args.profile          # raw value: compared against decoded response values
    profile_body = escape(profile)  # escaped value: interpolated into SOAP request bodies
    results = []

    def check(name, ok, detail=""):
        results.append((ok, name, detail))
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, (" — " + detail) if detail else ""))

    def response_name(root):
        bodies = find_all(root, "Body") if root is not None else []
        if bodies:
            for child in list(bodies[0]):
                return localname(child.tag)
        return ""

    # --- Device service -----------------------------------------------------
    status, text, root = client.call("device", "<tds:GetDeviceInformation/>")
    check("GetDeviceInformation", status == 200 and root is not None
          and response_name(root) == "GetDeviceInformationResponse",
          "HTTP %s" % status)

    status, text, root = client.call(
        "device", "<tds:GetCapabilities><tds:Category>All</tds:Category></tds:GetCapabilities>")
    # services are identified by the capability elements (Device/Media/PTZ), each
    # with an XAddr; the URL path spelling is not mandated by the spec
    services = {}
    for caps in find_all(root, "Capabilities") if root is not None else []:
        for cap in list(caps):
            xaddr = find_all(cap, "XAddr")
            if xaddr and (xaddr[0].text or "").strip().startswith("http"):
                services[localname(cap.tag)] = xaddr[0].text.strip()
    check("GetCapabilities advertises Device/Media/PTZ capabilities with XAddrs",
          status == 200 and all(s in services for s in ("Device", "Media", "PTZ")),
          "HTTP %s, capabilities %s" % (status, services))
    # subsequent service calls go to the advertised XAddr paths, not hard-coded ones
    for capability, xaddr in services.items():
        client.remember_service(capability, xaddr)

    status, text, root = client.call(
        "device", "<tds:GetServices><tds:IncludeCapability>true</tds:IncludeCapability></tds:GetServices>")
    ptz_xaddr = None
    for svc in find_all(root, "Service") if root is not None else []:
        ns = find_all(svc, "Namespace")
        xa = find_all(svc, "XAddr")
        if ns and xa and (ns[0].text or "").strip() == TPTZ \
                and (xa[0].text or "").strip().startswith("http"):
            ptz_xaddr = xa[0].text.strip()
    check("GetServices lists the PTZ service (Namespace + XAddr)",
          status == 200 and ptz_xaddr is not None,
          "HTTP %s, PTZ XAddr %s" % (status, ptz_xaddr))

    # --- Media service ------------------------------------------------------
    status, text, root = client.call("media", "<trt:GetProfiles/>")
    profiles = find_all(root, "Profiles") if root is not None else []
    tokens = [el.get("token") or "" for el in profiles]
    # the selected profile itself must carry the PTZ configuration, not just any
    # profile in the response
    selected = next((p for p in profiles if (p.get("token") or "") == profile), None)
    check("GetProfiles returns the selected profile with its own PTZ configuration",
          status == 200 and selected is not None
          and len(find_all(selected, "PTZConfiguration")) > 0,
          "HTTP %s, tokens %s" % (status, tokens))

    # --- PTZ service --------------------------------------------------------
    status, text, root = client.call(
        "ptz", "<tptz:GetStatus><tptz:ProfileToken>%s</tptz:ProfileToken></tptz:GetStatus>" % profile_body)
    # PanTilt/Zoom must be inside PTZStatus/Position — a MoveStatus/Zoom text
    # element must not satisfy the position check
    ok, detail = False, "HTTP %s" % status
    if status == 200 and root is not None:
        for ptz_status in find_all(root, "PTZStatus"):
            pos = next((c for c in list(ptz_status) if localname(c.tag) == "Position"), None)
            if pos is None:
                continue
            pantilt = next((c for c in list(pos) if localname(c.tag) == "PanTilt"), None)
            zoom = next((c for c in list(pos) if localname(c.tag) == "Zoom"), None)
            if pantilt is not None and "x" in pantilt.attrib and "y" in pantilt.attrib \
                    and zoom is not None and "x" in zoom.attrib:
                ok = True
                detail = "HTTP %s, Position PanTilt x=%s y=%s, Zoom x=%s" % (
                    status, pantilt.attrib.get("x"), pantilt.attrib.get("y"),
                    zoom.attrib.get("x"))
    check("GetStatus reports Position PanTilt(x,y)/Zoom(x) inside PTZStatus", ok, detail)

    move = (
        "<tptz:ContinuousMove><tptz:ProfileToken>%s</tptz:ProfileToken><tptz:Velocity>"
        '<tt:PanTilt x="0.1" y="0.0" space="%s"/><tt:Zoom x="0.0"/></tptz:Velocity>'
        "<tptz:Timeout>PT1S</tptz:Timeout></tptz:ContinuousMove>" % (profile_body, PT_VELOCITY_SPACE)
    )
    status, text, root = client.call("ptz", move)
    check("ContinuousMove accepted", status == 200 and root is not None
          and response_name(root) == "ContinuousMoveResponse", "HTTP %s" % status)

    stop = ("<tptz:Stop><tptz:ProfileToken>%s</tptz:ProfileToken>"
            "<tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>true</tptz:Zoom></tptz:Stop>" % profile_body)
    status, text, root = client.call("ptz", stop)
    check("Stop accepted", status == 200 and root is not None
          and response_name(root) == "StopResponse", "HTTP %s" % status)

    # pick a free preset slot so existing presets on the camera are preserved;
    # only the newly created preset is removed again. The inventory request must
    # succeed first — on error/fault/malformed XML no slot is picked and all
    # preset mutations are skipped, so nothing existing can be overwritten.
    status, text, root = client.call(
        "ptz", "<tptz:GetPresets><tptz:ProfileToken>%s</tptz:ProfileToken></tptz:GetPresets>" % profile_body)
    inventory_ok = (status == 200 and root is not None
                    and response_name(root) == "GetPresetsResponse"
                    and not find_all(root, "Fault"))
    used = {el.get("token") or "" for el in find_all(root, "Preset")} if inventory_ok else set()
    preset_token = None
    if inventory_ok:
        preset_token = next((str(n) for n in range(PRESET_COUNT) if str(n) not in used), None)
    check("GetPresets inventory ok, picked a free preset slot (existing presets kept)",
          inventory_ok and preset_token is not None,
          "HTTP %s, preset %s, existing %s" % (status, preset_token, sorted(used)))

    if preset_token is not None:
        # PTZ spec 5.4.1: omit PresetToken when creating a preset so the camera
        # allocates a free token itself; use the token from SetPresetResponse
        # (fallback: the free slot picked from the inventory)
        status, text, root = client.call(
            "ptz",
            "<tptz:SetPreset><tptz:ProfileToken>%s</tptz:ProfileToken>"
            "<tptz:PresetName>conformance</tptz:PresetName></tptz:SetPreset>" % profile_body)
        resp_tokens = [el.text.strip() for el in find_all(root, "PresetToken") if el.text] \
            if root is not None else []
        if resp_tokens:
            preset_token = resp_tokens[0]
        # raw token for response comparisons, escaped form for request bodies
        preset_token_body = escape(preset_token)
        check("SetPreset accepted (camera-allocated token %s)" % preset_token,
              status == 200 and root is not None
              and response_name(root) == "SetPresetResponse", "HTTP %s" % status)

        status, text, root = client.call(
            "ptz", "<tptz:GetPresets><tptz:ProfileToken>%s</tptz:ProfileToken></tptz:GetPresets>" % profile_body)
        preset_tokens = [el.get("token") or "" for el in find_all(root, "Preset")] if root is not None else []
        check("GetPresets lists the new preset %s" % preset_token,
              status == 200 and preset_token in preset_tokens,
              "HTTP %s, tokens %s" % (status, preset_tokens))

        status, text, root = client.call(
            "ptz",
            "<tptz:GotoPreset><tptz:ProfileToken>%s</tptz:ProfileToken>"
            "<tptz:PresetToken>%s</tptz:PresetToken></tptz:GotoPreset>" % (profile_body, preset_token_body))
        check("GotoPreset %s accepted" % preset_token, status == 200 and root is not None
              and response_name(root) == "GotoPresetResponse", "HTTP %s" % status)

        status, text, root = client.call(
            "ptz",
            "<tptz:RemovePreset><tptz:ProfileToken>%s</tptz:ProfileToken>"
            "<tptz:PresetToken>%s</tptz:PresetToken></tptz:RemovePreset>" % (profile_body, preset_token_body))
        check("RemovePreset %s accepted (only the new preset)" % preset_token,
              status == 200 and root is not None
              and response_name(root) == "RemovePresetResponse", "HTTP %s" % status)

    bad_move = (
        "<tptz:AbsoluteMove><tptz:ProfileToken>%s</tptz:ProfileToken><tptz:Position>"
        '<tt:PanTilt x="5.0" y="0.0" space="%s"/>'
        '<tt:Zoom x="0.0" space="%s"/></tptz:Position></tptz:AbsoluteMove>'
        % (profile_body, PT_POSITION_SPACE, ZOOM_POSITION_SPACE)
    )
    status, text, root = client.call("ptz", bad_move)
    subcodes = fault_subcodes(text)
    code = fault_code(text)
    check("out-of-range AbsoluteMove faults env:Sender/ter:InvalidArgVal",
          root is not None and len(find_all(root, "Fault")) > 0
          and code == (SOAP, "Sender") and "InvalidArgVal" in subcodes,
          "HTTP %s, code %s, subcodes %s" % (status, code, subcodes))

    if args.discovery:
        ok, xaddrs = client.discovery_probe(args.timeout)
        check("WS-Discovery Probe answered by the target with ProbeMatches + XAddrs",
              ok and len(xaddrs) > 0, "XAddrs %s" % xaddrs)

    failed = [r for r in results if not r[0]]
    print("\n%d/%d checks passed" % (len(results) - len(failed), len(results)))
    for _ok, name, detail in failed:
        print("  FAILED %s: %s" % (name, detail))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
