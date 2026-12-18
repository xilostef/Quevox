"""Render the Quévox icon (quevox/assets/quevox.ico + .png + logo.svg). Run once; outputs are committed.

The mark is a "Q": a gradient ring (mint -> indigo) holding a voice waveform, with the Q's
tail drawn as a short sound wave leaving the ring, on a deep-ink rounded tile.
"""
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "quevox" / "assets"
S = 1024                      # drawn at 4x, downsampled for clean edges
INK, INK2 = (12, 14, 22), (24, 27, 42)
MINT, INDIGO = (110, 242, 196), (139, 124, 255)


def gradient(size, a, b):
    """Diagonal a (top left) -> b (bottom right) gradient."""
    import numpy as np
    w, h = size
    t = (np.add.outer(np.arange(h), np.arange(w)) / (w + h - 2))[..., None]
    rgb = (np.array(a) * (1 - t) + np.array(b) * t).astype("uint8")
    return Image.fromarray(rgb, "RGB")


def render() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    tile = Image.new("L", (S, S), 0)
    ImageDraw.Draw(tile).rounded_rectangle((24, 24, S - 24, S - 24), radius=230, fill=255)
    img.paste(gradient((S, S), INK2, INK).convert("RGBA"), (0, 0), tile)

    # everything coloured is drawn as a white mask, then filled with the gradient
    mark = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(mark)
    import math
    c, r, t = S // 2 - 20, 290, 72            # ring centre, radius, thickness
    gap0, gap1 = 18, 62                       # degrees (clockwise from 3 o'clock): the Q's opening
    d.arc((c - r, c - r, c + r, c + r), start=gap1, end=gap0 + 360, fill=255, width=t)
    for ang in (gap0, gap1):                  # round the arc's ends
        x, y = c + (r - t / 2) * math.cos(math.radians(ang)), c + (r - t / 2) * math.sin(math.radians(ang))
        d.ellipse((x - t / 2, y - t / 2, x + t / 2, y + t / 2), fill=255)
    heights = [0.30, 0.62, 1.0, 0.72, 0.42]
    bw, gap = 50, 30
    x0 = c - (len(heights) * bw + (len(heights) - 1) * gap) // 2
    for i, h in enumerate(heights):
        bh = int(h * 290)
        x = x0 + i * (bw + gap)
        d.rounded_rectangle((x, c - bh // 2, x + bw, c + bh // 2), radius=bw // 2, fill=255)
    # the Q's tail: a sound wave leaving the ring through the opening, heading down-right
    mid = math.radians((gap0 + gap1) / 2)
    ux, uy = math.cos(mid), math.sin(mid)     # outward
    px, py = -uy, ux                          # perpendicular, for the wiggle
    pts = []
    for k in range(601):
        s_ = k / 600
        along = r * 0.78 + s_ * r * 0.70
        wig = math.sin(s_ * 2 * math.pi) * 30
        pts.append((c + ux * along + px * wig, c + uy * along + py * wig))
    rr = t * 0.40                             # a smooth round-capped stroke: stamp discs along the path
    for x, y in pts:
        d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=255)

    glow = mark.filter(ImageFilter.GaussianBlur(40))
    glow = ImageChops.multiply(glow, Image.new("L", (S, S), 120))
    img.paste(gradient((S, S), MINT, INDIGO).convert("RGBA"), (0, 0), ImageChops.multiply(glow, tile))
    img.paste(gradient((S, S), MINT, INDIGO).convert("RGBA"), (0, 0), mark)
    return img


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    img = render()
    img.resize((512, 512), Image.LANCZOS).save(OUT / "quevox.png")
    img.resize((256, 256), Image.LANCZOS).save(OUT.parent / "ui" / "web" / "logo.png")  # the window's own copy
    img.resize((256, 256), Image.LANCZOS).save(
        OUT / "quevox.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("wrote", OUT / "quevox.ico", OUT / "quevox.png")
