"""N3 wire records, independently implemented from documented observations.

Offsets below refer to the USB payload. Linux hidraw writes additionally need
the leading zero report number. See docs/protocol.md for evidence and limits.
"""

from dataclasses import dataclass
from collections.abc import Iterator

VENDOR_ID = 0x6603
PRODUCT_ID = 0x1002
OUTPUT_SIZE = 1024
INPUT_SIZE = 512
KEY_PIXELS = 64

# Our binding order: LCDs, round buttons, knob presses, then L/R per knob.
INPUT_CODES = (1, 2, 3, 4, 5, 6, 0x25, 0x30, 0x31, 0x33, 0x34, 0x35,
               0x90, 0x91, 0x60, 0x61, 0x50, 0x51)
CODE_TO_INDEX = {code: index for index, code in enumerate(INPUT_CODES)}


@dataclass(frozen=True)
class InputEvent:
    index: int
    pressed: bool
    rotary: bool = False
    code: int = 0
    state: int = 0


def report(payload: bytes) -> bytes:
    if len(payload) > OUTPUT_SIZE:
        raise ValueError("HID payload exceeds 1024 bytes")
    return b"\0" + payload.ljust(OUTPUT_SIZE, b"\0")


def command(token: bytes, fields: bytes = b"", offset: int = 10) -> bytes:
    if not 1 <= len(token) <= 14 or not 8 <= offset <= OUTPUT_SIZE:
        raise ValueError("Invalid command layout")
    payload = bytearray(OUTPUT_SIZE)
    payload[:3] = b"CRT"
    payload[5:5 + len(token)] = token
    if offset + len(fields) > OUTPUT_SIZE:
        raise ValueError("Command fields exceed report")
    payload[offset:offset + len(fields)] = fields
    return report(bytes(payload))


def handshake() -> bytes:
    return report(b"HAN")


def heartbeat() -> bytes:
    return command(b"CONNECT")


def brightness(value: int) -> bytes:
    if type(value) is not int or not 0 <= value <= 100:
        raise ValueError("Brightness must be an integer from 0 to 100")
    return command(b"LIG", bytes([value]))


def finish() -> bytes:
    return command(b"STP")


def image_reports(key: int, jpeg: bytes) -> Iterator[bytes]:
    """Legacy BAT transfer. JPEG is already oriented for this N3 firmware."""
    if not 1 <= key <= 6:
        raise ValueError("Only the six LCD buttons accept key images")
    if not 4 <= len(jpeg) <= 65535 or not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
        raise ValueError("Expected a JPEG of at most 65535 bytes")
    yield command(b"BAT", len(jpeg).to_bytes(2, "big") + bytes([key]))
    for offset in range(0, len(jpeg), OUTPUT_SIZE):
        yield report(jpeg[offset:offset + OUTPUT_SIZE])


def background_reports(jpeg: bytes) -> Iterator[bytes]:
    """N3V25 whole-panel JPEG, LOG location 1 (not a firmware upload)."""
    if not 4 <= len(jpeg) <= 1024 * 1024 or not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
        raise ValueError("Expected a panel JPEG of at most 1 MiB")
    yield command(b"LOG", len(jpeg).to_bytes(4, "big") + b"\x01", offset=8)
    for offset in range(0, len(jpeg), OUTPUT_SIZE):
        yield report(jpeg[offset:offset + OUTPUT_SIZE])


def is_upload_ack(payload: bytes) -> bool:
    return len(payload) >= 11 and payload[:3] == b"ACK" and payload[5:7] == b"OK" and payload[9] == 0


def decode_input(payload: bytes, *, knob_press_state: int = 1) -> InputEvent | None:
    """Decode the vendor ACK/OK event envelope, ignoring other device replies.

    Firmware sources disagree on knob press state (0 vs 1). Select one explicit
    convention, defaulting to the observed V25 N3 firmware's state 1, so a
    press/release pair cannot execute an action twice. LCD/button state 1 is
    press, 0/2 release. Rotary reports are discrete detents.
    """
    if type(knob_press_state) is not int or knob_press_state not in (0, 1):
        raise ValueError("Knob press state must be 0 or 1")
    if len(payload) < 11 or payload[:3] != b"ACK" or payload[5:7] != b"OK":
        return None
    code, state = payload[9:11]
    index = CODE_TO_INDEX.get(code)
    if index is None or state not in (0, 1, 2):
        return None
    rotary = index >= 12
    pressed = rotary or (state == knob_press_state if index >= 9 else state == 1)
    return InputEvent(index, pressed, rotary, code, state)
