"""Private catch-up history and Windows shortcuts for the overlay."""

import ctypes
import re
import sys
from collections import deque
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime
from itertools import cycle

from PyQt6.QtCore import QAbstractNativeEventFilter, QObject, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QKeySequence
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QDialogButtonBox, QLabel, QListView,
    QListWidget, QListWidgetItem, QVBoxLayout,
)


DEFAULT_HISTORY_HOTKEY = 'Ctrl+Alt+H'
DEFAULT_LAYOUT_HOTKEY = 'Ctrl+Alt+L'
DEFAULT_MARKER_HOTKEY = 'Ctrl+Alt+M'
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
        if bytes(event_type) in (b'windows_generic_MSG', b'windows_dispatcher_MSG'):
            msg = wintypes.MSG.from_address(int(message))
            if not msg.hWnd and msg.message == 0x0312:  # WM_HOTKEY sent to our thread
                action = self.owner._actions_by_id.get(msg.wParam)
                if action is not None:
                    self.owner.activated.emit(action)
                    return True, 0
        return False, 0


class GlobalHotkeys(QObject):
    """One native registration per chord, shared by all three configurable actions."""

    activated = pyqtSignal(str)
    _actions = ('history', 'layout', 'marker')
    _labels = {'history': 'Catch-up', 'layout': 'Lobby/Ingame', 'marker': 'Clip marker'}
    # RegisterHotKey identifiers are scoped to the thread; keep a common pool
    # across instances and avoid immediately recycling an ID with a queued event.
    _candidates = cycle(range(0x464B, 0xC000))
    _reserved = set()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.last_error = ''
        self._registrations = {}
        self._actions_by_id = {}
        self._filter = _HotkeyFilter(self)
        self._api = None
        if sys.platform == 'win32':
            self._api = ctypes.WinDLL('user32', use_last_error=True)
            self._api.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
            self._api.RegisterHotKey.restype = wintypes.BOOL
            self._api.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
            self._api.UnregisterHotKey.restype = wintypes.BOOL
        QApplication.instance().installNativeEventFilter(self._filter)

    def start(self, history, layout, marker):
        """Enable available shortcuts at startup and report any unavailable ones."""
        return self._apply((history, layout, marker), partial=True)

    def set_shortcuts(self, history, layout, marker):
        """Apply every edit or preserve all old assignments. Empty text disables."""
        return self._apply((history, layout, marker), partial=False)

    def _register(self, binding):
        if self._api is None:
            raise ValueError('Global shortcuts require Windows.')
        if len(self._reserved) >= 0xC000 - 0x464B:
            raise ValueError('No shortcut identifiers are available.')
        identifier = next(candidate for candidate in self._candidates if candidate not in self._reserved)
        modifiers, key = binding
        if not self._api.RegisterHotKey(None, identifier, modifiers | 0x4000, key):  # MOD_NOREPEAT
            code = ctypes.get_last_error() if sys.platform == 'win32' else 0
            if code == 1409:
                raise ValueError('This shortcut is already in use.')
            raise ValueError(f'Windows could not register this shortcut (error {code}).')
        self._reserved.add(identifier)
        return identifier

    def _unregister(self, identifiers):
        for identifier in identifiers:
            self._api.UnregisterHotKey(None, identifier)
            self._reserved.discard(identifier)

    def _apply(self, values, partial):
        bindings = {}
        errors = []
        staged = {}
        for action, value in zip(self._actions, values):
            if not value.strip():
                continue
            try:
                chord = parse_hotkey(value)
                if chord in bindings:
                    other = self._labels[bindings[chord]]
                    raise ValueError(f'Choose a different shortcut from {other}.')
                if chord not in self._registrations:
                    staged[chord] = self._register(chord)
                bindings[chord] = action
            except ValueError as exc:
                errors.append(f'{self._labels[action]} ({value}): {exc}')
                if not partial:
                    self._unregister(staged.values())
                    self.last_error = errors[0]
                    return self.last_error

        # Reuse native registrations when swapping actions. Keep the old ones
        # until every replacement is known to work, so rollback never has to
        # compete with another process to get our original shortcuts back.
        registrations = {**self._registrations, **staged}
        self._actions_by_id = {registrations[chord]: action for chord, action in bindings.items()}
        self._unregister(identifier for chord, identifier in self._registrations.items() if chord not in bindings)
        self._registrations = {chord: registrations[chord] for chord in bindings}
        self.last_error = '\n'.join(errors)
        return self.last_error

    def close(self):
        self._actions_by_id.clear()
        self._unregister(self._registrations.values())
        self._registrations.clear()
        app = QApplication.instance()
        if app is not None:
            app.removeNativeEventFilter(self._filter)
