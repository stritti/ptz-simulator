# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""SOAP requests and fault checks shared by the ONVIF tests."""

import base64
import hashlib
import xml.etree.ElementTree as ET

from ptzsim.onvif import find, text_of

SOAP = ('<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:tptz="http://www.onvif.org/ver20/ptz/wsdl" xmlns:trt="http://www.onvif.org/ver10/media/wsdl" '
        'xmlns:tds="http://www.onvif.org/ver10/device/wsdl" xmlns:tt="http://www.onvif.org/ver10/schema">'
        '<s:Header>{header}</s:Header><s:Body>{body}</s:Body></s:Envelope>')


def call(onvif, body, header=""):
    status, xml = onvif.handle(SOAP.format(header=header, body=body).encode(), "127.0.0.1:8080")
    return status, ET.fromstring(xml)


def username_token(user, password, nonce=b"0123456789abcdef", created="2026-10-18T10:00:00Z"):
    digest = base64.b64encode(hashlib.sha1(nonce + created.encode() + password.encode()).digest()).decode()
    return ('<wsse:Security xmlns:wsse="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd" '
            'xmlns:wsu="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">'
            f'<wsse:UsernameToken><wsse:Username>{user}</wsse:Username>'
            '<wsse:Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">'
            f'{digest}</wsse:Password><wsse:Nonce>{base64.b64encode(nonce).decode()}</wsse:Nonce>'
            f'<wsu:Created>{created}</wsu:Created></wsse:UsernameToken></wsse:Security>')


def subcodes(root):
    """The fault subcode chain, e.g. ["ter:InvalidArgVal", "ter:NoProfile"]."""
    chain, elem = [], find(root, "Code")
    while True:
        elem = next((e for e in elem if e.tag.endswith("}Subcode")), None) if elem is not None else None
        if elem is None:
            return chain
        chain.append(text_of(elem, "Value"))


def status_position(onvif):
    _, root = call(onvif, "<tptz:GetStatus><tptz:ProfileToken>Profile_1</tptz:ProfileToken></tptz:GetStatus>")
    pt, zoom = find(root, "Position", "PanTilt"), find(root, "Position", "Zoom")
    return float(pt.get("x")), float(pt.get("y")), float(zoom.get("x"))


PROBE = ('<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
         'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
         'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
         'xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><e:Header>'
         '<w:MessageID>uuid:probe-1</w:MessageID>'
         '<w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header>'
         '<e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>')
