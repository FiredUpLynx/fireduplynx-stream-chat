import ctypes
import os
import unittest
from ctypes import wintypes
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QLabel

from chat_history import (
    ChatHistory, DEFAULT_HISTORY_HOTKEY, DEFAULT_LAYOUT_HOTKEY, DEFAULT_MARKER_HOTKEY,
    GlobalHotkeys, HISTORY_LIMIT, HistoryDialog, parse_hotkey,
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

class HotkeyTests(unittest.TestCase):
    defaults = (DEFAULT_HISTORY_HOTKEY, DEFAULT_LAYOUT_HOTKEY, DEFAULT_MARKER_HOTKEY)

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.keys = GlobalHotkeys()
        self.addCleanup(self.keys.close)
        self.keys._api = Mock()
        self.keys._api.RegisterHotKey.return_value = True
        self.delivered = []
        self.keys.activated.connect(self.delivered.append)

    def deliver(self, identifier, hwnd=None, event=0x0312):
        message = wintypes.MSG()
        message.hWnd = hwnd
        message.message = event
        message.wParam = identifier
        return self.keys._filter.nativeEventFilter(b'windows_dispatcher_MSG', ctypes.addressof(message))[0]

    def test_three_shortcuts_swap_without_reregistering_and_disable(self):
        self.assertEqual(self.keys.start(*self.defaults), '')
        api = self.keys._api
        ids = []
        for call in api.RegisterHotKey.call_args_list:
            hwnd, identifier, modifiers, _key = call.args
            self.assertIsNone(hwnd)
            self.assertTrue(modifiers & 0x4000)  # MOD_NOREPEAT
            ids.append(identifier)
        self.assertEqual(len(set(ids)), 3)
        self.assertTrue(all(self.deliver(identifier) for identifier in ids))
        self.assertEqual(self.delivered, ['history', 'layout', 'marker'])
        self.assertFalse(self.deliver(ids[0], hwnd=1))
        self.assertFalse(self.deliver(ids[0], event=0x0100))
        self.assertFalse(self.deliver(0))
        first, second, third = self.defaults
        self.assertEqual(self.keys.set_shortcuts(third, first, second), '')
        self.assertEqual(api.RegisterHotKey.call_count, 3)
        api.UnregisterHotKey.assert_not_called()
        for identifier in ids:
            self.assertTrue(self.deliver(identifier))
        self.assertEqual(self.delivered[-3:], ['layout', 'marker', 'history'])
        self.assertEqual(self.keys.set_shortcuts(third, '', second), '')
        self.assertFalse(self.deliver(ids[0]))
        api.UnregisterHotKey.assert_called_once_with(None, ids[0])
        self.keys.close()
        self.assertEqual(api.UnregisterHotKey.call_count, 3)
        self.assertFalse(self.deliver(ids[2]))

    def test_failed_batch_rolls_back_staged_keys_preserving_originals(self):
        self.assertEqual(self.keys.start(*self.defaults), '')
        api = self.keys._api
        original = [call.args[1] for call in api.RegisterHotKey.call_args_list]
        api.RegisterHotKey.side_effect = [True, False]
        error = self.keys.set_shortcuts('Alt+1', 'Alt+2', '')
        self.assertIn('Lobby/Ingame', error)
        self.assertIn('Alt+2', error)
        staged = api.RegisterHotKey.call_args_list[-2].args[1]
        api.UnregisterHotKey.assert_called_once_with(None, staged)
        self.assertFalse(self.deliver(staged))
        self.assertTrue(all(self.deliver(identifier) for identifier in original))
        self.assertEqual(self.delivered, ['history', 'layout', 'marker'])
        self.assertEqual(self.keys.set_shortcuts(*self.defaults), '')
        self.assertEqual(api.RegisterHotKey.call_count, 5)

    def test_duplicate_and_invalid_bindings_keep_working_keys(self):
        self.assertEqual(self.keys.start(*self.defaults), '')
        self.assertIn('different shortcut', self.keys.set_shortcuts('ctrl+alt+h', 'Alt+Ctrl+H', ''))
        self.assertIn('Clip marker', self.keys.set_shortcuts(self.defaults[0], self.defaults[1], 'F12'))
        self.assertEqual(self.keys._api.RegisterHotKey.call_count, 3)
        self.keys._api.UnregisterHotKey.assert_not_called()

    def test_startup_failure_only_disables_occupied_key_and_can_retry(self):
        api = self.keys._api
        api.RegisterHotKey.side_effect = [True, False, True, True]
        self.assertIn('Lobby/Ingame', self.keys.start(*self.defaults))
        ids = [call.args[1] for call in api.RegisterHotKey.call_args_list]
        self.assertTrue(self.deliver(ids[0]))
        self.assertFalse(self.deliver(ids[1]))
        self.assertTrue(self.deliver(ids[2]))
        self.assertEqual(self.delivered, ['history', 'marker'])
        self.assertEqual(self.keys.set_shortcuts(*self.defaults), '')
        self.assertTrue(self.deliver(api.RegisterHotKey.call_args_list[-1].args[1]))
        self.assertEqual(self.delivered[-1], 'layout')

    def test_two_active_managers_use_distinct_ids(self):
        second = GlobalHotkeys()
        self.addCleanup(second.close)
        second._api = self.keys._api
        self.assertEqual(self.keys.start(*self.defaults), '')
        self.assertEqual(second.start('Alt+1', 'Alt+2', 'Alt+3'), '')
        ids = [call.args[1] for call in self.keys._api.RegisterHotKey.call_args_list]
        self.assertEqual(len(set(ids)), 6)
        self.assertFalse(self.deliver(ids[-1]))


if __name__ == '__main__':
    unittest.main()
