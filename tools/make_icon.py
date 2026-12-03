"""Build-time helper: draws the goblin icon into goblin_grid/assets (needs Pillow)."""
import os

from PIL import Image, ImageDraw

from goblin_grid.gui import GOBLIN_RECTS

OUT = os.path.join(os.path.dirname(__file__), "..", "goblin_grid", "assets")


def draw(scale: int) -> Image.Image:
    img = Image.new("RGBA", (16 * scale, 16 * scale), (20, 23, 15, 255))
    d = ImageDraw.Draw(img)
    for x0, y0, x1, y1, c in GOBLIN_RECTS:
        d.rectangle([x0 * scale, (y0 + 1) * scale, (x1 + 1) * scale - 1, (y1 + 2) * scale - 1], fill=c)
    return img


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    big = draw(16)                       # 256 px
    big.save(os.path.join(OUT, "goblin_grid.png"))
    big.save(os.path.join(OUT, "goblin_grid.ico"), sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
    print("icon written")
