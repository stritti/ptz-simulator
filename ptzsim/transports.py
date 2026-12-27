# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""Network / serial transports carrying VISCA to the simulated camera."""

from __future__ import annotations

import asyncio
import logging
import os
import struct
import time
from typing import Any, Callable, Dict, List, Optional, Protocol, Set, Tuple

from .visca import ViscaCamera, hexdump, split_packets

log = logging.getLogger("ptzsim")

Send = Callable[[bytes], None]


class PacketHandler(Protocol):
    """Anything that answers protocol packets: the VISCA :class:`Simulator`, a Pelco-D camera, ..."""

    def process(self, packet: bytes, send: Send) -> None: ...

# Upper bound for per-peer sender closures kept while fault injection needs them.
MAX_CACHED_SENDERS = 1024

# Sony VISCA over IP payload types.
SONY_VISCA_COMMAND = 0x0100
SONY_VISCA_INQUIRY = 0x0110
SONY_VISCA_REPLY = 0x0111
SONY_VISCA_DEVICE_SETTING = 0x0120
SONY_CONTROL_COMMAND = 0x0200
SONY_CONTROL_REPLY = 0x0201
SONY_HEADER = struct.Struct(">HHI")
# Control reply "ERROR": abnormality in the sequence number / in the message type.
ERROR_SEQUENCE = b"\x0f\x01"
ERROR_MESSAGE_TYPE = b"\x0f\x02"


def feed(handler: PacketHandler, buffer: bytearray, data: bytes, send: Send, split=split_packets,
         on_packet: Optional[Callable[[bytes], None]] = None) -> None:
    """Append received bytes to ``buffer``, split them into packets and process each.

    ``on_packet`` sees every packet first (used to log it to --capture).
    """
    buffer.extend(data)
    for packet in split(buffer):
        if on_packet is not None:
            on_packet(packet)
        handler.process(packet, send)


def wrap_send(transport: str, peer: Optional[str], send: Send, faults=None, capture=None,
              on_disconnect: Optional[Callable[[], None]] = None) -> Send:
    """Wrap a per-connection ``send`` with capture (``tx`` entries) and fault injection.

    Returns ``send`` unchanged when neither is enabled. Every transport, whatever
    protocol it carries, sends its replies through this.
    """
    if capture is not None:
        def send(data: bytes, _raw: Send = send, _cap: Any = capture,
                 _label: str = transport, _peer: Optional[str] = peer) -> None:
            _cap.log("tx", _label, _peer, data)
            _raw(data)
    if faults is not None:
        send = faults.wrap(transport, peer, send, on_disconnect)
    return send


class Simulator:
    """Runs the camera physics and routes replies back to the senders."""

    def __init__(self, camera: ViscaCamera, tick_interval: float = 0.02,
                 faults=None, capture=None):
        self.camera = camera
        self.tick_interval = tick_interval
        # Fault injection (--latency/--loss/...) and traffic capture (--capture), if enabled.
        self.faults = faults
        self.capture = capture
        # Completions waiting for motion: (sender, reply, socket).
        self._pending: List[Tuple[Send, bytes, Optional[int]]] = []
        self.clients = 0

    def wrap_out(self, transport: str, peer: Optional[str], send: Send,
                 on_disconnect: Optional[Callable[[], None]] = None) -> Send:
        """:func:`wrap_send` with this simulator's fault injector and capture.

        Transports call this once per connection and pass the result to :meth:`process`.
        """
        return wrap_send(transport, peer, send, self.faults, self.capture, on_disconnect)

    def capture_rx(self, transport: str, peer: Optional[str], data: bytes,
                   note: Optional[str] = None, replay: bool = True) -> None:
        """Log a received packet when a --capture file is active.

        ``replay=False`` marks wire traffic that must not be replayed (e.g. Sony
        control commands or duplicate sequence numbers).
        """
        if self.capture is not None:
            self.capture.log("rx", transport, peer, data, note=note, replay=replay)

    def process(self, packet: bytes, send: Send) -> None:
        log.debug("rx %s", hexdump(packet))
        self._flush()  # completions that are due go out before the next reply
        for reply in self.camera.handle(packet):
            if reply.clear_buffers:
                self._pending = []
            if reply.cancel_socket is not None:
                self._pending = [p for p in self._pending if p[2] != reply.cancel_socket]
            if reply.after_motion:
                self._pending.append((send, reply.data, reply.socket))
            else:
                self._send(send, reply.data)

    def _send(self, send: Send, data: bytes) -> None:
        log.debug("tx %s", hexdump(data))
        try:
            send(data)
        except (OSError, RuntimeError) as err:  # client went away
            log.debug("send failed: %s", err)

    def _flush(self) -> None:
        """Send every completion whose axes have stopped moving."""
        done = self.camera.socket_done
        due = [p for p in self._pending if done(p[2])]
        if due:
            self._pending = [p for p in self._pending if not done(p[2])]
            for send, data, _ in due:
                self._send(send, data)

    def step(self, dt: float) -> None:
        self.camera.state.tick(dt)
        self._flush()

    async def run(self) -> None:
        last = time.monotonic()
        while True:
            await asyncio.sleep(self.tick_interval)
            now = time.monotonic()
            self.step(now - last)
            last = now


# ---------------------------------------------------------------- raw TCP
async def serve_tcp(sim: Simulator, host: str, port: int) -> asyncio.AbstractServer:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        peer_name = f"{peer[0]}:{peer[1]}"
        log.info("TCP client connected: %s", peer)
        sim.clients += 1
        send = sim.wrap_out("VISCA/TCP", peer_name, writer.write, on_disconnect=writer.close)
        buffer = bytearray()
        try:
            while data := await reader.read(1024):
                feed(sim, buffer, data, send,
                     on_packet=lambda packet: sim.capture_rx("VISCA/TCP", peer_name, packet))
        except ConnectionError:
            pass
        finally:
            sim.clients -= 1
            log.info("TCP client disconnected: %s", peer)
            if sim.faults is not None:
                # a half-closing client still gets this connection's delayed replies
                await sim.faults.wait_link("VISCA/TCP", peer_name)
                sim.faults.release("VISCA/TCP", peer_name)  # a reconnect gets a fresh allowance
            writer.close()

    return await asyncio.start_server(handle, host, port)


# ---------------------------------------------------------------- raw UDP
class UdpProtocol(asyncio.DatagramProtocol):
    """Base of the UDP transports: one wrapped sender per peer address.

    With fault injection off the sender is built per datagram (no per-peer state
    is kept); with it on, senders are cached per peer so --disconnect-after counts
    per peer, and peers "disconnected" by it are ignored from then on.
    """

    #: Transport label for capture and fault injection (set by the subclass).
    transport_label = ""

    def __init__(self, sim: Simulator):
        self.sim = sim
        self.transport: Optional[asyncio.DatagramTransport] = None
        # One wrapped sender per controller, so --disconnect-after counts per peer.
        self._sends: Dict[Any, Send] = {}
        self._ignored: Set[Any] = set()  # peers "disconnected" by --disconnect-after

    def connection_made(self, transport) -> None:
        self.transport = transport

    @staticmethod
    def _peer(addr) -> str:
        return f"{addr[0]}:{addr[1]}"

    def _send_for(self, addr) -> Send:
        peer = self._peer(addr)
        # set in connection_made, before the first datagram arrives
        raw = lambda reply, a=addr: self.transport.sendto(reply, a)  # type: ignore[union-attr]
        if self.sim.faults is None:
            # no per-peer state needed: do not retain a sender per client socket
            return self.sim.wrap_out(self.transport_label, peer, raw)
        if addr not in self._sends:
            if len(self._sends) >= MAX_CACHED_SENDERS:
                self._sends.pop(next(iter(self._sends)))  # evict the oldest peer

            def ignore_peer(a=addr) -> None:
                self._ignored.add(a)

            self._sends[addr] = self.sim.wrap_out(self.transport_label, peer, raw, on_disconnect=ignore_peer)
        return self._sends[addr]


class RawUdpProtocol(UdpProtocol):
    transport_label = "VISCA/UDP"

    def datagram_received(self, data: bytes, addr) -> None:
        if addr in self._ignored:
            return
        peer = self._peer(addr)
        feed(self.sim, bytearray(), data, self._send_for(addr),
             on_packet=lambda packet: self.sim.capture_rx(self.transport_label, peer, packet))


# ------------------------------------------------------- Sony VISCA over IP
class SonyViscaIpProtocol(UdpProtocol):
    """Sony "VISCA over IP": 8-byte header (type, length, sequence) + VISCA."""

    transport_label = "Sony VISCA/IP"

    def __init__(self, sim: Simulator):
        super().__init__(sim)
        # Last sequence number per controller; a repeat is not executed again.
        self._last_sequence: Dict[Any, int] = {}

    def _reply(self, addr, payload_type: int, sequence: int, payload: bytes) -> None:
        header = SONY_HEADER.pack(payload_type, len(payload), sequence)
        self._send_for(addr)(header + payload)

    def _control_error(self, addr, sequence: int, error: bytes, reason: str) -> None:
        """Answer with control reply ERROR (no ACK, no completion follow) and log it,
        so a client that ignores the control reply shows up in the command log."""
        self.sim.camera.record("VISCA-IP", f"control error {hexdump(error)}: {reason}", ok=False)
        self._reply(addr, SONY_CONTROL_REPLY, sequence, error)

    def datagram_received(self, data: bytes, addr) -> None:
        if addr in self._ignored:
            return
        peer = self._peer(addr)
        if len(data) < SONY_HEADER.size:
            log.warning("short Sony VISCA-IP datagram from %s: %s", addr, hexdump(data))
            self.sim.capture_rx("Sony VISCA/IP", peer, data, note="short datagram", replay=False)
            return
        payload_type, length, sequence = SONY_HEADER.unpack_from(data)
        payload = data[SONY_HEADER.size:]
        if length == 0 or length != len(payload):
            # The length field must give the real payload size (Sony "VISCA over IP").
            self.sim.capture_rx("Sony VISCA/IP", peer, data, note="payload length mismatch", replay=False)
            self._control_error(addr, sequence, ERROR_MESSAGE_TYPE,
                                f"payload length field {length} but {len(payload)} payload bytes")
            return

        if payload_type == SONY_CONTROL_COMMAND:
            # 0x01 = RESET of the sequence number; answer with an ACK.
            log.info("Sony VISCA-IP control command %s from %s", hexdump(payload), addr)
            self.sim.capture_rx("Sony VISCA/IP", peer, data, note="control command", replay=False)
            if payload[:1] == b"\x01":
                self._last_sequence.pop(addr, None)
            self._reply(addr, SONY_CONTROL_REPLY, sequence, b"\x01")
            return
        if payload_type not in (SONY_VISCA_COMMAND, SONY_VISCA_INQUIRY, SONY_VISCA_DEVICE_SETTING):
            log.warning("unknown Sony VISCA-IP payload type %04X from %s", payload_type, addr)
            self.sim.capture_rx("Sony VISCA/IP", peer, data, note="unknown payload type", replay=False)
            self._control_error(addr, sequence, ERROR_MESSAGE_TYPE,
                                f"unknown payload type {payload_type:04X}")
            return
        # The message type must match the VISCA packet: 8x 01 .. command, 8x 09 .. inquiry.
        kind = payload[1:2]
        if (payload_type == SONY_VISCA_COMMAND and kind == b"\x09") or (
                payload_type == SONY_VISCA_INQUIRY and kind != b"\x09"):
            self.sim.capture_rx("Sony VISCA/IP", peer, data, note="message type mismatch", replay=False)
            self._control_error(addr, sequence, ERROR_MESSAGE_TYPE,
                                f"payload type {payload_type:04X} does not match {hexdump(payload)}")
            return
        # A retransmission with the same sequence number is not executed again.
        if self._last_sequence.get(addr) == sequence:
            self.sim.capture_rx("Sony VISCA/IP", peer, data, note=f"duplicate sequence {sequence}",
                                replay=False)
            self._control_error(addr, sequence, ERROR_SEQUENCE,
                                f"repeated sequence number {sequence}, not executed")
            return
        self._last_sequence[addr] = sequence

        errors = []

        def send(reply: bytes, a=addr, seq=sequence) -> None:
            # "Command canceled" (6z 04) reports a cancel that was performed.
            if reply[1] & 0xF0 == 0x60 and reply[2] != 0x04:
                errors.append(reply)
            self._reply(a, SONY_VISCA_REPLY, seq, bytes([0x90]) + reply[1:])

        buffer = bytearray(payload)
        for packet in split_packets(buffer):
            # Over IP the camera address is fixed to 1 and the controller to 0:
            # any address is accepted and every reply comes from 90.
            if packet[0] & 0xF0 == 0x80 and packet[0] != 0x88:
                packet = bytes([0x80 | self.sim.camera.address]) + packet[1:]
            self.sim.capture_rx("Sony VISCA/IP", peer, packet)
            self.sim.process(packet, send)
        # Sony "Delivery confirmation": a message that was answered with an error was
        # not performed, so a retransmission with the same number is executed again.
        if errors:
            self._last_sequence.pop(addr, None)


async def serve_udp(sim: Simulator, host: str, port: int, sony: bool):
    loop = asyncio.get_running_loop()
    factory = (lambda: SonyViscaIpProtocol(sim)) if sony else (lambda: RawUdpProtocol(sim))
    transport, _ = await loop.create_datagram_endpoint(factory, local_addr=(host, port))
    return transport


# ------------------------------------------------------------ serial (pty)
class PtyPort:
    """A pseudo terminal that behaves like the camera's RS-232/RS-422 port.

    ``sim`` answers the packets (the VISCA :class:`Simulator` or e.g. a
    :class:`~ptzsim.pelco.PelcoCamera`); ``split`` cuts the byte stream into
    packets (VISCA terminator or fixed-length frames). ``label`` names the
    transport for ``faults`` (--latency/--loss/...) and ``capture`` (--capture);
    ``replay=False`` marks the captured requests as not replayable by --script.
    Without ``faults``/``capture`` a :class:`Simulator`'s own are used.
    """

    def __init__(self, sim: PacketHandler, link: Optional[str] = None, split=split_packets,
                 label: str = "VISCA/serial", faults=None, capture=None, replay: bool = True):
        import termios
        import tty

        master, slave = os.openpty()
        tty.setraw(slave)
        attrs = termios.tcgetattr(slave)
        attrs[3] &= ~termios.ECHO
        termios.tcsetattr(slave, termios.TCSANOW, attrs)
        os.set_blocking(master, False)
        # The slave fd stays open so the pty survives client reconnects.
        self.master, self.slave = master, slave
        self.path = os.ttyname(slave)
        self.link = link
        if link:
            if os.path.islink(link):
                os.unlink(link)
            os.symlink(self.path, link)
            self.path = link
        self.sim = sim
        self.split = split
        self._buffer = bytearray()
        self._loop = asyncio.get_running_loop()
        def write(reply: bytes) -> None:
            os.write(self.master, reply)

        if isinstance(sim, Simulator):
            faults = sim.faults if faults is None else faults
            capture = sim.capture if capture is None else capture
        self.label = label
        self.capture = capture
        self.replay = replay

        # --disconnect-after closes the endpoint shortly after the allowed replies
        # went out (closing the master at once would discard them from the queue),
        # so the client reads the replies and then sees EOF like on a pulled cable
        def hangup() -> None:
            self._loop.call_later(0.1, self.close)
        self._send: Send = wrap_send(label, None, write, faults, capture, on_disconnect=hangup)
        self._loop.add_reader(master, self._readable)

    def _capture_rx(self, packet: bytes) -> None:
        if self.capture is not None:
            self.capture.log("rx", self.label, None, packet, replay=self.replay)

    def _readable(self) -> None:
        try:
            data = os.read(self.master, 1024)
        except (BlockingIOError, OSError):
            return
        feed(self.sim, self._buffer, data, self._send, split=self.split, on_packet=self._capture_rx)

    def close(self) -> None:
        """Stop reading, close both ends and remove the symlink."""
        if self.master < 0:
            return
        if not self._loop.is_closed():
            self._loop.remove_reader(self.master)
        for fd in (self.master, self.slave):
            os.close(fd)
        self.master = self.slave = -1
        if self.link and os.path.islink(self.link):
            os.unlink(self.link)


def serve_pty(sim, link: Optional[str] = None, split=split_packets) -> str:
    """Open a pseudo terminal that behaves like the camera's RS-232/RS-422 port.

    Returns the path of the slave device a client can open like a serial port.
    Use :class:`PtyPort` directly to close it again.
    """
    return PtyPort(sim, link, split).path
