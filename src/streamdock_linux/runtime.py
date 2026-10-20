"""Background device loop and shared profile navigation for GUI and daemon."""

from concurrent.futures import ThreadPoolExecutor
import copy
import fcntl
import os
from pathlib import Path
import queue
import threading
import time

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from . import protocol
from .actions import ActionRunner
from .device import N3Device, enumerate_devices
from .model import AppConfig, ConfigStore
from .obs import execute_obs
from .render import key_jpeg


class DeviceWorker(QThread):
    status = Signal(str, bool)
    event = Signal(object)
    raw = Signal(str)

    def __init__(self, preview=False, knob_press_state=1, parent=None):
        super().__init__(parent)
        self.preview = preview
        self.knob_press_state = knob_press_state
        self._stop = threading.Event()
        self._pending = queue.Queue()
        self._last_status = None
        self._images = None
        self._brightness = 75

    def upload(self, images):
        self._pending.put(("images", images))

    def brightness(self, level):
        self._pending.put(("brightness", level))

    def device_command(self, token):
        self._pending.put(("command", token))

    def stop(self):
        self._stop.set()

    def _status(self, text, connected=False):
        if self._last_status != (text, connected):
            self._last_status = text, connected
            self.status.emit(text, connected)

    def run(self):
        if self.preview:
            self._status("Preview mode · device output disabled")
            return
        device = None
        lock = None
        retry_at = heartbeat_at = 0
        try:
            runtime = Path(os.environ.get("XDG_RUNTIME_DIR", str(Path.home() / ".cache")))
            runtime.mkdir(parents=True, exist_ok=True)
            lock = (runtime / "streamdock-linux-device.lock").open("a")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                self._status("Background controller active · editor only")
                return
            while not self._stop.is_set():
                images = None
                level = None
                commands = []
                while True:
                    try:
                        kind, value = self._pending.get_nowait()
                    except queue.Empty:
                        break
                    if kind == "images":
                        self._images = images = value
                    elif kind == "brightness":
                        self._brightness = level = value
                    elif kind == "command":
                        commands.append(value)
                if device is None:
                    if time.monotonic() < retry_at:
                        self._stop.wait(.1)
                        continue
                    retry_at = time.monotonic() + 3
                    devices = enumerate_devices()
                    if not devices:
                        self._status("Waiting for Mirabox N3 · 6603:1002")
                        continue
                    info = devices[0]
                    if not (info.readable and info.writable):
                        self._status(f"N3 detected · permission needed for {info.path}")
                        continue
                    try:
                        device = N3Device(info).open()
                        try:
                            firmware = device.firmware_version()
                        except OSError:
                            firmware = "version unavailable"
                        device.initialize(self._brightness)
                        images = self._images
                        self._status(f"Connected · N3 · {firmware}", True)
                    except OSError as error:
                        if device:
                            device.close()
                        device = None
                        self._status(str(error))
                        continue
                try:
                    if level is not None:
                        device.write(protocol.brightness(level))
                    for token in commands:
                        device.write(protocol.command(token))
                    if images:
                        device.set_images(images)
                    if time.monotonic() >= heartbeat_at:
                        device.write(protocol.heartbeat())
                        heartbeat_at = time.monotonic() + 5
                    payload = device.read(.05)
                    if payload:
                        self.raw.emit(payload[:64].hex(" "))
                        if payload.startswith(b"HANDLER"):
                            device.write(protocol.handshake())
                        event = protocol.decode_input(payload, knob_press_state=self.knob_press_state)
                        if event:
                            self.event.emit(event)
                except OSError as error:
                    device.close()
                    device = None
                    self._status(f"Disconnected · {error}")
        finally:
            if device:
                device.close()
            if lock:
                lock.close()


class Controller(QObject):
    changed = Signal()
    message = Signal(str)
    highlighted = Signal(int, bool)
    navigation = Signal(str, str)
    action_done = Signal(str)

    def __init__(self, config: AppConfig, store: ConfigStore, preview=False, knob_press_state=1, parent=None):
        super().__init__(parent)
        self.config = config
        self.store = store
        self.page_id = config.selected_page or self.profile.pages[0].id
        self.history: list[tuple[str, str]] = []
        self.worker = DeviceWorker(preview=preview, knob_press_state=knob_press_state, parent=self)
        self.runner = ActionRunner(navigate=self.navigation.emit, obs_handler=execute_obs)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="n3-actions")
        self._queued_actions = 0
        self._closing = False
        self._mtime = self._get_mtime()
        self.navigation.connect(self.navigate)
        self.action_done.connect(self.message)
        self.worker.event.connect(self.on_device_event)
        self.reload_timer = QTimer(self)
        self.reload_timer.setInterval(1000)
        self.reload_timer.timeout.connect(self.reload_config)

    @property
    def profile(self):
        return next((p for p in self.config.profiles if p.id == self.config.selected_profile), self.config.profiles[0])

    @property
    def page(self):
        return next((p for p in self.profile.pages if p.id == self.page_id), self.profile.pages[0])

    def start(self):
        self.sync()
        self.worker.start()
        self.reload_timer.start()

    def _get_mtime(self):
        try:
            return self.store.path.stat().st_mtime_ns
        except FileNotFoundError:
            return None

    def save(self):
        self.store.save(self.config)
        self._mtime = self._get_mtime()

    def sync(self):
        self.worker.brightness(self.config.brightness)
        try:
            self.worker.upload([key_jpeg(key) for key in self.page.keys[:6]])
        except (OSError, ValueError) as error:
            self.message.emit(f"Cannot render key images: {error}")

    def reload_config(self):
        mtime = self._get_mtime()
        if mtime is not None and mtime != self._mtime:
            try:
                self.replace_config(self.store.load())
                self._mtime = mtime
                self.message.emit("Configuration reloaded")
            except (OSError, ValueError) as error:
                self._mtime = mtime
                self.message.emit(f"Cannot reload configuration: {error}")

    def replace_config(self, config):
        self.config = config
        self.page_id = config.selected_page or self.profile.pages[0].id
        self.history.clear()
        self.changed.emit()
        self.sync()

    def navigate(self, kind, target):
        if kind == "device":
            if target in ("sleep", "wake"):
                self.worker.device_command(b"HAN" if target == "sleep" else b"DIS")
            elif target in ("brightness_up", "brightness_down"):
                self.config.brightness = max(0, min(100, self.config.brightness + (10 if target.endswith("up") else -10)))
                self.worker.brightness(self.config.brightness)
                self.changed.emit()
                try:
                    self.save()
                except (OSError, ValueError) as error:
                    self.message.emit(str(error))
            else:
                self.message.emit(f"Unknown device action: {target}")
            return
        previous = self.config.selected_profile, self.page_id
        if kind == "back":
            if self.history:
                self.config.selected_profile, self.page_id = self.history.pop()
            else:
                self.page_id = self.profile.pages[0].id
        elif kind == "profile":
            profile = next((p for p in self.config.profiles if p.id == target or p.name == target), None)
            if not profile:
                self.message.emit(f"Profile not found: {target}")
                return
            self.history.append(previous)
            self.config.selected_profile = profile.id
            self.page_id = profile.pages[0].id
        else:
            if kind == "page" and target in ("next", "previous"):
                pages = self.profile.pages
                page = pages[(pages.index(self.page) + (1 if target == "next" else -1)) % len(pages)]
            else:
                page = next((p for p in self.profile.pages if p.id == target or p.name == target), None)
            if not page:
                self.message.emit(f"Page not found: {target}")
                return
            if kind == "folder":
                self.history.append(previous)
            self.page_id = page.id
        self.config.selected_page = self.page_id
        self.changed.emit()
        self.sync()
        try:
            self.save()
        except (OSError, ValueError) as error:
            self.message.emit(str(error))

    def on_device_event(self, event):
        self.highlighted.emit(event.index, event.pressed)
        if event.pressed:
            self.execute(event.index)

    def execute(self, index):
        if self._closing or not 0 <= index < len(self.page.keys):
            return
        if self._queued_actions >= 32:
            self.message.emit("Action queue is full")
            return
        key = copy.deepcopy(self.page.keys[index])
        self._queued_actions += 1
        def run():
            try:
                if not self._closing:
                    result = self.runner.execute(key)
                    self.action_done.emit(f"{key.title or key.kind}: {result.message}")
            finally:
                self._queued_actions -= 1
        self.executor.submit(run)

    def close(self):
        if self._closing:
            return
        self._closing = True
        self.reload_timer.stop()
        self.runner.cancel()
        self.worker.stop()
        self.worker.wait(5000)
        self.executor.shutdown(wait=True, cancel_futures=True)
        self.runner.close()
