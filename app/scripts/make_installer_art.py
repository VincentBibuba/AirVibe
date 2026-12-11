"""The Windows installer's pictures (app/build): the welcome and finish pages' sidebar (164 x 314), the other
pages' header (150 x 57) and the installer's icon, in the overlay's colours, from the app icon. Run it again after the
icon changes; the files it writes are kept in the repository (electron-builder reads them from app/build).

    python app/scripts/make_installer_art.py      (needs Pillow; Segoe UI on Windows, else Pillow's own font)
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

APP = Path(__file__).resolve().parent.parent
ICON = APP / "src" / "icons" / "app.png"
OUT = APP / "build"
# no words besides the name: the installer is in the system's language, the pictures are the same for all
BG, PANEL, ACCENT, FG = (15, 18, 23), (22, 27, 34), (92, 203, 224), (238, 241, 245)


def font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    for name in (("segoeuib.ttf" if bold else "segoeui.ttf"), "arial.ttf"):
        for folder in (Path("C:/Windows/Fonts"), Path("/Library/Fonts"), Path("/System/Library/Fonts/Supplemental")):
            if (folder / name).exists():
                return ImageFont.truetype(str(folder / name), size)
    return ImageFont.load_default()


def sidebar(icon: Image.Image) -> Image.Image:
    w, h = 164, 314
    im = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(im)
    for y in range(h):  # a quiet vertical gradient, darker at the bottom
        t = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(PANEL[i] * (1 - t) + BG[i] * t) for i in range(3)))
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for r in range(60, 0, -4):  # a soft accent glow behind the icon
        gd.ellipse([w / 2 - r, 92 - r, w / 2 + r, 92 + r], fill=(*ACCENT, int(5 + (60 - r) * 0.35)))
    im.paste(glow, (0, 0), glow)
    ic = icon.resize((72, 72), Image.LANCZOS)
    im.paste(ic, ((w - 72) // 2, 56), ic)
    d = ImageDraw.Draw(im)
    title = "AirVibe"
    f = font(19, bold=True)
    tw = d.textlength(title, font=f)
    d.text(((w - tw) / 2, 142), title, font=f, fill=FG)
    d.line([(w / 2 - 16, 172), (w / 2 + 16, 172)], fill=ACCENT, width=2)
    return im


def header(icon: Image.Image) -> Image.Image:
    w, h = 150, 57
    im = Image.new("RGB", (w, h), (255, 255, 255))
    ic = icon.resize((34, 34), Image.LANCZOS)
    im.paste(ic, (w - 34 - 10, (h - 34) // 2), ic)
    d = ImageDraw.Draw(im)
    f = font(14, bold=True)
    tw = d.textlength("AirVibe", font=f)
    d.text((w - 34 - 18 - tw, (h - 18) / 2 - 1), "AirVibe", font=f, fill=(28, 33, 40))
    return im


def main() -> None:
    icon = Image.open(ICON).convert("RGBA")
    OUT.mkdir(exist_ok=True)
    side = sidebar(icon)
    side.save(OUT / "installerSidebar.bmp")
    side.save(OUT / "uninstallerSidebar.bmp")
    header(icon).save(OUT / "installerHeader.bmp")
    icon.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("written:", ", ".join(p.name for p in sorted(OUT.glob("*.bmp")) + [OUT / "icon.ico"]))


if __name__ == "__main__":
    main()
