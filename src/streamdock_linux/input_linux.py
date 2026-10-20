"""Desktop-independent Linux keyboard injection via uinput.

The virtual keyboard works on Wayland and X11. Device creation is lazy so the
editor can run without input permissions. ``ydotool`` is a fallback when its
daemon is configured by the user. No shell is involved in either backend.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time


class InputUnavailable(RuntimeError):
    pass


# Linux input-event-codes.h key values. These are also the numeric codes used
# by ydotool; they are not HID scan codes.
_CODES = {
    "ESC": 1, "1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7,
    "7": 8, "8": 9, "9": 10, "0": 11, "MINUS": 12, "EQUAL": 13,
    "BACKSPACE": 14, "TAB": 15, "Q": 16, "W": 17, "E": 18,
    "R": 19, "T": 20, "Y": 21, "U": 22, "I": 23, "O": 24,
    "P": 25, "LEFTBRACE": 26, "RIGHTBRACE": 27, "ENTER": 28,
    "CTRL": 29, "A": 30, "S": 31, "D": 32, "F": 33, "G": 34,
    "H": 35, "J": 36, "K": 37, "L": 38, "SEMICOLON": 39,
    "APOSTROPHE": 40, "GRAVE": 41, "SHIFT": 42, "BACKSLASH": 43,
    "Z": 44, "X": 45, "C": 46, "V": 47, "B": 48, "N": 49,
    "M": 50, "COMMA": 51, "DOT": 52, "SLASH": 53, "RIGHTSHIFT": 54,
    "KPSTAR": 55, "ALT": 56, "SPACE": 57, "CAPSLOCK": 58,
    "F1": 59, "F2": 60, "F3": 61, "F4": 62, "F5": 63, "F6": 64,
    "F7": 65, "F8": 66, "F9": 67, "F10": 68, "NUMLOCK": 69,
    "SCROLLLOCK": 70, "F11": 87, "F12": 88, "KPENTER": 96,
    "RIGHTCTRL": 97, "KPSLASH": 98, "SYSRQ": 99, "RIGHTALT": 100,
    "HOME": 102, "UP": 103, "PAGEUP": 104, "LEFT": 105,
    "RIGHT": 106, "END": 107, "DOWN": 108, "PAGEDOWN": 109,
    "INSERT": 110, "DELETE": 111, "MUTE": 113, "VOLUMEDOWN": 114,
    "VOLUMEUP": 115, "PAUSE": 119, "SUPER": 125, "RIGHTSUPER": 126,
    "MENU": 127, "NEXTSONG": 163, "PLAYPAUSE": 164,
    "PREVIOUSSONG": 165, "STOPCD": 166,
}
_ALIASES = {
    "CONTROL": "CTRL", "LEFTCTRL": "CTRL", "LEFTCONTROL": "CTRL",
    "LEFTSHIFT": "SHIFT", "LEFTALT": "ALT", "META": "SUPER",
    "WIN": "SUPER", "WINDOWS": "SUPER", "CMD": "SUPER", "LEFTMETA": "SUPER",
    "RETURN": "ENTER", "ESCAPE": "ESC", "DEL": "DELETE",
    "PGUP": "PAGEUP", "PGDN": "PAGEDOWN", "PRINTSCREEN": "SYSRQ",
    "PRTSC": "SYSRQ", "SPACEBAR": "SPACE", "PLUS": "EQUAL",
    "-": "MINUS", "=": "EQUAL", "[": "LEFTBRACE", "]": "RIGHTBRACE",
    ";": "SEMICOLON", "'": "APOSTROPHE", "`": "GRAVE",
    "\\": "BACKSLASH", ",": "COMMA", ".": "DOT", "/": "SLASH",
}
_MEDIA = {
    "play": "PLAYPAUSE", "pause": "PLAYPAUSE", "play_pause": "PLAYPAUSE",
    "playpause": "PLAYPAUSE", "next": "NEXTSONG", "previous": "PREVIOUSSONG",
    "prev": "PREVIOUSSONG", "stop": "STOPCD", "mute": "MUTE",
    "volume_up": "VOLUMEUP", "volume_down": "VOLUMEDOWN",
}
_UNSHIFTED = {
    " ": "SPACE", "\n": "ENTER", "\t": "TAB", "-": "MINUS", "=": "EQUAL",
    "[": "LEFTBRACE", "]": "RIGHTBRACE", ";": "SEMICOLON", "'": "APOSTROPHE",
    "`": "GRAVE", "\\": "BACKSLASH", ",": "COMMA", ".": "DOT", "/": "SLASH",
}
_SHIFTED = dict(zip('!@#$%^&*()_+{}:"~|<>?', '1234567890-=[];\'`\\,./'))


def parse_hotkey(value: str) -> list[int]:
    """Turn ``Ctrl+Shift+C`` into Linux keycodes, rejecting unknown names."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Enter a hotkey such as Ctrl+Shift+C")
    names = value.split("+")
    if len(names) > 8 or any(not name.strip() for name in names):
        raise ValueError("Use + between key names; spell the plus key as Plus")
    codes: list[int] = []
    for original in names:
        name = original.strip().upper()
        if name.startswith("KEY_"):
            name = name[4:]
        name = _ALIASES.get(name, name)
        if name not in _CODES:
            raise ValueError(f"Unknown hotkey key: {original.strip()}")
        if original.strip().upper() == "PLUS" and _CODES["SHIFT"] not in codes:
            codes.append(_CODES["SHIFT"])
        if _CODES[name] not in codes:
            codes.append(_CODES[name])
    return codes


class LinuxInput:
    def __init__(self):
        self._device = None
        self._pointer = None
        self._backend: str | None = None
        self._lock = threading.RLock()
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def reset_cancel(self):
        self._cancel.clear()

    def _ensure_backend(self) -> None:
        if self._backend is not None:
            return
        reason = ""
        try:
            from evdev import UInput, ecodes
            self._device = UInput(
                {ecodes.EV_KEY: sorted(set(_CODES.values()))},
                name="StreamDock Linux virtual keyboard", vendor=0x1209, product=0x0001,
            )
            # Compositors discover new input devices asynchronously. This delay
            # happens once, when the first explicit action creates the keyboard.
            time.sleep(0.2)
            self._backend = "uinput"
            return
        except ImportError:
            reason = "Install the evdev Python dependency"
        except (OSError, ValueError) as exc:
            reason = f"Cannot open /dev/uinput: {exc}"
        if shutil.which("ydotool"):
            self._backend = "ydotool"
            return
        raise InputUnavailable(f"{reason}. Grant your user access to /dev/uinput, or configure ydotool.")

    def _emit_chord(self, codes: list[int]) -> None:
        self._ensure_backend()
        if self._backend == "ydotool":
            events = [f"{code}:1" for code in codes] + [f"{code}:0" for code in reversed(codes)]
            try:
                subprocess.run(["ydotool", "key", "--key-delay", "12", *events], check=True,
                               capture_output=True, timeout=10)
            except (OSError, subprocess.SubprocessError) as exc:
                raise InputUnavailable("ydotool could not inject keys; check that ydotoold is running") from exc
            return
        pressed = []
        try:
            for code in codes:
                self._device.write(1, code, 1)
                pressed.append(code)
            self._device.syn()
            time.sleep(0.012)
        finally:
            for code in reversed(pressed):
                self._device.write(1, code, 0)
            self._device.syn()

    def hotkey(self, value: str) -> None:
        codes = parse_hotkey(value)
        with self._lock:
            self._emit_chord(codes)

    def media(self, value: str) -> None:
        name = value.strip().lower().replace(" ", "_").replace("-", "_")
        if name not in _MEDIA:
            raise ValueError(f"Unknown media action: {value}")
        with self._lock:
            self._emit_chord([_CODES[_MEDIA[name]]])

    def mouse(self, value: str) -> None:
        """Named pointer actions; relative movement uses ``move X Y``."""
        names = {"left_click", "right_click", "middle_click", "double_click", "scroll_up", "scroll_down"}
        fields = value.split()
        movement = None
        if len(fields) == 3 and fields[0] == "move":
            try:
                movement = int(fields[1]), int(fields[2])
            except ValueError as error:
                raise ValueError("Mouse movement needs integer X/Y offsets") from error
            if any(abs(n) > 10000 for n in movement):
                raise ValueError("Mouse movement is limited to 10000 units per axis")
        elif value not in names:
            raise ValueError("Choose a mouse click, scroll, or move X Y action")
        with self._lock:
            try:
                from evdev import UInput, ecodes
                if self._pointer is None:
                    self._pointer = UInput({ecodes.EV_KEY: [ecodes.BTN_LEFT, ecodes.BTN_RIGHT, ecodes.BTN_MIDDLE],
                                            ecodes.EV_REL: [ecodes.REL_X, ecodes.REL_Y, ecodes.REL_WHEEL]},
                                           name="StreamDock Linux virtual pointer")
                    time.sleep(.2)
                if movement is not None:
                    for code, amount in zip((ecodes.REL_X, ecodes.REL_Y), movement):
                        self._pointer.write(ecodes.EV_REL, code, amount)
                    self._pointer.syn()
                elif value.startswith("scroll_"):
                    self._pointer.write(ecodes.EV_REL, ecodes.REL_WHEEL, 1 if value == "scroll_up" else -1)
                    self._pointer.syn()
                else:
                    code = {"right_click": ecodes.BTN_RIGHT, "middle_click": ecodes.BTN_MIDDLE}.get(value, ecodes.BTN_LEFT)
                    for _ in range(2 if value == "double_click" else 1):
                        try:
                            self._pointer.write(ecodes.EV_KEY, code, 1)
                            self._pointer.syn()
                            time.sleep(.012)
                        finally:
                            self._pointer.write(ecodes.EV_KEY, code, 0)
                            self._pointer.syn()
                        if value == "double_click":
                            time.sleep(.05)
            except ImportError as error:
                raise InputUnavailable("Mouse actions need the evdev Python dependency") from error
            except OSError as error:
                raise InputUnavailable(f"Cannot use virtual pointer through /dev/uinput: {error}") from error

    @staticmethod
    def _character_codes(character: str) -> list[int]:
        shift = False
        if character.isascii() and character.isalpha():
            name = character.upper()
            shift = character.isupper()
        elif character in "0123456789":
            name = character
        elif character in _SHIFTED:
            name = _UNSHIFTED.get(_SHIFTED[character], _SHIFTED[character])
            shift = True
        elif character in _UNSHIFTED:
            name = _UNSHIFTED[character]
        else:
            raise ValueError("Text contains characters requiring clipboard paste")
        return ([_CODES["SHIFT"]] if shift else []) + [_CODES[name]]

    def text(self, value: str) -> None:
        if not value:
            return
        with self._lock:
            # Clipboard paste respects the active keyboard layout and supports
            # arbitrary Unicode. It replaces the clipboard when available.
            if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
                command = ["wl-copy", "--type", "text/plain;charset=utf-8"]
            elif os.environ.get("DISPLAY") and shutil.which("xclip"):
                command = ["xclip", "-selection", "clipboard", "-in"]
            else:
                command = None
            if command:
                # Create the virtual keyboard first so a permission failure
                # doesn't replace the user's clipboard without typing anything.
                self._ensure_backend()
                try:
                    # Clipboard tools fork a selection owner; inherited pipes
                    # must not be captured or communicate() can wait forever.
                    subprocess.run(command, input=value.encode("utf-8"), check=True,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                except (OSError, subprocess.SubprocessError) as exc:
                    raise InputUnavailable("Could not set the desktop clipboard") from exc
                self._emit_chord([_CODES["CTRL"], _CODES["V"]])
                return
            try:
                chords = [self._character_codes(char) for char in value]
            except ValueError as exc:
                raise InputUnavailable("Unicode text needs wl-copy on Wayland or xclip on X11") from exc
            for codes in chords:
                if self._cancel.is_set():
                    raise InputUnavailable("Text action cancelled")
                self._emit_chord(codes)

    @property
    def backend(self) -> str:
        return self._backend or "not initialized"

    def close(self) -> None:
        with self._lock:
            if self._device is not None:
                self._device.close()
            self._device = None
            self._backend = None
            if self._pointer is not None:
                self._pointer.close()
                self._pointer = None
