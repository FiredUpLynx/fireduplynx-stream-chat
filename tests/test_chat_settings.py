import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt6.QtCore import QSettings
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import QApplication

from activity_panel import ACTIVITY_FILTERS, PINNABLE
from chat_settings import ChatPreferences, ChatSettingsDialog


class SettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_upgrade_preserves_old_settings_and_empty_selections(self):
        with tempfile.TemporaryDirectory() as directory:
            file = str(Path(directory) / 'preferences.ini')
            settings = QSettings(file, QSettings.Format.IniFormat)
            for key, value in [('twitchChannel', 'Example'), ('showTikTok', False), ('panelWidth', 475)]:
                settings.setValue(key, value)
            before = ChatPreferences.load(settings)
            self.assertEqual((before.twitch_channel, before.show_tiktok, before.width), ('Example', False, 475))
            self.assertTrue(before.show_header_icon)
            self.assertEqual(before.activity_types, frozenset(ACTIVITY_FILTERS))
            self.assertEqual(before.pin_types, PINNABLE)
            changed = replace(before, position='Custom', custom_x=-960, custom_y=100,
                              activity_types=frozenset(), pin_types=frozenset(),
                              history_hotkey='', twitch_client_id='exampleclient', show_header_icon=False)
            changed.save(settings)
            self.assertFalse(settings.value('showHeaderIcon', type=bool))
            self.assertEqual(ChatPreferences.load(QSettings(file, QSettings.Format.IniFormat)), changed)

    def test_shortcut_conflict_keeps_dialog_open(self):
        dialog = ChatSettingsDialog(ChatPreferences(twitch_channel='lynx', show_tiktok=False),
                                    validate_hotkey=lambda _shortcut: 'Shortcut is in use.')
        self.addCleanup(dialog.deleteLater)
        dialog.hotkey.setKeySequence(QKeySequence('Ctrl+Alt+J'))
        dialog.accept()
        self.assertNotEqual(dialog.result(), dialog.DialogCode.Accepted)
        self.assertEqual(dialog.tabs.currentIndex(), 1)
        self.assertIn('in use', dialog.channel_error.text())

    def test_twitch_sign_in_requires_own_channel_and_public_id(self):
        dialog = ChatSettingsDialog(ChatPreferences())
        self.addCleanup(dialog.deleteLater)
        requests = []
        dialog.sign_in_requested.connect(lambda client, channel: requests.append((client, channel)))
        dialog.sign_in.click()
        self.assertFalse(requests)
        dialog.twitch_name.setText('@Example')
        dialog.client_id.setText('examplepublicclient')
        dialog.sign_in.click()
        self.assertEqual(requests, [('examplepublicclient', 'Example')])
        self.assertTrue(dialog.auth_pending)
        dialog.set_account('example')
        self.assertFalse(dialog.auth_pending)
        self.assertFalse(dialog.sign_in.isEnabled())


if __name__ == '__main__':
    unittest.main()
