"""Desktop installation and a per-user, per-configuration editor instance."""

import argparse
import fcntl
import hashlib
import os
from pathlib import Path
import sys
import time

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket


def desktop_command(launcher: str | Path) -> str:
    """Quote one executable for Desktop Entry Exec syntax (not a shell)."""
    path = str(Path(launcher).expanduser().resolve())
    if any(character in path for character in ("\n", "\r", "\0", "=")):
        raise ValueError("Launcher path must not contain line breaks, NUL or an equals sign")
    for original, escaped in (("\\", "\\\\"), ('"', '\\"'), ("`", "\\`"), ("$", "\\$")):
        path = path.replace(original, escaped)
    # Desktop Entry string escaping is decoded before Exec argument quoting.
    return '"' + path.replace("\\", "\\\\").replace("%", "%%") + '"'


def desktop_entry(launcher: str | Path, *, autostart: bool = False) -> str:
    command = desktop_command(launcher)
    if autostart:
        return ("[Desktop Entry]\nType=Application\nName=StreamDock Linux\n"
                "Comment=Run Mirabox N3 controls in the system tray\n"
                f"Exec={command} --tray\nIcon=input-keyboard\nTerminal=false\n"
                "X-GNOME-Autostart-enabled=true\n")
    return ("[Desktop Entry]\nType=Application\nName=StreamDock Linux\n"
            "Comment=Configure Mirabox N3 keys and knobs\n"
            f"Exec={command}\nIcon=input-keyboard\nTerminal=false\n"
            "Categories=Utility;\nStartupNotify=true\n"
            "Actions=Tray;\n\n[Desktop Action Tray]\nName=Start in system tray\n"
            f"Exec={command} --tray\n")


def install_entries(launcher: str | Path, *, autostart: bool = False) -> tuple[Path, Path | None]:
    data_home = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    applications = data_home / "applications" / "streamdock-linux.desktop"
    applications.parent.mkdir(parents=True, exist_ok=True)
    applications.write_text(desktop_entry(launcher), encoding="utf-8")
    startup = None
    if autostart:
        startup = config_home / "autostart" / "streamdock-linux.desktop"
        startup.parent.mkdir(parents=True, exist_ok=True)
        startup.write_text(desktop_entry(launcher, autostart=True), encoding="utf-8")
    return applications, startup


def remove_autostart() -> None:
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    (config_home / "autostart" / "streamdock-linux.desktop").unlink(missing_ok=True)


class EditorInstance(QObject):
    """Keep one live editor for a config, and reopen it from another launch.

    The device controller has its own lock, so the optional headless daemon
    remains compatible. A lock protects stale-socket cleanup and startup races.
    """

    activate_requested = Signal()

    def __init__(self, config_path: Path, parent=None):
        super().__init__(parent)
        runtime_base = Path(os.environ.get("XDG_RUNTIME_DIR", str(Path.home() / ".cache")))
        runtime = runtime_base / "streamdock-linux"
        runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        identity = f"{os.getuid()}:{config_path.expanduser().resolve()}".encode()
        name = hashlib.sha256(identity).hexdigest()[:20]
        self.socket_path = str(runtime / f"editor-{name}.sock")
        self.lock_path = runtime / f"editor-{name}.lock"
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._accept)
        self._lock = None
        self._clients = set()

    def acquire(self) -> bool:
        self._lock = self.lock_path.open("a")
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self._lock.close()
            self._lock = None
            return False
        # Only the lock owner can remove a socket left by an unclean exit.
        QLocalServer.removeServer(self.socket_path)
        if not self.server.listen(self.socket_path):
            self.close()
            raise OSError(f"Cannot start editor socket: {self.server.errorString()}")
        return True

    def notify(self, *, show: bool = True) -> bool:
        client = QLocalSocket(self)
        try:
            deadline = time.monotonic() + 2
            while True:
                client.connectToServer(self.socket_path)
                if client.waitForConnected(100):
                    break
                if time.monotonic() >= deadline:
                    return False
                client.abort()
                time.sleep(.025)
            client.write(b"show\n" if show else b"keep\n")
            return not client.bytesToWrite() or client.waitForBytesWritten(1000)
        finally:
            client.disconnectFromServer()
            client.close()
            client.deleteLater()

    def _accept(self):
        while self.server.hasPendingConnections():
            client = self.server.nextPendingConnection()
            self._clients.add(client)
            client.readyRead.connect(lambda client=client: self._read(client))
            client.disconnected.connect(lambda client=client: self._discard(client))
            if client.bytesAvailable():
                self._read(client)

    def _read(self, client):
        if client.readLine(16) == b"show\n":
            self.activate_requested.emit()

    def _discard(self, client):
        self._clients.discard(client)
        client.deleteLater()

    def close(self):
        if self._lock is None:
            return
        for client in tuple(self._clients):
            client.close()
        self._clients.clear()
        self.server.close()
        QLocalServer.removeServer(self.socket_path)
        self._lock.close()
        self._lock = None


def main(argv=None):
    parser = argparse.ArgumentParser(description="Install local desktop entries")
    parser.add_argument("--launcher", type=Path)
    parser.add_argument("--autostart", action="store_true")
    parser.add_argument("--no-autostart", action="store_true")
    args = parser.parse_args(argv)
    if args.no_autostart:
        remove_autostart()
        return 0
    if not args.launcher:
        parser.error("--launcher is required")
    install_entries(args.launcher, autostart=args.autostart)
    return 0


if __name__ == "__main__":
    sys.exit(main())
