# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""A minimal VISCA client: ``ptzsim send`` and a helper for tests against a camera."""

from __future__ import annotations

import socket
from typing import List

from .transports import SONY_HEADER, SONY_VISCA_COMMAND, SONY_VISCA_INQUIRY


def send_packets(packets: List[bytes], host: str, port: int, proto: str, timeout: float) -> List[bytes]:
    """Send packets to a camera and return all replies received.

    ``proto`` is ``sony`` (VISCA over IP, UDP), ``udp`` or ``tcp`` (raw VISCA).
    """
    replies: List[bytes] = []
    if proto == "tcp":
        with socket.create_connection((host, port), timeout=timeout) as sock:
            for packet in packets:
                try:
                    sock.sendall(packet)
                except ConnectionError:  # camera hung up (e.g. --disconnect-after)
                    break
                replies += collect_replies(sock, datagram=False, sony=False)
        return replies

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        for seq, packet in enumerate(packets, start=1):
            if proto == "sony":
                kind = SONY_VISCA_INQUIRY if len(packet) > 1 and packet[1] == 0x09 else SONY_VISCA_COMMAND
                packet = SONY_HEADER.pack(kind, len(packet), seq) + packet
            sock.sendto(packet, (host, port))
            replies += collect_replies(sock, datagram=True, sony=proto == "sony")
    return replies


def collect_replies(sock: socket.socket, datagram: bool, sony: bool) -> List[bytes]:
    """Collect replies until the socket timeout or a final reply (completion, inquiry answer, error)."""
    replies: List[bytes] = []
    buffer = bytearray()
    while True:
        try:
            data = sock.recvfrom(1024)[0] if datagram else sock.recv(1024)
        except socket.timeout:
            break
        except ConnectionError:  # reset by the peer: same as EOF here
            break
        if not data:
            break
        if sony:
            data = data[SONY_HEADER.size:]
        if datagram:
            replies.append(data)
        else:
            buffer.extend(data)
            while 0xFF in buffer:
                end = buffer.index(0xFF)
                replies.append(bytes(buffer[: end + 1]))
                del buffer[: end + 1]
        if replies and is_final(replies[-1]):
            break
    return replies


def is_final(reply: bytes) -> bool:
    """Completion, inquiry answer or error ends a request; an ACK (y0 4z) does not."""
    return len(reply) >= 2 and reply[1] & 0xF0 in (0x50, 0x60) or reply[:1] == b"\x88"
