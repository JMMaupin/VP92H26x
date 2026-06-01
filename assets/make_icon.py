"""Génère l'icône de l'application (PNG multi-tailles + ICO).

Style épuré : carré arrondi à dégradé bleu, triangle « play » blanc et une flèche
de conversion. Lancer : ``python assets/make_icon.py``.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

ASSETS = Path(__file__).resolve().parent

# Palette (cohérente avec le thème de l'UI).
BG_TOP = (79, 140, 255)     # bleu accent clair
BG_BOTTOM = (45, 90, 200)   # bleu profond
WHITE = (255, 255, 255)


def _rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return mask


def _gradient(size: int) -> Image.Image:
    grad = Image.new("RGB", (size, size), BG_TOP)
    px = grad.load()
    for y in range(size):
        t = y / max(1, size - 1)
        r = int(BG_TOP[0] + (BG_BOTTOM[0] - BG_TOP[0]) * t)
        g = int(BG_TOP[1] + (BG_BOTTOM[1] - BG_TOP[1]) * t)
        b = int(BG_TOP[2] + (BG_BOTTOM[2] - BG_TOP[2]) * t)
        for x in range(size):
            px[x, y] = (r, g, b)
    return grad


def render(size: int = 512) -> Image.Image:
    """Rend l'icône à la taille donnée (sur-échantillonnée puis réduite)."""
    scale = 4
    s = size * scale
    radius = int(s * 0.235)

    base = _gradient(s).convert("RGBA")

    draw = ImageDraw.Draw(base)

    # Halo doux derrière le triangle pour la profondeur.
    cx, cy = s * 0.47, s * 0.5
    halo_r = s * 0.30
    halo = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    hdraw = ImageDraw.Draw(halo)
    hdraw.ellipse(
        [cx - halo_r, cy - halo_r, cx + halo_r, cy + halo_r],
        fill=(255, 255, 255, 28),
    )
    base = Image.alpha_composite(base, halo)
    draw = ImageDraw.Draw(base)

    # Arc de conversion (flèche circulaire) autour du triangle.
    arc_box = [s * 0.205, s * 0.205, s * 0.795, s * 0.795]
    arc_w = int(s * 0.055)
    draw.arc(arc_box, start=128, end=412, fill=(255, 255, 255, 235), width=arc_w)
    # Pointe de flèche au bout de l'arc.
    end_ang = math.radians(412)
    r_arc = (arc_box[2] - arc_box[0]) / 2
    ax = (arc_box[0] + arc_box[2]) / 2 + r_arc * math.cos(end_ang)
    ay = (arc_box[1] + arc_box[3]) / 2 + r_arc * math.sin(end_ang)
    tip = int(s * 0.085)
    tang = end_ang + math.pi / 2  # tangente
    p1 = (ax + tip * math.cos(tang - 0.5), ay + tip * math.sin(tang - 0.5))
    p2 = (ax + tip * math.cos(tang + 0.5), ay + tip * math.sin(tang + 0.5))
    p3 = (ax - tip * 0.6 * math.cos(tang), ay - tip * 0.6 * math.sin(tang))
    draw.polygon([p1, p2, p3], fill=(255, 255, 255, 235))

    # Triangle « play » blanc, centré, légèrement décalé à droite optiquement.
    tw = s * 0.26
    th = s * 0.30
    left = cx - tw * 0.42
    top = cy - th / 2
    draw.polygon(
        [(left, top), (left, top + th), (left + tw, cy)],
        fill=WHITE,
    )

    # Découpe en carré arrondi.
    mask = _rounded_mask(s, radius)
    base.putalpha(mask)

    # Réduction (anti-aliasing).
    return base.resize((size, size), Image.LANCZOS)


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)

    master = render(512)
    png_path = ASSETS / "icon.png"
    master.save(png_path)
    print(f"écrit {png_path}")

    # ICO multi-résolutions.
    ico_path = ASSETS / "icon.ico"
    sizes = [16, 24, 32, 48, 64, 128, 256]
    master.save(ico_path, format="ICO", sizes=[(n, n) for n in sizes])
    print(f"écrit {ico_path}")


if __name__ == "__main__":
    main()
