"""Original Qt editor with a physical N3 preview and local action catalogue."""

import copy
import json
from pathlib import Path
import uuid

from PySide6.QtCore import QByteArray, QEvent, QMimeData, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QDrag, QFont, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QColorDialog, QComboBox, QFileDialog, QFormLayout,
    QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMenu, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSlider, QSplitter,
    QSpinBox, QSystemTrayIcon, QTabBar, QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import __version__
from .model import AppConfig, ConfigError, DisplayConfig, KeyConfig, Page, Profile
from .render import key_image

ACTION_LABELS = {
    "none": "Empty", "hotkey": "Hotkey", "text": "Text", "command": "Open application",
    "url": "Website", "media": "Media control", "profile": "Switch profile",
    "page": "Go to page", "folder": "Open folder", "back": "Back",
    "multi": "Multi action", "delay": "Delay", "obs": "OBS Studio",
    "mouse": "Mouse", "audio": "Play sound", "microphone": "Microphone",
    "udp": "UDP message", "device": "Device control",
}
CATALOGUE = {
    "System": ["hotkey", "text", "command", "url", "media", "mouse", "audio", "microphone", "device"],
    "Navigation": ["profile", "page", "folder", "back"],
    "Automation": ["multi", "delay", "udp"],
    "Streaming": ["obs"],
}
HELP = {
    "none": "Drag an action onto a control, or choose one above.",
    "hotkey": "Shortcut such as Ctrl+Shift+S, Super+Return, or Alt+Tab.",
    "text": "Types this text using clipboard paste. Requires wl-copy on Wayland for Unicode.",
    "command": "Command and arguments, for example: firefox --new-window. Quote paths with spaces.",
    "url": "An http://, https:// or mailto: address opened in your default application.",
    "media": "play_pause, next, previous, stop, mute, volume_up, volume_down.",
    "profile": "Choose a profile below.", "page": "Choose a page below.",
    "folder": "Choose a page as the folder. A Back action returns to the previous page.",
    "back": "Returns from the current folder, or to the first page.",
    "multi": "Configure a sequence of actions. Steps run in order and stop after an error or cancellation.",
    "delay": "Wait this many seconds (0–60). Use inside a multi action.",
    "obs": "Configure the OBS server and choose a scene, recording, streaming, or input action.",
    "mouse": "left_click, right_click, middle_click, double_click, scroll_up, scroll_down, or move X Y.",
    "audio": "Path to an audio file, played with pw-play or ffplay.",
    "microphone": "mute, volume_up, or volume_down for the default PipeWire microphone.",
    "device": "brightness_up, brightness_down, sleep, or wake.",
    "udp": "Configure the destination host, port, and text message to send.",
}

CHOICES = {
    "media": [("Play / pause", "play_pause"), ("Previous track", "previous"), ("Next track", "next"),
              ("Stop", "stop"), ("Mute", "mute"), ("Volume up", "volume_up"), ("Volume down", "volume_down")],
    "mouse": [("Left click", "left_click"), ("Right click", "right_click"), ("Middle click", "middle_click"),
              ("Double click", "double_click"), ("Scroll up", "scroll_up"), ("Scroll down", "scroll_down")],
    "microphone": [("Mute / unmute", "mute"), ("Volume up", "volume_up"), ("Volume down", "volume_down")],
    "device": [("Brightness up", "brightness_up"), ("Brightness down", "brightness_down"),
               ("Sleep display", "sleep"), ("Wake display", "wake")],
}

STYLE = """
QWidget { background: #24262c; color: #e4e5eb; font-size: 13px; }
QMainWindow { background: #202127; }
QLabel#muted { color: #999dab; font-size: 12px; }
QLabel#heading { color: #fbfbfd; font-size: 16px; font-weight: 600; }
QFrame#panel { background: #292b32; border: 1px solid #353740; border-radius: 7px; }
QPushButton { background: #363944; border: 1px solid #484c59; border-radius: 5px; padding: 7px 12px; }
QPushButton:hover { background: #444956; border-color: #6d7a96; }
QPushButton#primary { background: #526cda; border-color: #6c86ed; font-weight: 600; }
QPushButton#primary:hover { background: #617be5; }
QLineEdit, QPlainTextEdit, QComboBox { background: #1e2026; border: 1px solid #424651; border-radius: 4px; padding: 6px; selection-background-color: #526cda; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border-color: #7c92e8; }
QListWidget, QTreeWidget { background: #24262c; border: 0; outline: none; }
QListWidget::item, QTreeWidget::item { padding: 9px 6px; border-radius: 4px; }
QListWidget::item:selected, QTreeWidget::item:selected { background: #3b466c; color: white; }
QTabBar::tab { background: #292c34; padding: 7px 16px; margin-right: 4px; border-radius: 4px; }
QTabBar::tab:selected { background: #455792; }
QSplitter::handle { background: #34363e; width: 2px; }
QSlider::groove:horizontal { height: 4px; background: #494c56; border-radius: 2px; }
QSlider::handle:horizontal { width: 13px; margin: -5px 0; background: #a8b7fa; border-radius: 6px; }
QToolTip { background: #353a4b; border: 1px solid #7482b2; padding: 5px; }
QScrollArea { border: 0; }
QStatusBar { background: #202127; color: #b3b8c8; }
"""


def label(text, name=None):
    widget = QLabel(text)
    if name:
        widget.setObjectName(name)
    return widget


def button(text, callback=None, primary=False):
    widget = QPushButton(text)
    if primary:
        widget.setObjectName("primary")
    if callback:
        widget.clicked.connect(callback)
    return widget


class ActionTree(QTreeWidget):
    def __init__(self):
        super().__init__()
        self.setHeaderHidden(True)
        self.setDragEnabled(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        for category, kinds in CATALOGUE.items():
            parent = QTreeWidgetItem([category])
            parent.setFlags(parent.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
            self.addTopLevelItem(parent)
            for kind in kinds:
                item = QTreeWidgetItem([ACTION_LABELS[kind]])
                item.setData(0, Qt.ItemDataRole.UserRole, kind)
                parent.addChild(item)
            parent.setExpanded(True)

    def startDrag(self, actions):
        item = self.currentItem()
        if not item or not item.data(0, Qt.ItemDataRole.UserRole):
            return
        mime = QMimeData()
        mime.setData("application/x-streamdock-action", QByteArray(item.data(0, Qt.ItemDataRole.UserRole).encode()))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)

    def filter(self, text):
        for i in range(self.topLevelItemCount()):
            parent = self.topLevelItem(i)
            visible = False
            for j in range(parent.childCount()):
                child = parent.child(j)
                match = text.casefold() in child.text(0).casefold() or text.casefold() in parent.text(0).casefold()
                child.setHidden(not match)
                visible |= match
            parent.setHidden(not visible)


class ObsDialog(QDialog):
    OPERATIONS = {
        "ToggleRecord": ("Toggle recording", ""),
        "ToggleStream": ("Toggle streaming", ""),
        "ToggleRecordPause": ("Pause / resume recording", ""),
        "SetCurrentProgramScene": ("Switch scene", "sceneName"),
        "ToggleInputMute": ("Toggle input mute", "inputName"),
        "TriggerStudioModeTransition": ("Studio transition", ""),
        "ToggleVirtualCam": ("Toggle virtual camera", ""),
    }

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("OBS Studio action")
        self.resize(470, 300)
        root = QVBoxLayout(self)
        form = QFormLayout()
        self.url = QLineEdit(settings.get("url", "ws://127.0.0.1:4455"))
        form.addRow("OBS server", self.url)
        self.operation = QComboBox()
        for request, (title, _) in self.OPERATIONS.items():
            self.operation.addItem(title, request)
        current = settings.get("requestType", "ToggleRecord")
        if current not in self.OPERATIONS:
            self.operation.addItem(current, current)
        self.operation.setCurrentIndex(self.operation.findData(current))
        form.addRow("Action", self.operation)
        self.target = QLineEdit()
        field = self.OPERATIONS.get(current, ("", ""))[1]
        self.target.setText(str(settings.get("requestData", {}).get(field, "")))
        self.target_label = QLabel("Scene or input name")
        form.addRow(self.target_label, self.target)
        self.advanced = QPlainTextEdit(json.dumps(settings.get("requestData", {}), indent=2))
        form.addRow("Advanced request data", self.advanced)
        self.password_env = QLineEdit(settings.get("passwordEnv", "STREAMDOCK_OBS_PASSWORD"))
        form.addRow("Password variable", self.password_env)
        root.addLayout(form)
        info = label("Enter the OBS scene/input name exactly as it appears in OBS. Enable the WebSocket server under OBS Tools. The password is read from the environment.", "muted")
        info.setWordWrap(True)
        root.addWidget(info)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        controls.accepted.connect(self.validate_and_accept)
        controls.rejected.connect(self.reject)
        root.addWidget(controls)
        self.operation.currentIndexChanged.connect(self.update_fields)
        self.update_fields()

    def update_fields(self, *_):
        request = self.operation.currentData()
        known = request in self.OPERATIONS
        field = self.OPERATIONS.get(request, ("", ""))[1]
        self.target.setVisible(bool(field))
        self.target_label.setVisible(bool(field))
        self.target_label.setText("Scene name" if field == "sceneName" else "Input name")
        self.advanced.setVisible(not known)

    def settings(self):
        request = self.operation.currentData()
        if request not in self.OPERATIONS:
            data = json.loads(self.advanced.toPlainText() or "{}")
            if not isinstance(data, dict):
                raise ValueError("Request data must be an object")
        else:
            field = self.OPERATIONS[request][1]
            data = {field: self.target.text()} if field else {}
            if field and not self.target.text().strip():
                raise ValueError("Enter a scene or input name")
        return {"url": self.url.text(), "requestType": request, "requestData": data,
                "passwordEnv": self.password_env.text() or "STREAMDOCK_OBS_PASSWORD"}

    def validate_and_accept(self):
        try:
            self.settings()
        except ValueError as error:
            QMessageBox.warning(self, "Check OBS action", str(error))
            return
        self.accept()


class SequenceDialog(QDialog):
    """Visual sequence editor; steps are ordinary actions with the same schema."""

    def __init__(self, steps, controller, parent=None, depth=0):
        super().__init__(parent)
        self.controller = controller
        self.depth = depth
        self.loading = False
        self.setWindowTitle("Multi action sequence")
        self.resize(650, 560)
        root = QVBoxLayout(self)
        root.addWidget(label("Actions run in order. Drag steps to reorder them.", "muted"))
        self.steps = QListWidget()
        self.steps.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        for step in steps:
            self.append(step)
        root.addWidget(self.steps, 1)
        bar = QHBoxLayout()
        bar.addWidget(button("Add step", self.add))
        bar.addWidget(button("Remove step", self.remove))
        bar.addStretch()
        root.addLayout(bar)
        form = QFormLayout()
        self.kind = QComboBox()
        for kind, text in ACTION_LABELS.items():
            self.kind.addItem(text, kind)
        self.title = QLineEdit()
        self.value = QPlainTextEdit()
        self.value.setMaximumHeight(90)
        self.target = QComboBox()
        form.addRow("Label", self.title)
        form.addRow("Action", self.kind)
        form.addRow("Value", self.value)
        form.addRow("Target", self.target)
        root.addLayout(form)
        self.configure = button("Configure…", self.configure_step)
        root.addWidget(self.configure)
        self.hint = label("", "muted")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        controls.accepted.connect(self.validate_and_accept)
        controls.rejected.connect(self.reject)
        root.addWidget(controls)
        self.steps.currentRowChanged.connect(self.select)
        self.kind.currentIndexChanged.connect(self.change_kind)
        self.title.textChanged.connect(self.update_step)
        self.value.textChanged.connect(self.update_step)
        self.target.currentIndexChanged.connect(self.update_step)
        if self.steps.count():
            self.steps.setCurrentRow(0)
        else:
            self.add()

    def append(self, step):
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, copy.deepcopy(step))
        item.setText(step.get("title") or ACTION_LABELS.get(step.get("kind"), "Empty"))
        self.steps.addItem(item)

    def add(self):
        if self.steps.count() >= 256:
            return
        self.append(KeyConfig(kind="delay", value="0.2", title="Wait").to_dict())
        self.steps.setCurrentRow(self.steps.count() - 1)

    def remove(self):
        row = self.steps.currentRow()
        if row >= 0:
            self.steps.takeItem(row)

    def select(self, row):
        item = self.steps.item(row)
        if not item:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        self.loading = True
        self.title.setText(data.get("title", ""))
        kind = data.get("kind", "none")
        self.kind.setCurrentIndex(self.kind.findData(kind))
        self.value.setPlainText(data.get("value", ""))
        self.target.clear()
        items = self.controller.config.profiles if kind == "profile" else self.controller.profile.pages
        for target in items:
            self.target.addItem(target.name, target.id)
        index = self.target.findData(data.get("target", ""))
        if index >= 0:
            self.target.setCurrentIndex(index)
        self.target.setVisible(kind in ("profile", "page", "folder"))
        self.value.setVisible(kind not in ("none", "back", "multi", "obs", "profile", "page", "folder"))
        self.configure.setVisible(kind in ("multi", "obs"))
        self.hint.setText(HELP.get(kind, ""))
        self.loading = False

    def change_kind(self, *_):
        if self.loading or not self.steps.currentItem():
            return
        item = self.steps.currentItem()
        data = item.data(Qt.ItemDataRole.UserRole)
        data["kind"] = self.kind.currentData()
        data["value"] = ""
        item.setData(Qt.ItemDataRole.UserRole, data)
        self.select(self.steps.currentRow())
        self.update_step()

    def update_step(self, *_):
        if self.loading or not self.steps.currentItem():
            return
        item = self.steps.currentItem()
        data = item.data(Qt.ItemDataRole.UserRole)
        kind = self.kind.currentData()
        data.update(title=self.title.text(), kind=kind, value=self.value.toPlainText())
        if kind in ("profile", "page", "folder"):
            data["target"] = self.target.currentData() or ""
        item.setData(Qt.ItemDataRole.UserRole, data)
        item.setText(data["title"] or ACTION_LABELS.get(kind, "Empty"))

    def configure_step(self):
        item = self.steps.currentItem()
        if not item:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        if data["kind"] == "multi":
            if self.depth >= 7:
                QMessageBox.warning(self, "Sequence limit", "Multi actions can nest up to eight levels.")
                return
            dialog = SequenceDialog(data.get("steps", []), self.controller, self, self.depth + 1)
            if dialog.exec():
                data["steps"] = dialog.result_steps()
        elif data["kind"] == "obs":
            dialog = ObsDialog(data.get("obs", {}), self)
            if dialog.exec():
                data["obs"] = dialog.settings()
        item.setData(Qt.ItemDataRole.UserRole, data)

    def result_steps(self):
        return [self.steps.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.steps.count())]

    def validate_and_accept(self):
        try:
            KeyConfig.from_dict({"kind": "multi", "steps": self.result_steps()})
        except ValueError as error:
            QMessageBox.warning(self, "Check sequence", str(error))
            return
        self.accept()


class DisplaySettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Background and screensaver")
        self.resize(590, 350)
        root = QVBoxLayout(self)
        description = label("Backgrounds cover the full LCD panel. GIF, animated WebP and video animate within the six key regions while the controller runs; the surrounding backdrop uses the first frame.", "muted")
        description.setWordWrap(True)
        root.addWidget(description)
        form = QFormLayout()
        self.background = QLineEdit(settings.background)
        self.screensaver = QLineEdit(settings.screensaver)
        for title, field in (("Background", self.background), ("Screensaver file", self.screensaver)):
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(field, 1)
            layout.addWidget(button("Browse…", lambda checked=False, entry=field: self.browse(entry)))
            layout.addWidget(button("Clear", field.clear))
            form.addRow(title, row)
        self.mode = QComboBox()
        for title, mode in (("Moving clock", "clock"), ("Image / animation / video", "media"), ("Blank", "blank")):
            self.mode.addItem(title, mode)
        self.mode.setCurrentIndex(self.mode.findData(settings.screensaver_mode))
        form.addRow("Screensaver", self.mode)
        self.idle = QSpinBox()
        self.idle.setRange(0, 86400)
        self.idle.setValue(settings.idle_seconds)
        self.idle.setSuffix(" seconds")
        self.idle.setSpecialValueText("Disabled")
        form.addRow("After dock inactivity", self.idle)
        self.fps = QSpinBox()
        self.fps.setRange(1, 20)
        self.fps.setValue(settings.fps)
        self.fps.setSuffix(" fps")
        form.addRow("Animation limit", self.fps)
        root.addLayout(form)
        note = label("The first key press or wheel turn wakes the screensaver without running its action. Video requires ffmpeg. Use the Artwork field to assign an animation to a single key.", "muted")
        note.setWordWrap(True)
        root.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.validate_and_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def browse(self, entry):
        path, _ = QFileDialog.getOpenFileName(self, "Choose image, animation or video", "",
                                             "Media (*.png *.jpg *.jpeg *.gif *.webp *.bmp *.mp4 *.m4v *.webm *.mov *.mkv *.avi);;All files (*)")
        if path:
            entry.setText(path)

    def settings(self):
        return DisplayConfig.from_dict({"background": self.background.text(), "screensaver": self.screensaver.text(),
                                        "idle_seconds": self.idle.value(), "fps": self.fps.value(),
                                        "screensaver_mode": self.mode.currentData()})

    def validate_and_accept(self):
        try:
            settings = self.settings()
            for path in (settings.background, settings.screensaver):
                if path and not Path(path).expanduser().is_file():
                    raise ValueError(f"File does not exist: {path}")
            if settings.screensaver_mode == "media" and not settings.screensaver:
                raise ValueError("Choose a screensaver file, or select the moving clock or blank mode")
        except ValueError as error:
            QMessageBox.warning(self, "Check display settings", str(error))
            return
        self.accept()


class N3Canvas(QWidget):
    selected = Signal(int)
    activate = Signal(int)
    assigned = Signal(int, str)
    swapped = Signal(int, int)

    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        self.index = 0
        self.pressed = set()
        self._drag_start = None
        self._tiles = []
        self.setMinimumSize(500, 310)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setToolTip("Click to edit · double-click to test · drag actions or swap controls")
        self.refresh()

    def sizeHint(self):
        return QSize(720, 400)

    def refresh(self):
        self._tiles = []
        for key in self.controller.page.keys[:6]:
            try:
                tile = key_image(key, 128)
                raw = tile.tobytes("raw", "RGB")
                self._tiles.append(QImage(raw, 128, 128, 384, QImage.Format.Format_RGB888).copy())
            except (OSError, ValueError):
                self._tiles.append(None)
        self.update()

    def set_frames(self, frames):
        if len(frames) != 6 or any(len(raw) != 64 * 64 * 3 for raw in frames):
            return
        self._tiles = [QImage(raw, 64, 64, 64 * 3, QImage.Format.Format_RGB888).copy() for raw in frames]
        self.update()

    def regions(self):
        controls = {}
        for i in range(6):
            controls[i] = QRectF(50 + (i % 3) * 106, 74 + (i // 3) * 108, 88, 88)
        for i in range(3):
            controls[6 + i] = QRectF(72 + i * 106, 307, 44, 30)
        for i, (x, y, radius) in enumerate(((439, 248, 31), (569, 248, 31), (504, 117, 49))):
            controls[9 + i] = QRectF(x - radius, y - radius, radius * 2, radius * 2)
            controls[12 + i * 2] = QRectF(x - radius - 33, y - 14, 26, 28)
            controls[13 + i * 2] = QRectF(x + radius + 7, y - 14, 26, 28)
        return controls

    def _point(self, point):
        scale = min(self.width() / 680, self.height() / 380)
        return QPointF((point.x() - (self.width() - 680 * scale) / 2) / scale,
                       (point.y() - (self.height() - 380 * scale) / 2) / scale)

    def _hit(self, point):
        point = self._point(point)
        return next((i for i, rect in self.regions().items() if rect.contains(point)), None)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale = min(self.width() / 680, self.height() / 380)
        painter.translate((self.width() - 680 * scale) / 2, (self.height() - 380 * scale) / 2)
        painter.scale(scale, scale)
        painter.setPen(QPen(QColor("#0e1014"), 2))
        painter.setBrush(QColor("#121419"))
        painter.drawRoundedRect(QRectF(21, 24, 631, 334), 27, 27)
        painter.setPen(QPen(QColor("#343946"), 1))
        painter.drawRoundedRect(QRectF(32, 55, 335, 252), 12, 12)
        painter.setFont(QFont("sans-serif", 9))
        for i, rect in self.regions().items():
            active = i in self.pressed
            selected = i == self.index
            painter.setPen(QPen(QColor("#91a5ff" if selected else "#4a5263"), 3 if selected else 1))
            painter.setBrush(QColor("#566798" if active else "#282d38"))
            if i < 6:
                painter.drawRoundedRect(rect, 9, 9)
                if self._tiles[i]:
                    painter.drawImage(rect.adjusted(5, 5, -5, -5), self._tiles[i])
                painter.setPen(QColor("#929baa"))
                painter.drawText(QRectF(rect.x(), rect.y() + 88, rect.width(), 16), Qt.AlignmentFlag.AlignCenter, str(i + 1))
            elif 9 <= i < 12:
                painter.drawEllipse(rect)
                painter.setPen(QPen(QColor("#586171"), 3))
                painter.drawArc(rect.adjusted(6, 6, -6, -6), 40 * 16, 280 * 16)
                painter.setPen(QColor("#d2d7e5"))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(i - 8))
            else:
                painter.drawRoundedRect(rect, 10, 10)
                painter.setPen(QColor("#d2d7e5"))
                text = str(i + 1) if i < 9 else ("‹" if i % 2 == 0 else "›")
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.setPen(QColor("#838c9f"))
        painter.drawText(QRectF(422, 173, 170, 24), Qt.AlignmentFlag.AlignCenter, "MIRABOX N3")
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            index = self._hit(event.position())
            if index is not None:
                self.index = index
                self._drag_start = event.position().toPoint()
                self.selected.emit(index)
                self.update()

    def mouseDoubleClickEvent(self, event):
        index = self._hit(event.position())
        if index is not None:
            self.activate.emit(index)

    def mouseMoveEvent(self, event):
        if self._drag_start is not None and event.buttons() & Qt.MouseButton.LeftButton:
            if (event.position().toPoint() - self._drag_start).manhattanLength() >= QApplication.startDragDistance():
                mime = QMimeData()
                mime.setData("application/x-streamdock-key", QByteArray(str(self.index).encode()))
                drag = QDrag(self)
                drag.setMimeData(mime)
                self._drag_start = None
                drag.exec(Qt.DropAction.MoveAction)

    def mouseReleaseEvent(self, event):
        self._drag_start = None

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat("application/x-streamdock-action") or event.mimeData().hasFormat("application/x-streamdock-key"):
            event.acceptProposedAction()

    def dropEvent(self, event):
        index = self._hit(event.position())
        if index is None:
            return
        if event.mimeData().hasFormat("application/x-streamdock-action"):
            self.assigned.emit(index, bytes(event.mimeData().data("application/x-streamdock-action")).decode())
        elif event.mimeData().hasFormat("application/x-streamdock-key"):
            self.swapped.emit(int(bytes(event.mimeData().data("application/x-streamdock-key"))), index)
        event.acceptProposedAction()


class MainWindow(QMainWindow):
    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        self.selection = 0
        self._loading = False
        self._closing = False
        self.setWindowTitle("StreamDock Linux — Mirabox N3")
        self.resize(1280, 880)
        self.setMinimumSize(1060, 740)
        self.setStyleSheet(STYLE)
        self.auto_save = QTimer(self)
        self.auto_save.setSingleShot(True)
        self.auto_save.setInterval(600)
        self.auto_save.timeout.connect(self.save)
        self._build()
        self.controller.changed.connect(self.refresh)
        self.controller.message.connect(self.show_message)
        self.controller.worker.status.connect(self.device_status)
        self.controller.highlighted.connect(self.highlight)
        self.controller.worker.frames.connect(self.canvas.set_frames)
        self.controller.worker.screensaver_changed.connect(self.screensaver_state)
        self.refresh()
        self._tray()

    def _build(self):
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(16, 14, 16, 10)
        toolbar = QHBoxLayout()
        toolbar.addWidget(label("StreamDock", "heading"))
        toolbar.addWidget(label("LINUX  /  N3", "muted"))
        toolbar.addStretch()
        toolbar.addWidget(button("Import…", self.import_config))
        toolbar.addWidget(button("Export…", self.export_config))
        toolbar.addWidget(button("Help", self.help))
        toolbar.addWidget(button("Apply to device", self.apply, True))
        root.addLayout(toolbar)
        panels = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(panels, 1)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 14, 12, 0)
        left_layout.addWidget(label("DEVICE", "muted"))
        self.device_selector = QComboBox()
        self.device_selector.addItem("Mirabox N3 · 6603:1002")
        left_layout.addWidget(self.device_selector)
        self.connection = label("Starting…", "muted")
        self.connection.setWordWrap(True)
        left_layout.addWidget(self.connection)
        left_layout.addSpacing(20)
        profiles_row = QHBoxLayout()
        profiles_row.addWidget(label("PROFILES", "muted"))
        profiles_row.addStretch()
        profiles_row.addWidget(button("+", self.add_profile))
        left_layout.addLayout(profiles_row)
        self.profiles = QListWidget()
        self.profiles.currentRowChanged.connect(self.select_profile)
        self.profiles.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.profiles.customContextMenuRequested.connect(self.profile_menu)
        left_layout.addWidget(self.profiles, 1)
        left_layout.addWidget(label("DISPLAY BRIGHTNESS", "muted"))
        self.brightness = QSlider(Qt.Orientation.Horizontal)
        self.brightness.setRange(0, 100)
        self.brightness.valueChanged.connect(self.brightness_changed)
        left_layout.addWidget(self.brightness)
        self.brightness_label = label("75%", "muted")
        left_layout.addWidget(self.brightness_label)
        left_layout.addWidget(button("Background / screensaver…", self.display_settings))
        self.saver_preview = button("Preview screensaver", self.toggle_screensaver)
        self.saver_preview.setCheckable(True)
        left_layout.addWidget(self.saver_preview)
        left_layout.addSpacing(12)
        left_layout.addWidget(label("Local profiles · no account required", "muted"))
        panels.addWidget(left)

        middle = QWidget()
        mid = QVBoxLayout(middle)
        mid.setContentsMargins(14, 12, 14, 0)
        breadcrumb = QHBoxLayout()
        self.breadcrumb = label("Default / Main", "heading")
        breadcrumb.addWidget(self.breadcrumb)
        breadcrumb.addStretch()
        breadcrumb.addWidget(button("Back", lambda: self.controller.navigate("back", "")))
        mid.addLayout(breadcrumb)
        self.canvas = N3Canvas(self.controller)
        self.canvas.selected.connect(self.select_key)
        self.canvas.activate.connect(self.controller.execute)
        self.canvas.assigned.connect(self.assign)
        self.canvas.swapped.connect(self.swap)
        mid.addWidget(self.canvas, 5)
        page_row = QHBoxLayout()
        self.pages = QTabBar()
        self.pages.setExpanding(False)
        self.pages.setUsesScrollButtons(True)
        self.pages.currentChanged.connect(self.select_page)
        self.pages.tabBarDoubleClicked.connect(self.rename_page)
        page_row.addWidget(self.pages, 1)
        page_row.addWidget(button("+", self.add_page))
        page_row.addWidget(button("−", self.remove_page))
        mid.addLayout(page_row)
        mid.addWidget(label("Click a control to edit · double-click to test · drag to rearrange", "muted"))

        inspector = QFrame()
        inspector.setObjectName("panel")
        box = QVBoxLayout(inspector)
        self.control_label = label("LCD key 1", "heading")
        box.addWidget(self.control_label)
        form = QFormLayout()
        self.title = QLineEdit()
        self.title.setPlaceholderText("Title shown on the key")
        self.title.textChanged.connect(self.edit)
        form.addRow("Title", self.title)
        self.kind = QComboBox()
        for kind, text in ACTION_LABELS.items():
            self.kind.addItem(text, kind)
        self.kind.currentIndexChanged.connect(self.edit)
        form.addRow("Action", self.kind)
        self.value = QPlainTextEdit()
        self.value.setMaximumHeight(95)
        self.value.textChanged.connect(self.edit)
        form.addRow("Value", self.value)
        self.options = QComboBox()
        self.options.currentIndexChanged.connect(self.select_option)
        self.options_label = QLabel("Operation")
        form.addRow(self.options_label, self.options)
        self.configure_action_button = button("Configure…", self.configure_action)
        form.addRow("", self.configure_action_button)
        self.target = QComboBox()
        self.target.currentIndexChanged.connect(self.edit)
        self.target_label = QLabel("Target")
        form.addRow(self.target_label, self.target)
        icon_row = QWidget()
        icon_layout = QHBoxLayout(icon_row)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        self.icon_path = QLineEdit()
        self.icon_path.setPlaceholderText("Optional local image")
        self.icon_path.editingFinished.connect(self.edit)
        icon_layout.addWidget(self.icon_path)
        icon_layout.addWidget(button("Browse…", self.choose_icon))
        self.color = button("Color…", self.choose_color)
        icon_layout.addWidget(self.color)
        form.addRow("Artwork", icon_row)
        box.addLayout(form)
        self.hint = label("", "muted")
        self.hint.setWordWrap(True)
        box.addWidget(self.hint)
        actions = QHBoxLayout()
        actions.addWidget(button("Test action", lambda: self.controller.execute(self.selection)))
        actions.addWidget(button("Cancel sequence", self.controller.runner.cancel))
        actions.addStretch()
        actions.addWidget(button("Create folder", self.create_folder))
        actions.addWidget(button("Clear", self.clear))
        box.addLayout(actions)
        mid.addWidget(inspector, 3)
        panels.addWidget(middle)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(12, 14, 0, 0)
        right_layout.addWidget(label("ACTIONS", "muted"))
        search = QLineEdit()
        search.setPlaceholderText("Search actions…")
        right_layout.addWidget(search)
        self.tree = ActionTree()
        self.tree.itemDoubleClicked.connect(self.assign_item)
        search.textChanged.connect(self.tree.filter)
        right_layout.addWidget(self.tree, 1)
        right_layout.addWidget(label("Drag an action onto any key or knob", "muted"))
        panels.addWidget(right)
        panels.setSizes([205, 805, 225])
        panels.setStretchFactor(1, 1)
        self.setCentralWidget(content)
        self.statusBar().showMessage(f"StreamDock Linux {__version__} · configuration stored locally")
        save_action = QAction("Save", self)
        save_action.setShortcut(QKeySequence.StandardKey.Save)
        save_action.triggered.connect(self.apply)
        self.addAction(save_action)
        quit_action = QAction("Quit", self)
        quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        quit_action.triggered.connect(self.quit)
        self.addAction(quit_action)

    def _tray(self):
        self.tray = None
        self.tray_menu = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(self)
            pixmap = QPixmap(32, 32)
            pixmap.fill(QColor("#526cda"))
            painter = QPainter(pixmap)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("white"))
            for x in range(3):
                for y in range(2):
                    painter.drawRoundedRect(5 + x * 8, 8 + y * 9, 6, 6, 1, 1)
            painter.end()
            self.setWindowIcon(QIcon(pixmap))
            self.tray.setIcon(QIcon(pixmap))
            self.tray.setToolTip("StreamDock Linux")
            self.tray_menu = QMenu(self)
            self.tray_menu.addAction("Show editor", self.show_editor)
            self.tray_menu.addAction("Hide editor", self.hide)
            self.tray_menu.addSeparator()
            self.tray_menu.addAction("Quit", self.quit)
            self.tray.setContextMenu(self.tray_menu)
            self.tray.activated.connect(self.tray_activated)
            self.tray.messageClicked.connect(self.show_editor)
            QApplication.instance().setQuitOnLastWindowClosed(False)
            self.tray.show()

    def show_editor(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_editor()

    def changeEvent(self, event):
        super().changeEvent(event)
        if (event.type() == QEvent.Type.WindowStateChange and self.isMinimized()
                and getattr(self, "tray", None) and QSystemTrayIcon.isSystemTrayAvailable()):
            QTimer.singleShot(0, self.hide_if_minimized)

    def hide_if_minimized(self):
        if self.isMinimized():
            self.hide()

    def refresh(self):
        self._loading = True
        self.profiles.clear()
        for profile in self.controller.config.profiles:
            self.profiles.addItem(profile.name)
        self.profiles.setCurrentRow(self.controller.config.profiles.index(self.controller.profile))
        while self.pages.count():
            self.pages.removeTab(0)
        for page in self.controller.profile.pages:
            self.pages.addTab(page.name)
        self.pages.setCurrentIndex(self.controller.profile.pages.index(self.controller.page))
        self.breadcrumb.setText(f"{self.controller.profile.name}  /  {self.controller.page.name}")
        self.brightness.setValue(self.controller.config.brightness)
        self.brightness_label.setText(f"{self.controller.config.brightness}%")
        self._loading = False
        self.canvas.refresh()
        self.select_key(self.selection)

    def select_key(self, index):
        self.selection = index
        self.canvas.index = index
        self.canvas.update()
        key = self.controller.page.keys[index]
        self._loading = True
        if index < 6:
            name = f"LCD key {index + 1}"
        elif index < 9:
            name = f"Round button {index - 5}"
        elif index < 12:
            name = f"Knob {index - 8} · press"
        else:
            name = f"Knob {(index - 12) // 2 + 1} · {'left' if index % 2 == 0 else 'right'}"
        self.control_label.setText(name)
        self.title.setText(key.title)
        self.kind.setCurrentIndex(self.kind.findData(key.kind))
        self.value.setPlainText(json.dumps(key.steps, indent=2) if key.kind == "multi" else
                                json.dumps(key.obs, indent=2) if key.kind == "obs" and key.obs else key.value)
        self.icon_path.setText(key.icon)
        self.color.setStyleSheet(f"background:{key.color};")
        self.update_fields(key.kind, key.target or key.value)
        self._loading = False

    def update_fields(self, kind, target=""):
        nav = kind in ("profile", "page", "folder")
        self.target.setVisible(nav)
        self.target_label.setVisible(nav)
        self.value.setVisible(not nav and kind not in ("none", "back", "multi", "obs", "udp", *CHOICES))
        self.configure_action_button.setVisible(kind in ("multi", "obs", "udp", "audio"))
        self.configure_action_button.setText("Choose audio file…" if kind == "audio" else "Configure…")
        self.options.setVisible(kind in CHOICES)
        self.options_label.setVisible(kind in CHOICES)
        self.hint.setText(HELP.get(kind, ""))
        old = self._loading
        self._loading = True
        self.options.clear()
        if kind in CHOICES:
            self.options.addItem("Choose…", "")
            for name, value in CHOICES[kind]:
                self.options.addItem(name, value)
            value = self.value.toPlainText()
            option_index = self.options.findData(value)
            if option_index < 0 and value:
                self.options.addItem(value, value)
                option_index = self.options.count() - 1
            self.options.setCurrentIndex(max(0, option_index))
        self.target.clear()
        items = self.controller.config.profiles if kind == "profile" else self.controller.profile.pages
        for item in items:
            self.target.addItem(item.name, item.id)
        found = self.target.findData(target)
        if found >= 0:
            self.target.setCurrentIndex(found)
        self._loading = old

    def edit(self, *_):
        if self._loading:
            return
        key = self.controller.page.keys[self.selection]
        kind = self.kind.currentData()
        changed_kind = key.kind != kind
        if changed_kind:
            self._loading = True
            self.value.clear()
            self.update_fields(kind)
            self._loading = False
        candidate = key.to_dict()
        if changed_kind:
            candidate.update(target="", steps=[], obs={})
        candidate.update(title=self.title.text(), kind=kind, icon=self.icon_path.text())
        value = self.value.toPlainText()
        try:
            if kind in ("profile", "page", "folder"):
                candidate["target"] = self.target.currentData() or ""
            elif kind in CHOICES:
                candidate["value"] = self.options.currentData() or ""
            elif kind in ("multi", "obs", "udp"):
                pass
            else:
                candidate["value"] = value
            self.controller.page.keys[self.selection] = KeyConfig.from_dict(candidate)
        except (ValueError, TypeError) as error:
            self.show_message(f"Edit not saved: {error}")
            return
        self.canvas.refresh()
        self.auto_save.start()

    def select_option(self, *_):
        if not self._loading:
            self.edit()

    def configure_action(self):
        key = self.controller.page.keys[self.selection]
        if key.kind == "multi":
            dialog = SequenceDialog(key.steps, self.controller, self)
            if dialog.exec():
                key.steps = dialog.result_steps()
        elif key.kind == "obs":
            dialog = ObsDialog(key.obs, self)
            if dialog.exec():
                key.obs = dialog.settings()
        elif key.kind == "audio":
            path, _ = QFileDialog.getOpenFileName(self, "Choose audio file", "", "Audio (*.wav *.ogg *.flac *.mp3 *.opus);;All files (*)")
            if path:
                key.value = path
        elif key.kind == "udp":
            dialog = QDialog(self)
            dialog.setWindowTitle("UDP message")
            layout = QVBoxLayout(dialog)
            form = QFormLayout()
            try:
                settings = json.loads(key.value or "{}")
            except ValueError:
                settings = {}
            host = QLineEdit(settings.get("host", "127.0.0.1"))
            port = QSpinBox()
            port.setRange(1, 65535)
            port.setValue(settings.get("port", 9000))
            data = QPlainTextEdit(settings.get("data", ""))
            form.addRow("Host", host)
            form.addRow("Port", port)
            form.addRow("Message", data)
            layout.addLayout(form)
            controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            controls.accepted.connect(dialog.accept)
            controls.rejected.connect(dialog.reject)
            layout.addWidget(controls)
            if dialog.exec():
                key.value = json.dumps({"host": host.text(), "port": port.value(), "data": data.toPlainText()}, ensure_ascii=False)
        self.select_key(self.selection)
        self.save()

    def assign_item(self, item, column):
        kind = item.data(0, Qt.ItemDataRole.UserRole)
        if kind:
            self.assign(self.selection, kind)

    def assign(self, index, kind):
        key = self.controller.page.keys[index]
        key.kind = kind
        key.value = ""
        key.steps = []
        key.obs = {}
        key.target = ""
        if not key.title:
            key.title = ACTION_LABELS[kind]
        self.select_key(index)
        self.save()

    def swap(self, source, target):
        if not (0 <= source < 18 and 0 <= target < 18):
            return
        keys = self.controller.page.keys
        keys[source], keys[target] = keys[target], keys[source]
        self.canvas.refresh()
        self.select_key(target)
        self.save()

    def choose_icon(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose key artwork", "", "Images / animations / videos (*.png *.jpg *.jpeg *.webp *.gif *.bmp *.mp4 *.m4v *.webm *.mov *.mkv *.avi)")
        if path:
            self.icon_path.setText(path)
            self.edit()
            self.apply()

    def display_settings(self):
        dialog = DisplaySettingsDialog(self.controller.config.display, self)
        if dialog.exec():
            self.controller.config.display = dialog.settings()
            self.apply()

    def toggle_screensaver(self):
        self.controller.preview_screensaver(self.saver_preview.isChecked())

    def screensaver_state(self, active):
        self.saver_preview.setChecked(active)
        self.saver_preview.setText("Exit screensaver" if active else "Preview screensaver")

    def choose_color(self):
        key = self.controller.page.keys[self.selection]
        color = QColorDialog.getColor(QColor(key.color), self, "Key background")
        if color.isValid():
            key.color = color.name()
            self.select_key(self.selection)
            self.canvas.refresh()
            self.save()

    def select_profile(self, index):
        if not self._loading and 0 <= index < len(self.controller.config.profiles):
            self.controller.navigate("profile", self.controller.config.profiles[index].id)

    def select_page(self, index):
        if not self._loading and 0 <= index < len(self.controller.profile.pages):
            self.controller.navigate("page", self.controller.profile.pages[index].id)

    def add_profile(self):
        name, ok = QInputDialog.getText(self, "New profile", "Profile name")
        if ok and name.strip():
            profile = Profile(id=uuid.uuid4().hex, name=name.strip())
            self.controller.config.profiles.append(profile)
            self.controller.navigate("profile", profile.id)

    def profile_menu(self, position):
        menu = QMenu(self)
        menu.addAction("Rename…", self.rename_profile)
        menu.addAction("Duplicate", self.duplicate_profile)
        if len(self.controller.config.profiles) > 1:
            menu.addAction("Delete…", self.delete_profile)
        menu.exec(self.profiles.mapToGlobal(position))

    def rename_profile(self):
        profile = self.controller.profile
        name, ok = QInputDialog.getText(self, "Rename profile", "Name", text=profile.name)
        if ok and name.strip():
            profile.name = name.strip()
            self.refresh()
            self.save()

    def duplicate_profile(self):
        profile = copy.deepcopy(self.controller.profile)
        profile.id = uuid.uuid4().hex
        profile.name += " copy"
        self.controller.config.profiles.append(profile)
        self.controller.navigate("profile", profile.id)

    def delete_profile(self):
        if QMessageBox.question(self, "Delete profile", f"Delete {self.controller.profile.name}?") != QMessageBox.StandardButton.Yes:
            return
        self.controller.config.profiles.remove(self.controller.profile)
        self.controller.config.selected_profile = self.controller.config.profiles[0].id
        self.controller.page_id = self.controller.profile.pages[0].id
        self.controller.config.selected_page = self.controller.page_id
        self.controller.history.clear()
        self.refresh()
        self.apply()

    def add_page(self):
        name, ok = QInputDialog.getText(self, "New page", "Page name")
        if ok and name.strip():
            page = Page(id=uuid.uuid4().hex, name=name.strip())
            self.controller.profile.pages.append(page)
            self.controller.navigate("page", page.id)

    def rename_page(self, index):
        if index < 0:
            return
        page = self.controller.profile.pages[index]
        name, ok = QInputDialog.getText(self, "Rename page", "Name", text=page.name)
        if ok and name.strip():
            page.name = name.strip()
            self.refresh()
            self.save()

    def remove_page(self):
        if len(self.controller.profile.pages) == 1:
            self.show_message("Each profile needs at least one page")
            return
        if QMessageBox.question(self, "Delete page", f"Delete {self.controller.page.name}?") != QMessageBox.StandardButton.Yes:
            return
        self.controller.profile.pages.remove(self.controller.page)
        self.controller.history.clear()
        self.controller.page_id = self.controller.profile.pages[0].id
        self.controller.config.selected_page = self.controller.page_id
        self.refresh()
        self.apply()

    def create_folder(self):
        name, ok = QInputDialog.getText(self, "Create folder", "Folder name")
        if ok and name.strip():
            page = Page(id=uuid.uuid4().hex, name=name.strip())
            page.keys[0] = KeyConfig(title="Back", kind="back", color="#536291")
            self.controller.profile.pages.append(page)
            self.controller.page.keys[self.selection] = KeyConfig(title=name.strip(), kind="folder", target=page.id, color="#536291")
            self.refresh()
            self.apply()

    def clear(self):
        self.controller.page.keys[self.selection] = KeyConfig()
        self.select_key(self.selection)
        self.canvas.refresh()
        self.save()

    def brightness_changed(self, value):
        if self._loading:
            return
        self.controller.config.brightness = value
        self.brightness_label.setText(f"{value}%")
        self.controller.worker.brightness(value)
        self.auto_save.start()

    def save(self):
        try:
            self.controller.save()
            self.show_message("Saved locally")
            return True
        except (OSError, ValueError) as error:
            self.show_message(f"Cannot save: {error}")
            return False

    def apply(self):
        if self.save():
            self.controller.sync()
            self.show_message("Saved · display update queued")

    def import_config(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import configuration or StreamDock profile", "", "Profiles (*.json *.streamDockProfile *.zip);;All files (*)")
        if not path:
            return
        try:
            if Path(path).suffix == ".json":
                try:
                    config = self.controller.store.import_file(path)
                    warnings = []
                except ConfigError:
                    from .importer import import_legacy
                    config, warnings = import_legacy(path)
            else:
                from .importer import import_legacy
                config, warnings = import_legacy(path)
            existing = self.controller.config
            for profile in config.profiles:
                if any(item.id == profile.id for item in existing.profiles):
                    profile.id = uuid.uuid4().hex
                existing.profiles.append(profile)
            self.controller.replace_config(existing)
            self.save()
            if warnings:
                QMessageBox.information(self, "Profile imported with notes", "\n".join(warnings[:16]))
            else:
                self.show_message("Imported · select the new profile to use it")
        except (OSError, ValueError, KeyError) as error:
            QMessageBox.warning(self, "Import failed", str(error))

    def export_config(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export all profiles", "streamdock-profiles.json", "JSON (*.json)")
        if path:
            try:
                self.controller.store.export_file(self.controller.config, path)
                self.show_message(f"Exported {path}")
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, "Export failed", str(error))

    def device_status(self, message, connected):
        self.connection.setText(message)
        self.connection.setStyleSheet("color: #8ac7a0;" if connected else "color: #c9b889;")
        self.show_message(message)

    def highlight(self, index, pressed):
        if pressed:
            self.canvas.pressed.add(index)
            QTimer.singleShot(160, lambda: self.highlight(index, False))
        else:
            self.canvas.pressed.discard(index)
        self.canvas.update()

    def show_message(self, message):
        self.statusBar().showMessage(message, 10000)

    def help(self):
        QMessageBox.information(self, "StreamDock Linux", f"StreamDock Linux {__version__}\n\nEdit profiles on the left. Drag actions onto LCD keys, round buttons or wheel controls. Wheels turn left for volume down, right for volume up, and press to mute by default. Use Artwork for animated key icons and Background / screensaver for a shared backdrop or idle display.\n\nChanges save automatically. Close hides to the tray when available; Ctrl+Q quits. Animation playback needs the controller running.\n\nDevice permissions: install packaging/70-streamdock-n3.rules and reconnect the N3. Wayland hotkeys use /dev/uinput; Unicode text uses wl-copy.\n\nConfiguration: {self.controller.store.path}\n\nIndependent implementation; vendor marketplace, binary plugins and firmware updates are not supported.")

    def quit(self):
        self._closing = True
        self.save()
        QApplication.instance().quit()

    def closeEvent(self, event):
        self.save()
        if self.tray and QSystemTrayIcon.isSystemTrayAvailable() and not self._closing:
            self.hide()
            self.tray.showMessage("StreamDock Linux", "Still running in the tray. Use Quit to stop.")
            event.ignore()
        else:
            event.accept()
            if self.tray:
                QApplication.instance().quit()
