"""Screenshots to go with the next command: the monitor under the mouse, or an area the user dragged.
AirVibe's own windows are left out of the picture while "hidden from screen sharing" is on.
"""

from __future__ import annotations

import io
import logging
import sys

log = logging.getLogger(__name__)


def _cursor() -> tuple[int, int] | None:
    """The mouse position on the virtual screen (Windows only), or None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        pt = wintypes.POINT()
        return (pt.x, pt.y) if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)) else None
    except (OSError, AttributeError):
        return None


def monitor_at(monitors: list[dict], point: tuple[int, int] | None) -> dict:
    """The monitor (mss dict: left, top, width, height) that contains ``point``; the first one otherwise."""
    if point:
        x, y = point
        for m in monitors:
            if m["left"] <= x < m["left"] + m["width"] and m["top"] <= y < m["top"] + m["height"]:
                return m
    return monitors[0]


def grab_active_screen(max_width: int = 1920, quality: int = 85) -> bytes | None:
    """JPEG bytes of the monitor the mouse is on (what the user is looking at), or None on failure."""
    try:
        import mss
        from PIL import Image
    except ImportError:
        log.info("mss or Pillow missing: no screenshots")
        return None
    try:
        grabber = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
        with grabber as s:
            raw = s.grab(monitor_at(s.monitors[1:] or s.monitors, _cursor()))
            im = Image.frombytes("RGB", raw.size, raw.rgb)
        if im.width > max_width:
            im = im.resize((max_width, round(im.height * max_width / im.width)), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality, optimize=True)
        return buf.getvalue()
    except Exception:
        log.warning("screenshot failed", exc_info=True)
        return None


def grab_region(left: int, top: int, width: int, height: int, max_width: int = 1920, quality: int = 88) -> bytes | None:
    """JPEG of a rectangle of the screen in physical pixels (virtual-screen coordinates), e.g. one the user
    dragged: small text stays readable and the model gets only what matters."""
    if width < 4 or height < 4:
        return None
    try:
        import mss
        from PIL import Image
    except ImportError:
        log.info("mss or Pillow missing: no screenshots")
        return None
    try:
        grabber = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
        with grabber as s:
            raw = s.grab({"left": int(left), "top": int(top), "width": int(width), "height": int(height)})
            im = Image.frombytes("RGB", raw.size, raw.rgb)
        if im.width > max_width:
            im = im.resize((max_width, round(im.height * max_width / im.width)), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality, optimize=True)
        return buf.getvalue()
    except Exception:
        log.warning("region screenshot failed", exc_info=True)
        return None


