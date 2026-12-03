import ctypes
import os
import unittest
from ctypes import wintypes
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QLabel

from chat_history import (
    ChatHistory, DEFAULT_HISTORY_HOTKEY, GlobalHotkey, HISTORY_LIMIT, HistoryDialog, parse_hotkey,
)


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.history = ChatHistory()
        self.history.configure({'Twitch': 'Lynx', 'TikTok': 'Lynx.Tea'})

    def test_mentions_match_the_platform_and_whole_handle(self):
        examples = [
            ('Twitch', 'Thanks @LYNX!', True), ('Twitch', 'hey @lynxlover', False),
            ('TikTok', '@Lynx.Tea.', True), ('TikTok', '@lynx.tea.more', False),
            ('TikTok', 'https://example.com/me@lynx.tea', False), ('TikTok', '@lynx', False),
        ]
        for platform, text, expected in examples:
            with self.subTest(platform=platform, text=text):
                self.history.add_message(platform, 'viewer', text)
                self.assertEqual(self.history.entries[-1].mention, expected)

    def test_bounded_history_and_channel_changes(self):
        for i in range(HISTORY_LIMIT + 5):
            self.history.add_message('Twitch', 'a', str(i))
        self.assertEqual(len(self.history.entries), HISTORY_LIMIT)
        self.assertEqual(self.history.entries[0].text, '5')
        self.history.add_message('TikTok', 'b', 'kept')
        self.history.configure({'Twitch': 'someone_else', 'TikTok': 'LYNX.TEA'})
        self.assertEqual([row.text for row in self.history.entries], ['kept'])
        self.history.configure({})
        self.history.add_message('TikTok', 'b', 'stale')
        self.assertFalse(self.history.entries)

    def test_moderation_scoped_to_platform_message_and_user(self):
        self.history.add_message('Twitch', 'B', 'delete', '100', '200')
        self.history.add_message('TikTok', 'B', 'other platform', '100', '200')
        self.history.add_message('Twitch', 'B', 'timeout', '101', '200')
        self.history.add_message('Twitch', '200', 'different user', '102', '201')
        self.history.moderate('Twitch', 'message', '100')
        self.assertNotIn('delete', [row.text for row in self.history.entries])
        self.history.moderate('Twitch', 'user', '200')
        self.assertEqual([row.text for row in self.history.entries], ['other platform', 'different user'])
        self.history.moderate('Twitch', 'clear')
        self.assertEqual([row.text for row in self.history.entries], ['other platform'])

    def test_previous_visit_marker_and_extra_controls(self):
        self.history.add_message('Twitch', 'first', '<b>shown literally</b>')
        pin_controls = QLabel('Pin controls')
        dialog = HistoryDialog(self.history, pin_controls)
        try:
            dialog.open_history()
            self.app.processEvents()
            self.assertTrue(pin_controls.isVisible())
            self.assertEqual(dialog.messages.item(0).text(), 'New since your last visit')
            self.assertIn('<b>shown literally</b>', dialog.messages.item(1).text())
            dialog.hide()
            self.assertEqual(dialog.messages.count(), 0)
            self.history.add_message('TikTok', 'second', '@lynx.tea hi')
            dialog.open_history()
            self.app.processEvents()
            self.assertEqual(dialog.messages.item(1).text(), 'New since your last visit')
            self.assertIn('Mention', dialog.messages.item(2).text())
            self.assertEqual(dialog.messages.item(2).data(Qt.ItemDataRole.UserRole), 2)
        finally:
            dialog.close()

    def test_hotkey_mapping_and_reserved_keys(self):
        self.assertEqual(parse_hotkey(DEFAULT_HISTORY_HOTKEY), (3, 72))
        self.assertEqual(parse_hotkey('Ctrl+Shift+6'), (6, 54))
        self.assertEqual(parse_hotkey('F8'), (0, 0x77))
        for invalid in ['H', 'F12', 'Ctrl+Alt+F12', 'Ctrl+H, Ctrl+J', '']:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_hotkey(invalid)

    def test_shortcut_collision_and_delivery(self):
        shortcut = GlobalHotkey()
        shortcut._api = Mock()
        shortcut._api.RegisterHotKey.side_effect = [True, False, True]
        delivered = []
        shortcut.activated.connect(lambda: delivered.append(True))
        try:
            self.assertTrue(shortcut.set_shortcut(DEFAULT_HISTORY_HOTKEY))
            active = shortcut._active_id
            self.assertFalse(shortcut.set_shortcut('Ctrl+F8'))
            self.assertTrue(shortcut.last_error)
            self.assertEqual(shortcut._active_id, active)
            shortcut._api.UnregisterHotKey.assert_not_called()
            self.assertTrue(shortcut.set_shortcut(DEFAULT_HISTORY_HOTKEY))
            self.assertEqual(shortcut._api.RegisterHotKey.call_count, 2)
            message = wintypes.MSG()
            message.message = 0x0312
            message.wParam = active
            self.assertEqual(shortcut._filter.nativeEventFilter(
                b'windows_dispatcher_MSG', ctypes.addressof(message)), (True, 0))
            self.assertEqual(delivered, [True])
            self.assertTrue(shortcut.set_shortcut('Alt+2'))
            shortcut._api.UnregisterHotKey.assert_called_once_with(None, active)
            self.assertTrue(shortcut.set_shortcut(''))
            self.assertEqual(shortcut._active_id, 0)
        finally:
            shortcut.close()


if __name__ == '__main__':
    unittest.main()
