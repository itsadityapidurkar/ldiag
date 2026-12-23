"""Zero-dependency multi-row live terminal graph renderer (btop-style)."""

from __future__ import annotations

_BLOCKS = (" ", "▁", "▂", "▃", "▄", "▅", "▆", "▇", "█")

_DOT_BITS = (
    (0x01, 0x08),
    (0x02, 0x10),
    (0x04, 0x20),
    (0x40, 0x80),
)


def braille_plot(
    values: list[float],
    width: int,
    height: int,
    min_val: float = 0.0,
    max_val: float | None = None,
    fill: bool = True,
    mode: str = "blocks",
) -> list[str]:
    """Render values into `height` rows of `width` terminal characters.

    Default mode uses Unicode block elements (▁▂▃▄▅▆▇█) which render crisply
    in virtually every monospace font without missing-glyph boxes.
    Pass mode="braille" for 2x4 Braille sub-pixel plots.
    """
    if width <= 0 or height <= 0:
        return []
    if mode == "braille":
        return _braille_grid(values, width, height, min_val, max_val, fill)
    return _block_grid(values, width, height, min_val, max_val)


def _block_grid(
    values: list[float],
    width: int,
    height: int,
    min_val: float,
    max_val: float | None,
) -> list[str]:
    grid = [["·" if r == height - 1 else " " for _ in range(width)] for r in range(height)]
    if not values:
        return ["".join(row) for row in grid]

    tail = values[-width:]
    hi = max_val if max_val is not None else max(tail)
    lo = min_val
    if hi <= lo:
        hi = lo + 1.0

    levels = height * 8
    offset = width - len(tail)
    for i, raw in enumerate(tail):
        norm = max(0.0, min(1.0, (raw - lo) / (hi - lo)))
        units = int(round(norm * levels))
        if units == 0 and raw > lo:
            units = 1
        x = offset + i
        for r_from_bottom in range(height):
            row_idx = height - 1 - r_from_bottom
            cell_units = max(0, min(8, units - r_from_bottom * 8))
            if cell_units > 0:
                grid[row_idx][x] = _BLOCKS[cell_units]
    return ["".join(row) for row in grid]


def _braille_grid(
    values: list[float],
    width: int,
    height: int,
    min_val: float,
    max_val: float | None,
    fill: bool,
) -> list[str]:
    px_w = width * 2
    px_h = height * 4
    grid = [[0] * width for _ in range(height)]
    if values:
        tail = values[-px_w:]
        hi = max_val if max_val is not None else max(tail)
        lo = min_val
        if hi <= lo:
            hi = lo + 1.0
        offset = px_w - len(tail)
        for i, raw in enumerate(tail):
            x = offset + i
            norm = max(0.0, min(1.0, (raw - lo) / (hi - lo)))
            top_y = int(round((1.0 - norm) * (px_h - 1)))
            cell_x, sub_x = x // 2, x % 2
            end_y = (px_h - 1) if fill else top_y
            for py in range(top_y, end_y + 1):
                grid[py // 4][cell_x] |= _DOT_BITS[py % 4][sub_x]
    return ["".join(chr(0x2800 + code) for code in row) for row in grid]


def stats(values: list[float]) -> tuple[float, float, float]:
    """Return (current, average, peak) for a series."""
    if not values:
        return (0.0, 0.0, 0.0)
    return (values[-1], sum(values) / len(values), max(values))


_FAN_FRAMES = ("|", "/", "─", "\\")


def fan_frame(rpm: int, now: float | None = None) -> str:
    """Return a single-character fan blade frame that spins proportionally to RPM."""
    if rpm <= 0:
        return "·"
    import time as _time

    t = _time.monotonic() if now is None else now
    # Higher RPM advances frames faster (e.g. 1200 RPM ~ 1 rev/s, 4800 RPM ~ 4 rev/s)
    steps_per_sec = max(1.0, min(16.0, rpm / 600.0))
    idx = int(t * steps_per_sec) % len(_FAN_FRAMES)
    return _FAN_FRAMES[idx]


def fan_pct(rpm: int, max_rpm: int = 6000) -> float:
    """Estimate fan speed percentage against a typical laptop max RPM."""
    if rpm <= 0 or max_rpm <= 0:
        return 0.0
    return max(0.0, min(100.0, (rpm / max_rpm) * 100.0))


_FAN_ART_FRAMES: tuple[tuple[str, ...], ...] = (
    (
        "  ╭───────╮  ",
        " │    █    │ ",
        " │    █    │ ",
        " │ ▀▀▀●▀▀▀ │ ",
        " │    █    │ ",
        " │    █    │ ",
        "  ╰───────╯  ",
    ),
    (
        "  ╭───────╮  ",
        " │   ▄     │ ",
        " │    █  ▄ │ ",
        " │  ▄ ● ▀  │ ",
        " │ ▀  █    │ ",
        " │     ▀   │ ",
        "  ╰───────╯  ",
    ),
    (
        "  ╭───────╮  ",
        " │  ╲   ╱  │ ",
        " │   ╲ ╱   │ ",
        " │    ●    │ ",
        " │   ╱ ╲   │ ",
        " │  ╱   ╲  │ ",
        "  ╰───────╯  ",
    ),
    (
        "  ╭───────╮  ",
        " │     ▄   │ ",
        " │ ▄  █    │ ",
        " │  ▀ ● ▄  │ ",
        " │    █  ▀ │ ",
        " │   ▀     │ ",
        "  ╰───────╯  ",
    ),
)


def fan_art(rpm: int, now: float | None = None) -> list[str]:
    """Return a 7-line circular fan widget whose 4 blades spin with RPM."""
    if rpm <= 0:
        return list(_FAN_ART_FRAMES[0])
    import time as _time

    t = _time.monotonic() if now is None else now
    steps_per_sec = max(1.0, min(16.0, rpm / 550.0))
    idx = int(t * steps_per_sec) % len(_FAN_ART_FRAMES)
    return list(_FAN_ART_FRAMES[idx])
