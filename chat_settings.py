from dataclasses import dataclass
import re

from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox,
    QLabel, QLineEdit, QSpinBox, QVBoxLayout,
)


POSITIONS = ('Middle right', 'Middle left', 'Upper right', 'Upper left', 'Lower right', 'Lower left')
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
            show_activity=_checked(settings, 'showActivity', defaults.show_activity),
            show_twitch=_checked(settings, 'showTwitch', defaults.show_twitch),
            show_tiktok=_checked(settings, 'showTikTok', defaults.show_tiktok),
            twitch_channel=twitch,
            tiktok_channel=tiktok,
            show_streamlabs=_checked(settings, 'showStreamlabs', defaults.show_streamlabs),
        )

    def save(self, settings: QSettings):
        settings.setValue('panelWidth', self.width)
        settings.setValue('textSize', self.text_size)
        settings.setValue('backgroundOpacity', self.opacity)
        settings.setValue('position', self.position)
        settings.setValue('showViewers', self.show_viewers)
        settings.setValue('showActivity', self.show_activity)
        settings.setValue('showTwitch', self.show_twitch)
        settings.setValue('showTikTok', self.show_tiktok)
        settings.setValue('twitchChannel', self.twitch_channel)
        settings.setValue('tiktokChannel', self.tiktok_channel)
        settings.setValue('showStreamlabs', self.show_streamlabs)
        settings.sync()


class ChatSettingsDialog(QDialog):
    def __init__(self, initial: ChatPreferences):
        super().__init__()
        self.setWindowTitle('FiredUpLynx Stream Chat Settings')
        self.setSizeGripEnabled(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        channels = QGroupBox('Channels')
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
        layout.addWidget(channels)

        appearance = QGroupBox('Appearance and layout')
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
        layout.addWidget(appearance)

        contents = QGroupBox('Visibility')
        content_form = QFormLayout(contents)
        sections = QVBoxLayout()
        self.viewers_box = QCheckBox('Viewer counts')
        self.activity_box = QCheckBox('Recent activity')
        sections.addWidget(self.viewers_box)
        sections.addWidget(self.activity_box)
        self.streamlabs_box = QCheckBox('Include activity from this computer’s Streamlabs Desktop')
        self.streamlabs_box.setToolTip('Reads events from the account connected to Streamlabs Desktop on this PC.')
        sections.addWidget(self.streamlabs_box)
        content_form.addRow(sections)
        self.twitch_name.textChanged.connect(lambda _: self.streamlabs_box.setChecked(False))
        self.twitch_box.toggled.connect(lambda _: self.streamlabs_box.setChecked(False))
        layout.addWidget(contents)

        self.channel_error = QLabel()
        self.channel_error.setWordWrap(True)
        self.channel_error.hide()
        channel_form.addRow(self.channel_error)

        button = QDialogButtonBox.StandardButton
        buttons = QDialogButtonBox(button.Ok | button.Cancel | button.RestoreDefaults)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        reset = buttons.button(button.RestoreDefaults)
        reset.setText('Reset appearance and sections')
        reset.clicked.connect(lambda: self._fill_display(ChatPreferences()))
        layout.addWidget(buttons)
        self._fill(initial)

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
        self.activity_box.setChecked(prefs.show_activity)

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
            self.channel_error.setText('Select Twitch, TikTok, or both.')
            self.channel_error.show()
            self.twitch_box.setFocus()
            return
        for platform, switch, field in (('Twitch', self.twitch_box, self.twitch_name),
                                        ('TikTok', self.tiktok_box, self.tiktok_name)):
            if switch.isChecked() and field.text().strip() and not _valid_handle(platform, _handle(field.text())):
                self.channel_error.setText(f'Enter a {platform} username, such as @your_channel.')
                self.channel_error.show()
                field.setFocus()
                field.selectAll()
                return
        if not self.preferences().has_channels():
            self.channel_error.setText('Enter a username for at least one selected platform.')
            self.channel_error.show()
            (self.twitch_name if self.twitch_box.isChecked() else self.tiktok_name).setFocus()
            return
        super().accept()

    def preferences(self) -> ChatPreferences:
        return ChatPreferences(
            width=self.width_box.value(),
            text_size=self.text_box.value(),
            opacity=self.opacity_box.value(),
            position=self.position_box.currentText(),
            show_viewers=self.viewers_box.isChecked(),
            show_activity=self.activity_box.isChecked(),
            show_twitch=self.twitch_box.isChecked() and bool(_handle(self.twitch_name.text())),
            show_tiktok=self.tiktok_box.isChecked() and bool(_handle(self.tiktok_name.text())),
            twitch_channel=_handle(self.twitch_name.text()),
            tiktok_channel=_handle(self.tiktok_name.text()),
            show_streamlabs=self.streamlabs_box.isChecked(),
        )
