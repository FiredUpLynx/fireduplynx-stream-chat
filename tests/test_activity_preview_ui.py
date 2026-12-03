import importlib.machinery
import importlib.util
import os
import unittest
from dataclasses import replace
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt6.QtCore import QRect, Qt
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


if __name__ == '__main__':
    unittest.main()
