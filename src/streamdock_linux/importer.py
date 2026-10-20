"""Read legacy StreamDock profiles as data, without extracting or running them.

The format was independently described from operator-supplied manifests. Images
and plugin code are deliberately not imported. Foreign rectangular key layouts
are paginated onto the N3's six LCD keys; unidentified knob layouts are reported.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import stat
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

from .input_linux import parse_hotkey
from .model import AppConfig, ConfigError, KeyConfig, LCD_KEY_COUNT, Page, Profile

MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_MANIFEST_TOTAL = 16 * 1024 * 1024
MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
MAX_MEMBERS = 4096
MAX_PAGES = 100
MAX_STEPS = 256


class LegacyImportError(ConfigError):
    """The selected legacy file cannot be imported safely or unambiguously."""


def _decode_manifest(encoded: bytes, label: str) -> dict:
    if len(encoded) > MAX_MANIFEST_BYTES:
        raise LegacyImportError(f"Manifest exceeds 4 MiB: {label}")
    try:
        def reject_constant(value: str) -> None:
            raise ValueError(f"Invalid JSON constant: {value}")
        value = json.loads(encoded.decode("utf-8-sig"), parse_constant=reject_constant)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise LegacyImportError(f"Invalid legacy manifest: {label}") from exc
    if not isinstance(value, dict) or not isinstance(value.get("Actions"), dict):
        raise LegacyImportError(f"Legacy manifest needs an Actions object: {label}")
    return value


def _disk_manifests(path: Path) -> list[tuple[str, dict]]:
    if path.is_dir():
        root_file = path / "manifest.json"
    else:
        root_file = path
    root = root_file.parent.resolve()
    candidates = [root_file]
    nested = root / "profiles"
    if nested.is_dir():
        for candidate in nested.rglob("manifest.json"):
            if candidate.parent.name.endswith(".sdProfile"):
                candidates.append(candidate)
                if len(candidates) > MAX_PAGES:
                    raise LegacyImportError("Profile contains more than 100 manifests")
    result = []
    total = 0
    for candidate in candidates:
        resolved = candidate.resolve()
        if not resolved.is_relative_to(root):
            raise LegacyImportError("Profile contains a link outside its directory")
        try:
            with resolved.open("rb") as handle:
                encoded = handle.read(MAX_MANIFEST_BYTES + 1)
        except OSError as exc:
            raise LegacyImportError(f"Cannot read manifest: {candidate.name}") from exc
        total += len(encoded)
        if total > MAX_MANIFEST_TOTAL:
            raise LegacyImportError("Combined profile manifests exceed 16 MiB")
        label = str(candidate.relative_to(root))
        result.append((root.name if candidate == root_file else str(candidate.parent.relative_to(root)),
                       _decode_manifest(encoded, label)))
    return result


def _archive_manifests(path: Path) -> list[tuple[str, dict]]:
    try:
        if path.stat().st_size > MAX_ARCHIVE_BYTES:
            raise LegacyImportError("Profile archive exceeds 256 MiB")
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members) > MAX_MEMBERS:
                raise LegacyImportError("Profile archive has too many members")
            seen: set[str] = set()
            total = 0
            for member in members:
                name = PurePosixPath(member.filename)
                if ("\\" in member.filename or name.is_absolute() or ".." in name.parts
                        or (name.parts and ":" in name.parts[0])):
                    raise LegacyImportError("Profile archive contains an unsafe member path")
                normalized = str(name)
                if normalized in seen:
                    raise LegacyImportError("Profile archive contains duplicate member paths")
                seen.add(normalized)
                if stat.S_ISLNK(member.external_attr >> 16):
                    raise LegacyImportError("Profile archive contains a symbolic link")
                if member.flag_bits & 1:
                    raise LegacyImportError("Encrypted profile archives are unsupported")
                total += member.file_size
                if total > MAX_ARCHIVE_BYTES:
                    raise LegacyImportError("Expanded profile archive exceeds 256 MiB")
            manifests = [m for m in members if not m.is_dir() and PurePosixPath(m.filename).name == "manifest.json"]
            if not manifests:
                raise LegacyImportError("Profile archive has no manifest.json")
            minimum_depth = min(len(PurePosixPath(m.filename).parts) for m in manifests)
            roots = [m for m in manifests if len(PurePosixPath(m.filename).parts) == minimum_depth]
            if len(roots) != 1:
                raise LegacyImportError("Profile archive has multiple possible root manifests")
            root_member = roots[0]
            prefix = PurePosixPath(root_member.filename).parent
            ordered = [root_member] + sorted(
                (m for m in manifests if m is not root_member and
                 PurePosixPath(m.filename).is_relative_to(prefix) and
                 PurePosixPath(m.filename).parent.name.endswith(".sdProfile")),
                key=lambda m: m.filename,
            )
            if len(ordered) > MAX_PAGES:
                raise LegacyImportError("Profile archive contains more than 100 manifests")
            result = []
            total_json = 0
            for member in ordered:
                if member.file_size > MAX_MANIFEST_BYTES:
                    raise LegacyImportError("A profile manifest exceeds 4 MiB")
                total_json += member.file_size
                if total_json > MAX_MANIFEST_TOTAL:
                    raise LegacyImportError("Combined profile manifests exceed 16 MiB")
                with archive.open(member) as handle:
                    encoded = handle.read(MAX_MANIFEST_BYTES + 1)
                parent = PurePosixPath(member.filename).parent
                source_id = str(parent) if str(parent) != "." else path.stem
                result.append((source_id, _decode_manifest(encoded, member.filename)))
            return result
    except (OSError, zipfile.BadZipFile, RuntimeError, EOFError, NotImplementedError) as exc:
        raise LegacyImportError("Cannot read the selected profile archive") from exc


def _text(value: Any, maximum: int = 65536) -> str:
    if not isinstance(value, str) or len(value) > maximum or "\x00" in value:
        return ""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return ""
    return value


def _identifier(source: str, prefix: str) -> str:
    return prefix + hashlib.sha256(source.encode("utf-8")).hexdigest()[:16]


_VKEYS = {
    8: "Backspace", 9: "Tab", 13: "Enter", 19: "Pause", 20: "CapsLock",
    27: "Escape", 32: "Space", 33: "PageUp", 34: "PageDown", 35: "End",
    36: "Home", 37: "Left", 38: "Up", 39: "Right", 40: "Down",
    44: "PrintScreen", 45: "Insert", 46: "Delete", 91: "Super", 92: "RightSuper",
    93: "Menu", 144: "NumLock", 145: "ScrollLock", 186: "Semicolon",
    187: "Equal", 188: "Comma", 189: "Minus", 190: "Dot", 191: "Slash",
    192: "Grave", 219: "LeftBrace", 220: "Backslash", 221: "RightBrace",
    222: "Apostrophe",
}
_QTKEYS = {0x01000000: "Escape", 0x01000001: "Tab", 0x01000003: "Backspace",
           0x01000004: "Enter", 0x01000005: "Enter", 0x01000006: "Insert",
           0x01000007: "Delete", 0x01000010: "Home", 0x01000011: "End",
           0x01000012: "Left", 0x01000013: "Up", 0x01000014: "Right",
           0x01000015: "Down", 0x01000016: "PageUp", 0x01000017: "PageDown"}


def _hotkey(settings: dict) -> str:
    code = settings.get("VKeyCode")
    key = ""
    if type(code) is int:
        if 48 <= code <= 57 or 65 <= code <= 90:
            key = chr(code)
        elif 112 <= code <= 123:
            key = f"F{code - 111}"
        else:
            key = _VKEYS.get(code, "")
    if not key and type(settings.get("QTKeyCode")) is int:
        code = settings["QTKeyCode"]
        key = chr(code) if 48 <= code <= 57 or 65 <= code <= 90 else _QTKEYS.get(code, "")
    if not key:
        return ""
    modifiers = [name for field, name in (
        ("KeyCtrl", "Ctrl"), ("RKeyCtrl", "RightCtrl"),
        ("KeyShift", "Shift"), ("RKeyShift", "RightShift"),
        ("KeyOption", "Alt"), ("RKeyOption", "RightAlt"),
        ("KeyCmd", "Super"), ("RKeyCmd", "RightSuper"),
    ) if settings.get(field) is True]
    value = "+".join([*modifiers, key])
    try:
        parse_hotkey(value)
    except ValueError:
        return ""
    return value


_MEDIA = {0: "previous", 1: "play_pause", 2: "next", 3: "stop", 4: "mute",
          5: "volume_up", 6: "volume_down"}
_DIRECT_MEDIA = {
    "com.hotspot.streamdock.hotkey.quickcontrol.mute": "mute",
    "com.hotspot.streamdock.hotkey.quickcontrol.volumeup": "volume_up",
    "com.hotspot.streamdock.hotkey.quickcontrol.volumedown": "volume_down",
    "com.hotspot.streamdock.touchbar.playpause": "play_pause",
    "com.hotspot.streamdock.touchbar.nexttrack": "next",
    "com.hotspot.streamdock.touchbar.previoustrack": "previous",
}


class _Converter:
    def __init__(self, aliases: dict[str, str], warnings: list[str]):
        self.aliases = aliases
        self.warnings = warnings
        self.budget = MAX_STEPS

    def warn(self, context: str, message: str) -> None:
        self.warnings.append(f"{context}: {message}")

    def target(self, settings: dict) -> str:
        for field in ("ProfileUUID", "PageUUID", "profile", "page", "path"):
            value = _text(settings.get(field), 4096)
            if value:
                for candidate in (value, value.replace("\\", "/"),
                                  PurePosixPath(value.replace("\\", "/")).name):
                    if candidate in self.aliases:
                        return self.aliases[candidate]
        return ""

    def action(self, data: Any, context: str, depth: int = 0) -> KeyConfig:
        if not isinstance(data, dict):
            self.warn(context, "invalid action object; left unassigned")
            return KeyConfig()
        states = data.get("States", [])
        index = data.get("State", 0)
        state = (states[index] if isinstance(states, list) and type(index) is int
                 and 0 <= index < len(states) and isinstance(states[index], dict) else {})
        title = _text(state.get("Title"), 256) or _text(data.get("Name"), 256)
        key = KeyConfig(title=title)
        if state.get("Image"):
            self.warn(context, "image reference omitted; choose your own local image")
        settings = data.get("Settings", {})
        if not isinstance(settings, dict):
            self.warn(context, "invalid settings object; left unassigned")
            return key
        uuid = _text(data.get("UUID"), 256)
        prefix = "com.hotspot.streamdock."
        suffix = uuid[len(prefix):] if isinstance(uuid, str) and uuid.startswith(prefix) else ""
        if suffix == "system.website":
            value = _text(settings.get("path"))
            try:
                parsed = urlsplit(value)
                valid = parsed.scheme.lower() in {"https", "http"} and bool(parsed.netloc)
            except ValueError:
                valid = False
            if valid and settings.get("openInBrowser", True) is not False:
                key.kind, key.value = "url", value
            else:
                self.warn(context, "website settings could not be translated; left unassigned")
        elif suffix in {"system.open", "system.openApps"}:
            value = _text(settings.get("path"))
            if (re.match(r"^[a-zA-Z]:", value) or "\\" in value
                    or value.lower().endswith((".exe", ".bat", ".cmd", ".lnk", ".msi"))):
                self.warn(context, "Windows application/path is incompatible; choose a Linux command")
            elif value.startswith("/"):
                key.kind, key.value = "command", shlex.join(["xdg-open", value])
                self.warn(context, "local open action translated to xdg-open; review the Linux path")
            else:
                self.warn(context, "open action needs an explicit Linux path; left unassigned")
        elif suffix in {"system.hotkey", "system.super.hotkey"}:
            if isinstance(settings.get("Hotkeys"), list) and any(
                isinstance(h, dict) and h.get("VKeyCode", -1) != -1 for h in settings["Hotkeys"]
            ):
                self.warn(context, "multiple legacy hotkeys need manual review; left unassigned")
            else:
                value = _hotkey(settings)
                if value:
                    key.kind, key.value = "hotkey", value
                else:
                    self.warn(context, "unrecognized platform key code; left unassigned")
        elif suffix == "system.text":
            value = _text(settings.get("text", settings.get("Text")))
            if value:
                key.kind, key.value = "text", value
            else:
                self.warn(context, "text settings could not be translated; left unassigned")
        elif suffix == "system.multimedia" or uuid in _DIRECT_MEDIA:
            value = _DIRECT_MEDIA.get(uuid)
            if value is None and type(settings.get("actionIdx")) is int:
                value = _MEDIA.get(settings["actionIdx"])
            if value:
                key.kind, key.value = "media", value
            else:
                self.warn(context, "unsupported media action; left unassigned")
        elif suffix in {"page.next", "page.previous"}:
            key.kind, key.target = "page", suffix.split(".")[-1]
        elif suffix in {"page.goto", "profile.openchild", "profile.rotate"}:
            target = self.target(settings)
            if target:
                key.kind = "folder" if suffix == "profile.openchild" else "page"
                key.target = target
            else:
                self.warn(context, "navigation target is not in this import; left unassigned")
        elif suffix == "profile.backtoparent":
            key.kind = "back"
        elif suffix == "multiactions.routine":
            steps = settings.get("Actions", data.get("Actions"))
            if not isinstance(steps, list) or depth >= 8 or len(steps) > self.budget:
                self.warn(context, "unsupported or excessive multi-action layout; left unassigned")
            else:
                self.budget -= len(steps)
                key.kind = "multi"
                key.steps = [self.action(item, f"{context} step {i + 1}", depth + 1).to_dict()
                             for i, item in enumerate(steps)]
        elif suffix == "multiactions.delay":
            self.warn(context, "legacy delay units are unverified; left unassigned")
        else:
            self.warn(context, "unsupported action type; kept as an unassigned placeholder")
        return key


def import_legacy(path: str | Path) -> tuple[AppConfig, list[str]]:
    """Build a reviewable configuration from a manifest, directory or ZIP.

    This reads files only. It never launches actions/plugins, extracts archives,
    downloads URLs, copies artwork, or changes the current application settings.
    Unsupported actions preserve their title as ``kind='none'`` placeholders.
    """
    path = Path(path).expanduser().resolve()
    if path.is_file() and path.suffix.lower() in {".streamdockprofile", ".zip"}:
        manifests = _archive_manifests(path)
    else:
        manifests = _disk_manifests(path)
    warnings: list[str] = []
    pages: list[Page] = []
    aliases: dict[str, str] = {}
    assignments: list[tuple[Page, int, Any, str]] = []
    for source_id, manifest in manifests:
        name = _text(manifest.get("Name"), 256) or "Imported page"
        parsed: list[tuple[int, int, Any, str]] = []
        for coordinate, action in manifest["Actions"].items():
            if not isinstance(coordinate, str) or not re.fullmatch(r"\d{1,3},\d{1,3}", coordinate):
                warnings.append(f"{name}: unrecognized control coordinate omitted")
                continue
            x, y = map(int, coordinate.split(","))
            if x >= 128 or y >= 128:
                raise LegacyImportError("Legacy key coordinates exceed supported bounds")
            controller = action.get("Controller", "") if isinstance(action, dict) else ""
            if not isinstance(controller, str) or controller not in {"", "Keypad"}:
                warnings.append(f"{name} {coordinate}: unverified controller layout omitted")
                continue
            parsed.append((x, y, action, coordinate))
        width = max(3, max((item[0] for item in parsed), default=0) + 1)
        height = max(2, max((item[1] for item in parsed), default=0) + 1)
        count = (width * height + LCD_KEY_COUNT - 1) // LCD_KEY_COUNT
        if len(pages) + count > MAX_PAGES:
            raise LegacyImportError("Imported layout would exceed 100 pages")
        group = [Page(id=_identifier(f"{source_id}:{i}", "legacy-page-"),
                      name=name if count == 1 else f"{name[:240]} ({i + 1}/{count})")
                 for i in range(count)]
        for alias in (source_id, PurePosixPath(source_id).name,
                      PurePosixPath(source_id).name.removesuffix(".sdProfile")):
            if alias in aliases and aliases[alias] != group[0].id:
                raise LegacyImportError("Legacy profiles have ambiguous navigation identifiers")
            aliases[alias] = group[0].id
        if count > 1:
            warnings.append(f"{name}: {width}×{height} layout split across {count} N3 pages in row order")
        for x, y, action, coordinate in parsed:
            page_number, slot = divmod(y * width + x, LCD_KEY_COUNT)
            assignments.append((group[page_number], slot, action, f"{name} {coordinate}"))
        pages.extend(group)
    converter = _Converter(aliases, warnings)
    for page, index, data, context in assignments:
        converter.budget = MAX_STEPS
        page.keys[index] = converter.action(data, context)
    profile_id = _identifier(manifests[0][0], "legacy-profile-")
    config = AppConfig(selected_profile=profile_id, profiles=[Profile(
        id=profile_id, name=_text(manifests[0][1].get("Name"), 256) or "Imported scene", pages=pages,
    )])
    config.validate()
    return config, warnings
