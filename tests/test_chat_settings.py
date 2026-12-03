import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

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
            self.assertEqual((before.match_mentions, before.match_activity_types), (True, PINNABLE))
            self.assertEqual((before.layout_hotkey, before.marker_hotkey), ('Ctrl+Alt+L', 'Ctrl+Alt+M'))
            changed = replace(before, position='Custom', custom_x=-960, custom_y=100,
                              activity_types=frozenset(), pin_types=frozenset(),
                              history_hotkey='', show_header_icon=False, layout_hotkey='',
                              marker_hotkey='Ctrl+F9', match_mentions=False, match_activity_types=frozenset())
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

    def test_ingame_controls_shortcuts_and_session_actions(self):
        calls = []
        def validate(*keys):
            calls.append(keys)
            return 'Mark clip shortcut is in use.'

        prefs = ChatPreferences(twitch_channel='lynx', show_tiktok=False)
        dialog = ChatSettingsDialog(prefs, validate_hotkeys=validate)
        self.addCleanup(dialog.deleteLater)
        actions = []
        dialog.layout_toggle_requested.connect(lambda: actions.append('layout'))
        dialog.session_requested.connect(lambda: actions.append('session'))
        dialog.layout_button.click()
        dialog.session_button.click()
        self.assertEqual(actions, ['layout', 'session'])
        dialog.set_match_mode(True)
        self.assertEqual(dialog.layout_button.text(), 'Switch to Lobby')
        dialog.mentions_box.setChecked(False)
        dialog.match_checks['bits'].setChecked(False)
        dialog.pin_checks['gift'].setChecked(False)
        self.assertFalse(dialog.match_checks['gift'].isEnabled())
        self.assertTrue(dialog.match_checks['gift'].isChecked())
        dialog.marker_hotkey.setKeySequence(QKeySequence('Ctrl+F8'))
        chosen = dialog.preferences()
        self.assertFalse(chosen.match_mentions)
        self.assertEqual(chosen.match_activity_types, PINNABLE - {'bits'})
        dialog.accept()
        self.assertEqual(calls, [('Ctrl+Alt+H', 'Ctrl+Alt+L', 'Ctrl+F8')])
        self.assertNotEqual(dialog.result(), dialog.DialogCode.Accepted)
        self.assertEqual(dialog.tabs.tabText(dialog.tabs.currentIndex()), 'Layout')
        self.assertIn('clip', dialog.channel_error.text())

    @patch('chat_settings.PUBLIC_CLIENT_ID', 'sharedclient')
    def test_twitch_sign_in_uses_the_publisher_app(self):
        dialog = ChatSettingsDialog(ChatPreferences())
        self.addCleanup(dialog.deleteLater)
        requests = []
        dialog.sign_in_requested.connect(lambda client, channel: requests.append((client, channel)))
        dialog.sign_in.click()
        self.assertFalse(requests)
        dialog.twitch_name.setText('@Example')
        dialog.sign_in.click()
        self.assertEqual(requests, [('sharedclient', 'Example')])
        self.assertTrue(dialog.auth_pending)

    @patch('chat_settings.PUBLIC_CLIENT_ID', 'sharedclient')
    def test_previously_linked_broadcaster_switches_to_shared_app_only_on_new_sign_in(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / 'legacy.ini'), QSettings.Format.IniFormat)
            settings.setValue('twitchClientId', 'oldpersonalclient')
            settings.setValue('twitchChannel', 'example')
            dialog = ChatSettingsDialog(ChatPreferences.load(settings))
            self.addCleanup(dialog.deleteLater)
            dialog.preferences().save(settings)
            self.assertEqual(settings.value('twitchClientId'), 'oldpersonalclient')
        requests = []
        dialog.sign_in_requested.connect(lambda client, channel: requests.append((client, channel)))
        dialog.set_account('example')
        self.assertFalse(dialog.auth_pending)
        self.assertFalse(dialog.sign_in.isEnabled())
        self.assertEqual(dialog.auth_status.text(), 'Linked to @example.')
        dialog.sign_in.click()
        self.assertFalse(requests)
        dialog.set_account('')
        dialog.sign_in.click()
        self.assertEqual(requests, [('sharedclient', 'example')])


if __name__ == '__main__':
    unittest.main()
