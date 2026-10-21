"""Animated N3 composition, timing and idle behavior using proven LCD slots."""

from dataclasses import dataclass
from datetime import datetime
import math
import threading

from PIL import Image, ImageDraw, ImageFont

from .media import load_clip, MediaError
from .model import DisplayConfig, KeyConfig
from .render import image_jpeg, key_image

CANVAS_SIZE = (192, 128)
PANEL_SIZE = (320, 240)


@dataclass(frozen=True)
class DisplayFrame:
    changed: dict[int, bytes]
    images: tuple[Image.Image, ...]
    screensaver: bool
    delay: float
    background: bytes


class DisplayScene:
    """Decode once, render against a monotonic clock, send only changed keys.

    A background is a continuous image over the 3×2 LCD key canvas. Screensavers
    temporarily replace that canvas and key labels. The first dock interaction
    wakes the display and is consumed so it cannot trigger a hidden action.
    """

    def __init__(self, keys, settings: DisplayConfig, *, cancel: threading.Event | None = None):
        if len(keys) != 6:
            raise ValueError("A display scene needs six LCD keys")
        self.keys = tuple(KeyConfig.from_dict(key.to_dict()) for key in keys)
        self.settings = DisplayConfig.from_dict(settings.to_dict())
        self.errors = []
        self._clips = {}
        self._cancel = cancel
        self.icons = tuple(self._load(key.icon, (64, 64)) for key in self.keys)
        self.background = self._load(settings.background, PANEL_SIZE)
        self.screensaver = self._load(settings.screensaver, CANVAS_SIZE) if settings.screensaver_mode == "media" else None
        self._blank_panel = image_jpeg(Image.new("RGB", PANEL_SIZE, "black"))
        self._normal_panel = (image_jpeg(self.background.frames[0].image)
                              if self.background is not None else self._blank_panel)
        self._started = 0.0
        self._last_input = 0.0
        self._saver_started = None
        self._forced_saver = False
        self._previous = {}
        self._last_frame = None

    def _load(self, path, size):
        if not path:
            return None
        identity = path, size
        if identity not in self._clips:
            try:
                self._clips[identity] = load_clip(path, size, cancel=self._cancel)
            except (MediaError, OSError) as error:
                if self._cancel is not None and self._cancel.is_set():
                    raise
                self.errors.append(f"{path}: {error}")
                self._clips[identity] = None
        return self._clips[identity]

    def activate(self, now: float):
        self._started = self._last_input = now
        self._saver_started = None
        self._previous.clear()

    def is_screensaver(self, now: float) -> bool:
        return self._forced_saver or (self.settings.idle_seconds > 0 and
                                     now - self._last_input >= self.settings.idle_seconds)

    def activity(self, now: float) -> bool:
        """Return whether this interaction only wakes the screensaver."""
        consumed = self.is_screensaver(now)
        self._last_input = now
        self._forced_saver = False
        if consumed:
            self._saver_started = None
            self._previous.clear()
        return consumed

    def preview_screensaver(self, now: float):
        self._forced_saver = True
        self._saver_started = now
        self._previous.clear()

    def invalidate(self):
        self._previous.clear()

    @staticmethod
    def _tile(canvas, index):
        x, y = (index % 3) * 64, (index // 3) * 64
        return canvas.crop((x, y, x + 64, y + 64))

    @staticmethod
    def _clock(elapsed, wall_time):
        canvas = Image.new("RGB", CANVAS_SIZE, "#111829")
        draw = ImageDraw.Draw(canvas)
        x = 14 + int((math.sin(elapsed * .27) + 1) * 45)
        y = 15 + int((math.cos(elapsed * .19) + 1) * 32)
        draw.rounded_rectangle((x, y, x + 70, y + 24), radius=8, fill="#334d85")
        draw.text((96, 57), wall_time.strftime("%H:%M"), anchor="mm", fill="white",
                  font=ImageFont.load_default(size=30))
        draw.text((96, 83), wall_time.strftime("%a %d %b"), anchor="mm", fill="#b5c5ee",
                  font=ImageFont.load_default(size=13))
        return canvas

    def render(self, now: float, *, wall_time: datetime | None = None) -> DisplayFrame:
        elapsed = max(0.0, now - self._started)
        saver = self.is_screensaver(now)
        delays = []
        if saver:
            if self._saver_started is None:
                self._saver_started = now
                self._previous.clear()
            saver_elapsed = max(0.0, now - self._saver_started)
            if self.settings.screensaver_mode == "media" and self.screensaver is not None:
                canvas = self.screensaver.frame_at(saver_elapsed)
                delays.append(self.screensaver.next_delay(saver_elapsed))
            elif self.settings.screensaver_mode == "blank":
                canvas = Image.new("RGB", CANVAS_SIZE, "black")
            else:
                canvas = self._clock(saver_elapsed, wall_time or datetime.now())
                delays.append(.1)
            images = tuple(self._tile(canvas, index) for index in range(6))
        else:
            self._saver_started = None
            backdrop = (self.background.frame_at(elapsed).resize(CANVAS_SIZE, Image.Resampling.LANCZOS)
                        if self.background is not None else None)
            if self.background is not None:
                delays.append(self.background.next_delay(elapsed))
            images = []
            for index, (key, clip) in enumerate(zip(self.keys, self.icons)):
                if clip is not None:
                    artwork = clip.frame_at(elapsed)
                    delays.append(clip.next_delay(elapsed))
                else:
                    artwork = None
                # Avoid reopening failed or already-decoded icon files in the
                # renderer; the original path stays in the saved key settings.
                rendered_key = KeyConfig.from_dict(key.to_dict())
                rendered_key.icon = ""
                images.append(key_image(rendered_key, artwork=artwork,
                                        background=self._tile(backdrop, index) if backdrop is not None else None))
            images = tuple(images)
            if self.settings.idle_seconds:
                delays.append(max(.001, self.settings.idle_seconds - (now - self._last_input)))
        changed = {}
        for index, image in enumerate(images, 1):
            raw = image.tobytes()
            if self._previous.get(index) != raw:
                changed[index] = image_jpeg(image, max_bytes=3000)
                self._previous[index] = raw
        delay = max(1 / self.settings.fps, min(delays, default=math.inf))
        self._last_frame = DisplayFrame(changed, images, saver, delay,
                                        self._blank_panel if saver else self._normal_panel)
        return self._last_frame
