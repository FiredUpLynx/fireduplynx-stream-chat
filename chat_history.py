"""Private, in-memory catch-up history and its Windows shortcut."""

import ctypes
import re
import sys
from collections import deque
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime

from PyQt6.QtCore import QAbstractNativeEventFilter, QObject, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QKeySequence
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QDialogButtonBox, QLabel, QListView,
    QListWidget, QListWidgetItem, QVBoxLayout,
)


DEFAULT_HISTORY_HOTKEY = 'Ctrl+Alt+H'
HISTORY_LIMIT = 100


@dataclass(frozen=True, slots=True)
class ChatMessage:
    sequence: int
    timestamp: datetime
    platform: str
    username: str
    text: str
    mention: bool
    message_id: str
    user_id: str


class ChatHistory(QObject):
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries = deque(maxlen=HISTORY_LIMIT)
        self.channels = {}
        self._mention_patterns = {}
        self.latest_sequence = 0

    def configure(self, channels):
        channels = {platform: name.strip().removeprefix('@').casefold()
                    for platform, name in channels.items() if name.strip()}
        if channels == self.channels:
            return
        retained = {p for p, name in channels.items() if self.channels.get(p) == name}
        self.entries = deque((row for row in self.entries if row.platform in retained),
                             maxlen=HISTORY_LIMIT)
        self.channels = channels
        self._mention_patterns = {}
        for platform, channel in channels.items():
            # A dot can belong to a TikTok handle; a sentence-ending period cannot.
            suffix = r'(?!\w|\.+\w)' if platform == 'TikTok' else r'(?!\w)'
            self._mention_patterns[platform] = re.compile(
                r'(?<![\w@])@' + re.escape(channel) + suffix, re.IGNORECASE)
        self.changed.emit()

    def add_message(self, platform, username, text, message_id='', user_id=''):
        text = str(text or '').strip()[:2000]
        if platform not in self.channels or not text:
            return
        self.latest_sequence += 1
        self.entries.append(ChatMessage(
            self.latest_sequence, datetime.now().astimezone(), platform,
            str(username or '').strip()[:100] or platform, text,
            bool(self._mention_patterns[platform].search(text)),
            str(message_id or '')[:128], str(user_id or '')[:128],
        ))
        self.changed.emit()

    def moderate(self, platform, action, target=''):
        if platform not in self.channels or action not in ('message', 'user', 'clear'):
            return
        target = str(target or '').strip()
        if not target and action != 'clear':
            return

        def should_remove(row):
            if row.platform != platform:
                return False
            if action == 'message':
                return row.message_id == target
            if action == 'user':
                return row.user_id == target if row.user_id else row.username.casefold() == target.casefold()
            return True

        kept = deque((row for row in self.entries if not should_remove(row)), maxlen=HISTORY_LIMIT)
        if len(kept) != len(self.entries):
            self.entries = kept
            self.changed.emit()


class HistoryDialog(QDialog):
    visibility_changed = pyqtSignal(bool)

    def __init__(self, history, extra_widget=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Catch up · FiredUpLynx Stream Chat')
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        self.resize(485, 480)
        self.history = history
        self._last_close = 0
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(100)
        self._refresh_timer.timeout.connect(self._refresh)
        self.history.changed.connect(self._schedule_refresh)
        layout = QVBoxLayout(self)
        if extra_widget is not None:
            layout.addWidget(extra_widget)
        self.messages = QListWidget()
        self.messages.setAccessibleName('Recent chat messages')
        self.messages.setWordWrap(True)
        self.messages.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.messages.setResizeMode(QListView.ResizeMode.Adjust)
        self.messages.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.messages.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.messages.setSpacing(3)
        layout.addWidget(self.messages)
        self.empty = QLabel('Waiting for chat messages…')
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def open_history(self):
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh(first_open=True)
        self.visibility_changed.emit(True)

    def hideEvent(self, event):
        self._refresh_timer.stop()
        self._last_close = self.history.latest_sequence
        self.messages.clear()
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def _schedule_refresh(self):
        if self.isVisible() and not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def _refresh(self, first_open=False):
        bar = self.messages.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 2
        prior_top = self.messages.itemAt(5, 5)
        prior_sequence = prior_top.data(Qt.ItemDataRole.UserRole) if prior_top else None
        prior_offset = self.messages.visualItemRect(prior_top).top() if prior_top else 0
        selected = self.messages.currentItem()
        selected_sequence = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        self.messages.clear()
        marker = None
        first_retained = None
        for row in self.history.entries:
            if marker is None and row.sequence > self._last_close:
                marker = QListWidgetItem('New since your last visit', self.messages)
                marker.setFlags(Qt.ItemFlag.ItemIsEnabled)
                font = marker.font()
                font.setBold(True)
                marker.setFont(font)
            label = f'{row.timestamp:%H:%M}  ·  {row.platform}  ·  {row.username}'
            if row.mention:
                label += '  ·  Mention'
            item = QListWidgetItem(f'{label}\n{row.text}', self.messages)
            item.setData(Qt.ItemDataRole.UserRole, row.sequence)
            if row.sequence == selected_sequence:
                self.messages.setCurrentItem(item)
            if row.mention:
                item.setBackground(QColor('#493749'))
                item.setForeground(QColor('#fff2ec'))
            if (first_retained is None and prior_sequence is not None
                    and row.sequence >= prior_sequence):
                first_retained = item
        populated = bool(self.history.entries)
        self.empty.setVisible(not populated)
        self.messages.setVisible(populated)
        self.messages.doItemsLayout()
        if first_open and marker is not None:
            self.messages.scrollToItem(marker, QAbstractItemView.ScrollHint.PositionAtTop)
        elif first_open or at_end:
            self.messages.scrollToBottom()
        elif first_retained is not None:
            self.messages.scrollToItem(first_retained, QAbstractItemView.ScrollHint.PositionAtTop)
            bar.setValue(bar.value() - prior_offset)


def parse_hotkey(text):
    """Translate a Qt shortcut string to the Windows modifier mask and virtual key."""
    sequence = QKeySequence.fromString(text, QKeySequence.SequenceFormat.PortableText)
    if sequence.count() != 1:
        raise ValueError('Choose a single shortcut.')
    combo = sequence[0]
    key = combo.key().value
    modifiers = combo.keyboardModifiers()
    modifier_flags = {
        Qt.KeyboardModifier.ControlModifier: 0x0002,
        Qt.KeyboardModifier.AltModifier: 0x0001,
        Qt.KeyboardModifier.ShiftModifier: 0x0004,
        Qt.KeyboardModifier.MetaModifier: 0x0008,
    }
    mask = sum(code for flag, code in modifier_flags.items() if modifiers & flag)
    if (ord('A') <= key <= ord('Z') or ord('0') <= key <= ord('9')) and mask:
        return mask, key
    if Qt.Key.Key_F1.value <= key <= Qt.Key.Key_F24.value and key != Qt.Key.Key_F12.value:
        return mask, 0x70 + key - Qt.Key.Key_F1.value
    raise ValueError('Use a modifier with a letter or digit, or choose F1–F24 except F12.')


class _HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def nativeEventFilter(self, event_type, message):
        if self.owner._active_id and bytes(event_type) in (b'windows_generic_MSG', b'windows_dispatcher_MSG'):
            msg = wintypes.MSG.from_address(int(message))
            if not msg.hWnd and msg.message == 0x0312 and msg.wParam == self.owner._active_id:
                self.owner.activated.emit()
                return True, 0
        return False, 0


class GlobalHotkey(QObject):
    activated = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.last_error = ''
        self._active_id = 0
        self._binding = None
        self._filter = _HotkeyFilter(self)
        self._api = None
        if sys.platform == 'win32':
            self._api = ctypes.WinDLL('user32', use_last_error=True)
            self._api.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
            self._api.RegisterHotKey.restype = wintypes.BOOL
            self._api.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
            self._api.UnregisterHotKey.restype = wintypes.BOOL
        QApplication.instance().installNativeEventFilter(self._filter)

    def set_shortcut(self, text):
        self.last_error = ''
        if not text.strip():
            self._unregister()
            return True
        try:
            binding = parse_hotkey(text)
        except ValueError as exc:
            self.last_error = str(exc)
            return False
        if not self._api:
            self.last_error = 'Global shortcuts require Windows.'
            return False
        if binding == self._binding:
            return True
        # Register the replacement before surrendering a working shortcut.
        candidate = 0x464C if self._active_id == 0x464B else 0x464B
        modifiers, key = binding
        if not self._api.RegisterHotKey(None, candidate, modifiers | 0x4000, key):
            code = ctypes.get_last_error()
            self.last_error = ('This shortcut is already in use.' if code == 1409
                               else f'Windows could not register this shortcut (error {code}).')
            return False
        self._unregister()
        self._active_id = candidate
        self._binding = binding
        return True

    def _unregister(self):
        if self._active_id:
            self._api.UnregisterHotKey(None, self._active_id)
            self._active_id = 0
            self._binding = None

    def close(self):
        self._unregister()
        app = QApplication.instance()
        if app is not None:
            app.removeNativeEventFilter(self._filter)
