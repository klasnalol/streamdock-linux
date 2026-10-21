"""Bounded local image/video decoding, independent of Qt and vendor software."""

from bisect import bisect_right
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import selectors
import shutil
import subprocess
import tempfile
from threading import Event
import time

from PIL import Image, ImageOps


class MediaError(ValueError):
    """A local media file cannot be decoded within the supported limits."""


@dataclass(frozen=True)
class Frame:
    image: Image.Image
    duration: float


@dataclass(frozen=True)
class Clip:
    frames: tuple[Frame, ...]
    _ends: tuple[float, ...] = field(init=False, repr=False)

    def __post_init__(self):
        if not self.frames:
            raise MediaError("Media contains no frames")
        total = 0.0
        ends = []
        size = self.frames[0].image.size
        for frame in self.frames:
            if frame.image.mode != "RGB" or frame.image.size != size:
                raise MediaError("Media frames must have the same size and RGB format")
            if not math.isfinite(frame.duration) or frame.duration <= 0:
                raise MediaError("Frame duration must be positive and finite")
            total += frame.duration
            ends.append(total)
        object.__setattr__(self, "_ends", tuple(ends))

    @property
    def size(self) -> tuple[int, int]:
        return self.frames[0].image.size

    @property
    def duration(self) -> float:
        return self._ends[-1]

    @property
    def animated(self) -> bool:
        return len(self.frames) > 1

    def _position(self, elapsed: float) -> float:
        if not math.isfinite(elapsed):
            raise ValueError("Elapsed time must be finite")
        return max(0.0, elapsed) % self.duration

    def frame_index_at(self, elapsed: float) -> int:
        return min(bisect_right(self._ends, self._position(elapsed)), len(self.frames) - 1)

    def frame_at(self, elapsed: float) -> Image.Image:
        """Return the already decoded frame for a looping monotonic timeline."""
        return self.frames[self.frame_index_at(elapsed)].image

    def next_delay(self, elapsed: float) -> float:
        """Seconds until the next frame; static images have no next frame."""
        if not self.animated:
            return math.inf
        position = self._position(elapsed)
        index = min(bisect_right(self._ends, position), len(self.frames) - 1)
        return max(0.001, self._ends[index] - position)


_VIDEO_SUFFIXES = {".mp4", ".m4v", ".webm", ".mov", ".mkv", ".avi"}
_DECODED_BYTE_LIMIT = 128 * 1024 * 1024
_VIDEO_FPS = 10


def _check_cancel(cancel: Event | None):
    if cancel is not None and cancel.is_set():
        raise MediaError("Media loading cancelled")


def _fit_image(source: Image.Image, size: tuple[int, int], fit: str) -> Image.Image:
    # Pillow's seek() composes GIF disposal and WebP blending before conversion.
    rgba = source.convert("RGBA")
    if fit == "cover":
        tile = ImageOps.fit(rgba, size, method=Image.Resampling.LANCZOS)
        result = Image.new("RGB", size, "black")
        result.paste(tile, (0, 0), tile)
    else:
        tile = ImageOps.contain(rgba, size, method=Image.Resampling.LANCZOS)
        result = Image.new("RGB", size, "black")
        result.paste(tile, ((size[0] - tile.width) // 2, (size[1] - tile.height) // 2), tile)
    return result


def _load_image(path, size, fit, max_frames, max_duration, max_pixels, cancel=None) -> Clip:
    frames = []
    duration = 0.0
    frame_bytes = size[0] * size[1] * 3
    try:
        with Image.open(path) as source:
            if source.width * source.height > max_pixels:
                raise MediaError(f"Image exceeds {max_pixels:,} source pixels")
            for index in range(max_frames + 1):
                _check_cancel(cancel)
                try:
                    source.seek(index)
                except EOFError:
                    break
                if index == max_frames:
                    raise MediaError(f"Animation exceeds {max_frames} frames")
                if (index + 1) * frame_bytes > _DECODED_BYTE_LIMIT:
                    raise MediaError("Decoded animation exceeds 128 MiB")
                if source.width * source.height > max_pixels:
                    raise MediaError(f"Image exceeds {max_pixels:,} source pixels")
                # WebP updates its frame timestamp/duration when pixels load.
                source.load()
                _check_cancel(cancel)
                milliseconds = source.info.get("duration", 100)
                try:
                    seconds = float(milliseconds) / 1000
                    if not math.isfinite(seconds):
                        raise ValueError
                except (TypeError, ValueError):
                    seconds = 0.1
                seconds = min(10.0, max(0.04, seconds))
                duration += seconds
                if duration > max_duration + 1e-8:
                    raise MediaError(f"Animation exceeds {max_duration:g} seconds")
                frames.append(Frame(_fit_image(source, size, fit), seconds))
    except MediaError:
        raise
    except (OSError, ValueError, EOFError, Image.DecompressionBombError) as error:
        raise MediaError(f"Cannot read image: {error}") from error
    _check_cancel(cancel)
    return Clip(tuple(frames))


def _probe_video(path: Path, max_duration: float, max_pixels: int, cancel=None) -> float | None:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise MediaError("Video requires ffmpeg and ffprobe; install your distribution's ffmpeg package")
    try:
        metadata = _read_video(
            ["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-select_streams", "v:0",
             "-show_entries", "stream=width,height,duration:format=duration", "-of", "json", str(path)],
            byte_limit=65536, timeout=15, cancel=cancel, _operation="Reading video metadata",
        )
        info = json.loads(metadata)
        stream = info.get("streams", [])[0]
        width, height = int(stream["width"]), int(stream["height"])
        if width <= 0 or height <= 0 or width * height > max_pixels:
            raise MediaError(f"Video exceeds {max_pixels:,} source pixels")
        duration = None
        for raw_duration in (stream.get("duration"), info.get("format", {}).get("duration")):
            try:
                duration = float(raw_duration)
                break
            except (TypeError, ValueError):
                continue
        if duration is not None:
            if not math.isfinite(duration) or duration <= 0:
                duration = None
            elif duration > max_duration + 1e-6:
                raise MediaError(f"Video exceeds {max_duration:g} seconds")
        return duration
    except MediaError:
        raise
    except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
        raise MediaError("Cannot read video metadata") from error


def _read_video(
    argv: list[str], byte_limit: int, timeout: float, cancel: Event | None = None,
    *, _operation: str = "Video decoding",
) -> bytes:
    """Read a bounded stream; cancellation kills and reaps its subprocess."""
    _check_cancel(cancel)
    with tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors)
        except OSError as error:
            raise MediaError(f"Cannot start ffmpeg: {error}") from error
        chunks = []
        total = 0
        deadline = time.monotonic() + timeout
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while True:
                    _check_cancel(cancel)
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise MediaError(f"{_operation} timed out")
                    if not selector.select(min(0.1, remaining)):
                        continue
                    block = process.stdout.read1(min(65536, byte_limit - total + 1))
                    if not block:
                        break
                    total += len(block)
                    if total > byte_limit:
                        if _operation == "Reading video metadata":
                            raise MediaError("Video metadata exceeds its size limit")
                        raise MediaError("Decoded video exceeds the frame or memory limit")
                    chunks.append(block)
            while True:
                _check_cancel(cancel)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise MediaError(f"{_operation} timed out")
                try:
                    code = process.wait(timeout=min(0.1, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
            if code:
                errors.seek(0)
                detail = errors.read(400).decode("utf-8", errors="replace").strip()
                message = "Cannot read video metadata" if _operation == "Reading video metadata" else "Cannot decode video"
                raise MediaError(f"{message}{': ' + detail if detail else ''}")
            _check_cancel(cancel)
            return b"".join(chunks)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdout.close()


def _load_video(path, size, fit, max_frames, max_duration, max_pixels, cancel=None) -> Clip:
    duration = _probe_video(path, max_duration, max_pixels, cancel=cancel)
    if duration is not None and math.ceil(duration * _VIDEO_FPS - 1e-6) > max_frames:
        raise MediaError(f"Video exceeds {max_frames} frames at {_VIDEO_FPS} frames per second")
    width, height = size
    frame_bytes = width * height * 3
    if fit == "cover":
        scale = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
    else:
        scale = (f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                 f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black")
    argv = [
        "ffmpeg", "-v", "error", "-nostdin", "-threads", "1", "-protocol_whitelist", "file,pipe",
        "-i", str(path), "-map", "0:v:0", "-an", "-sn", "-dn",
        "-vf", f"fps={_VIDEO_FPS}:start_time=0,{scale}", "-threads", "1",
        "-frames:v", str(max_frames + 1), "-t", str(max_duration + 1 / _VIDEO_FPS),
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    raw = _read_video(argv, min(frame_bytes * max_frames, _DECODED_BYTE_LIMIT), timeout=45, cancel=cancel)
    if len(raw) % frame_bytes:
        raise MediaError("Video contains an incomplete frame")
    count = len(raw) // frame_bytes
    if not count:
        raise MediaError("Video contains no decodable frames")
    if count / _VIDEO_FPS > max_duration + 1e-6:
        raise MediaError(f"Video exceeds {max_duration:g} seconds")
    frames = []
    for index in range(count):
        _check_cancel(cancel)
        seconds = 1 / _VIDEO_FPS
        if duration is not None and index == count - 1:
            seconds = min(10.0, max(0.04, duration - index / _VIDEO_FPS))
        start = index * frame_bytes
        frames.append(Frame(Image.frombytes("RGB", size, raw[start:start + frame_bytes]), seconds))
    return Clip(tuple(frames))


def load_clip(
    path: str | Path, size: tuple[int, int], *, fit: str = "cover",
    max_frames: int = 600, max_duration: float = 60.0, max_pixels: int = 32_000_000,
    cancel: Event | None = None,
) -> Clip:
    """Decode local static images, GIF/WebP animations, or ffmpeg-supported videos.

    GIF/WebP frame delays are clamped to 40 ms–10 s; video is sampled at 10 fps.
    Animated files loop regardless of their embedded repeat count. Limits reject
    the entire clip, so a long file never appears to be a successful short import.
    Transparency and contain-mode letterboxing are composited over black.
    """
    _check_cancel(cancel)
    if not isinstance(path, (str, Path)):
        raise MediaError("Choose a local media file")
    local = Path(path).expanduser().resolve()
    if not local.is_file():
        raise MediaError(f"Media file does not exist: {local}")
    if (not isinstance(size, tuple) or len(size) != 2
            or any(isinstance(value, bool) or not isinstance(value, int) or value <= 0 for value in size)):
        raise MediaError("Output size must contain two positive integers")
    if size[0] * size[1] * 3 > _DECODED_BYTE_LIMIT:
        raise MediaError("Output image exceeds 128 MiB")
    if fit not in {"cover", "contain"}:
        raise MediaError("Image fit must be 'cover' or 'contain'")
    if isinstance(max_frames, bool) or not isinstance(max_frames, int) or max_frames < 1:
        raise MediaError("Frame limit must be a positive integer")
    if not isinstance(max_duration, (int, float)) or not math.isfinite(max_duration) or max_duration <= 0:
        raise MediaError("Duration limit must be positive and finite")
    if isinstance(max_pixels, bool) or not isinstance(max_pixels, int) or max_pixels < 1:
        raise MediaError("Pixel limit must be a positive integer")
    if local.suffix.lower() in _VIDEO_SUFFIXES:
        return _load_video(local, size, fit, max_frames, max_duration, max_pixels, cancel=cancel)
    return _load_image(local, size, fit, max_frames, max_duration, max_pixels, cancel=cancel)
