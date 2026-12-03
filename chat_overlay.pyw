import ctypes
import sys
from collections import deque
from ctypes import wintypes
from pathlib import Path

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSettings, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QIcon, QPainter, QPen, QPixmap, QTextLayout, QTextOption
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QToolButton, QWidget
from chat_settings import ChatPreferences, ChatSettingsDialog
from chat_runtime import FeedRunner


PLATFORMS = {'Twitch': '#ccafff', 'TikTok': '#78e3dd'}
ACTIVITY_COLORS = {**PLATFORMS, 'Streamlabs': '#92e6ae'}


def font(size, weight=QFont.Weight.Normal):
    face = QFont('Segoe UI')
    face.setPixelSize(size)
    face.setWeight(weight)
    return face


def message_layout(text, width, size=16, max_lines=4):
    layout = QTextLayout(' '.join(text.split())[:600], font(size))
    options = QTextOption()
    options.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(options)
    layout.beginLayout()
    height = 0.0
    for _ in range(max_lines):
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(width)
        line.setPosition(QPointF(0, height))
        height += line.height()
    layout.endLayout()
    return layout, height


def compact_state(status):
    state = status.casefold()
    if 'no live room' in state:
        return 'No LIVE room', '#92999f'
    if state == 'waiting for live':
        return 'Waiting for LIVE', '#92999f'
    if state == 'checking live':
        return 'Checking LIVE', '#d6c198'
    if any(word in state for word in ('offline', 'not live', 'not currently live')):
        return 'Offline', '#92999f'
    if any(word in state for word in ('disconnected', 'retry', 'error', 'failed', 'unavailable', 'reconnect', 'blocked', 'rate limit')):
        return 'Retrying', '#ffb776'
    if state.startswith(('connected', 'live', 'listening', 'joined')):
        return 'Connected', '#90e7a8'
    if any(word in state for word in ('missing', 'configure', 'not configured', 'no channel', 'disabled', 'setup')):
        return 'Setup', '#ffb776'
    return 'Connecting', '#d6c198'


class ChatPanel(QWidget):
    status_changed = pyqtSignal()

    def __init__(self, preferences):
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus
                 | Qt.WindowType.WindowTransparentForInput)
        super().__init__(None, flags)
        self.setWindowTitle('FiredUpLynx Stream Chat – Configurable')
        self.header_icon = QIcon(str(Path(__file__).with_name('lynx-header.svg')))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.preferences = preferences
        self.channels = {}
        self.statuses = {}
        self.viewers = {}
        self.messages = deque(maxlen=5)
        self.activities = deque(maxlen=12)
        self.rows = []
        self.activity_rows = []
        self.apply_preferences(preferences)
        QApplication.instance().primaryScreenChanged.connect(self.reflow)
        for screen in QApplication.screens():
            screen.availableGeometryChanged.connect(self.reflow)

    def apply_preferences(self, preferences):
        channels = {}
        if preferences.has_channels():
            if preferences.show_twitch:
                channels['Twitch'] = preferences.twitch_channel.casefold()
            if preferences.show_tiktok:
                channels['TikTok'] = preferences.tiktok_channel.casefold()
        retained = {platform for platform, channel in channels.items() if self.channels.get(platform) == channel}
        retained_activity = set(retained)
        if (self.preferences.show_streamlabs and preferences.show_streamlabs
                and self.channels.get('Twitch') == channels.get('Twitch')):
            retained_activity.add('Streamlabs')
        else:
            retained_activity.discard('Twitch')
        self.messages = deque((row for row in self.messages if row[0] in retained), maxlen=self.messages.maxlen)
        self.activities = deque((row for row in self.activities if row[0] in retained_activity),
                                maxlen=self.activities.maxlen)
        self.statuses = {key: self.statuses[key] if key in retained else 'Connecting' for key in channels}
        self.viewers = {key: self.viewers[key] if key in retained else '—' for key in channels}
        self.channels = channels
        self.preferences = preferences
        self.status_changed.emit()
        self.reflow()

    def set_status(self, platform, status):
        if platform in self.channels:
            self.statuses[platform] = str(status)
            self.status_changed.emit()
            self.update()

    def add_message(self, platform, username, text):
        if platform in self.channels and str(text).strip():
            self.messages.append((platform, str(username).strip() or platform, str(text)))
            self.reflow()

    def set_viewers(self, platform, count):
        if platform in self.viewers and self.viewers[platform] != count:
            self.viewers[platform] = count
            self.update()

    def add_activity(self, platform, kind, summary):
        if platform in ('Twitch', 'Streamlabs') and not self.preferences.show_streamlabs:
            return
        if (platform in self.channels or platform == 'Streamlabs') and summary.strip():
            self.activities.append((platform, kind.strip() or 'Activity', summary.strip()[:600]))
            if self.preferences.show_activity:
                self.reflow()

    def reflow(self, *_):
        area = QApplication.primaryScreen().availableGeometry()
        width = min(self.preferences.width, area.width() - 24)
        max_height = max(210, int(area.height() * .46))
        self.activity_rows = []
        activity_height = 0
        if self.channels and self.preferences.show_activity:
            activity_height = 30
            for platform, kind, summary in reversed(self.activities):
                layout, body_height = message_layout(summary, width - 39, self.preferences.text_size - 2, 2)
                row_height = 24 + int(body_height + .99)
                if self.activity_rows and (len(self.activity_rows) >= 3 or
                                           activity_height + row_height > max_height * .43):
                    break
                self.activity_rows.append((platform, kind, layout, row_height))
                activity_height += row_height
            self.activity_rows.reverse()
        rows = []
        self.content_top = 76 if self.preferences.show_viewers else 53
        if not self.channels:
            self.content_top = 32
        height = self.content_top + 8
        for platform, username, body in reversed(self.messages):
            layout, body_height = message_layout(body, width - 39, self.preferences.text_size)
            row_height = 31 + int(body_height + .99)
            if rows and height + row_height + activity_height > max_height:
                break
            rows.append((platform, username, layout, row_height))
            height += row_height
        self.rows = rows[::-1]
        self.setFixedSize(width, height + (0 if rows else 32) + activity_height)
        margin = min(25, area.width() // 50)
        placement = self.preferences.position
        x = area.left() + margin if placement.endswith('left') else area.right() - width - margin + 1
        if placement.startswith('Upper'):
            y = area.top() + margin
        elif placement.startswith('Lower'):
            y = area.bottom() - self.height() - margin + 1
        else:
            y = area.center().y() - self.height() // 2
        self.move(x, y)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        alpha = min(255, round(self.preferences.opacity * 256 / 100))
        p.setBrush(QColor(16, 19, 25, alpha))
        p.setPen(QPen(QColor(220, 232, 248, 66), 1))
        p.drawRoundedRect(QRectF(.5, .5, self.width() - 1, self.height() - 1), 11, 11)
        p.setPen(QColor('#faf7f3'))
        p.setFont(font(17, QFont.Weight.DemiBold))
        title_x = 15
        if not self.header_icon.isNull():
            self.header_icon.paint(p, QRect(13, 5, 23, 23))
            title_x = 42
        p.drawText(QPointF(title_x, 24), 'Stream chat')
        x = 16
        p.setFont(font(12))
        metrics = QFontMetricsF(p.font())
        labels = []
        for platform, status in self.statuses.items():
            state, color = compact_state(status)
            labels.append((f'{platform} · {state}', color))
        available = self.width() - x - 15 - 25 * len(labels) + 14
        too_wide = sum(metrics.horizontalAdvance(label) for label, _ in labels) > available
        for label, color in labels:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(color))
            p.drawEllipse(QRectF(x, 37, 5, 5))
            p.setPen(QColor('#e5e7ed'))
            if too_wide:
                label = metrics.elidedText(label, Qt.TextElideMode.ElideRight, available / len(labels))
            p.drawText(QPointF(x + 11, 44), label)
            x += 25 + metrics.horizontalAdvance(label)
        if self.preferences.show_viewers and self.viewers:
            p.setPen(QColor('#e5e7ed'))
            p.setFont(font(13))
            p.drawText(QPointF(15, 66), 'Viewers')
            left = 74
            column_width = (self.width() - left - 12) / len(self.viewers)
            p.setFont(font(13, QFont.Weight.DemiBold))
            metrics = QFontMetricsF(p.font())
            for platform, count in self.viewers.items():
                p.setPen(QColor(PLATFORMS[platform]))
                label = metrics.elidedText(f'{platform}  {count}', Qt.TextElideMode.ElideRight, column_width - 4)
                p.drawText(QPointF(left, 66), label)
                left += column_width
        y = self.content_top
        if not self.rows:
            p.setPen(QColor('#bfc5cd'))
            p.setFont(font(14))
            hint = 'Waiting for messages…' if self.channels else 'Click the gear to choose your channels.'
            p.drawText(QPointF(15, y + 20), hint)
            y += 32
        for platform, username, body, height in self.rows:
            p.setPen(QColor(245, 245, 245, 25))
            p.drawLine(15, y, self.width() - 15, y)
            p.setFont(font(12, QFont.Weight.DemiBold))
            p.setPen(QColor(PLATFORMS[platform]))
            p.drawText(QPointF(16, y + 18), platform)
            left = 24 + QFontMetricsF(p.font()).horizontalAdvance(platform)
            p.setFont(font(14, QFont.Weight.DemiBold))
            p.setPen(QColor('#f5f3f3'))
            name = QFontMetricsF(p.font()).elidedText(username, Qt.TextElideMode.ElideRight, self.width() - left - 16)
            p.drawText(QPointF(left, y + 18), name)
            p.setPen(QColor('#f0eff1'))
            body.draw(p, QPointF(16, y + 23))
            y += height
        if self.channels and self.preferences.show_activity:
            p.setPen(QColor(245, 245, 245, 68))
            p.drawLine(15, y + 2, self.width() - 15, y + 2)
            p.setFont(font(14, QFont.Weight.DemiBold))
            p.setPen(QColor('#f5f3f3'))
            p.drawText(QPointF(15, y + 23), 'Recent activity')
            if not self.activity_rows:
                p.setFont(font(12))
                p.setPen(QColor('#bfc5cd'))
                p.drawText(QPointF(119, y + 23), 'Waiting for events…')
            y += 30
            for platform, kind, summary, height in self.activity_rows:
                p.setFont(font(12, QFont.Weight.DemiBold))
                p.setPen(QColor(ACTIVITY_COLORS[platform]))
                label = f'{platform}  ·  {kind.replace("_", " ")}'
                p.drawText(QPointF(16, y + 13), QFontMetricsF(p.font()).elidedText(
                    label, Qt.TextElideMode.ElideRight, self.width() - 32))
                p.setPen(QColor('#f0eff1'))
                summary.draw(p, QPointF(16, y + 17))
                y += height
        p.end()


def exclude_from_capture(widget):
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
    return bool(user32.SetWindowDisplayAffinity(int(widget.winId()), 0x11))


def configure_native_window(panel):
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    hwnd = int(panel.winId())
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    extended_style = user32.GetWindowLongPtrW(hwnd, -20)
    # WS_EX_NOACTIVATE preserves the foreground game when Windows shows this panel.
    user32.SetWindowLongPtrW(hwnd, -20, extended_style | 0x08000000)
    return exclude_from_capture(panel)


def acquire_instance():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    handle = kernel.CreateMutexW(None, False, 'Local\\FiredUpLynx.StreamChat.Configurable')
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return None if ctypes.get_last_error() == 183 else handle


class SettingsGear(QToolButton):
    """A small, independently clickable window on the click-through chat header."""

    def __init__(self, panel):
        super().__init__(panel)
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWindowTitle('Stream chat settings button')
        self.setAccessibleName('Chat settings')
        self.setToolTip('Chat settings')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(28, 28)
        face = QFont('Segoe MDL2 Assets')
        face.setPixelSize(16)
        self.setFont(face)
        self.setText('\ue713')
        self.setStyleSheet(
            'QToolButton { color: #e5e7ed; background: #272c36; border: none; border-radius: 6px; }'
            'QToolButton:hover { color: white; background: #424a5a; }'
            'QToolButton:pressed { color: #ff6552; background: #303644; }'
        )
        self.protected = configure_native_window(self)
        panel.installEventFilter(self)
        self.align(panel)
        self.setVisible(panel.isVisible())

    def align(self, panel):
        self.move(panel.mapToGlobal(QPoint(panel.width() - self.width() - 8, 3)))

    def eventFilter(self, panel, event):
        kind = event.type()
        if kind in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show):
            self.align(panel)
            if kind == QEvent.Type.Show:
                self.show()
        elif kind == QEvent.Type.Hide:
            self.hide()
        return super().eventFilter(panel, event)


def chat_icon():
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor('#f4e3df'), 3))
    p.setBrush(QColor('#23202b'))
    p.drawRoundedRect(3, 6, 42, 35, 9, 9)
    p.setPen(Qt.PenStyle.NoPen)
    for x, color in [(13, PLATFORMS['Twitch']), (27, PLATFORMS['TikTok'])]:
        p.setBrush(QColor(color))
        p.drawEllipse(x, 19, 8, 8)
    p.end()
    return QIcon(pixmap)


def main():
    instance = acquire_instance()
    if not instance:
        return 0
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    icon = chat_icon()
    app.setWindowIcon(icon)
    settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                         'FiredUpLynx', 'Stream Chat Configurable')
    prefs = ChatPreferences.load(settings)

    panel = ChatPanel(prefs)
    feeds = FeedRunner()
    handlers = {'status': panel.set_status, 'message': panel.add_message,
                'activity': panel.add_activity, 'viewers': panel.set_viewers}

    def dispatch(generation, kind, args):
        if generation == feeds.generation:
            handlers[kind](*args)

    feeds.event.connect(dispatch, Qt.ConnectionType.QueuedConnection)
    protected = configure_native_window(panel)
    gear = SettingsGear(panel)

    tray = QSystemTrayIcon(icon)
    menu = QMenu()

    dialog = None

    def open_settings():
        nonlocal dialog
        if dialog is not None:
            dialog.raise_()
            dialog.activateWindow()
            return
        dialog = ChatSettingsDialog(panel.preferences)
        dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        exclude_from_capture(dialog)

        def finish(result):
            nonlocal dialog
            if result == ChatSettingsDialog.DialogCode.Accepted:
                values = dialog.preferences()
                values.save(settings)
                feeds.configure(values)
                panel.apply_preferences(values)
            dialog.deleteLater()
            dialog = None

        dialog.finished.connect(finish)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    gear.clicked.connect(open_settings)
    menu.addAction('Chat settings…', open_settings)
    toggle = menu.addAction('Hide chat')

    def toggle_panel():
        panel.setVisible(not panel.isVisible())
        toggle.setText('Hide chat' if panel.isVisible() else 'Show chat')

    toggle.triggered.connect(toggle_panel)
    menu.addSeparator()
    menu.addAction('Quit stream chat', app.quit)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason: toggle_panel() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)

    def update_tooltip():
        details = [f'{key}: {value[:44]}' for key, value in panel.statuses.items()]
        if not (protected and gear.protected):
            details.append('Capture exclusion unavailable')
        tray.setToolTip('\n'.join(['FiredUpLynx Stream Chat – Configurable', *details]))

    panel.status_changed.connect(update_tooltip)
    update_tooltip()
    tray.show()
    panel.show()
    if prefs.has_channels():
        feeds.configure(prefs)
    try:
        return app.exec()
    finally:
        feeds.close()


if __name__ == '__main__':
    raise SystemExit(main())
