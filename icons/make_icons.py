"""AirVibe's icons from the SVG sources next to this file: the app icon, the Windows icon, the tray icons (and the
recording state's, with a red dot), the installer's pictures and a preview.

    uv run --no-project --python 3.12 --with resvg-py --with pillow python icons/make_icons.py

The sources: airvibe.svg (the app icon, 48 px and up), airvibe-small.svg (the same tile, simplified for 16 to 32 px)
and airvibe-tray.svg (the tray: the plane alone with a thin dark edge, on transparent, for light and dark taskbars).
Run it again after changing one; the files it writes are kept in the repository.
"""

from __future__ import annotations

import importlib.util
import io
import sys
from pathlib import Path

import resvg_py
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent  # the public tree (in the upstream repository: tools/vibe_export/public)
ICONS = ROOT / "app" / "src" / "icons"
BUILD = ROOT / "app" / "build"
ICO_SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
TRAY_SIZES = [16, 20, 24, 32, 48]
# the recording state: a red dot at the top right (the same red as the overlay's)
REC_DOT = '<circle cx="{c}" cy="{c0}" r="{r}" fill="#FF4D4F" stroke="#1B1E27" stroke-width="{w}"/>'


def svg(name: str, rec: bool = False) -> str:
    text = (HERE / name).read_text(encoding="utf-8")
    if rec:
        text = text.replace("</svg>", REC_DOT.format(c=400, c0=112, r=96, w=24) + "\n</svg>")
    return text


def render(text: str, size: int) -> Image.Image:
    png = bytes(resvg_py.svg_to_bytes(svg_string=text, width=size, height=size))
    return Image.open(io.BytesIO(png)).convert("RGBA")


def app_icon(size: int) -> Image.Image:
    return render(svg("airvibe-small.svg" if size <= 32 else "airvibe.svg"), size)


def tray(size: int, rec: bool = False) -> Image.Image:
    return render(svg("airvibe-tray.svg", rec), size)


def ico(path: Path, images: list[Image.Image]) -> None:
    """A multi-size .ico from images drawn at each size (Pillow would otherwise scale one down)."""
    images = sorted(images, key=lambda im: im.width)
    images[-1].save(path, format="ICO", sizes=[(im.width, im.height) for im in images], append_images=images[:-1])


def installer_art() -> list[Path]:
    """The installer's sidebar and header from the app icon, drawn by app/scripts/make_installer_art.py."""
    for base in (ROOT, *ROOT.parents):
        script = base / "app" / "scripts" / "make_installer_art.py"
        if script.exists():
            break
    else:
        sys.exit("app/scripts/make_installer_art.py not found")
    spec = importlib.util.spec_from_file_location("make_installer_art", script)
    art = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(art)
    icon = app_icon(256)
    side = art.sidebar(icon)
    side.save(BUILD / "installerSidebar.bmp")
    side.save(BUILD / "uninstallerSidebar.bmp")
    art.header(icon).save(BUILD / "installerHeader.bmp")
    return [BUILD / "installerSidebar.bmp", BUILD / "uninstallerSidebar.bmp", BUILD / "installerHeader.bmp"]


def preview() -> Image.Image:
    """The icons at 256, 48, 32 and 16 px and the tray at 32 and 16 px, on a light and a dark band."""
    items = [app_icon(256), app_icon(48), app_icon(32), app_icon(16), tray(32), tray(16), tray(32, True), tray(16, True)]
    w = sum(im.width for im in items) + 24 * (len(items) + 1)
    out = Image.new("RGBA", (w, 2 * 300), (0, 0, 0, 0))
    for band, bg in enumerate([(243, 244, 246, 255), (24, 26, 32, 255)]):
        out.paste(Image.new("RGBA", (w, 300), bg), (0, band * 300))
        x = 24
        for im in items:
            out.alpha_composite(im, (x, band * 300 + (300 - im.height) // 2))
            x += im.width + 24
    return out


def main() -> None:
    ICONS.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    written = []
    app_icon(512).save(ICONS / "app.png")
    written.append(ICONS / "app.png")
    ico(BUILD / "icon.ico", [app_icon(s) for s in ICO_SIZES])
    written.append(BUILD / "icon.ico")
    for rec in (False, True):
        name = "tray-rec" if rec else "tray"
        tray(16, rec).save(ICONS / f"{name}.png")  # the macOS menu bar: 16 pt and its @2x
        tray(32, rec).save(ICONS / f"{name}@2x.png")
        ico(ICONS / f"{name}.ico", [tray(s, rec) for s in TRAY_SIZES])
        written += [ICONS / f"{name}.png", ICONS / f"{name}@2x.png", ICONS / f"{name}.ico"]
    written += installer_art()
    preview().save(HERE / "preview.png")
    written.append(HERE / "preview.png")
    print("written:", ", ".join(p.relative_to(ROOT).as_posix() for p in written))


if __name__ == "__main__":
    main()
