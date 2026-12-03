import importlib.machinery
import importlib.util
import os
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtTest import QSignalSpy
from PyQt6.QtWidgets import QApplication

from activity_widgets import ActivityInbox
from chat_settings import ChatPreferences, ChatSettingsDialog
from overlay_preview import OverlayPreview


entry = Path(__file__).resolve().parents[1] / 'chat_overlay.pyw'
loader = importlib.machinery.SourceFileLoader('preview_test_panel', str(entry))
spec = importlib.util.spec_from_loader(loader.name, loader)
overlay = importlib.util.module_from_spec(spec)
loader.exec_module(overlay)


class PreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.dialog = ChatSettingsDialog(ChatPreferences())
        self.live = overlay.ChatPanel(ChatPreferences(twitch_channel='real_channel', show_tiktok=False))
        self.protected = []
        self.preview = OverlayPreview(self.dialog, self.live, overlay.ChatPanel, self.protected.append)

    def tearDown(self):
        self.preview.close()
        self.dialog.close()
        self.live.close()
        self.dialog.deleteLater()
        self.live.deleteLater()

    def test_first_run_preview_uses_sample_handles_and_preserves_live_events(self):
        self.live.show()
        self.dialog.preview_button.click()
        sample = self.preview.sample
        self.assertTrue(sample.isVisible())
        self.assertEqual(self.protected, [sample])
        self.assertFalse(self.live.isVisible())
        self.assertEqual(set(sample.channels), {'Twitch', 'TikTok'})
        self.assertTrue(any(row.mention for row in sample.history.entries))
        self.assertEqual(sample.activities.pinned()[0].category, 'gift')
        self.assertFalse(self.live.activities.pinned())
        self.live.add_message('Twitch', 'viewer', 'real message during preview')
        self.dialog.reject()
        self.assertIsNone(self.preview.sample)
        self.assertTrue(self.live.isVisible())
        self.assertEqual([m.text for m in self.live.history.entries], ['real message during preview'])
        self.assertEqual(self.dialog.twitch_name.text(), '')
        self.assertEqual(self.dialog.tiktok_name.text(), '')

    def test_offline_controls_reseed_and_hidden_panel_stays_hidden(self):
        self.dialog.preview_requested.emit()
        self.dialog.twitch_box.setChecked(False)
        self.dialog.tiktok_name.setText('actual_name')
        sample = self.preview.sample
        self.assertEqual(sample.channels, {'TikTok': 'actual_name'})
        self.assertTrue(any('@actual_name' in row.text for row in sample.history.entries))
        self.dialog.width_box.setValue(444)
        self.assertIs(self.preview.sample, sample)
        self.assertEqual(sample.width(), 444)
        sample.position_chosen.emit(30, 40)
        self.assertEqual((self.dialog.preferences().custom_x, self.dialog.preferences().custom_y), (30, 40))
        self.assertEqual(self.dialog.preferences().position, 'Custom')
        self.assertTrue(self.live.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.assertFalse(sample.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.dialog.tiktok_box.setChecked(False)
        self.assertFalse(self.preview.sample.channels)
        self.assertFalse(self.preview.sample.history.entries)
        self.preview.toggle()
        self.assertFalse(self.live.isVisible())

    def test_header_icon_preview_cancel_and_live_placement(self):
        def left_header_pixels(panel):
            # The same space holds the coral icon when enabled and the title when hidden.
            image = panel.grab(QRect(13, 5, 25, 23)).toImage()
            colors = [image.pixelColor(x, y) for y in range(image.height()) for x in range(image.width())]
            coral = any(c.red() > 180 and c.red() > c.green() + 60 for c in colors)
            title = any(min(c.red(), c.green(), c.blue()) > 175 for c in colors)
            return coral, title

        checkbox = self.dialog.header_icon_box
        self.assertEqual(checkbox.text(), 'Lynx Icon')
        self.assertTrue(checkbox.isChecked())
        self.assertEqual(left_header_pixels(self.live), (True, False))
        self.dialog.preview_button.click()
        self.assertEqual(left_header_pixels(self.preview.sample), (True, False))
        checkbox.click()
        self.assertEqual(left_header_pixels(self.preview.sample), (False, True))
        chosen = self.dialog.preferences()
        self.assertFalse(chosen.show_header_icon)
        self.dialog.reject()
        self.assertEqual(left_header_pixels(self.live), (True, False))
        self.live.apply_preferences(replace(self.live.preferences, show_header_icon=chosen.show_header_icon))
        self.assertEqual(left_header_pixels(self.live), (False, True))

    def test_inbox_acknowledges_selection_and_keeps_filters(self):
        self.live.add_activity('Twitch', 'Bits', 'First cheer')
        self.live.add_activity('Twitch', 'Gift subs', 'Second gift')
        self.live.add_activity('Twitch', 'Follow', 'New follow')
        inbox = ActivityInbox(self.live)
        try:
            self.assertEqual(inbox.list.count(), 2)
            inbox.list.setCurrentRow(1)
            key = inbox.list.currentItem().data(Qt.ItemDataRole.UserRole)
            self.live.add_activity('Twitch', 'Subscription', 'Third sub')
            inbox.refresh()
            self.assertEqual(inbox.list.currentItem().data(Qt.ItemDataRole.UserRole), key)
            inbox.ack.click()
            self.assertEqual([r.summary for r in self.live.activities.pinned()], ['Third sub', 'Second gift'])
            self.live.apply_preferences(replace(self.live.preferences, activity_types=frozenset({'bits'})))
            inbox.refresh()
            self.assertFalse(inbox.ack.isEnabled())
            inbox.kind.setCurrentIndex(1)
            self.assertEqual(inbox.list.count(), 1)
            self.assertIn('First cheer', inbox.list.item(0).text())
            self.assertFalse(inbox.ack.isEnabled())
        finally:
            inbox.deleteLater()

    def test_ingame_only_expands_for_new_enabled_events_and_collects_everything(self):
        panel = self.live
        modes = QSignalSpy(panel.mode_changed)
        panel.add_message('Twitch', 'A', '@real_channel before the match')
        panel.add_activity('Twitch', 'Gift subs', 'An earlier gift')
        panel.toggle_match_mode()
        compact = panel.size()
        self.assertEqual((compact.height(), panel.rows, panel.activity_rows), (34, [], []))
        panel.grab()
        panel.add_message('Twitch', 'B', 'ordinary chat')
        panel.add_activity('Twitch', 'Follow', 'B followed')
        self.assertEqual(panel.size(), compact)
        self.assertEqual(len(panel.history.entries), 2)
        self.assertEqual(len(panel.activities.recent()), 1)
        panel.add_message('Twitch', 'C', '@real_channel look here', 'important')
        self.assertEqual([r[1] for r in panel.rows], ['C'])
        self.assertFalse(panel.activity_rows)
        panel.add_message('Twitch', 'D', 'another message')
        self.assertEqual([r[1] for r in panel.rows], ['C'])
        self.assertGreater(panel.height(), compact.height())
        panel.grab()
        panel.history.moderate('Twitch', 'message', 'important')
        self.assertEqual(panel.size(), compact)
        self.assertEqual(len(panel.history.entries), 3)

        panel.notice_timer.setInterval(30)
        timer = QSignalSpy(panel.notice_timer.timeout)
        panel.add_activity('Twitch', 'Subscription', 'E subscribed')
        self.assertEqual([r[1] for r in panel.activity_rows], ['Subscription'])
        self.assertFalse(panel.rows)
        panel.grab()
        self.assertTrue(timer.wait(1000))
        self.assertEqual(panel.size(), compact)
        panel.toggle_match_mode()
        self.assertEqual([list(record) for record in modes], [[True], [False]])
        self.assertEqual([r.username for r in panel.history.entries], ['A', 'B', 'D'])
        self.assertEqual(panel.rows[-1][1], 'D')
        self.assertEqual(len(panel.activities.pinned()), 2)

    def test_ingame_filters_account_changes_and_acknowledgement(self):
        panel = self.live
        panel.apply_preferences(replace(panel.preferences, match_mentions=False,
                                        match_activity_types=frozenset({'bits'})))
        panel.toggle_match_mode()
        panel.add_message('Twitch', 'A', '@real_channel quiet')
        panel.add_activity('Twitch', 'Gift subs', 'B gifted a sub')
        self.assertIsNone(panel.match_notice)
        panel.add_activity('Twitch', 'Bits', 'C cheered')
        panel.acknowledge(panel.match_notice.id)
        self.assertIsNone(panel.match_notice)
        panel.add_activity('Twitch', 'Bits', 'D cheered')
        panel.apply_preferences(replace(panel.preferences, show_activity=False))
        self.assertIsNone(panel.match_notice)
        panel.add_activity('Twitch', 'Bits', 'E cheered')
        self.assertIsNone(panel.match_notice)
        self.assertEqual(len(panel.activities.pinned()), 3)
        panel.apply_preferences(replace(panel.preferences, match_mentions=True))
        panel.add_message('Twitch', 'F', '@real_channel before a channel change')
        self.assertEqual(panel.match_notice.username, 'F')
        panel.apply_preferences(replace(panel.preferences, twitch_channel='other'))
        self.assertIsNone(panel.match_notice)
        self.assertFalse(panel.history.entries)

    def test_ingame_preview_tracks_live_mode_with_its_own_events(self):
        self.live.toggle_match_mode()
        self.live.show()
        self.dialog.preview_button.click()
        self.assertTrue(self.preview.sample.match_mode)
        self.assertEqual(self.preview.sample.height(), 34)
        self.live.add_message('Twitch', 'viewer', '@real_channel while previewing')
        self.assertFalse(self.preview.sample.rows)
        self.live.toggle_match_mode()
        self.assertFalse(self.preview.sample.match_mode)
        self.assertGreater(len(self.preview.sample.rows), 0)
        self.dialog.reject()
        self.assertEqual([row.username for row in self.live.history.entries], ['viewer'])

    def test_settings_gear_stays_clickable_on_compact_header(self):
        panel = self.live
        with patch.object(overlay, 'configure_native_window', return_value=True):
            gear = overlay.SettingsGear(panel)
        try:
            panel.show()
            panel.toggle_match_mode()
            self.app.processEvents()
            self.assertTrue(gear.isVisible())
            self.assertFalse(gear.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
            self.assertEqual(gear.pos(), panel.mapToGlobal(QPoint(panel.width() - gear.width() - 8, 3)))
            self.assertTrue(panel.geometry().contains(gear.geometry()))
            clicks = QSignalSpy(gear.clicked)
            gear.click()
            self.assertEqual(len(clicks), 1)
        finally:
            gear.close()
            gear.deleteLater()

    def test_marker_feedback_uses_the_existing_header_then_restores_it(self):
        panel = self.live
        panel.toggle_match_mode()
        size = panel.size()
        before = panel.grab().toImage()
        panel.show_marker_status('Clip marked')
        shown = panel.grab().toImage()
        self.assertNotEqual(before, shown)
        self.assertEqual(panel.size(), size)
        self.assertEqual(before.copy(157, 0, 88, 34), shown.copy(157, 0, 88, 34))
        success_ms = panel.marker_status_timer.interval()
        panel.show_marker_status('Sync recording clock')
        self.assertGreater(panel.marker_status_timer.interval(), success_ms)
        timer = QSignalSpy(panel.marker_status_timer.timeout)
        panel.marker_status_timer.start(30)
        self.assertTrue(timer.wait(1000))
        self.assertEqual(panel.grab().toImage(), before)

if __name__ == '__main__':
    unittest.main()
