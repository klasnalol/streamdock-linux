"""Media fixtures are drawn here; no artwork or videos come from the vendor."""

import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from streamdock_linux.media import Clip, Frame, MediaError, _read_video, load_clip


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def gif(self, name="colors.gif", durations=(100, 300)):
        path = self.root / name
        first = Image.new("RGB", (12, 12), "red")
        second = Image.new("RGB", (12, 12), "blue")
        first.save(path, save_all=True, append_images=[second], duration=list(durations), loop=1)
        return path

    def test_unequal_frame_durations_loop_on_monotonic_timeline(self):
        clip = load_clip(self.gif(), (8, 8))
        self.assertTrue(clip.animated)
        self.assertEqual(clip.size, (8, 8))
        self.assertAlmostEqual(clip.duration, 0.4)
        self.assertEqual(clip.frame_at(0).getpixel((0, 0)), (255, 0, 0))
        self.assertEqual(clip.frame_at(0.1).getpixel((0, 0)), (0, 0, 255))
        self.assertEqual(clip.frame_at(0.399).getpixel((0, 0)), (0, 0, 255))
        self.assertEqual(clip.frame_at(4.01).getpixel((0, 0)), (255, 0, 0))
        self.assertAlmostEqual(clip.next_delay(0.05), 0.05)
        self.assertAlmostEqual(clip.next_delay(0.15), 0.25)
        self.assertEqual(clip.frame_index_at(-1), 0)
        with self.assertRaises(ValueError):
            clip.frame_at(math.nan)

    def test_frame_delays_are_bounded(self):
        clip = load_clip(self.gif(durations=(10, 20_000)), (8, 8))
        self.assertEqual([frame.duration for frame in clip.frames], [0.04, 10.0])

    def test_cover_crops_center_and_contain_letterboxes(self):
        path = self.root / "wide.png"
        image = Image.new("RGB", (30, 10), "red")
        ImageDraw.Draw(image).rectangle((10, 0, 19, 9), fill="blue")
        image.save(path)
        cover = load_clip(path, (10, 10))
        contain = load_clip(path, (30, 30), fit="contain")
        self.assertFalse(cover.animated)
        self.assertEqual(cover.frame_at(100).getpixel((4, 4)), (0, 0, 255))
        self.assertTrue(math.isinf(cover.next_delay(10)))
        self.assertEqual(contain.frame_at(0).getpixel((15, 0)), (0, 0, 0))
        self.assertEqual(contain.frame_at(0).getpixel((15, 15)), (0, 0, 255))

    def test_transparency_is_composited_on_black(self):
        path = self.root / "alpha.png"
        Image.new("RGBA", (8, 8), (255, 0, 0, 128)).save(path)
        image = load_clip(path, (8, 8)).frame_at(0)
        self.assertEqual(image.mode, "RGB")
        self.assertEqual(image.getpixel((4, 4)), (128, 0, 0))

    def test_gif_partial_updates_preserve_previous_frame(self):
        path = self.root / "composited.gif"
        palette = [0, 0, 0, 255, 0, 0, 0, 255, 0] + [0] * (768 - 9)
        first = Image.new("P", (12, 12), 0)
        first.putpalette(palette)
        ImageDraw.Draw(first).rectangle((0, 0, 3, 3), fill=1)
        second = Image.new("P", (12, 12), 0)
        second.putpalette(palette)
        ImageDraw.Draw(second).rectangle((8, 8, 11, 11), fill=2)
        first.save(path, save_all=True, append_images=[second], transparency=0,
                   duration=[100, 100], disposal=1, optimize=False)
        clip = load_clip(path, (12, 12))
        self.assertEqual(clip.frames[1].image.getpixel((1, 1)), (255, 0, 0))
        self.assertEqual(clip.frames[1].image.getpixel((10, 10)), (0, 255, 0))

    def test_animated_webp(self):
        path = self.root / "colors.webp"
        try:
            Image.new("RGB", (8, 8), "red").save(
                path, save_all=True, append_images=[Image.new("RGB", (8, 8), "blue")],
                duration=[80, 240], lossless=True,
            )
        except (OSError, KeyError):
            self.skipTest("Pillow was compiled without animated WebP")
        clip = load_clip(path, (8, 8))
        self.assertEqual(len(clip.frames), 2)
        self.assertAlmostEqual(clip.duration, 0.32)
        self.assertEqual(clip.frame_at(0.1).getpixel((0, 0)), (0, 0, 255))

    def test_frame_duration_and_pixel_limits_reject_whole_clip(self):
        path = self.gif()
        with self.assertRaisesRegex(MediaError, "exceeds 1 frames"):
            load_clip(path, (8, 8), max_frames=1)
        with self.assertRaisesRegex(MediaError, "exceeds 0.2 seconds"):
            load_clip(path, (8, 8), max_duration=0.2)
        with self.assertRaisesRegex(MediaError, "source pixels"):
            load_clip(path, (8, 8), max_pixels=100)
        with patch("streamdock_linux.media._DECODED_BYTE_LIMIT", 250):
            with self.assertRaisesRegex(MediaError, "Decoded animation"):
                load_clip(path, (8, 8))

    def test_corrupt_and_missing_media_are_explicit_errors(self):
        path = self.root / "bad.gif"
        path.write_bytes(b"not a GIF")
        with self.assertRaisesRegex(MediaError, "Cannot read image"):
            load_clip(path, (8, 8))
        with self.assertRaisesRegex(MediaError, "does not exist"):
            load_clip(self.root / "missing.gif", (8, 8))
        with self.assertRaises(MediaError):
            load_clip("https://example.invalid/a.gif", (8, 8))

    def test_invalid_options_fail_before_allocating(self):
        path = self.gif()
        for options in ({"size": (0, 8)}, {"size": (True, 8)}, {"fit": "stretch"},
                        {"max_frames": 0}, {"max_duration": math.inf}, {"max_pixels": 0}):
            with self.subTest(options=options), self.assertRaises(MediaError):
                load_clip(path, **({"size": (8, 8)} | options))

    def test_clip_requires_consistent_frames(self):
        with self.assertRaises(MediaError):
            Clip(())
        with self.assertRaises(MediaError):
            Clip((Frame(Image.new("RGB", (8, 8)), -1),))
        with self.assertRaises(MediaError):
            Clip((Frame(Image.new("RGBA", (8, 8)), 1),))

    def test_subprocess_output_is_bounded_and_child_is_reaped(self):
        with self.assertRaisesRegex(MediaError, "limit"):
            _read_video([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'x' * 10000)"],
                        byte_limit=100, timeout=5)

    def test_subprocess_timeout_kills_child(self):
        with self.assertRaisesRegex(MediaError, "timed out"):
            _read_video([sys.executable, "-c", "import time; time.sleep(10)"],
                        byte_limit=100, timeout=0.05)

    def test_cancelled_image_load_stops_before_decoding(self):
        cancel = threading.Event()
        cancel.set()
        with patch("streamdock_linux.media._fit_image") as fit:
            with self.assertRaisesRegex(MediaError, "Media loading cancelled"):
                load_clip(self.gif(), (8, 8), cancel=cancel)
        fit.assert_not_called()

    def test_image_loading_checks_cancel_between_frames(self):
        from streamdock_linux.media import _fit_image
        cancel = threading.Event()

        def fit_and_cancel(*args):
            result = _fit_image(*args)
            cancel.set()
            return result

        with patch("streamdock_linux.media._fit_image", side_effect=fit_and_cancel) as fit:
            with self.assertRaisesRegex(MediaError, "Media loading cancelled"):
                load_clip(self.gif(), (8, 8), cancel=cancel)
        self.assertEqual(fit.call_count, 1)

    def test_cancel_active_subprocess_kills_and_reaps_child(self):
        # Cover both stdout polling and the wait after stdout has already closed.
        for script in ("import time; time.sleep(10)",
                       "import os,time; os.close(1); time.sleep(10)"):
            with self.subTest(script=script):
                cancel = threading.Event()
                processes = []
                timers = []
                popen = subprocess.Popen

                def start(*args, **kwargs):
                    process = popen(*args, **kwargs)
                    processes.append(process)
                    timer = threading.Timer(0.05, cancel.set)
                    timers.append(timer)
                    timer.start()
                    return process

                started = time.monotonic()
                try:
                    with patch("streamdock_linux.media.subprocess.Popen", side_effect=start):
                        with self.assertRaisesRegex(MediaError, "Media loading cancelled"):
                            _read_video([sys.executable, "-c", script], 100, 5, cancel=cancel)
                finally:
                    for timer in timers:
                        timer.cancel()
                        timer.join()
                self.assertLess(time.monotonic() - started, 2)
                self.assertEqual(len(processes), 1)
                self.assertIsNotNone(processes[0].poll())
                self.assertLess(processes[0].returncode, 0)
                self.assertTrue(processes[0].stdout.closed)

    def test_cancel_video_probe_uses_same_bounded_reader(self):
        cancel = threading.Event()
        path = self.root / "probe.mp4"
        path.write_bytes(b"dummy")
        processes = []
        timers = []
        popen = subprocess.Popen

        def probe(*args, **kwargs):
            self.assertEqual(args[0][0], "ffprobe")
            process = popen([sys.executable, "-c", "import time; time.sleep(10)"], **kwargs)
            processes.append(process)
            timer = threading.Timer(0.05, cancel.set)
            timers.append(timer)
            timer.start()
            return process

        try:
            with patch("streamdock_linux.media.shutil.which", return_value="/tool"), \
                    patch("streamdock_linux.media.subprocess.Popen", side_effect=probe):
                with self.assertRaisesRegex(MediaError, "Media loading cancelled"):
                    load_clip(path, (8, 8), cancel=cancel)
        finally:
            for timer in timers:
                timer.cancel()
                timer.join()
        self.assertEqual(len(processes), 1)
        self.assertIsNotNone(processes[0].poll())

    def test_video_requires_optional_system_tools(self):
        path = self.root / "clip.mp4"
        path.write_bytes(b"dummy")
        with patch("streamdock_linux.media.shutil.which", return_value=None):
            with self.assertRaisesRegex(MediaError, "ffmpeg and ffprobe"):
                load_clip(path, (8, 8))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg is optional")
    def test_local_video_with_spaces_is_decoded_and_duration_checked(self):
        path = self.root / "clip with spaces $literal.mp4"
        result = subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=32x16:r=10:d=0.4",
             "-threads", "1", "-pix_fmt", "yuv420p", str(path)],
            capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        clip = load_clip(path, (16, 16))
        self.assertEqual(len(clip.frames), 4)
        self.assertAlmostEqual(clip.duration, 0.4)
        self.assertGreater(clip.frame_at(0.2).getpixel((8, 8))[0], 240)
        with self.assertRaisesRegex(MediaError, "exceeds 0.2 seconds"):
            load_clip(path, (16, 16), max_duration=0.2)
        with self.assertRaisesRegex(MediaError, "exceeds 2 frames"):
            load_clip(path, (16, 16), max_frames=2)


if __name__ == "__main__":
    unittest.main()
