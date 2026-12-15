# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""The simulated camera that every control protocol drives.

:class:`SimulatedCamera` holds what all protocols share: the camera model
(:class:`~ptzsim.state.CameraState`), the command log shown on the dashboard and
read by :mod:`ptzsim.testing`, and the ``--instant`` switch. The protocol
adapters (:class:`~ptzsim.visca.ViscaCamera`, :class:`~ptzsim.pelco.PelcoCamera`,
:class:`~ptzsim.onvif.OnvifCamera`, NDI, the keyboard UI) each get the same
instance; none of them depends on another protocol.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Optional

from .state import CameraState


def call_later_if_running(delay: float, callback: Callable[..., Any], *args: Any) -> Optional[asyncio.TimerHandle]:
    """Schedule ``callback(*args)`` on the running event loop after ``delay`` seconds.

    Returns None without a running loop (unit tests that call a protocol handler
    directly): nothing could fire later anyway.
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    return loop.call_later(delay, callback, *args)

LOG_SIZE = 200  # entries kept in the command log and in the error log


def hexdump(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data)


@dataclass
class LogEntry:
    raw: bytes
    description: str
    ok: bool
    # Shown instead of the hex dump for non-VISCA protocols (e.g. "ONVIF").
    label: str = ""
    # Wall-clock time the command arrived, for the command log.
    time: float = field(default_factory=time.time)

    @property
    def source(self) -> str:
        return self.label or hexdump(self.raw)


class SimulatedCamera:
    """One simulated camera: its state, its command log and its timing mode."""

    def __init__(self, state: Optional[CameraState] = None, instant: bool = False, address: int = 1):
        self.state = state or CameraState()
        # True: moves jump to their target at once (--instant, tests).
        self.instant = instant
        # Device address shown on the dashboard; the VISCA address (--address,
        # changed by the VISCA "address set" broadcast).
        self.address = address
        self.log: Deque[LogEntry] = deque(maxlen=LOG_SIZE)
        # Rejected commands only, so later successful traffic cannot push them out
        # of the bounded command log (read by ptzsim.testing.rejected).
        self.errors: Deque[LogEntry] = deque(maxlen=LOG_SIZE)
        self.command_count = 0

    def record(self, label: str, description: str, ok: bool = True) -> None:
        """Count and log a command; ``label`` names the protocol (e.g. "ONVIF")."""
        self.command_count += 1
        self.append(LogEntry(b"", description, ok, label))

    def append(self, entry: LogEntry) -> None:
        """Add an entry to the command log (and to the error log if it failed)."""
        self.log.append(entry)
        if not entry.ok:
            self.errors.append(entry)
