"""Render the app and tray icons (run with the engine venv: needs Pillow).

Concept: a marker-yellow speech bubble with two lines of "text" on it (the note someone slips you
mid-conversation). The recording variant adds a red dot. Small sizes are drawn separately with
thicker, fewer strokes so they stay legible in the Windows tray.

usage: python app/scripts/make_icons.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "src" / "icons"
YELLOW = (242, 194, 48, 255)
INK = (20, 23, 28, 255)
RED = (255, 77, 79, 255)
WHITE = (255, 255, 255, 255)


def bubble(size: int, rec: bool = False) -> Image.Image:
    s = 8  # supersample
    W = size * s
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    small = size <= 20
    pad = W * (0.04 if small else 0.08)
    edge = W * (0.07 if small else 0.045)
    # bubble = rounded body + tail; outline drawn as a fatter ink silhouette underneath (no seams)
    top, left, right = pad + edge, pad + edge, W - pad - edge
    bottom = W * (0.72 if small else 0.70)
    r = (bottom - top) * 0.32
    tx = left + (right - left) * 0.22
    tail = [(tx, bottom - r * 0.5), (tx + W * 0.20, bottom - r * 0.5), (left + W * 0.03, W - pad - edge)]
    d.rounded_rectangle([left - edge, top - edge, right + edge, bottom + edge], radius=r + edge, fill=INK)
    d.polygon(tail, fill=INK, outline=INK, width=int(edge * 2))
    d.line(tail + [tail[0]], fill=INK, width=int(edge * 2), joint="curve")
    for x, y in tail:
        d.ellipse([x - edge, y - edge, x + edge, y + edge], fill=INK)
    d.rounded_rectangle([left, top, right, bottom], radius=r, fill=YELLOW)
    d.polygon(tail, fill=YELLOW)
    # two lines of text on the card
    lw = W * (0.11 if small else 0.075)
    y1 = top + (bottom - top) * (0.36 if small else 0.34)
    y2 = top + (bottom - top) * (0.66 if small else 0.64)
    x0 = left + (right - left) * 0.22
    d.line([(x0, y1), (right - (right - left) * 0.22, y1)], fill=INK, width=int(lw))
    d.line([(x0, y2), (right - (right - left) * (0.45 if small else 0.40), y2)], fill=INK, width=int(lw))
    x1a, x1b = right - (right - left) * 0.22, right - (right - left) * (0.45 if small else 0.40)
    for x, y in ((x0, y1), (x0, y2), (x1a, y1), (x1b, y2)):  # round caps on both ends
        d.ellipse([x - lw / 2, y - lw / 2, x + lw / 2, y + lw / 2], fill=INK)
    if rec:
        cr = W * (0.23 if small else 0.17)
        cx, cy = W - cr - pad * 0.3, W - cr - pad * 0.3
        d.ellipse([cx - cr, cy - cr, cx + cr, cy + cr], fill=RED, outline=WHITE, width=int(W * 0.04))
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    sizes = [16, 20, 24, 32, 48, 64, 128, 256]
    for rec in (False, True):
        name = "tray-rec" if rec else "tray"
        imgs = [bubble(n, rec) for n in sizes]
        imgs[-1].save(OUT / f"{name}.ico", sizes=[(n, n) for n in sizes], append_images=imgs[:-1])
        bubble(32, rec).save(OUT / f"{name}.png")
        bubble(64, rec).save(OUT / f"{name}@2x.png")
    bubble(512).save(OUT / "app.png")
    # preview sheet: light and dark backgrounds, every size
    sheet = Image.new("RGBA", (560, 200), (0, 0, 0, 0))
    for row, bg in enumerate(((245, 246, 248, 255), (32, 32, 32, 255))):
        band = Image.new("RGBA", (560, 100), bg)
        x = 10
        for n in (16, 24, 32, 48, 64):
            for rec in (False, True):
                ic = bubble(n, rec)
                band.alpha_composite(ic, (x, (100 - n) // 2))
                x += n + 12
        sheet.alpha_composite(band, (0, row * 100))
    sheet.save(OUT / "preview.png")
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
