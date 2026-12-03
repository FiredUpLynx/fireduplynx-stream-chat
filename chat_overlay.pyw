import ctypes
import sys
from ctypes import wintypes
from itertools import islice
from pathlib import Path

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSettings, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QFont, QFontMetricsF, QIcon, QPainter, QPen, QPixmap, QTextLayout, QTextOption
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QToolButton, QWidget
from chat_settings import ChatPreferences, ChatSettingsDialog
from chat_runtime import FeedRunner
from activity_panel import Activity, ActivityFeed
from activity_widgets import ActivityInbox
from chat_history import ChatHistory, GlobalHotkeys, HistoryDialog
from chat_updates import update_service
from overlay_preview import OverlayPreview
from session_dialog import SessionDialog
from stream_session import StreamSession
from twitch_activity import connected_account
from viewer_counts import format_viewer_snapshot, merge_viewer_snapshot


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
    activity_changed = pyqtSignal()
    position_chosen = pyqtSignal(int, int)
    mode_changed = pyqtSignal(bool)

    def __init__(self, preferences, preview=False):
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        if not preview:
            flags |= Qt.WindowType.WindowTransparentForInput
        super().__init__(None, flags)
        self.preview = preview
        self.drag_offset = None
        self.setWindowTitle('Stream chat placement preview' if preview else 'FiredUpLynx Stream Chat – Configurable')
        self.header_icon = QIcon(str(Path(__file__).with_name('lynx-header.svg')))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not preview)
        if preview:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.preferences = preferences
        self.channels = {}
        self.statuses = {}
        self.viewers = {}
        self.history = ChatHistory()
        self.activities = ActivityFeed()
        self.activity_statuses = {}
        self.match_mode = False
        self.match_notice = None
        self.last_seen_message = 0
        self.notice_timer = QTimer(self, interval=8000, singleShot=True)
        self.notice_timer.timeout.connect(self._dismiss_notice)
        self.marker_status = ''
        self.marker_status_timer = QTimer(self, singleShot=True)
        self.marker_status_timer.timeout.connect(self._clear_marker_status)
        self.rows = []
        self.activity_rows = []
        self.apply_preferences(preferences)
        self.history.changed.connect(self._history_changed)
        self.age_timer = QTimer(self, interval=15000)
        self.age_timer.timeout.connect(self.reflow)
        self.age_timer.start()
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
        if 'Twitch' not in retained:
            self.activity_statuses.pop('Twitch activity', None)
        if 'Streamlabs' not in retained_activity:
            self.activity_statuses.pop('Streamlabs', None)
        self.activities.retain(retained_activity)
        self.activities.set_pin_types(preferences.pin_types)
        if isinstance(self.match_notice, Activity):
            if (self.match_notice.platform not in retained_activity
                    or not self._can_interrupt(self.match_notice, preferences)):
                self.match_notice = None
        elif not preferences.match_mentions:
            self.match_notice = None
        self.statuses = {key: self.statuses[key] if key in retained else 'Connecting' for key in channels}
        self.viewers = {key: self.viewers[key] if key in retained else '—' for key in channels}
        self.channels = channels
        self.preferences = preferences
        self.history.configure(channels)
        self.activity_changed.emit()
        self.status_changed.emit()
        self.reflow()

    def set_status(self, platform, status):
        if platform in ('Streamlabs', 'Twitch activity'):
            self.activity_statuses[platform] = str(status)
            self.status_changed.emit()
            return
        if platform in self.channels:
            self.statuses[platform] = str(status)
            self.status_changed.emit()
            self.update()

    def add_message(self, platform, username, text, message_id='', user_id=''):
        if platform in self.channels and str(text).strip():
            self.history.add_message(platform, username, text, message_id, user_id)

    def _history_changed(self):
        if self.history.latest_sequence != self.last_seen_message:
            self.last_seen_message = self.history.latest_sequence
            latest = self.history.entries[-1]
            if self.match_mode and self.preferences.match_mentions and latest.mention:
                self.match_notice = latest
                self.notice_timer.start()
        if (self.match_notice is not None and not isinstance(self.match_notice, Activity)
                and self.match_notice not in self.history.entries):
            self.match_notice = None
        self.reflow()

    @staticmethod
    def _can_interrupt(entry, prefs):
        return (prefs.show_activity and entry.category in prefs.activity_types
                and entry.category in prefs.pin_types and entry.category in prefs.match_activity_types)

    def _dismiss_notice(self):
        self.notice_timer.stop()
        self.match_notice = None
        self.reflow()

    def toggle_match_mode(self):
        self.match_mode = not self.match_mode
        self._dismiss_notice()
        self.mode_changed.emit(self.match_mode)

    def show_marker_status(self, text):
        self.marker_status = text
        self.marker_status_timer.start(2200 if text == 'Clip marked' else 4500)
        self.update()

    def _clear_marker_status(self):
        self.marker_status = ''
        self.update()

    def set_viewers(self, platform, count):
        if platform in self.viewers:
            self.viewers[platform] = merge_viewer_snapshot(self.viewers.get(platform), count)
            self.reflow()

    def add_activity(self, platform, kind, summary):
        if platform in self.channels or (platform == 'Streamlabs' and self.preferences.show_streamlabs):
            entry = self.activities.add(platform, kind, summary, pin_types=self.preferences.pin_types)
            if self.match_mode and entry is not None and self._can_interrupt(entry, self.preferences):
                self.match_notice = entry
                self.notice_timer.start()
            self.activity_changed.emit()
            if self.preferences.show_activity:
                self.reflow()

    def acknowledge(self, activity_id):
        if self.activities.acknowledge(activity_id):
            if isinstance(self.match_notice, Activity) and self.match_notice.id == activity_id:
                self.match_notice = None
            self.activity_changed.emit()
            self.reflow()

    def _chat_row(self, entry, width):
        layout, body_height = message_layout(entry.text, width - 39, self.preferences.text_size)
        return entry.platform, entry.username, layout, 31 + int(body_height + .99), entry.mention

    def _activity_row(self, entry, width, pinned):
        layout, body_height = message_layout(entry.summary, width - 39, self.preferences.text_size - 2, 2)
        return entry.platform, entry.kind, layout, 24 + int(body_height + .99), pinned

    def _match_height(self, width):
        self.content_top = 34
        if self.match_notice is None:
            return self.content_top
        if isinstance(self.match_notice, Activity):
            row = self._activity_row(self.match_notice, width, True)
            self.activity_rows.append(row)
        else:
            row = self._chat_row(self.match_notice, width)
            self.rows.append(row)
        return self.content_top + row[3] + 4

    def _lobby_height(self, width, max_height):
        self.pin_count = 0
        activity_height = 0
        if self.channels and self.preferences.show_activity:
            activity_height = 30
            visible_types = self.preferences.activity_types
            pinned = self.activities.pinned(visible_types)
            self.pin_count = len(pinned)
            for index, entry in enumerate(pinned[:3] + self.activities.recent(visible_types)[:3]):
                row = self._activity_row(entry, width, index < len(pinned))
                row_height = row[3]
                if self.activity_rows and (len(self.activity_rows) >= 3 or
                                           activity_height + row_height > max_height * .43):
                    break
                self.activity_rows.append(row)
                activity_height += row_height
        rows = []
        self.viewer_labels = []
        metrics = QFontMetricsF(font(13, QFont.Weight.DemiBold))
        for platform, snapshot in self.viewers.items():
            count, stale = format_viewer_snapshot(snapshot)
            self.viewer_labels.append((platform, f'{platform}  {count}', stale))
        column = (width - 86) / max(1, len(self.viewer_labels))
        self.stack_viewers = any(metrics.horizontalAdvance(label) > column - 4
                                 for _, label, _ in self.viewer_labels)
        viewer_lines = len(self.viewer_labels) if self.stack_viewers else 1
        self.content_top = 76 + (viewer_lines - 1) * 18 if self.preferences.show_viewers else 53
        if not self.channels:
            self.content_top = 32
        height = self.content_top + 8
        for entry in islice(reversed(self.history.entries), 5):
            row = self._chat_row(entry, width)
            row_height = row[3]
            if rows and height + row_height + activity_height > max_height:
                break
            rows.append(row)
            height += row_height
        self.rows = rows[::-1]
        return height + (0 if rows else 32) + activity_height

    def reflow(self, *_):
        placement = self.preferences.position
        target = QPoint(self.preferences.custom_x, self.preferences.custom_y)
        screen = QApplication.screenAt(target) if placement == 'Custom' else None
        area = (screen or QApplication.primaryScreen()).availableGeometry()
        width = min(self.preferences.width, area.width() - 24)
        self.rows = []
        self.activity_rows = []
        if self.match_mode:
            if self.match_notice is None:
                width = min(width, 245)
            height = self._match_height(width)
        else:
            height = self._lobby_height(width, max(210, int(area.height() * .46)))
        self.setFixedSize(width, height)
        margin = min(25, area.width() // 50)
        x = area.left() + margin if placement.endswith('left') else area.right() - width - margin + 1
        if placement.startswith('Upper'):
            y = area.top() + margin
        elif placement.startswith('Lower'):
            y = area.bottom() - self.height() - margin + 1
        else:
            y = area.center().y() - self.height() // 2
        if placement == 'Custom':
            x = max(area.left(), min(target.x(), area.right() - width + 1))
            y = max(area.top(), min(target.y(), area.bottom() - self.height() + 1))
        if self.drag_offset is None:
            self.move(x, y)
        self.update()

    def mousePressEvent(self, event):
        if self.preview and event.button() == Qt.MouseButton.LeftButton:
            self.drag_offset = event.globalPosition().toPoint() - self.pos()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self.drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.drag_offset is not None and event.button() == Qt.MouseButton.LeftButton:
            self.drag_offset = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.position_chosen.emit(self.x(), self.y())
            event.accept()
            return
        super().mouseReleaseEvent(event)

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
        if self.preferences.show_header_icon and not self.header_icon.isNull():
            self.header_icon.paint(p, QRect(13, 5, 23, 23))
            title_x = 42
        title = 'Stream chat'
        if self.preview:
            title = 'Preview' if self.match_mode else 'Preview · drag to position'
        title_right = self.width() - (12 if self.preview else 42)
        if self.match_mode:
            badge_font = font(12, QFont.Weight.DemiBold)
            badge_x = title_right - QFontMetricsF(badge_font).horizontalAdvance('Ingame')
            title_right = badge_x - 7
        if self.marker_status:
            p.setFont(font(14, QFont.Weight.DemiBold))
            p.setPen(QColor('#b3eecc' if self.marker_status == 'Clip marked' else '#ffdc95'))
            title = self.marker_status
        title = QFontMetricsF(p.font()).elidedText(title, Qt.TextElideMode.ElideRight, max(0, title_right - title_x))
        p.drawText(QPointF(title_x, 24), title)
        if self.match_mode:
            p.setFont(badge_font)
            p.setPen(QColor('#ffdc95'))
            p.drawText(QPointF(badge_x, 23), 'Ingame')
        else:
            self._paint_connection_info(p)
        self._paint_rows(p)
        p.end()

    def _paint_connection_info(self, p):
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
            column_width = (self.width() - left - 12) / (1 if self.stack_viewers else len(self.viewer_labels))
            p.setFont(font(13, QFont.Weight.DemiBold))
            metrics = QFontMetricsF(p.font())
            for index, (platform, label, stale) in enumerate(self.viewer_labels):
                p.setPen(QColor('#a5aab4' if stale else PLATFORMS[platform]))
                y = 66 + index * 18 if self.stack_viewers else 66
                x = left if self.stack_viewers else left + index * column_width
                p.drawText(QPointF(x, y), metrics.elidedText(label, Qt.TextElideMode.ElideRight, column_width))

    def _paint_rows(self, p):
        y = self.content_top
        if not self.match_mode and not self.rows:
            p.setPen(QColor('#bfc5cd'))
            p.setFont(font(14))
            hint = 'Waiting for messages…' if self.channels else 'Click the gear to choose your channels.'
            p.drawText(QPointF(15, y + 20), hint)
            y += 32
        for platform, username, body, height, mention in self.rows:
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
            p.setPen(QColor('#ffdc95' if mention else '#f0eff1'))
            body.draw(p, QPointF(16, y + 23))
            y += height
        if not self.match_mode and self.channels and self.preferences.show_activity:
            p.setPen(QColor(245, 245, 245, 68))
            p.drawLine(15, y + 2, self.width() - 15, y + 2)
            p.setFont(font(14, QFont.Weight.DemiBold))
            p.setPen(QColor('#f5f3f3'))
            p.drawText(QPointF(15, y + 23), f'Activity · {self.pin_count} pinned' if self.pin_count else 'Recent activity')
            if not self.activity_rows:
                p.setFont(font(12))
                p.setPen(QColor('#bfc5cd'))
                p.drawText(QPointF(119, y + 23), 'Waiting for events…')
            y += 30
        for platform, kind, summary, height, pinned in self.activity_rows:
            p.setFont(font(12, QFont.Weight.DemiBold))
            p.setPen(QColor(ACTIVITY_COLORS[platform]))
            label = f'{platform}  ·  {kind.replace("_", " ")}' + ('  ·  Pinned' if pinned else '')
            p.drawText(QPointF(16, y + 13), QFontMetricsF(p.font()).elidedText(
                label, Qt.TextElideMode.ElideRight, self.width() - 32))
            p.setPen(QColor('#f0eff1'))
            summary.draw(p, QPointF(16, y + 17))
            y += height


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
    update_service()
    icon = chat_icon()
    app.setWindowIcon(icon)
    settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                         'FiredUpLynx', 'Stream Chat Configurable')
    prefs = ChatPreferences.load(settings)

    panel = ChatPanel(prefs)
    feeds = FeedRunner()
    session = StreamSession()

    def configure_session():
        session.configure(twitch=panel.channels.get('Twitch', ''), tiktok=panel.channels.get('TikTok', ''))

    configure_session()

    def receive_activity(platform, kind, summary):
        panel.add_activity(platform, kind, summary)
        # The overlay batches likes for readability. The session receives them as they arrive.
        if (platform, kind) == ('TikTok', 'Likes'):
            return
        if platform in panel.channels or (platform == 'Streamlabs' and panel.preferences.show_streamlabs):
            session.record_activity(platform, kind, summary)

    handlers = {'status': panel.set_status, 'message': panel.add_message,
                'activity': receive_activity, 'recap_activity': session.record_activity, 'viewers': panel.set_viewers,
                'moderate': panel.history.moderate}

    def dispatch(generation, kind, args):
        if generation == feeds.generation:
            handlers[kind](*args)

    feeds.event.connect(dispatch, Qt.ConnectionType.QueuedConnection)
    protected = configure_native_window(panel)
    gear = SettingsGear(panel)

    tray = QSystemTrayIcon(icon)
    menu = QMenu()

    dialog = None
    preview = None
    inbox = ActivityInbox(panel)
    history = HistoryDialog(panel.history, extra_widget=inbox)
    history.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
    history_protected = exclude_from_capture(history)
    shortcut = GlobalHotkeys()
    session_dialog = None

    def open_session():
        nonlocal session_dialog
        if session_dialog is None:
            session_dialog = SessionDialog(session)
            exclude_from_capture(session_dialog)
        session_dialog.open_tools()

    def mark_clip():
        if session.mark_clip():
            status = 'Clip marked'
        elif session.last_error:
            status = 'Marker not saved'
        elif session.active_id is None:
            status = 'Start a session'
        else:
            status = 'Sync recording clock'
        panel.show_marker_status(status)

    def toggle_history():
        if history.isVisible() and history.isActiveWindow():
            history.close()
        else:
            history.open_history()

    actions = {'history': toggle_history, 'layout': panel.toggle_match_mode, 'marker': mark_clip}
    shortcut.activated.connect(lambda name: actions[name]())
    shortcut.start(prefs.history_hotkey, prefs.layout_hotkey, prefs.marker_hotkey)

    def connection_details():
        if dialog is not None:
            details = [f'{name}: {state}' for name, state in panel.activity_statuses.items()]
            dialog.feed_state.setText('\n'.join(details))

    def auth_event(kind, value):
        if dialog is None:
            return
        if kind == 'code':
            url = QUrl(value['url'])
            code = value['code']
            if url.scheme() == 'https' and url.host() in ('www.twitch.tv', 'twitch.tv'):
                QDesktopServices.openUrl(url)
            dialog.auth_status.setText(f'Enter {code} at twitch.tv/activate, then approve access.')
        else:
            dialog.set_account(connected_account())
            if kind == 'error':
                dialog.show_auth_error(str(value))

    feeds.auth_event.connect(auth_event, Qt.ConnectionType.QueuedConnection)

    def open_settings():
        nonlocal dialog, preview
        if dialog is not None:
            dialog.raise_()
            dialog.activateWindow()
            return
        dialog = ChatSettingsDialog(panel.preferences, validate_hotkeys=shortcut.set_shortcuts)
        dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        exclude_from_capture(dialog)
        preview = OverlayPreview(dialog, panel, ChatPanel, configure_native_window)
        dialog.catch_up_requested.connect(history.open_history)
        dialog.set_match_mode(panel.match_mode)
        dialog.layout_toggle_requested.connect(panel.toggle_match_mode)
        panel.mode_changed.connect(dialog.set_match_mode)
        dialog.session_requested.connect(open_session)
        dialog.sign_in_requested.connect(feeds.sign_in_twitch)
        dialog.sign_out_requested.connect(feeds.disconnect_twitch)
        dialog.cancel_sign_in.connect(feeds.cancel_twitch_sign_in)
        dialog.set_account(connected_account())
        connection_details()
        if shortcut.last_error:
            dialog.channel_error.setText(shortcut.last_error)
            dialog.channel_error.show()

        def finish(result):
            nonlocal dialog, preview
            preview.close()
            preview = None
            if dialog.auth_pending:
                feeds.cancel_twitch_sign_in()
            if result == ChatSettingsDialog.DialogCode.Accepted:
                values = dialog.preferences()
                values.save(settings)
                feeds.configure(values)
                panel.apply_preferences(values)
                configure_session()
            dialog.deleteLater()
            dialog = None

        dialog.finished.connect(finish)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    gear.clicked.connect(open_settings)
    menu.addAction('Chat settings…', open_settings)
    menu.addAction('Catch up on chat and activity…', toggle_history)
    layout_action = menu.addAction('Switch to Ingame', panel.toggle_match_mode)
    panel.mode_changed.connect(lambda ingame: layout_action.setText('Switch to Lobby' if ingame else 'Switch to Ingame'))
    menu.addAction('Clip markers and session recap…', open_session)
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
        details = [f'{key}: {value[:44]}' for key, value in (panel.statuses | panel.activity_statuses).items()]
        if shortcut.last_error:
            details.append(shortcut.last_error)
        if not (protected and gear.protected and history_protected):
            details.append('Capture exclusion unavailable')
        tray.setToolTip('\n'.join(['FiredUpLynx Stream Chat – Configurable', *details]))

    panel.status_changed.connect(update_tooltip)
    panel.status_changed.connect(connection_details)
    update_tooltip()
    tray.show()
    panel.show()
    if prefs.has_channels():
        feeds.configure(prefs)
    try:
        return app.exec()
    finally:
        shortcut.close()
        feeds.close()
        session.close()


if __name__ == '__main__':
    if sys.argv[1:2] == ['--finish-update']:
        if not getattr(sys, 'frozen', False) or len(sys.argv) != 3:
            raise SystemExit(1)
        from chat_updates import finish_update
        raise SystemExit(finish_update(Path(sys.executable), Path(sys.argv[2])))
    if sys.argv[1:] == ['--check-build']:
        from packaging_check import run
        raise SystemExit(run(ChatPanel))
    raise SystemExit(main())
