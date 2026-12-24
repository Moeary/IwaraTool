"""The pictures inside a demo audio work: generated scenes with some detail, each of another size.

Nothing here is a real picture: shelves of books, a rainy window and a lamp, drawn with random numbers.
"""
from __future__ import annotations

import io
import math
import random
from functools import lru_cache

SIZES = {"Cover.jpg": (1120, 840), "Scene 1.jpg": (1200, 800), "Scene 2.jpg": (2400, 1600), "Scene 3.jpg": (1000, 1500)}
_WOOD = ((58, 38, 30), (74, 50, 38))
_BOOKS = ((146, 66, 58), (196, 142, 78), (66, 98, 112), (92, 112, 78), (208, 188, 152), (112, 78, 122), (52, 62, 92))


@lru_cache(maxsize=16)
def scene(path: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFilter

    name = path.rsplit("/", 1)[-1]
    width, height = SIZES.get(name, (1200, 800))
    rng = random.Random(path)
    image = Image.new("RGB", (width, height), _WOOD[0])
    draw = ImageDraw.Draw(image)
    unit = min(width, height) / 100
    shelf = unit * 26
    window = (width * 0.58, height * 0.08, width * 0.94, height * 0.7) if width > height else \
        (width * 0.2, height * 0.06, width * 0.8, height * 0.42)
    top = 0.0
    while top < height:  # shelves of books, some leaning
        x = 0.0
        while x < width:
            thick, tall = rng.uniform(2.2, 5.2) * unit, rng.uniform(0.66, 0.92) * shelf
            color = tuple(max(0, min(255, part + rng.randint(-16, 16))) for part in rng.choice(_BOOKS))
            lean = rng.choice((0, 0, 0, 0, 1.6)) * unit
            foot = top + shelf - unit * 1.6
            draw.polygon([(x + lean, foot - tall), (x + lean + thick, foot - tall), (x + thick, foot), (x, foot)], fill=color)
            band = foot - tall * rng.uniform(0.6, 0.85)
            draw.line([(x + lean * 0.7, band), (x + lean * 0.7 + thick, band)], fill=tuple(min(255, c + 50) for c in color),
                      width=max(1, round(unit * 0.5)))
            x += thick + rng.uniform(0.1, 0.5) * unit
        draw.rectangle((0, top + shelf - unit * 1.6, width, top + shelf), fill=_WOOD[1])
        top += shelf
    left, up, right, down = window
    draw.rectangle((left - unit * 2, up - unit * 2, right + unit * 2, down + unit * 2), fill=_WOOD[1])
    night = Image.new("RGB", (round(right - left), round(down - up)))
    sky = ImageDraw.Draw(night)
    for y in range(night.height):
        part = y / night.height
        sky.line([(0, y), (night.width, y)], fill=(round(22 + 40 * part), round(32 + 52 * part), round(72 + 58 * part)))
    for _ in range(26):  # lights of the town behind the rain
        r, cx, cy = rng.uniform(1.2, 4) * unit, rng.uniform(0, night.width), rng.uniform(0.55, 0.95) * night.height
        sky.ellipse((cx - r, cy - r, cx + r, cy + r), fill=rng.choice(((250, 206, 122), (244, 152, 110), (170, 208, 240))))
    night = night.filter(ImageFilter.GaussianBlur(unit * 0.9))
    rain = ImageDraw.Draw(night)
    for _ in range(220):
        x, y, length = rng.uniform(0, night.width), rng.uniform(0, night.height), rng.uniform(2, 9) * unit
        rain.line([(x, y), (x - length * 0.16, y + length)], fill=(176, 200, 228), width=max(1, round(unit * 0.16)))
    image.paste(night, (round(left), round(up)))
    middle = (left + right) / 2
    draw.rectangle((middle - unit * 0.7, up, middle + unit * 0.7, down), fill=_WOOD[1])
    draw.rectangle((left, (up + down) / 2 - unit * 0.7, right, (up + down) / 2 + unit * 0.7), fill=_WOOD[1])
    light = Image.new("L", (width // 4, height // 4), 0)  # a lamp at the left
    glow = ImageDraw.Draw(light)
    cx, cy, reach = light.width * 0.24, light.height * 0.5, math.hypot(*light.size) * 0.42
    for step in range(40):
        r = reach * (1 - step / 40)
        glow.ellipse((cx - r, cy - r, cx + r, cy + r), fill=round(170 * (step / 40) ** 1.5))
    warm = Image.new("RGB", image.size, (255, 206, 138))
    image = Image.composite(Image.blend(image, warm, 0.55), Image.eval(image, lambda part: round(part * 0.62)),
                            light.resize(image.size, Image.BICUBIC))
    data = io.BytesIO()
    image.save(data, "JPEG", quality=88)
    return data.getvalue()
