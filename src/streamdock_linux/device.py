"""Direct Linux hidraw I/O. No vendor libraries, firmware, or subprocesses."""

from dataclasses import asdict, dataclass
from collections import deque
import os
import fcntl
from pathlib import Path
import select
import threading
import time

from . import protocol


class DeviceAccessError(OSError):
    pass


@dataclass(frozen=True)
class DeviceInfo:
    path: str
    serial: str
    name: str
    readable: bool
    writable: bool
    interface: str

    def to_dict(self):
        return asdict(self)


def enumerate_devices(sysfs: Path = Path("/sys/class/hidraw"), dev: Path = Path("/dev")) -> list[DeviceInfo]:
    found = []
    if not sysfs.exists():
        return found
    for node in sorted(sysfs.glob("hidraw*")):
        try:
            info = dict(line.split("=", 1) for line in (node / "device/uevent").read_text().splitlines() if "=" in line)
            _, vendor, product = info.get("HID_ID", "::").split(":")
            if (int(vendor, 16), int(product, 16)) != (protocol.VENDOR_ID, protocol.PRODUCT_ID):
                continue
            # The keyboard interface belongs to the kernel/compositor. Open only
            # the vendor interface, identified by its report descriptor.
            desc = (node / "device/report_descriptor").read_bytes()
            if b"\x96\x00\x04\x91" not in desc or b"\x96\x00\x02\x81" not in desc:
                continue
            path = dev / node.name
            found.append(DeviceInfo(str(path), info.get("HID_UNIQ", ""),
                                    info.get("HID_NAME", "Mirabox N3"),
                                    os.access(path, os.R_OK), os.access(path, os.W_OK),
                                    info.get("HID_PHYS", "")))
        except (OSError, ValueError):
            continue
    return found


class N3Device:
    def __init__(self, info: DeviceInfo):
        self.info = info
        self.fd: int | None = None
        self._write_lock = threading.RLock()
        self._deferred_input = deque()

    def open(self):
        try:
            self.fd = os.open(self.info.path, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        except PermissionError as error:
            raise DeviceAccessError(f"Access denied to {self.info.path}. Install packaging/70-streamdock-n3.rules and reconnect the N3.") from error
        return self

    def close(self):
        with self._write_lock:
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
            self._deferred_input.clear()

    def write(self, packet: bytes):
        if len(packet) != protocol.OUTPUT_SIZE + 1 or packet[0] != 0:
            raise ValueError("Expected a zero report number and 1024-byte payload")
        with self._write_lock:
            if self.fd is None:
                raise OSError("N3 is disconnected")
            deadline = time.monotonic() + 2
            while True:
                try:
                    count = os.write(self.fd, packet)
                    if count != len(packet):
                        raise OSError(f"Short HID report: {count}/{len(packet)}")
                    return
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("N3 did not accept the HID report")
                    select.select([], [self.fd], [], 0.05)

    def read(self, timeout: float = 0.1) -> bytes:
        if self._deferred_input:
            return self._deferred_input.popleft()
        return self._read_raw(timeout)

    def _read_raw(self, timeout: float) -> bytes:
        if self.fd is None:
            return b""
        if select.select([self.fd], [], [], timeout)[0]:
            try:
                return os.read(self.fd, protocol.INPUT_SIZE)
            except BlockingIOError:
                pass
        return b""

    def set_background(self, jpeg: bytes):
        """Set the full 320×240 panel, preserving controls received during ACK.

        This stored backdrop is updated on scene/idle changes, rather than on
        every animation frame. Live animation uses the indexed LCD regions.
        """
        packets = list(protocol.background_reports(jpeg))
        with self._write_lock:
            self.write(packets[0])
            time.sleep(.02)
            for packet in packets[1:]:
                self.write(packet)
                time.sleep(.002)
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                payload = self._read_raw(min(.03, max(0, deadline - time.monotonic())))
                if protocol.is_upload_ack(payload):
                    self.write(protocol.finish())
                    return
                if payload:
                    self._deferred_input.append(payload)
            raise TimeoutError("N3 did not acknowledge the panel background")

    def firmware_version(self) -> str:
        """Read HID input report zero through GET_REPORT, without device writes."""
        if self.fd is None:
            raise OSError("N3 is disconnected")
        buffer = bytearray(protocol.INPUT_SIZE + 1)
        # Linux HIDIOCGINPUT(len): _IOC(_IOC_READ|_IOC_WRITE, 'H', 0x0a, len).
        request = (3 << 30) | (len(buffer) << 16) | (ord("H") << 8) | 0x0A
        count = fcntl.ioctl(self.fd, request, buffer, True)
        return bytes(buffer[1:max(1, count)]).split(b"\0", 1)[0].decode("ascii", errors="replace")

    def initialize(self, level: int = 75):
        self.write(protocol.handshake())
        self.write(protocol.command(b"DIS"))
        self.write(protocol.brightness(level))
        self.write(protocol.command(b"VER"))

    def set_images(self, images: list[bytes]):
        if len(images) != 6:
            raise ValueError("Expected six rendered key images")
        self.set_key_images(dict(enumerate(images, 1)))

    def set_key_images(self, images: dict[int, bytes]):
        # Validate the entire update before sending any header to the device.
        if any(type(key) is not int or not 1 <= key <= 6 for key in images):
            raise ValueError("LCD image indices must be 1 through 6")
        packets = [(key, list(protocol.image_reports(key, jpeg))) for key, jpeg in sorted(images.items())]
        if not packets:
            return
        # Prevent heartbeats/brightness from interleaving JPEG payload packets.
        with self._write_lock:
            for key, reports in packets:
                for packet in reports:
                    self.write(packet)
                    time.sleep(0.002)
            self.write(protocol.finish())

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()
