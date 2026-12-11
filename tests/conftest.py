# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""Fixtures shared by several test modules."""

import pytest

from ptzsim.camera import SimulatedCamera
from ptzsim.onvif import OnvifCamera


@pytest.fixture
def onvif():
    """An ONVIF camera whose moves finish at once."""
    return OnvifCamera(SimulatedCamera(instant=True))
