"""Editor, headless controller, and device diagnostics entry points."""

import argparse
import json
import os
from pathlib import Path
import signal
import sys
import time

from . import __version__


def parser():
    result = argparse.ArgumentParser(description="Native Linux editor for Mirabox N3 (6603:1002)")
    result.add_argument("--version", action="version", version=__version__)
    result.add_argument("--config", type=Path, help="Configuration JSON path")
    mode = result.add_mutually_exclusive_group()
    mode.add_argument("--preview", action="store_true", help="Open editor without device I/O")
    mode.add_argument("--daemon", action="store_true", help="Run device controller without editor")
    mode.add_argument("--diagnose", action="store_true", help="Read-only device/permission report as JSON")
    mode.add_argument("--monitor", action="store_true", help="Read vendor events without sending commands or running actions")
    result.add_argument("--seconds", type=float, default=0, help="Exit after this many seconds (0 = no limit)")
    result.add_argument("--knob-press-state", type=int, choices=(0, 1), default=1,
                        help="Firmware encoder press convention, default 1 (verified V25 N3)")
    result.add_argument("--screenshot", type=Path, help="Save an editor screenshot; implies preview mode")
    result.add_argument("--tray", action="store_true", help="Start in system tray; show editor if no tray is available")
    return result


def diagnose():
    from .device import enumerate_devices
    import importlib.util
    import shutil
    return {
        "app_version": __version__, "usb_id": "6603:1002",
        "devices": [info.to_dict() for info in enumerate_devices()],
        "uinput_writable": os.access("/dev/uinput", os.W_OK),
        "session": os.environ.get("XDG_SESSION_TYPE", "unknown"),
        "dependencies": {name: importlib.util.find_spec(name) is not None
                         for name in ("PySide6", "PIL", "evdev", "websockets")},
        "clipboard": {name: shutil.which(name) for name in ("wl-copy", "xclip")},
        "udev_rule_installed": Path("/etc/udev/rules.d/70-streamdock-n3.rules").is_file(),
    }


def monitor(seconds=0, knob_press_state=1):
    from .device import N3Device, enumerate_devices
    from .protocol import decode_input
    devices = enumerate_devices()
    if not devices:
        print("No Mirabox N3 vendor interface found", file=sys.stderr)
        return 1
    deadline = time.monotonic() + seconds if seconds else float("inf")
    try:
        with N3Device(devices[0]) as device:
            print("Reading N3 vendor reports. No commands or actions are sent.", file=sys.stderr)
            while time.monotonic() < deadline:
                payload = device.read(.2)
                if payload:
                    event = decode_input(payload, knob_press_state=knob_press_state)
                    print(json.dumps({"raw": payload.hex(), "event": event.__dict__ if event else None}), flush=True)
    except OSError as error:
        print(str(error), file=sys.stderr)
        return 2
    return 0


def main(argv=None):
    args = parser().parse_args(argv)
    if args.seconds < 0:
        parser().error("--seconds must be nonnegative")
    if args.tray and (args.daemon or args.monitor or args.diagnose):
        parser().error("--tray requires the graphical editor")
    if args.diagnose:
        print(json.dumps(diagnose(), indent=2))
        return 0
    if args.monitor:
        try:
            return monitor(args.seconds, args.knob_press_state)
        except KeyboardInterrupt:
            return 0
    # A screenshot is always passive, including on machines with device access.
    preview = args.preview or bool(args.screenshot)
    if args.daemon:
        from PySide6.QtCore import QCoreApplication as QtApplication
    else:
        from PySide6.QtWidgets import QApplication as QtApplication
    from PySide6.QtCore import QCoreApplication, QEvent, QTimer
    from .model import ConfigStore
    from .runtime import Controller
    app = QtApplication([sys.argv[0]])
    app.setApplicationName("StreamDock Linux")
    app.setOrganizationName("StreamDock Linux")
    store = ConfigStore(args.config)
    instance = None
    if not args.daemon and not preview:
        from .desktop import EditorInstance
        try:
            instance = EditorInstance(store.path, app)
            if not instance.acquire():
                if instance.notify(show=not args.tray):
                    return 0
                print("An editor is already running but cannot be reached. Try launching again.", file=sys.stderr)
                return 2
        except OSError as error:
            print(f"Cannot create editor instance: {error}", file=sys.stderr)
            return 2
    try:
        config = store.load()
    except (OSError, ValueError) as error:
        if instance:
            instance.close()
        print(f"Cannot load configuration: {error}", file=sys.stderr)
        return 2
    controller = Controller(config, store, preview=preview, knob_press_state=args.knob_press_state)
    if not args.daemon:
        from .ui import MainWindow
        window = MainWindow(controller)
        if instance:
            instance.activate_requested.connect(window.show_editor)
        if not args.tray or not window.tray or args.screenshot:
            window.show_editor()
    else:
        controller.worker.status.connect(lambda text, connected: print(text, flush=True))
        controller.message.connect(lambda text: print(text, flush=True))
    app.aboutToQuit.connect(controller.close)
    old_sigint = signal.signal(signal.SIGINT, lambda *unused: app.quit())
    old_sigterm = signal.signal(signal.SIGTERM, lambda *unused: app.quit())
    # Periodically return to Python so process signals work in a Qt event loop.
    signal_timer = QTimer(app)
    signal_timer.timeout.connect(lambda: None)
    signal_timer.start(200)
    controller.start()
    if args.screenshot:
        def capture():
            args.screenshot.parent.mkdir(parents=True, exist_ok=True)
            if not window.grab().save(str(args.screenshot)):
                print("Could not save screenshot", file=sys.stderr)
                app.exit(2)
        QTimer.singleShot(700, capture)
    if args.seconds:
        QTimer.singleShot(int(args.seconds * 1000), app.quit)
    try:
        return app.exec()
    finally:
        # Python signal handlers otherwise retain QApplication beyond the
        # widget wrappers. Dispose Qt objects while the interpreter/event
        # dispatcher are still alive, rather than during PySide finalization.
        signal.signal(signal.SIGINT, old_sigint)
        signal.signal(signal.SIGTERM, old_sigterm)
        signal_timer.stop()
        controller.close()
        if not args.daemon:
            window._closing = True
            window.auto_save.stop()
            if window.tray:
                window.tray.hide()
            window.close()
            window.deleteLater()
        controller.deleteLater()
        signal_timer.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if instance:
            instance.close()


if __name__ == "__main__":
    sys.exit(main())
