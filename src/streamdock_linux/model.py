"""Versioned, portable configuration for the original Linux implementation.

Reading/importing a configuration only constructs data. Actions run exclusively
through an explicit call to :class:`ActionRunner`.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2
# N3: six LCD keys, three round buttons, three encoder presses, then three
# encoder left/right pairs. Only the first six positions accept LCD artwork.
KEY_COUNT = 18
LCD_KEY_COUNT = 6
GRID_COLUMNS = 3
GRID_ROWS = 2
MAX_CONFIG_BYTES = 4 * 1024 * 1024
MAX_MULTI_STEPS = 256
MAX_MULTI_DEPTH = 8
ACTION_KINDS = frozenset({
    "none", "hotkey", "text", "command", "url", "media", "profile", "page",
    "folder", "back", "multi", "delay", "obs", "mouse", "audio", "microphone", "udp", "device",
})


class ConfigError(ValueError):
    """A configuration is malformed or has an unsupported version."""


def _object(value: Any, allowed: set[str], context: str) -> dict:
    if not isinstance(value, dict):
        raise ConfigError(f"{context} must be an object")
    unknown = set(value) - allowed
    if unknown:
        raise ConfigError(f"Unknown {context} fields: {', '.join(sorted(unknown))}")
    return value


def _string(value: Any, context: str, limit: int = 65536) -> str:
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise ConfigError(f"{context} must be text with at most {limit} characters and no NUL")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ConfigError(f"{context} contains invalid Unicode") from exc
    return value


def _identifier(value: Any, context: str) -> str:
    value = _string(value, context, 128)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
        raise ConfigError(f"{context} must be a nonempty identifier")
    return value


def _array(value: Any, context: str, limit: int, minimum: int = 0) -> list:
    if not isinstance(value, list) or not minimum <= len(value) <= limit:
        raise ConfigError(f"{context} must contain {minimum} to {limit} items")
    return value


def _json_object(value: Any, context: str) -> dict:
    if not isinstance(value, dict):
        raise ConfigError(f"{context} must be an object")
    try:
        encoded = json.dumps(value, allow_nan=False)
    except (ValueError, TypeError, RecursionError) as exc:
        raise ConfigError(f"{context} must contain JSON data") from exc
    if len(encoded) > 65536:
        raise ConfigError(f"{context} is too large")
    # Copy so that caller-owned mutable data cannot modify validated settings.
    return json.loads(encoded)


@dataclass
class KeyConfig:
    title: str = ""
    kind: str = "none"
    value: str = ""
    icon: str = ""
    color: str = "#303642"
    steps: list[dict] = field(default_factory=list)
    target: str = ""
    obs: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "title": self.title, "kind": self.kind, "value": self.value,
            "icon": self.icon, "color": self.color,
            "steps": [dict(step) for step in self.steps],
            "target": self.target, "obs": dict(self.obs),
        }

    @classmethod
    def from_dict(cls, value: Any, *, _depth: int = 0, _budget: list[int] | None = None) -> KeyConfig:
        if _depth > MAX_MULTI_DEPTH:
            raise ConfigError(f"Multi actions may nest at most {MAX_MULTI_DEPTH} levels")
        if _budget is None:
            _budget = [MAX_MULTI_STEPS]
        data = _object(value, {"title", "kind", "value", "icon", "color", "steps", "target", "obs"}, "key")
        kind = _string(data.get("kind", "none"), "Action kind", 32)
        if kind not in ACTION_KINDS:
            raise ConfigError(f"Unsupported action kind: {kind}")
        color = _string(data.get("color", "#303642"), "Key color", 7)
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ConfigError("Key color must be #RRGGBB")
        steps = _array(data.get("steps", []), "Multi steps", MAX_MULTI_STEPS)
        clean_steps = []
        for step in steps:
            _budget[0] -= 1
            if _budget[0] < 0:
                raise ConfigError(f"An action may have at most {MAX_MULTI_STEPS} total steps")
            clean_steps.append(cls.from_dict(step, _depth=_depth + 1, _budget=_budget).to_dict())
        return cls(
            title=_string(data.get("title", ""), "Key title", 256),
            kind=kind,
            value=_string(data.get("value", ""), "Action value"),
            icon=_string(data.get("icon", ""), "Icon path", 4096),
            color=color,
            steps=clean_steps,
            target=_string(data.get("target", ""), "Navigation target", 256),
            obs=_json_object(data.get("obs", {}), "OBS settings"),
        )


@dataclass
class Page:
    id: str = "main"
    name: str = "Main"
    keys: list[KeyConfig] = field(default_factory=lambda: [KeyConfig() for _ in range(KEY_COUNT)])

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "keys": [key.to_dict() for key in self.keys]}

    @classmethod
    def from_dict(cls, value: Any) -> Page:
        data = _object(value, {"id", "name", "keys"}, "page")
        keys = _array(data.get("keys", []), "Page keys", KEY_COUNT, KEY_COUNT)
        return cls(
            id=_identifier(data.get("id"), "Page ID"),
            name=_string(data.get("name", ""), "Page name", 256),
            keys=[KeyConfig.from_dict(key) for key in keys],
        )


@dataclass
class Profile:
    id: str = "default"
    name: str = "Default"
    pages: list[Page] = field(default_factory=lambda: [Page()])

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "pages": [page.to_dict() for page in self.pages]}

    @classmethod
    def from_dict(cls, value: Any) -> Profile:
        data = _object(value, {"id", "name", "pages"}, "profile")
        pages = [Page.from_dict(page) for page in _array(data.get("pages", []), "Profile pages", 100, 1)]
        if len({page.id for page in pages}) != len(pages):
            raise ConfigError("Page IDs must be unique within a profile")
        return cls(
            id=_identifier(data.get("id"), "Profile ID"),
            name=_string(data.get("name", ""), "Profile name", 256),
            pages=pages,
        )


@dataclass
class DisplayConfig:
    background: str = ""
    screensaver: str = ""
    idle_seconds: int = 0
    fps: int = 10
    screensaver_mode: str = "clock"

    def to_dict(self) -> dict:
        return {"background": self.background, "screensaver": self.screensaver,
                "idle_seconds": self.idle_seconds, "fps": self.fps,
                "screensaver_mode": self.screensaver_mode}

    @classmethod
    def from_dict(cls, value: Any) -> DisplayConfig:
        data = _object(value, {"background", "screensaver", "idle_seconds", "fps", "screensaver_mode"}, "display settings")
        idle = data.get("idle_seconds", 0)
        fps = data.get("fps", 10)
        if type(idle) is not int or not 0 <= idle <= 86400:
            raise ConfigError("Screensaver delay must be between 0 and 86400 seconds")
        if type(fps) is not int or not 1 <= fps <= 20:
            raise ConfigError("Animation frame rate must be between 1 and 20")
        mode = data.get("screensaver_mode", "clock")
        if not isinstance(mode, str) or mode not in {"clock", "media", "blank"}:
            raise ConfigError("Screensaver must be clock, media, or blank")
        return cls(_string(data.get("background", ""), "Background path", 4096),
                   _string(data.get("screensaver", ""), "Screensaver path", 4096), idle, fps, mode)


@dataclass
class AppConfig:
    version: int = SCHEMA_VERSION
    brightness: int = 75
    selected_profile: str = "default"
    profiles: list[Profile] = field(default_factory=lambda: [Profile()])
    selected_page: str = ""
    display: DisplayConfig = field(default_factory=DisplayConfig)

    def to_dict(self) -> dict:
        return {
            "version": self.version, "brightness": self.brightness,
            "selected_profile": self.selected_profile,
            "profiles": [profile.to_dict() for profile in self.profiles],
            "selected_page": self.selected_page,
            "display": self.display.to_dict(),
        }

    @classmethod
    def from_dict(cls, value: Any) -> AppConfig:
        data = _object(value, {"version", "brightness", "selected_profile", "profiles", "selected_page", "display"}, "configuration")
        if type(data.get("version")) is not int or data["version"] not in (1, SCHEMA_VERSION):
            raise ConfigError(f"Supported configuration versions are 1 and {SCHEMA_VERSION}")
        brightness = data.get("brightness", 75)
        if type(brightness) is not int or not 0 <= brightness <= 100:
            raise ConfigError("Brightness must be an integer from 0 to 100")
        profiles = [Profile.from_dict(profile) for profile in _array(data.get("profiles", []), "Profiles", 100, 1)]
        if len({profile.id for profile in profiles}) != len(profiles):
            raise ConfigError("Profile IDs must be unique")
        selected = _identifier(data.get("selected_profile", profiles[0].id), "Selected profile")
        if selected not in {profile.id for profile in profiles}:
            raise ConfigError("Selected profile does not exist")
        selected_page = _string(data.get("selected_page", ""), "Selected page", 128)
        if selected_page and selected_page not in {page.id for profile in profiles if profile.id == selected for page in profile.pages}:
            raise ConfigError("Selected page does not exist in the selected profile")
        config = cls(SCHEMA_VERSION, brightness, selected, profiles, selected_page,
                     DisplayConfig.from_dict(data.get("display", {})))
        if data["version"] == 1:
            migrate_legacy_wheel_defaults(config)
        return config

    def validate(self) -> None:
        """Validate mutable editor state before saving it."""
        self.from_dict(self.to_dict())


def default_config() -> AppConfig:
    """Create generic actions using original labels and no vendor resources."""
    keys = [
        KeyConfig("Copy", "hotkey", "Ctrl+C", color="#3366AA"),
        KeyConfig("Paste", "hotkey", "Ctrl+V", color="#3366AA"),
        KeyConfig("Undo", "hotkey", "Ctrl+Z", color="#3366AA"),
        KeyConfig("Redo", "hotkey", "Ctrl+Shift+Z", color="#3366AA"),
        KeyConfig("Browser", "url", "https://duckduckgo.com", color="#397E63"),
        KeyConfig("Files", "command", shlex.join(["xdg-open", str(Path.home())]), color="#397E63"),
        KeyConfig("Hello", "text", "Hello from StreamDock Linux!", color="#397E63"),
        KeyConfig("Mute", "media", "mute", color="#9A6342"),
        KeyConfig("Previous", "media", "previous", color="#77559B"),
        KeyConfig("Mute", "media", "mute", color="#9A6342"),
        KeyConfig("Mute", "media", "mute", color="#9A6342"),
        KeyConfig("Mute", "media", "mute", color="#9A6342"),
        KeyConfig("Volume -", "media", "volume_down", color="#9A6342"),
        KeyConfig("Volume +", "media", "volume_up", color="#9A6342"),
        KeyConfig("Volume -", "media", "volume_down", color="#9A6342"),
        KeyConfig("Volume +", "media", "volume_up", color="#9A6342"),
        KeyConfig("Volume -", "media", "volume_down", color="#9A6342"),
        KeyConfig("Volume +", "media", "volume_up", color="#9A6342"),
    ]
    return AppConfig(profiles=[Profile(pages=[Page(keys=keys)])])


def migrate_legacy_wheel_defaults(config: AppConfig) -> bool:
    """Correct old stock encoder bindings while preserving customized controls.

    Match the complete saved action, including its artwork, title and color.
    A user who edited any part of a binding keeps that binding unchanged.
    """
    legacy = [
        KeyConfig("Play / Pause", "media", "play_pause", color="#77559B"),
        KeyConfig("Next", "media", "next", color="#77559B"),
        KeyConfig("Volume +", "media", "volume_up", color="#9A6342"),
        KeyConfig("Volume -", "media", "volume_down", color="#9A6342"),
        KeyConfig("Volume +", "media", "volume_up", color="#9A6342"),
        KeyConfig("Previous", "media", "previous", color="#77559B"),
        KeyConfig("Next", "media", "next", color="#77559B"),
        KeyConfig("Undo", "hotkey", "Ctrl+Z", color="#3366AA"),
        KeyConfig("Redo", "hotkey", "Ctrl+Shift+Z", color="#3366AA"),
    ]
    corrected = default_config().profiles[0].pages[0].keys[9:]
    changed = False
    for profile in config.profiles:
        for page in profile.pages:
            for index, (old, new) in enumerate(zip(legacy, corrected), start=9):
                if old != new and page.keys[index].to_dict() == old.to_dict():
                    page.keys[index] = KeyConfig.from_dict(new.to_dict())
                    changed = True
    return changed


class ConfigStore:
    def __init__(self, path: str | Path | None = None):
        if path is None:
            config_home = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
            path = config_home / "streamdock-linux" / "config.json"
        self.path = Path(path).expanduser()

    @staticmethod
    def _read(path: Path) -> AppConfig:
        try:
            with path.open("rb") as handle:
                encoded = handle.read(MAX_CONFIG_BYTES + 1)
            if len(encoded) > MAX_CONFIG_BYTES:
                raise ConfigError("Configuration exceeds 4 MiB")
            def invalid_constant(value: str) -> None:
                raise ConfigError(f"Invalid JSON constant: {value}")
            data = json.loads(encoded.decode("utf-8"), parse_constant=invalid_constant)
            return AppConfig.from_dict(data)
        except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
            raise ConfigError(f"Invalid JSON configuration: {exc}") from exc

    def load(self) -> AppConfig:
        if not self.path.exists():
            return default_config()
        return self._read(self.path)

    @staticmethod
    def _write(config: AppConfig, path: Path) -> None:
        config.validate()
        payload = (json.dumps(config.to_dict(), ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        if len(payload) > MAX_CONFIG_BYTES:
            raise ConfigError("Configuration exceeds 4 MiB")
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_name = None
        try:
            with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent, prefix=f".{path.name}.", delete=False) as handle:
                temp_name = handle.name
                os.fchmod(handle.fileno(), 0o600)
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, path)
            temp_name = None
            directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            if temp_name is not None:
                Path(temp_name).unlink(missing_ok=True)

    def save(self, config: AppConfig) -> None:
        self._write(config, self.path)

    def import_file(self, path: str | Path) -> AppConfig:
        """Read and validate an exchange file; never run actions or overwrite settings."""
        return self._read(Path(path).expanduser())

    def export_file(self, config: AppConfig, path: str | Path) -> None:
        self._write(config, Path(path).expanduser())
