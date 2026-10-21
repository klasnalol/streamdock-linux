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
from .display import DisplayScene
from .model import AppConfig, ConfigStore
from .obs import execute_obs


class DeviceWorker(QThread):
    status = Signal(str, bool)
    event = Signal(object)
    raw = Signal(str)
    frames = Signal(object)
    screensaver_changed = Signal(bool)

    def __init__(self, preview=False, knob_press_state=1, parent=None):
        super().__init__(parent)
        self.preview = preview
        self.knob_press_state = knob_press_state
        self._stop = threading.Event()
        self._pending = queue.Queue()
        self._last_status = None
        self._images = None
        self._brightness = 75
        self._scene = None

    def upload(self, images):
        self._pending.put(("images", images))

    def brightness(self, level):
        self._pending.put(("brightness", level))

    def device_command(self, token):
        self._pending.put(("command", token))

    def scene(self, scene):
        self._pending.put(("scene", scene))

    def screensaver(self, active=True):
        self._pending.put(("screensaver", active))

    def activity(self):
        self._pending.put(("activity", None))

    def stop(self):
        self._stop.set()

    def _status(self, text, connected=False):
        if self._last_status != (text, connected):
            self._last_status = text, connected
            self.status.emit(text, connected)

    def run(self):
        device = None
        lock = None
        retry_at = heartbeat_at = next_frame = 0
        owner = not self.preview
        sleeping = force_saver = False
        previous_saver = None
        panel_jpeg = None
        try:
            if self.preview:
                self._status("Preview mode · device output disabled")
            else:
                runtime = Path(os.environ.get("XDG_RUNTIME_DIR", str(Path.home() / ".cache")))
                runtime.mkdir(parents=True, exist_ok=True)
                lock = (runtime / "streamdock-linux-device.lock").open("a")
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    owner = False
                    self._status("Background controller active · editor preview")
            while not self._stop.is_set():
                now = time.monotonic()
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
                        if value == b"HAN":
                            sleeping = True
                        elif value == b"DIS":
                            sleeping = False
                            if self._scene:
                                self._scene.invalidate()
                            next_frame = 0
                    elif kind == "scene":
                        self._scene = value
                        value.activate(now)
                        if force_saver:
                            value.preview_screensaver(now)
                        next_frame = 0
                    elif kind == "screensaver":
                        force_saver = value
                        if self._scene:
                            if value:
                                self._scene.preview_screensaver(now)
                            else:
                                self._scene.activity(now)
                        next_frame = 0
                    elif kind == "activity":
                        force_saver = False
                        if self._scene:
                            self._scene.activity(now)
                        next_frame = 0
                if owner and device is None and now >= retry_at:
                    retry_at = now + 3
                    devices = enumerate_devices()
                    if not devices:
                        self._status("Waiting for Mirabox N3 · 6603:1002")
                    elif not (devices[0].readable and devices[0].writable):
                        info = devices[0]
                        self._status(f"N3 detected · permission needed for {info.path}")
                    else:
                        info = devices[0]
                        try:
                            device = N3Device(info).open()
                            try:
                                firmware = device.firmware_version()
                            except OSError:
                                firmware = "version unavailable"
                            device.initialize(self._brightness)
                            panel_jpeg = None
                            if sleeping:
                                device.write(protocol.command(b"HAN"))
                            if self._scene:
                                self._scene.invalidate()
                                next_frame = 0
                            images = self._images
                            self._status(f"Connected · N3 · {firmware}", True)
                        except OSError as error:
                            if device:
                                device.close()
                            device = None
                            self._status(str(error))
                try:
                    if device and level is not None:
                        device.write(protocol.brightness(level))
                    if device:
                        for token in commands:
                            device.write(protocol.command(token))
                    if device and images:
                        device.set_images(images)
                    if self._scene and time.monotonic() >= next_frame:
                        frame = self._scene.render(time.monotonic())
                        if device and not sleeping and frame.background != panel_jpeg:
                            device.set_background(frame.background)
                            panel_jpeg = frame.background
                            # A full-panel upload can cover existing icon pixels.
                            self._scene.invalidate()
                            frame = self._scene.render(time.monotonic())
                        if frame.changed:
                            self.frames.emit(tuple(image.tobytes() for image in frame.images))
                            if device and not sleeping:
                                device.set_key_images(frame.changed)
                        if frame.screensaver != previous_saver:
                            previous_saver = frame.screensaver
                            self.screensaver_changed.emit(previous_saver)
                        next_frame = time.monotonic() + frame.delay
                    if device and time.monotonic() >= heartbeat_at:
                        device.write(protocol.heartbeat())
                        heartbeat_at = time.monotonic() + 5
                    if not device:
                        self._stop.wait(min(.03, max(.001, next_frame - time.monotonic())))
                        continue
                    for index in range(32):
                        payload = device.read(min(.03, max(.001, next_frame - time.monotonic())) if index == 0 else 0)
                        if not payload:
                            break
                        self.raw.emit(payload[:64].hex(" "))
                        if payload.startswith(b"HANDLER"):
                            device.write(protocol.handshake())
                        event = protocol.decode_input(payload, knob_press_state=self.knob_press_state)
                        if event:
                            consumed = self._scene.activity(time.monotonic()) if self._scene else False
                            force_saver = False
                            next_frame = 0
                            if sleeping:
                                device.write(protocol.command(b"DIS"))
                                sleeping = False
                                if self._scene:
                                    self._scene.invalidate()
                                consumed = True
                            if not consumed:
                                self.event.emit(event)
                except OSError as error:
                    if device:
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
        self.media_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="n3-media")
        self._media_cancel = None
        self._media_future = None
        self._scene_generation = 0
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
        if self._closing:
            return
        self._scene_generation += 1
        generation = self._scene_generation
        if self._media_cancel:
            self._media_cancel.set()
        if self._media_future:
            self._media_future.cancel()
        cancel = self._media_cancel = threading.Event()
        keys = copy.deepcopy(self.page.keys[:6])
        settings = copy.deepcopy(self.config.display)
        future = self._media_future = self.media_executor.submit(DisplayScene, keys, settings, cancel=cancel)
        def prepared(result):
            if self._closing or cancel.is_set() or generation != self._scene_generation:
                return
            try:
                scene = result.result()
                for error in scene.errors:
                    self.message.emit(f"Media: {error}")
                self.worker.scene(scene)
            except Exception as error:
                self.message.emit(f"Cannot prepare display: {error}")
        future.add_done_callback(prepared)

    def preview_screensaver(self, active=True):
        self.worker.screensaver(active)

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
        self.worker.activity()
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
        if self._media_cancel:
            self._media_cancel.set()
        self.media_executor.shutdown(wait=True, cancel_futures=True)
        self.worker.stop()
        self.worker.wait(5000)
        self.executor.shutdown(wait=True, cancel_futures=True)
        self.runner.close()
