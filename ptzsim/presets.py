# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""Preset file (``--preset-file``): presets that survive a simulator restart.

The camera model (:class:`ptzsim.state.CameraState`) only knows that it has a
store to save to; reading, writing and checking the file live here.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict
from typing import Dict

from .state import (FOCUS_MAX, FOCUS_MIN, PAN_MAX, PAN_MIN, PRESET_COUNT, TILT_MAX, TILT_MIN, ZOOM_MAX, ZOOM_MIN,
                    Preset, clamp)

log = logging.getLogger("ptzsim")

PRESET_FILE_VERSION = 1


def presets_to_json(presets: Dict[int, Preset]) -> str:
    """Serialise presets for a preset file (see :class:`PresetStore`)."""
    data = {"version": PRESET_FILE_VERSION,
            "presets": {str(n): asdict(p) for n, p in sorted(presets.items())}}
    return json.dumps(data, indent=2) + "\n"


def presets_from_json(text: str) -> Dict[int, Preset]:
    """Parse a preset file; raises ValueError for a malformed file or a preset out of range."""
    try:
        data = json.loads(text)
        items = data["presets"].items()
        presets = {}
        for key, value in items:
            number = int(key)
            name = value.get("name")
            if name is not None and not isinstance(name, str):
                raise ValueError(f"preset {number}: name must be a string")
            if not 0 <= number < PRESET_COUNT:
                raise ValueError(f"preset {number} out of range 0..{PRESET_COUNT - 1}")
            presets[number] = Preset(
                pan=clamp(float(value["pan"]), PAN_MIN, PAN_MAX),
                tilt=clamp(float(value["tilt"]), TILT_MIN, TILT_MAX),
                zoom=clamp(float(value["zoom"]), ZOOM_MIN, ZOOM_MAX),
                focus=clamp(float(value["focus"]), FOCUS_MIN, FOCUS_MAX),
                name=name)
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
        raise ValueError(f"malformed preset file: {exc}") from exc
    return presets



class PresetStore:
    """A JSON preset file: :meth:`load` at start-up, :meth:`save` after every change.

    Creating the store checks that the file can be written, so a wrong path fails
    at start-up and not at the first saved preset.
    """

    def __init__(self, path: str):
        directory = os.path.dirname(os.path.abspath(path))
        if not os.path.isdir(directory):
            raise OSError(f"preset file directory {directory} does not exist")
        if not os.access(directory, os.W_OK) or (os.path.exists(path) and not os.access(path, os.W_OK)):
            raise OSError(f"preset file {path} is not writable")
        self.path = path

    def load(self) -> Dict[int, Preset]:
        """The stored presets; none when the file does not exist yet (it is created at the first save)."""
        if not os.path.exists(self.path):
            return {}
        with open(self.path, encoding="utf-8") as f:
            return presets_from_json(f.read())

    def save(self, presets: Dict[int, Preset]) -> None:
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(presets_to_json(presets))
            os.replace(tmp, self.path)  # never leave a half-written file behind
        except OSError as err:
            # The camera keeps the preset (the protocol command succeeded); only the
            # copy on disk is stale, so report it instead of failing the command.
            log.error("cannot write preset file %s: %s", self.path, err)
