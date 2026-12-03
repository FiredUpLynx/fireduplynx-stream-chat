from dataclasses import dataclass
import re

from PyQt6.QtCore import QSettings, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout,
    QGroupBox, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit, QPushButton,
    QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)
from activity_panel import ACTIVITY_FILTERS, PINNABLE
from chat_history import DEFAULT_HISTORY_HOTKEY, DEFAULT_LAYOUT_HOTKEY, DEFAULT_MARKER_HOTKEY
from chat_updates import UpdatesWidget
from chat_version import VERSION
from twitch_app import PUBLIC_CLIENT_ID


POSITIONS = ('Middle right', 'Middle left', 'Upper right', 'Upper left', 'Lower right', 'Lower left', 'Custom')
WIDTH_RANGE = (300, 600)
TEXT_RANGE = (12, 24)
OPACITY_RANGE = (0, 100)


def _number(settings, key, default, limits):
    try:
        value = int(str(settings.value(key, default)).strip())
    except ValueError:
        return default
    return max(limits[0], min(limits[1], value))


def _checked(settings, key, default):
    value = str(settings.value(key, default)).strip().lower()
    if value in ('false', '0', 'no', 'off'):
        return False
    if value in ('true', '1', 'yes', 'on'):
        return True
    return default


def _handle(value):
    return value.strip().removeprefix('@') if isinstance(value, str) else ''


def _categories(settings, key, allowed):
    if not settings.contains(key):
        return frozenset(allowed)
    return frozenset(str(settings.value(key) or '').split(',')) & frozenset(allowed)


def _valid_handle(platform, name):
    if platform == 'Twitch':
        return bool(re.fullmatch(r'[a-zA-Z0-9_]{1,25}', name))
    return bool(re.fullmatch(r'[\w.]+', name)) and not name.endswith('.')


@dataclass(frozen=True)
class ChatPreferences:
    width: int = 352
    text_size: int = 16
    opacity: int = 80
    position: str = POSITIONS[0]
    show_viewers: bool = True
    show_activity: bool = True
    show_twitch: bool = True
    show_tiktok: bool = True
    twitch_channel: str = ''
    tiktok_channel: str = ''
    show_streamlabs: bool = False
    custom_x: int = 40
    custom_y: int = 40
    history_hotkey: str = DEFAULT_HISTORY_HOTKEY
    activity_types: frozenset = frozenset(ACTIVITY_FILTERS)
    pin_types: frozenset = PINNABLE
    show_header_icon: bool = True
    layout_hotkey: str = DEFAULT_LAYOUT_HOTKEY
    marker_hotkey: str = DEFAULT_MARKER_HOTKEY
    match_mentions: bool = True
    match_activity_types: frozenset = PINNABLE

    def has_channels(self):
        selected = [(platform, name) for enabled, platform, name in (
            (self.show_twitch, 'Twitch', self.twitch_channel),
            (self.show_tiktok, 'TikTok', self.tiktok_channel),
        ) if enabled]
        return bool(selected) and all(_valid_handle(platform, name) for platform, name in selected)

    @classmethod
    def load(cls, settings: QSettings):
        defaults = cls()
        position = settings.value('position', defaults.position)
        twitch = _handle(settings.value('twitchChannel', defaults.twitch_channel))
        tiktok = _handle(settings.value('tiktokChannel', defaults.tiktok_channel))
        return cls(
            width=_number(settings, 'panelWidth', defaults.width, WIDTH_RANGE),
            text_size=_number(settings, 'textSize', defaults.text_size, TEXT_RANGE),
            opacity=_number(settings, 'backgroundOpacity', defaults.opacity, OPACITY_RANGE),
            position=position if position in POSITIONS else defaults.position,
            show_viewers=_checked(settings, 'showViewers', defaults.show_viewers),
            show_header_icon=_checked(settings, 'showHeaderIcon', defaults.show_header_icon),
            show_activity=_checked(settings, 'showActivity', defaults.show_activity),
            show_twitch=_checked(settings, 'showTwitch', defaults.show_twitch),
            show_tiktok=_checked(settings, 'showTikTok', defaults.show_tiktok),
            twitch_channel=twitch,
            tiktok_channel=tiktok,
            show_streamlabs=_checked(settings, 'showStreamlabs', defaults.show_streamlabs),
            custom_x=_number(settings, 'customX', defaults.custom_x, (-100000, 100000)),
            custom_y=_number(settings, 'customY', defaults.custom_y, (-100000, 100000)),
            history_hotkey=str(settings.value('historyHotkey', defaults.history_hotkey) or ''),
            layout_hotkey=str(settings.value('layoutHotkey', defaults.layout_hotkey) or ''),
            marker_hotkey=str(settings.value('markerHotkey', defaults.marker_hotkey) or ''),
            match_mentions=_checked(settings, 'matchMentions', defaults.match_mentions),
            match_activity_types=_categories(settings, 'matchActivityTypes', PINNABLE),
            activity_types=_categories(settings, 'activityTypes', ACTIVITY_FILTERS),
            pin_types=_categories(settings, 'pinTypes', PINNABLE),
        )

    def save(self, settings: QSettings):
        settings.setValue('panelWidth', self.width)
        settings.setValue('textSize', self.text_size)
        settings.setValue('backgroundOpacity', self.opacity)
        settings.setValue('position', self.position)
        settings.setValue('showViewers', self.show_viewers)
        settings.setValue('showHeaderIcon', self.show_header_icon)
        settings.setValue('showActivity', self.show_activity)
        settings.setValue('showTwitch', self.show_twitch)
        settings.setValue('showTikTok', self.show_tiktok)
        settings.setValue('twitchChannel', self.twitch_channel)
        settings.setValue('tiktokChannel', self.tiktok_channel)
        settings.setValue('showStreamlabs', self.show_streamlabs)
        settings.setValue('customX', self.custom_x)
        settings.setValue('customY', self.custom_y)
        settings.setValue('historyHotkey', self.history_hotkey)
        settings.setValue('layoutHotkey', self.layout_hotkey)
        settings.setValue('markerHotkey', self.marker_hotkey)
        settings.setValue('matchMentions', self.match_mentions)
        settings.setValue('matchActivityTypes', ','.join(sorted(self.match_activity_types)))
        settings.setValue('activityTypes', ','.join(sorted(self.activity_types)))
        settings.setValue('pinTypes', ','.join(sorted(self.pin_types)))
        settings.sync()


class ChatSettingsDialog(QDialog):
    preview_requested = pyqtSignal()
    appearance_changed = pyqtSignal()
    catch_up_requested = pyqtSignal()
    layout_toggle_requested = pyqtSignal()
    session_requested = pyqtSignal()
    sign_in_requested = pyqtSignal(str, str)
    sign_out_requested = pyqtSignal()
    cancel_sign_in = pyqtSignal()

    def __init__(self, initial: ChatPreferences, validate_hotkey=None, *, validate_hotkeys=None):
        super().__init__()
        self.validate_hotkey = validate_hotkey
        self.validate_hotkeys = validate_hotkeys
        self.custom_x, self.custom_y = initial.custom_x, initial.custom_y
        self.setWindowTitle(f'FiredUpLynx Stream Chat {VERSION} · Settings')
        self.setSizeGripEnabled(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        channels = QWidget()
        channel_form = QFormLayout(channels)
        channel_form.addRow(QLabel('Enter a username for Twitch, TikTok, or both.'))
        self.twitch_box = QCheckBox('Twitch')
        self.tiktok_box = QCheckBox('TikTok')
        self.twitch_name = QLineEdit()
        self.tiktok_name = QLineEdit()
        for platform, switch, field in (('Twitch', self.twitch_box, self.twitch_name),
                                        ('TikTok', self.tiktok_box, self.tiktok_name)):
            field.setAccessibleName(f'{platform} username')
            field.setPlaceholderText('@username')
            channel_form.addRow(switch, field)
            switch.toggled.connect(field.setEnabled)
        self.tabs.addTab(channels, 'Channels')

        self.streamlabs_box = QCheckBox('Read activity from Streamlabs Desktop')
        self.streamlabs_box.setToolTip('Includes tips from the local Streamlabs account.')
        channel_form.addRow(self.streamlabs_box)
        self.feed_state = QLabel()
        self.feed_state.setWordWrap(True)
        channel_form.addRow(self.feed_state)
        direct = QGroupBox('Direct Twitch alerts')
        direct_form = QFormLayout(direct)
        actions = QHBoxLayout()
        self.sign_in = QPushButton('Sign in to Twitch')
        self.sign_out = QPushButton('Disconnect Twitch')
        self.cancel_auth = QPushButton('Cancel sign-in')
        for button in (self.sign_in, self.sign_out, self.cancel_auth):
            actions.addWidget(button)
        direct_form.addRow(actions)
        self.auth_status = QLabel()
        self.auth_status.setTextFormat(Qt.TextFormat.PlainText)
        self.auth_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.auth_status.setWordWrap(True)
        direct_form.addRow(self.auth_status)
        channel_form.addRow(direct)
        self.sign_in.clicked.connect(self._sign_in)
        self.sign_out.clicked.connect(self.sign_out_requested.emit)
        self.cancel_auth.clicked.connect(self.cancel_sign_in.emit)
        self.auth_pending = False
        self.set_account('')

        appearance = QWidget()
        form = QFormLayout(appearance)
        self.width_box = self._number_box(WIDTH_RANGE, 8, ' px')
        self.text_box = self._number_box(TEXT_RANGE, 1, ' px')
        self.opacity_box = self._number_box(OPACITY_RANGE, 5, '%')
        self.position_box = QComboBox()
        self.position_box.addItems(POSITIONS)
        form.addRow('Panel &width', self.width_box)
        form.addRow('Message text &size', self.text_box)
        form.addRow('Background &opacity', self.opacity_box)
        form.addRow('&Position', self.position_box)
        self.viewers_box = QCheckBox('Show viewer counts')
        form.addRow(self.viewers_box)
        self.header_icon_box = QCheckBox('Lynx Icon')
        form.addRow(self.header_icon_box)
        self.hotkey = self._shortcut_box()
        self.layout_hotkey = self._shortcut_box()
        self.marker_hotkey = self._shortcut_box()
        form.addRow('Catch-up shortcut', self.hotkey)
        form.addRow('Switch layout shortcut', self.layout_hotkey)
        form.addRow('Mark clip shortcut', self.marker_hotkey)
        actions = QHBoxLayout()
        self.layout_button = QPushButton()
        self.layout_button.clicked.connect(self.layout_toggle_requested.emit)
        self.set_match_mode(False)
        catch_up = QPushButton('Open catch-up')
        catch_up.clicked.connect(self.catch_up_requested.emit)
        actions.addWidget(self.layout_button)
        actions.addWidget(catch_up)
        form.addRow(actions)
        self.session_button = QPushButton('Clip markers and session recap')
        self.session_button.clicked.connect(self.session_requested.emit)
        form.addRow(self.session_button)
        self.preview_button = QPushButton('Preview with sample chat')
        self.preview_button.clicked.connect(self.preview_requested.emit)
        form.addRow(self.preview_button)
        hint = QLabel('Drag the sample panel to position it. OK saves the placement.')
        hint.setWordWrap(True)
        form.addRow(hint)
        self.tabs.addTab(appearance, 'Layout')

        contents = QWidget()
        filters = QGridLayout(contents)
        self.activity_box = QCheckBox('Show activity on the overlay')
        filters.addWidget(self.activity_box, 0, 0, 1, 3)
        for col, label in enumerate(('Activity', 'Show', 'Pin until acknowledged')):
            filters.addWidget(QLabel(label), 1, col)
        self.visible_checks, self.pin_checks = {}, {}
        for row, (key, label) in enumerate(ACTIVITY_FILTERS.items(), 2):
            filters.addWidget(QLabel(label), row, 0)
            visible = self.visible_checks[key] = QCheckBox()
            visible.setAccessibleName('Show ' + label)
            filters.addWidget(visible, row, 1)
            if key in PINNABLE:
                pin = self.pin_checks[key] = QCheckBox()
                pin.setAccessibleName('Pin ' + label)
                filters.addWidget(pin, row, 2)
        filters.setRowStretch(2 + len(ACTIVITY_FILTERS), 1)
        self.twitch_name.textChanged.connect(lambda _: self.streamlabs_box.setChecked(False))
        self.twitch_box.toggled.connect(lambda _: self.streamlabs_box.setChecked(False))
        self.tabs.addTab(contents, 'Activity')

        match = QWidget()
        interrupts = QVBoxLayout(match)
        explanation = QLabel('Ingame shows a compact header. The following events can expand it for eight seconds.')
        explanation.setWordWrap(True)
        interrupts.addWidget(explanation)
        self.mentions_box = QCheckBox('@mentions of your channel')
        interrupts.addWidget(self.mentions_box)
        pinned_group = QGroupBox('Pinned activity')
        pinned_layout = QVBoxLayout(pinned_group)
        self.match_checks = {}
        for key, label in ACTIVITY_FILTERS.items():
            if key in PINNABLE:
                check = self.match_checks[key] = QCheckBox(label)
                pinned_layout.addWidget(check)
                self.visible_checks[key].toggled.connect(self._update_match_controls)
                self.pin_checks[key].toggled.connect(self._update_match_controls)
        self.activity_box.toggled.connect(self._update_match_controls)
        pinned_hint = QLabel('Enable Show and Pin for an activity in the Activity tab to use it here.')
        pinned_hint.setWordWrap(True)
        pinned_layout.addWidget(pinned_hint)
        interrupts.addWidget(pinned_group)
        interrupts.addStretch()
        self.tabs.addTab(match, 'Ingame')
        self.tabs.addTab(UpdatesWidget(), 'Updates')

        self.channel_error = QLabel()
        self.channel_error.setWordWrap(True)
        self.channel_error.hide()
        layout.addWidget(self.channel_error)

        button = QDialogButtonBox.StandardButton
        buttons = QDialogButtonBox(button.Ok | button.Cancel | button.RestoreDefaults)
        buttons.button(button.Ok).setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        reset = buttons.button(button.RestoreDefaults)
        reset.setText('Reset appearance and sections')
        reset.clicked.connect(lambda: self._fill_display(ChatPreferences()))
        layout.addWidget(buttons)
        self._fill(initial)
        for control in (self.width_box, self.text_box, self.opacity_box):
            control.valueChanged.connect(self.appearance_changed.emit)
        self.position_box.currentTextChanged.connect(self.appearance_changed.emit)
        for control in (self.viewers_box, self.header_icon_box, self.activity_box, self.mentions_box,
                        *self.visible_checks.values(), *self.pin_checks.values(), *self.match_checks.values()):
            control.toggled.connect(self.appearance_changed.emit)
        for control in (self.twitch_name, self.tiktok_name):
            control.textChanged.connect(self.appearance_changed.emit)
        for control in (self.twitch_box, self.tiktok_box, self.streamlabs_box):
            control.toggled.connect(self.appearance_changed.emit)

    def _sign_in(self):
        channel = _handle(self.twitch_name.text())
        if not self.twitch_box.isChecked() or not _valid_handle('Twitch', channel):
            self.auth_status.setText('Select Twitch above and enter the channel you stream from.')
            return
        self.auth_pending = True
        self.cancel_auth.show()
        self.sign_in.setEnabled(False)
        self.auth_status.setText('Requesting a sign-in code…')
        self.sign_in_requested.emit(PUBLIC_CLIENT_ID, channel)

    def set_account(self, login):
        self.auth_pending = False
        self.sign_out.setText('Disconnect Twitch')
        self.sign_out.setVisible(bool(login))
        self.cancel_auth.hide()
        self.sign_in.setEnabled(not bool(login))
        self.auth_status.setText(f'Linked to @{login}.' if login else 'Sign in to receive follows, subscriptions and Bits with Streamlabs closed.')

    def show_auth_error(self, message):
        self.auth_status.setText(message)
        if 'saved' in message.casefold() and not self.sign_out.isVisible():
            self.sign_out.setText('Reset saved sign-in')
            self.sign_out.show()

    def set_preview_position(self, x, y):
        self.custom_x, self.custom_y = x, y
        if self.position_box.currentText() == 'Custom':
            self.appearance_changed.emit()
        else:
            self.position_box.setCurrentText('Custom')

    def set_match_mode(self, active):
        self.layout_button.setText('Switch to Lobby' if active else 'Switch to Ingame')

    def _update_match_controls(self):
        for key, check in self.match_checks.items():
            check.setEnabled(self.activity_box.isChecked() and self.visible_checks[key].isChecked()
                             and self.pin_checks[key].isChecked())

    @staticmethod
    def _shortcut_box():
        box = QKeySequenceEdit()
        box.setMaximumSequenceLength(1)
        box.setClearButtonEnabled(True)
        return box

    @staticmethod
    def _number_box(limits, step, suffix):
        box = QSpinBox()
        box.setRange(*limits)
        box.setSingleStep(step)
        box.setSuffix(suffix)
        return box

    def _fill_display(self, prefs):
        self.width_box.setValue(prefs.width)
        self.text_box.setValue(prefs.text_size)
        self.opacity_box.setValue(prefs.opacity)
        self.position_box.setCurrentText(prefs.position)
        self.viewers_box.setChecked(prefs.show_viewers)
        self.header_icon_box.setChecked(prefs.show_header_icon)
        self.activity_box.setChecked(prefs.show_activity)
        self.custom_x, self.custom_y = prefs.custom_x, prefs.custom_y
        self.hotkey.setKeySequence(QKeySequence(prefs.history_hotkey))
        self.layout_hotkey.setKeySequence(QKeySequence(prefs.layout_hotkey))
        self.marker_hotkey.setKeySequence(QKeySequence(prefs.marker_hotkey))
        self.mentions_box.setChecked(prefs.match_mentions)
        for key, box in self.visible_checks.items():
            box.setChecked(key in prefs.activity_types)
        for key, box in self.pin_checks.items():
            box.setChecked(key in prefs.pin_types)
        for key, box in self.match_checks.items():
            box.setChecked(key in prefs.match_activity_types)
        self._update_match_controls()

    def _fill(self, prefs):
        self._fill_display(prefs)
        self.twitch_box.setChecked(prefs.show_twitch)
        self.tiktok_box.setChecked(prefs.show_tiktok)
        self.twitch_name.setText(prefs.twitch_channel)
        self.tiktok_name.setText(prefs.tiktok_channel)
        self.twitch_name.setEnabled(prefs.show_twitch)
        self.tiktok_name.setEnabled(prefs.show_tiktok)
        self.streamlabs_box.setChecked(prefs.show_streamlabs)
        self.channel_error.hide()

    def accept(self):
        if not self.twitch_box.isChecked() and not self.tiktok_box.isChecked():
            self.tabs.setCurrentIndex(0)
            self.channel_error.setText('Select Twitch, TikTok, or both.')
            self.channel_error.show()
            self.twitch_box.setFocus()
            return
        for platform, switch, field in (('Twitch', self.twitch_box, self.twitch_name),
                                        ('TikTok', self.tiktok_box, self.tiktok_name)):
            if switch.isChecked() and field.text().strip() and not _valid_handle(platform, _handle(field.text())):
                self.tabs.setCurrentIndex(0)
                self.channel_error.setText(f'Enter a {platform} username, such as @your_channel.')
                self.channel_error.show()
                field.setFocus()
                field.selectAll()
                return
        if not self.preferences().has_channels():
            self.tabs.setCurrentIndex(0)
            self.channel_error.setText('Enter a username for at least one selected platform.')
            self.channel_error.show()
            (self.twitch_name if self.twitch_box.isChecked() else self.tiktok_name).setFocus()
            return
        prefs = self.preferences()
        problem = ''
        if self.validate_hotkeys:
            problem = self.validate_hotkeys(prefs.history_hotkey, prefs.layout_hotkey, prefs.marker_hotkey)
        elif self.validate_hotkey:
            problem = self.validate_hotkey(prefs.history_hotkey)
        if problem:
            self.tabs.setCurrentIndex(1)
            self.channel_error.setText(problem)
            self.channel_error.show()
            return
        super().accept()

    def preferences(self) -> ChatPreferences:
        return ChatPreferences(
            width=self.width_box.value(),
            text_size=self.text_box.value(),
            opacity=self.opacity_box.value(),
            position=self.position_box.currentText(),
            show_viewers=self.viewers_box.isChecked(),
            show_header_icon=self.header_icon_box.isChecked(),
            show_activity=self.activity_box.isChecked(),
            show_twitch=self.twitch_box.isChecked() and bool(_handle(self.twitch_name.text())),
            show_tiktok=self.tiktok_box.isChecked() and bool(_handle(self.tiktok_name.text())),
            twitch_channel=_handle(self.twitch_name.text()),
            tiktok_channel=_handle(self.tiktok_name.text()),
            show_streamlabs=self.streamlabs_box.isChecked(),
            custom_x=self.custom_x, custom_y=self.custom_y,
            history_hotkey=self.hotkey.keySequence().toString(QKeySequence.SequenceFormat.PortableText),
            layout_hotkey=self.layout_hotkey.keySequence().toString(QKeySequence.SequenceFormat.PortableText),
            marker_hotkey=self.marker_hotkey.keySequence().toString(QKeySequence.SequenceFormat.PortableText),
            match_mentions=self.mentions_box.isChecked(),
            match_activity_types=frozenset(k for k, box in self.match_checks.items() if box.isChecked()),
            activity_types=frozenset(k for k, box in self.visible_checks.items() if box.isChecked()),
            pin_types=frozenset(k for k, box in self.pin_checks.items() if box.isChecked()),
        )
