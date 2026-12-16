"""How the overlay looks: ``[overlay]`` values the settings window changes and the overlay applies at once.

- ``opacity``: the panel's background, in percent (30-100). Only the dark glass behind the text changes; text,
  icons and borders stay solid. 88 is the look the overlay always had.
- ``text_scale``: every text on the overlay, in percent (85-130).
- ``fold_after_s``: in Vibe, the overlay folds into the small pill after this long without input (0 = never).
- ``mini_width`` / ``mini_height``: the folded pill's width and the most height it may take, in px. The
  overlay's edges set them by dragging; the unfolded overlay's size is the corner grip's, kept apart by the app.

The app asks ``GET /overlay/look`` when the overlay connects; a change is broadcast as ``overlay_look``. A value
that is not a number, or outside its range, falls back to the default: config.toml is written by hand.
"""

from __future__ import annotations

import math

# key -> (default, lowest, highest); whole numbers (percent, or px for the pill)
RANGES = {
    "opacity": (88, 30, 100),
    "text_scale": (100, 85, 130),
    # the pill: about 40 Latin or 20 CJK characters of each session's name beside its number and state
    "mini_width": (480, 280, 1600),
    "mini_height": (360, 100, 1200),
}
FOLD_AFTER_S = (30, 60, 120, 300, 0)  # 0 = never
FOLD_DEFAULT = 60


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def look(cfg) -> dict:
    """The overlay's look as config.toml and settings.json say, every value within its range."""
    section = getattr(cfg, "overlay", None) or {}
    out = {}
    for key, (default, low, high) in RANGES.items():
        n = _number(section.get(key, default))
        out[key] = round(n) if n is not None and low <= n <= high else default
    fold = _number(section.get("fold_after_s", FOLD_DEFAULT))
    out["fold_after_s"] = int(fold) if fold is not None and int(fold) == fold and int(fold) in FOLD_AFTER_S else FOLD_DEFAULT
    return out
