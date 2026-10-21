"""Orientation fixtures use original asymmetric artwork, not vendor assets."""

import io
from pathlib import Path
import tempfile
import unittest

from PIL import Image, ImageDraw

from streamdock_linux.model import KeyConfig
from streamdock_linux.render import image_jpeg, key_jpeg


class RenderingTests(unittest.TestCase):
    def test_busy_animated_tile_fits_native_frame_budget(self):
        import random
        source = Image.frombytes("RGB", (64, 64), random.Random(17).randbytes(64 * 64 * 3))
        encoded = image_jpeg(source, max_bytes=3000)
        self.assertLessEqual(len(encoded), 3000)
        with Image.open(io.BytesIO(encoded)) as decoded:
            self.assertEqual(decoded.size, (64, 64))
            decoded.load()

    def test_n3_wire_jpeg_rotates_top_marker_clockwise_to_right(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "asymmetric.png"
            image = Image.new("RGB", (64, 64), "blue")
            ImageDraw.Draw(image).rectangle((0, 0, 63, 31), fill="red")
            image.save(path)
            encoded = key_jpeg(KeyConfig(icon=str(path)))
            with Image.open(io.BytesIO(encoded)) as wire:
                self.assertEqual(wire.size, (64, 64))
                left, right = wire.getpixel((16, 32)), wire.getpixel((48, 32))
            self.assertGreater(right[0], 230)
            self.assertLess(right[2], 25)
            self.assertGreater(left[2], 230)
            self.assertLess(left[0], 25)


if __name__ == "__main__":
    unittest.main()
