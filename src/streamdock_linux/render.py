"""Render user-selected artwork and original text tiles in memory."""

import io
import textwrap
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .protocol import KEY_PIXELS


@lru_cache(maxsize=16)
def _font(size):
    for path in ("/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(path).is_file():
            return ImageFont.truetype(path, max(10, size // 6))
    return ImageFont.load_default(size=max(10, size // 6))


def key_image(key, size: int = KEY_PIXELS, *, artwork=None, background=None) -> Image.Image:
    image = (ImageOps.fit(background.convert("RGB"), (size, size)) if background is not None
             else Image.new("RGB", (size, size), key.color))
    if artwork is not None:
        tile = ImageOps.fit(artwork.convert("RGBA"), (size, size))
        image.paste(tile, (0, 0), tile)
    elif key.icon:
        path = Path(key.icon).expanduser()
        if path.is_file():
            with Image.open(path) as source:
                if source.width * source.height > 32_000_000:
                    raise ValueError("Icon is too large")
                tile = ImageOps.fit(source.convert("RGBA"), (size, size))
                image.paste(tile, (0, 0), tile)
    if key.title:
        draw = ImageDraw.Draw(image, "RGBA")
        font = _font(size)
        lines = textwrap.wrap(key.title, width=9, max_lines=3, placeholder="…") or [""]
        text = "\n".join(lines)
        if key.icon or artwork is not None or background is not None:
            draw.rectangle((0, size * .56, size, size), fill=(0, 0, 0, 170))
            y = size * .78
        else:
            y = size * .5
        draw.multiline_text((size / 2, y), text, font=font, fill="white", anchor="mm", align="center", spacing=2)
    return image


def key_jpeg(key, rotation: int = -90) -> bytes:
    image = key_image(key)
    return image_jpeg(image, rotation)


def image_jpeg(image: Image.Image, rotation: int = -90, *, max_bytes: int | None = None) -> bytes:
    if rotation:
        image = image.rotate(rotation, expand=True)
    for quality in range(90, 0, -10):
        output = io.BytesIO()
        image.save(output, "JPEG", quality=quality, subsampling=0)
        encoded = output.getvalue()
        if max_bytes is None or len(encoded) <= max_bytes:
            return encoded
    raise ValueError(f"JPEG cannot fit within {max_bytes} bytes")
