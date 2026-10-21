"""Animation delivery and wake input handling against a simulated N3."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import queue
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import Qt

from streamdock_linux.device import DeviceInfo, N3Device
from streamdock_linux.display import DisplayScene
from streamdock_linux.model import DisplayConfig, KeyConfig
from streamdock_linux.runtime import DeviceWorker
from test_protocol import input_fixture


class FakeDevice:
    def __init__(self):
        self.inputs = queue.Queue()
        self.updates = queue.Queue()
        self.writes = []
        self.closed = False

    def open(self):
        return self

    def firmware_version(self):
        return "test"

    def initialize(self, brightness):
        pass

    def write(self, report):
        self.writes.append(report)

    def set_key_images(self, changed):
        self.updates.put(changed)

    def set_background(self, jpeg):
        pass

    def read(self, timeout):
        try:
            return self.inputs.get(timeout=timeout)
        except queue.Empty:
            return b""

    def close(self):
        self.closed = True


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.keys = [KeyConfig(color="#234567") for _ in range(6)]
        self.fake = FakeDevice()
        info = DeviceInfo("/unused", "", "test", True, True, "")
        for replacement in (patch.dict(os.environ, XDG_RUNTIME_DIR=self.directory.name),
                            patch("streamdock_linux.runtime.enumerate_devices", return_value=[info]),
                            patch("streamdock_linux.runtime.N3Device", return_value=self.fake)):
            replacement.start()
            self.addCleanup(replacement.stop)
        self.worker = DeviceWorker()
        self.addCleanup(self.stop_worker)

    def stop_worker(self):
        self.worker.stop()
        self.assertTrue(self.worker.wait(2000))

    def test_screensaver_wake_is_consumed_and_next_press_dispatches(self):
        events = queue.Queue()
        self.worker.event.connect(events.put, Qt.ConnectionType.DirectConnection)
        self.worker.scene(DisplayScene(self.keys, DisplayConfig(screensaver_mode="blank")))
        self.worker.screensaver(True)
        self.worker.start()
        self.assertEqual(len(self.fake.updates.get(timeout=2)), 6)
        self.fake.inputs.put(input_fixture(1, 1))  # wake only
        self.fake.inputs.put(input_fixture(1, 0))  # release is harmless
        self.fake.inputs.put(input_fixture(2, 1))
        released = events.get(timeout=2)
        pressed = events.get(timeout=2)
        self.assertEqual((released.index, released.pressed), (0, False))
        self.assertEqual((pressed.index, pressed.pressed), (1, True))
        self.assertTrue(events.empty())
        self.assertEqual(len(self.fake.updates.get(timeout=2)), 6)

    def test_sleep_wake_resends_static_display(self):
        self.worker.scene(DisplayScene(self.keys, DisplayConfig()))
        self.worker.start()
        self.fake.updates.get(timeout=2)
        self.worker.device_command(b"HAN")
        deadline = time.monotonic() + 2
        while not any(report[6:9] == b"HAN" for report in self.fake.writes) and time.monotonic() < deadline:
            time.sleep(.005)
        self.assertTrue(any(report[6:9] == b"HAN" for report in self.fake.writes))
        self.worker.device_command(b"DIS")
        self.assertEqual(len(self.fake.updates.get(timeout=2)), 6)

    def test_preview_animates_continuously_without_opening_device(self):
        path = Path(self.directory.name) / "icon.gif"
        Image.new("RGB", (64, 64), "red").save(path, save_all=True,
            append_images=[Image.new("RGB", (64, 64), "blue")], duration=100, loop=0)
        self.keys[0].icon = str(path)
        self.worker.preview = True
        frames = queue.Queue()
        self.worker.frames.connect(frames.put, Qt.ConnectionType.DirectConnection)
        self.worker.scene(DisplayScene(self.keys, DisplayConfig()))
        self.worker.start()
        first = frames.get(timeout=2)
        second = frames.get(timeout=2)
        self.assertNotEqual(first[0], second[0])
        self.assertEqual(first[1:], second[1:])
        self.assertTrue(self.fake.updates.empty())
        self.assertFalse(self.fake.writes)


class PartialUploadTests(unittest.TestCase):
    def test_full_panel_upload_waits_for_ack_without_losing_key_input(self):
        device = N3Device(DeviceInfo("/unused", "", "", True, True, ""))
        key_input = input_fixture(2, 1)
        ack = input_fixture(0, 0)
        with patch.object(device, "write") as write, \
                patch.object(device, "_read_raw", side_effect=[key_input, ack]) as read, \
                patch("streamdock_linux.device.time.sleep"):
            device.set_background(b"\xff\xd8\xff\xd9")
            self.assertEqual(read.call_count, 2)
            self.assertEqual(write.call_args_list[0].args[0][6:9], b"LOG")
            self.assertEqual(write.call_args_list[-1].args[0][6:9], b"STP")
            self.assertEqual(device.read(0), key_input)

    def test_bad_panel_image_sends_nothing(self):
        device = N3Device(DeviceInfo("/unused", "", "", True, True, ""))
        with patch.object(device, "write") as write:
            with self.assertRaises(ValueError):
                device.set_background(b"not a JPEG")
            write.assert_not_called()

    def test_invalid_second_image_sends_no_partial_update(self):
        device = N3Device(DeviceInfo("/unused", "", "", True, True, ""))
        with patch.object(device, "write") as write:
            with self.assertRaises(ValueError):
                device.set_key_images({1: b"\xff\xd8\xff\xd9", 2: b"invalid"})
            write.assert_not_called()

    def test_only_requested_lcd_slot_is_transferred(self):
        device = N3Device(DeviceInfo("/unused", "", "", True, True, ""))
        with patch.object(device, "write") as write, patch("streamdock_linux.device.time.sleep"):
            device.set_key_images({3: b"\xff\xd8\xff\xd9"})
            reports = [call.args[0] for call in write.call_args_list]
            self.assertEqual(len(reports), 3)
            self.assertEqual(reports[0][6:9], b"BAT")
            self.assertEqual(reports[0][13], 3)
            self.assertEqual(reports[-1][6:9], b"STP")


if __name__ == "__main__":
    unittest.main()
