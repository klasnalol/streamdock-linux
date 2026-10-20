"""Render user-selected artwork and original text tiles in memory."""

import io
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .protocol import KEY_PIXELS


def key_image(key, size: int = KEY_PIXELS) -> Image.Image:
    image = Image.new("RGB", (size, size), key.color)
    if key.icon:
        path = Path(key.icon).expanduser()
        if path.is_file():
            with Image.open(path) as source:
                if source.width * source.height > 32_000_000:
                    raise ValueError("Icon is too large")
                tile = ImageOps.fit(source.convert("RGBA"), (size, size))
                image.paste(tile, (0, 0), tile)
    if key.title:
        draw = ImageDraw.Draw(image, "RGBA")
        font = None
        for path in ("/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
                     "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
            if Path(path).is_file():
                font = ImageFont.truetype(path, max(10, size // 6))
                break
        if font is None:
            font = ImageFont.load_default(size=max(10, size // 6))
        lines = textwrap.wrap(key.title, width=9, max_lines=3, placeholder="…") or [""]
        text = "\n".join(lines)
        if key.icon:
            draw.rectangle((0, size * .56, size, size), fill=(0, 0, 0, 170))
            y = size * .78
        else:
            y = size * .5
        draw.multiline_text((size / 2, y), text, font=font, fill="white", anchor="mm", align="center", spacing=2)
    return image


def key_jpeg(key, rotation: int = -90) -> bytes:
    image = key_image(key)
    if rotation:
        image = image.rotate(rotation, expand=True)
    output = io.BytesIO()
    image.save(output, "JPEG", quality=90, subsampling=0)
    return output.getvalue()
