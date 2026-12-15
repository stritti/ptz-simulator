# SPDX-FileCopyrightText: 2026 Stephan Strittmatter
# SPDX-License-Identifier: MIT

"""Text-mode camera picture: what the simulated camera sees at its current pan/tilt/zoom.

Same virtual scene as the NDI test picture (``ndi.SceneRenderer``): a horizon at 0°
tilt, a 5° checker pattern, a post every 45° of pan labelled with its angle, the
landmarks of ``scenery`` (mountains, a house, a UFO, ...) and a crosshair in the
centre. Standard library only.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from . import scenery
from . import state as st

BASE_FOV = 60.0  # horizontal field of view at 1x, degrees (as in ndi.SceneRenderer)
CELL_ASPECT = 2.0  # a terminal cell is about twice as high as wide
POST_SPACING = 45
FINE_GRID_CELLS = 6  # columns per degree before the 1° grid is drawn
POST_TOP = 8.0  # posts reach from the ground up to this elevation, degrees
LABEL_ELEVATION = 11.0

# Characters, also used by the TUI to pick colours.
SKY, STAR, GROUND_A, GROUND_B, FINE = " ", "·", ".", ":", "+"
HORIZON, POST, CROSS = "─", "│", "◎"

# Terminal colours ("fg[/bg][+bold]", see scenery.Paint) of the background characters.
STYLES = {
    STAR: "blue", GROUND_A: "green", GROUND_B: "green", POST: "red",
    CROSS: "yellow+bold", FINE: "blue+dim", HORIZON: "bold",
}

Styles = List[List[Optional[str]]]


def _on_line(value: float, spacing: float, cell: float) -> bool:
    """True if a grid line every ``spacing`` degrees falls into the cell starting at value.

    Half-open cells, so a line is drawn in exactly one column/row.
    """
    offset = (value + cell / 2) % spacing
    return offset < cell - 1e-9  # tolerance: a line exactly on a cell edge belongs to one cell


def render_view(s: st.CameraState, cols: int, rows: int) -> List[str]:
    """Render the picture as ``rows`` strings of ``cols`` characters (without border)."""
    return render_picture(s, cols, rows)[0]


def render_picture(s: st.CameraState, cols: int, rows: int) -> Tuple[List[str], Styles]:
    """The picture's lines plus the terminal colour of every cell (None: default)."""
    if not s.power:
        return _standby(s, cols, rows)
    return _picture(s, cols, rows)


def _standby(s: st.CameraState, cols: int, rows: int) -> Tuple[List[str], Styles]:
    """In standby the picture stays where the camera points, dimmed, with a STANDBY label."""
    lines, _ = _picture(s, cols, rows)
    grid = [list(line) for line in lines]
    styles: Styles = [["dim"] * cols for _ in range(rows)]
    text = " STANDBY "
    if rows and cols >= len(text):
        mid = rows // 2
        start = (cols - len(text)) // 2
        grid[mid][start:start + len(text)] = text
        styles[mid][start:start + len(text)] = ["bold"] * len(text)
    return ["".join(row) for row in grid], styles


def _picture(s: st.CameraState, cols: int, rows: int) -> Tuple[List[str], Styles]:
    fov = BASE_FOV / s.zoom_ratio
    dx = fov / cols  # degrees per column
    dy = dx * CELL_ASPECT  # degrees per row
    cx, cy = cols // 2, rows // 2  # the crosshair cell shows exactly pan/tilt
    fine_grid = dx <= 1 / FINE_GRID_CELLS  # 1° grid once its lines are far enough apart
    landmarks = scenery.visible(s.pan_degrees - (cx + 1) * dx, s.pan_degrees + (cols - cx) * dx,
                                s.tilt_degrees - (rows - cy) * dy, s.tilt_degrees + (cy + 1) * dy)

    grid: List[List[str]] = []
    styles: Styles = []
    for r in range(rows):
        el = s.tilt_degrees - (r - cy) * dy
        row: List[str] = []
        style: List[Optional[str]] = []
        in_row = [lm for lm in landmarks if lm.el <= el <= lm.top]
        for c in range(cols):
            az = s.pan_degrees + (c - cx) * dx
            hit = scenery.cell_at(in_row, az, el, dx, dy) if in_row else None
            if hit is not None:
                row.append(hit[0])
                style.append(hit[1].term)
                continue
            ch = _background_char(az, el, dx, dy, fine_grid)
            row.append(ch)
            style.append(STYLES.get(ch))
        grid.append(row)
        styles.append(style)

    _draw_angle_labels(grid, styles, s, fov, dx, dy)
    if rows and cols:
        grid[cy][cx] = CROSS
        styles[cy][cx] = STYLES[CROSS]
    return ["".join(row) for row in grid], styles


def _background_char(az: float, el: float, dx: float, dy: float, fine_grid: bool) -> str:
    """The scenery behind the landmarks at az/el: horizon, posts, grid, sky or ground."""
    if _on_line(el, 360, dy):
        return HORIZON
    if el < POST_TOP and _on_line(az, POST_SPACING, dx):
        return POST
    if fine_grid and (_on_line(az, 1, dx) or _on_line(el, 1, dy)):
        return FINE
    if el > 0:
        return STAR if _on_line(az, 5, dx) and _on_line(el, 5, dy) else SKY
    checker = (int(az // 5) + int(el // 5)) % 2
    return GROUND_A if checker else GROUND_B


def _draw_angle_labels(grid: List[List[str]], styles: Styles, s: st.CameraState,
                       fov: float, dx: float, dy: float) -> None:
    """Write the pan angle labels above the posts into ``grid``."""
    rows, cols = len(grid), len(grid[0]) if grid else 0
    cx, cy = cols // 2, rows // 2
    label_row = round(cy - (LABEL_ELEVATION - s.tilt_degrees) / dy)
    if not 0 <= label_row < rows:
        return
    first = int((s.pan_degrees - fov) // POST_SPACING) * POST_SPACING
    for angle in range(first, int(s.pan_degrees + fov) + POST_SPACING, POST_SPACING):
        label = f"{angle}°"
        col = round(cx + (angle - s.pan_degrees) / dx) - len(label) // 2
        for i, ch in enumerate(label):
            if 0 <= col + i < cols:
                grid[label_row][col + i] = ch
                styles[label_row][col + i] = None


def framed_view(s: st.CameraState, cols: int, rows: int) -> List[str]:
    """The picture with a border and a caption; ``cols``/``rows`` include the border."""
    return framed_picture(s, cols, rows)[0]


def framed_picture(s: st.CameraState, cols: int, rows: int) -> Tuple[List[str], Styles]:
    """``framed_view`` plus the colours of the picture inside the border."""
    inner_cols, inner_rows = max(1, cols - 2), max(1, rows - 2)
    caption = f" Camera {s.pan_degrees:+.1f}° {s.tilt_degrees:+.1f}° {s.zoom_ratio:.1f}x "
    top = "┌" + caption[:inner_cols].ljust(inner_cols, "─") + "┐"
    lines, styles = render_picture(s, inner_cols, inner_rows)
    body = ["│" + line + "│" for line in lines]
    return [top] + body + ["└" + "─" * inner_cols + "┘"], styles
