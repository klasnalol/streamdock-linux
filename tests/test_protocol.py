"""Independent packet fixtures; these are synthetic, not hardware captures."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamdock_linux import protocol
from streamdock_linux.device import enumerate_devices


class PacketTests(unittest.TestCase):
    def test_handshake_and_brightness_byte_positions(self):
        self.assertEqual(protocol.handshake(), b"\x00HAN" + bytes(1021))
        expected = bytearray(1025)
        expected[1:4] = b"CRT"
        expected[6:9] = b"LIG"
        expected[11] = 73
        self.assertEqual(protocol.brightness(73), bytes(expected))
        self.assertEqual(protocol.brightness(0)[11], 0)
        self.assertEqual(protocol.brightness(100)[11], 100)

    def test_heartbeat_and_finish_tokens_do_not_overlap_fields(self):
        heartbeat = bytearray(1025)
        heartbeat[1:4] = b"CRT"
        heartbeat[6:13] = b"CONNECT"
        self.assertEqual(protocol.heartbeat(), bytes(heartbeat))
        finish = bytearray(1025)
        finish[1:4] = b"CRT"
        finish[6:9] = b"STP"
        self.assertEqual(protocol.finish(), bytes(finish))

    def test_invalid_brightness_and_oversized_report(self):
        for value in (-1, 101, True, 1.5, "50"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                protocol.brightness(value)
        with self.assertRaises(ValueError):
            protocol.report(bytes(1025))

    def test_jpeg_header_has_big_endian_length_and_one_based_key(self):
        jpeg = b"\xff\xd8" + b"x" * 1021 + b"\xff\xd9"
        packets = list(protocol.image_reports(6, jpeg))
        expected = bytearray(1025)
        expected[1:4] = b"CRT"
        expected[6:9] = b"BAT"
        expected[11:14] = b"\x04\x01\x06"
        self.assertEqual(packets[0], bytes(expected))
        self.assertEqual(packets[1], b"\x00" + jpeg[:1024])
        self.assertEqual(packets[2], b"\x00" + jpeg[1024:] + bytes(1023))

    def test_exact_jpeg_chunk_boundary_does_not_add_empty_packet(self):
        for size, expected_chunks in ((4, 1), (1023, 1), (1024, 1), (1025, 2),
                                      (2048, 2), (65535, 64)):
            with self.subTest(size=size):
                jpeg = b"\xff\xd8" + b"x" * (size - 4) + b"\xff\xd9"
                packets = list(protocol.image_reports(1, jpeg))
                self.assertEqual(len(packets), expected_chunks + 1)
                self.assertTrue(all(len(packet) == 1025 for packet in packets))
                combined = b"".join(packet[1:] for packet in packets[1:])
                self.assertEqual(combined[:size], jpeg)
                self.assertEqual(combined[size:], bytes(len(combined) - size))

    def test_bad_image_and_non_lcd_keys_are_rejected(self):
        for key, jpeg in ((0, b"\xff\xd8\xff\xd9"), (7, b"\xff\xd8\xff\xd9"),
                          (1, b"not jpeg"), (1, b"\xff\xd8missing-end"),
                          (1, b"\xff\xd8" + bytes(65532) + b"\xff\xd9")):
            with self.subTest(key=key, size=len(jpeg)), self.assertRaises(ValueError):
                list(protocol.image_reports(key, jpeg))

    def test_full_panel_header_has_32bit_size_and_location_one(self):
        jpeg = b"\xff\xd8" + bytes(65536) + b"\xff\xd9"
        packets = list(protocol.background_reports(jpeg))
        header = packets[0][1:]
        self.assertEqual(header[:3], b"CRT")
        self.assertEqual(header[5:8], b"LOG")
        self.assertEqual(int.from_bytes(header[8:12], "big"), len(jpeg))
        self.assertEqual(header[12], 1)
        self.assertEqual(b"".join(packet[1:] for packet in packets[1:])[:len(jpeg)], jpeg)
        self.assertTrue(protocol.is_upload_ack(input_fixture(0, 0)))
        self.assertFalse(protocol.is_upload_ack(input_fixture(1, 1)))


def input_fixture(code, state):
    # Vendor envelopes have ACK at 0, OK at 5, control at 9 and state at 10.
    return b"ACK\x00\x00OK\x00\x00" + bytes([code, state]) + bytes(501)


class DecoderTests(unittest.TestCase):
    def test_lcd_and_round_button_press_release(self):
        for index, code in enumerate((1, 2, 3, 4, 5, 6, 0x25, 0x30, 0x31)):
            with self.subTest(index=index):
                pressed = protocol.decode_input(input_fixture(code, 1))
                self.assertEqual((pressed.index, pressed.pressed, pressed.rotary), (index, True, False))
                for state in (0, 2):
                    released = protocol.decode_input(input_fixture(code, state))
                    self.assertFalse(released.pressed)

    def test_knob_press_conventions_never_dispatch_both_edges(self):
        for convention in (0, 1):
            for index, code in enumerate((0x33, 0x34, 0x35), start=9):
                with self.subTest(convention=convention, code=code):
                    states = [protocol.decode_input(input_fixture(code, state), knob_press_state=convention)
                              for state in (0, 1, 2)]
                    self.assertEqual(sum(event.pressed for event in states), 1)
                    self.assertTrue(states[convention].pressed)
                    self.assertTrue(all(event.index == index for event in states))
                    self.assertTrue(all(not event.rotary for event in states))
        self.assertFalse(protocol.decode_input(input_fixture(0x33, 0)).pressed)
        self.assertTrue(protocol.decode_input(input_fixture(0x33, 1)).pressed)

    def test_rotary_directions_have_distinct_binding_indices(self):
        for index, code in enumerate((0x90, 0x91, 0x60, 0x61, 0x50, 0x51), start=12):
            with self.subTest(code=code):
                event = protocol.decode_input(input_fixture(code, 0))
                self.assertEqual((event.index, event.pressed, event.rotary, event.code),
                                 (index, True, True, code))

    def test_unknown_reply_code_state_and_truncated_payload_are_ignored(self):
        for payload in (b"", b"ACK", b"HANDLER", input_fixture(0x7f, 1),
                        input_fixture(1, 255), input_fixture(1, 3),
                        b"NAK" + input_fixture(1, 1)[3:],
                        input_fixture(1, 1)[:5] + b"NO" + input_fixture(1, 1)[7:],
                        input_fixture(1, 1)[:10]):
            with self.subTest(payload=payload[:11]):
                self.assertIsNone(protocol.decode_input(payload))

    def test_bad_knob_convention_is_a_configuration_error(self):
        for value in (-1, 2, True, "0"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                protocol.decode_input(input_fixture(1, 1), knob_press_state=value)


class EnumerationTests(unittest.TestCase):
    def test_only_matching_vendor_interface_is_returned(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            sysfs, dev = base / "sys", base / "dev"
            dev.mkdir()
            def fixture(name, identity, descriptor):
                device = sysfs / name / "device"
                device.mkdir(parents=True)
                (device / "uevent").write_text(
                    f"HID_ID={identity}\nHID_NAME=Test N3\nHID_UNIQ=serial-demo\nHID_PHYS=usb-test/input2\n")
                (device / "report_descriptor").write_bytes(descriptor)
                (dev / name).touch()
            vendor_descriptor = b"\x06\x00\xff\x96\x00\x04\x91\x02\x96\x00\x02\x81\x02"
            fixture("hidraw0", "0003:00006603:00001002", vendor_descriptor)
            fixture("hidraw1", "0003:00006603:00001002", b"\x05\x01\x09\x06")
            fixture("hidraw2", "0003:00006603:00009999", vendor_descriptor)
            fixture("hidraw3", "malformed", vendor_descriptor)
            with patch("streamdock_linux.device.os.access", return_value=False):
                devices = enumerate_devices(sysfs, dev)
            self.assertEqual(len(devices), 1)
            info = devices[0]
            self.assertEqual(info.path, str(dev / "hidraw0"))
            self.assertEqual(info.serial, "serial-demo")
            self.assertFalse(info.readable)
            self.assertFalse(info.writable)

    def test_absent_sysfs_returns_empty_list(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(enumerate_devices(Path(directory) / "absent"), [])


if __name__ == "__main__":
    unittest.main()
