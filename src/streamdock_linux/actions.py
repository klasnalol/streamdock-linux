"""Explicit action dispatch for device presses and editor previews."""

from __future__ import annotations

import math
import json
import shlex
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from .input_linux import LinuxInput
from .model import ConfigError, KeyConfig, MAX_MULTI_DEPTH, MAX_MULTI_STEPS

MAX_DELAY_SECONDS = 60.0
MAX_SEQUENCE_SECONDS = 300.0


@dataclass(frozen=True)
class ActionResult:
    success: bool
    message: str = ""
    cancelled: bool = False

    def __bool__(self) -> bool:
        return self.success


class _Cancelled(Exception):
    pass


class ActionRunner:
    """Run one sequence at a time; call from a worker to keep the UI responsive.

    Navigation callbacks receive ``(kind, target)``. OBS callbacks receive the
    complete ``KeyConfig`` and may raise an exception or return an ActionResult.
    No configuration load/save operation invokes this class.
    """

    def __init__(
        self,
        input_backend=None,
        navigate: Callable[[str, str], None] | None = None,
        obs_handler: Callable[[KeyConfig], object] | None = None,
    ):
        self.input = input_backend if input_backend is not None else LinuxInput()
        self.navigate = navigate
        self.obs_handler = obs_handler
        self._cancel = threading.Event()
        self._running = threading.Lock()
        self._processes: list[subprocess.Popen] = []

    def cancel(self) -> None:
        """Cancel remaining steps; already launched applications keep running."""
        self._cancel.set()
        if hasattr(self.input, "cancel"):
            self.input.cancel()

    def reset_cancel(self) -> None:
        self._cancel.clear()
        if hasattr(self.input, "reset_cancel"):
            self.input.reset_cancel()

    def execute(
        self, key: KeyConfig, on_navigate: Callable[[str, str], None] | None = None,
    ) -> ActionResult:
        if not self._running.acquire(blocking=False):
            return ActionResult(False, "Another action sequence is still running")
        self._cancel.clear()
        if hasattr(self.input, "reset_cancel"):
            self.input.reset_cancel()
        try:
            clean = KeyConfig.from_dict(key.to_dict())
            self._run(clean, on_navigate if on_navigate is not None else self.navigate,
                      deadline=time.monotonic() + MAX_SEQUENCE_SECONDS,
                      budget=[MAX_MULTI_STEPS], depth=0)
            return ActionResult(True, "Action completed")
        except _Cancelled:
            return ActionResult(False, "Action cancelled", cancelled=True)
        except (ConfigError, ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
            return ActionResult(False, str(exc))
        except Exception as exc:
            # Plugin/callback failures must not kill the device event thread.
            return ActionResult(False, f"Action failed: {exc}")
        finally:
            self._running.release()

    def _check_cancel(self, deadline: float) -> None:
        if self._cancel.is_set():
            raise _Cancelled()
        if time.monotonic() > deadline:
            raise ValueError("Action sequence exceeded five minutes")

    def _launch(self, argv: list[str]) -> None:
        # Keep process objects until children exit, then poll to reap them.
        self._processes = [process for process in self._processes if process.poll() is None]
        process = subprocess.Popen(
            argv, shell=False, start_new_session=True, close_fds=True,
            cwd=Path.home(), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self._processes.append(process)

    def _run(self, key: KeyConfig, navigate, *, deadline: float, budget: list[int], depth: int) -> None:
        self._check_cancel(deadline)
        if depth > MAX_MULTI_DEPTH:
            raise ValueError("Multi action nesting is too deep")
        kind, value = key.kind, key.value
        if kind == "none":
            return
        if kind == "hotkey":
            self.input.hotkey(value)
        elif kind == "text":
            self.input.text(value)
        elif kind == "media":
            self.input.media(value)
        elif kind == "mouse":
            self.input.mouse(value)
        elif kind == "audio":
            path = Path(value).expanduser()
            if not path.is_file():
                raise ValueError("Choose an existing audio file")
            if shutil.which("pw-play"):
                self._launch(["pw-play", str(path.resolve())])
            elif shutil.which("ffplay"):
                self._launch(["ffplay", "-nodisp", "-autoexit", "-loglevel", "error", str(path.resolve())])
            else:
                raise RuntimeError("Sound playback needs pw-play or ffplay")
        elif kind == "microphone":
            operations = {"mute": ["set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle"],
                          "volume_up": ["set-volume", "@DEFAULT_AUDIO_SOURCE@", "5%+"],
                          "volume_down": ["set-volume", "@DEFAULT_AUDIO_SOURCE@", "5%-"]}
            if value not in operations:
                raise ValueError("Microphone action must be mute, volume_up, or volume_down")
            if not shutil.which("wpctl"):
                raise RuntimeError("Microphone controls need WirePlumber's wpctl")
            completed = subprocess.run(["wpctl", *operations[value]], shell=False,
                                       capture_output=True, timeout=5)
            if completed.returncode:
                raise RuntimeError("WirePlumber could not change the default microphone")
        elif kind == "udp":
            options = json.loads(value or "{}")
            if not isinstance(options, dict):
                raise ValueError("UDP settings must be an object")
            host, port, data = options.get("host", "127.0.0.1"), options.get("port"), options.get("data", "")
            if not isinstance(host, str) or not host or type(port) is not int or not 1 <= port <= 65535 or not isinstance(data, str):
                raise ValueError("UDP needs a host, port 1–65535, and text data")
            payload = data.encode("utf-8")
            if len(payload) > 65507:
                raise ValueError("UDP message exceeds one datagram")
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                udp.settimeout(3)
                udp.sendto(payload, (host, port))
        elif kind == "command":
            argv = shlex.split(value)
            if not argv or not argv[0]:
                raise ValueError("Enter a command and its arguments")
            self._launch(argv)
        elif kind == "url":
            if any(char in value for char in ("\r", "\n", "\x00")):
                raise ValueError("URL contains invalid characters")
            parsed = urlsplit(value)
            if parsed.scheme not in {"http", "https", "mailto"}:
                raise ValueError("URLs must use http, https, or mailto")
            if parsed.scheme in {"http", "https"} and not parsed.hostname:
                raise ValueError("URL must include a host name")
            if parsed.scheme == "mailto" and not parsed.path:
                raise ValueError("Mail URL must include a recipient")
            self._launch(["xdg-open", value])
        elif kind in {"profile", "page", "folder", "back", "device"}:
            if navigate is None:
                raise ValueError("Navigation is unavailable")
            target = value if kind == "device" else key.target or value
            if kind != "back" and not target:
                raise ValueError("Choose a navigation target")
            navigate(kind, target)
        elif kind == "delay":
            try:
                seconds = float(value)
            except (ValueError, OverflowError) as exc:
                raise ValueError("Delay must be a number of seconds") from exc
            if not math.isfinite(seconds) or not 0 <= seconds <= MAX_DELAY_SECONDS:
                raise ValueError("Each delay must be between 0 and 60 seconds")
            remaining = deadline - time.monotonic()
            if seconds > remaining:
                raise ValueError("Action sequence would exceed five minutes")
            if self._cancel.wait(seconds):
                raise _Cancelled()
        elif kind == "multi":
            for step in key.steps:
                budget[0] -= 1
                if budget[0] < 0:
                    raise ValueError("Multi action has too many steps")
                self._run(KeyConfig.from_dict(step), navigate, deadline=deadline,
                          budget=budget, depth=depth + 1)
        elif kind == "obs":
            if self.obs_handler is None:
                raise ValueError("OBS integration is not configured")
            result = self.obs_handler(key)
            if isinstance(result, ActionResult) and not result.success:
                raise RuntimeError(result.message)
            if result is False:
                raise RuntimeError("OBS request failed")
        else:
            raise ValueError(f"Unsupported action: {kind}")
        self._check_cancel(deadline)

    def close(self) -> None:
        self.cancel()
        if hasattr(self.input, "close"):
            self.input.close()
