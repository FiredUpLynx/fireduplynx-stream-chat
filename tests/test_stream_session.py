import csv
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from activity_details import ActivityText
from chat_feeds import bind_tiktok_activity, GiftEvent
from stream_session import StreamSession, timecode
from streamlabs_events import activity_row, RecentActivity
from twitch_activity import ActivityRouter, event_row


class SessionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'private' / 'sessions.db'
        self.now = 10000
        self.session = self.open()

    def open(self):
        store = StreamSession(self.path, clock=lambda: self.now)
        self.addCleanup(store.close)
        store.configure(twitch='@Lynx', tiktok='LynxTV')
        return store

    def test_opt_in_recording_clock_sync_snapshot_and_recovery(self):
        s = self.session
        s.record_activity('Twitch', *event_row('channel.follow', {'user_name': 'Viewer'}))
        self.assertFalse(s.mark_clip())
        self.assertFalse(self.path.exists())
        session_id = s.start_session()
        self.assertFalse(s.mark_clip())
        s.sync_clock(3659)
        self.now += 2
        self.assertTrue(s.mark_clip())
        self.assertEqual(timecode(s.markers(session_id)[0]['seconds']), '01:01:01')
        s.close()
        s = self.open()
        self.assertEqual(s.active_id, session_id)
        s.sync_clock(12)
        self.now += 4
        self.assertTrue(s.mark_clip('=SUM(5)'))
        marks = s.markers(session_id)
        self.assertEqual([m['seconds'] for m in marks], [3661, 16])
        self.assertTrue(s.rename_marker(marks[0]['id'], 'Final squad, "clutch"'))
        destination = self.path.parent / 'clips.csv'
        s.export_markers(session_id, destination)
        with destination.open(encoding='utf-8-sig', newline='') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r['Label'] for r in rows], ['Final squad, "clutch"', "'=SUM(5)"])
        self.assertEqual([r['Recording time'] for r in rows], ['01:01:01', '00:00:16'])
        self.assertTrue(s.end_session())
        self.assertFalse(s.mark_clip())
        self.assertNotEqual(s.start_session(), session_id)
        self.assertEqual(len(s.markers(session_id)), 2)

    def test_observed_quantities_streak_replays_and_channels(self):
        s = self.session
        first = s.start_session()
        # Run actual source mappers and the private feed router, as in the app.
        router = ActivityRouter(s.record_activity)
        router.set_topics({'channel.follow'})
        router.direct('Twitch', *event_row('channel.follow', {'user_name': 'A followed B'}))
        router.local(*activity_row({'platform': 'twitch', 'type': 'follow', 'name': 'A followed B'}))
        router.direct('Twitch', *event_row('channel.subscription.gift', {'is_anonymous': True, 'total': 5}))
        router.direct('Twitch', *event_row('channel.subscription.message', {'user_name': 'X', 'cumulative_months': 12}))
        bits = event_row('channel.cheer', {'user_name': '+A', 'bits': 75})
        bits[1].event_id = 'EventSub:1'
        router.direct('Twitch', *bits)
        # Unknown quantities stay unknown.
        router.local(*activity_row({'platform': 'twitch', 'type': 'bits', 'name': 'X'}))
        handlers = {}
        def on(kind):
            return lambda handler: handlers.setdefault(kind, handler)
        bind_tiktok_activity(SimpleNamespace(on=on), 'lynxtv', s.record_activity)
        gift = SimpleNamespace(to_user=SimpleNamespace(display_id='lynxtv'),
                               user=SimpleNamespace(nickname='X sent Y'),
                               common=SimpleNamespace(msg_id=99), gift=SimpleNamespace(name='Rose ×2'),
                               repeat_count=4, order_id='order-1', streaking=True)
        handlers[GiftEvent](gift)
        gift.streaking = False
        handlers[GiftEvent](gift)
        handlers[GiftEvent](gift)
        s.close()
        s = self.open()
        s.record_activity('Twitch', *bits)
        observed = {(r['platform'], r['category'], r['actor'], r['detail']): (r['units'], r['unknown'])
                    for r in s.recap(first)}
        self.assertEqual(observed, {
            ('Twitch', 'Follows', 'A followed B', ''): (1, 0),
            ('Twitch', 'Gift subs', 'Anonymous', ''): (5, 0),
            ('Twitch', 'Subscriptions', 'X', ''): (1, 0),
            ('Twitch', 'Bits', '+A', ''): (75, 0),
            ('Twitch', 'Bits', 'X', ''): (0, 1),
            ('TikTok', 'Gifts', 'X sent Y', 'Rose ×2'): (4, 0),
        })
        dest = self.path.parent / 'recap.csv'
        s.export_recap(first, dest)
        with dest.open(encoding='utf-8-sig', newline='') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual({r['Channel'] for r in rows}, {'lynx', 'lynxtv'})
        self.assertIn("'+A", [r['Viewer'] for r in rows])
        s.configure(twitch='Another')
        self.assertIsNone(s.active_id)
        self.assertEqual(s.list_sessions()[0]['ended'], self.now)
        second = s.start_session()
        s.record_activity('TikTok', 'Gift', ActivityText('ignored', 'X', 5))
        self.assertFalse(s.recap(second))
        self.assertTrue(s.delete_session(first))
        self.assertFalse(s.recap(first))
        self.assertEqual(s.active_id, second)
        self.assertTrue(s.delete_session(second))
        self.assertIsNone(s.active_id)

    def test_failed_storage_reports_error_and_preserves_active_id(self):
        self.path.parent.mkdir()
        self.path.write_bytes(b'this is not sqlite')
        errors = []
        self.session.error.connect(errors.append)
        self.assertIsNone(self.session.start_session())
        self.assertTrue(errors)
        self.assertEqual(self.path.read_bytes(), b'this is not sqlite')

    def test_delayed_streamlabs_activity_respects_source_time_after_rollover(self):
        s = self.session
        first = s.start_session()
        local = RecentActivity()
        local.started = self.now - 50
        local.update([], s.record_activity)
        self.now += 10
        s.end_session()
        second = s.start_session()
        event = {'platform': 'twitch', 'type': 'follow', 'name': 'Viewer', '_id': '1', 'created_at': self.now - 5}
        local.update([event], s.record_activity)
        self.assertFalse(s.recap(first))
        self.assertFalse(s.recap(second))
        local.update([{**event, '_id': '2', 'created_at': self.now + 1}], s.record_activity)
        self.assertEqual(s.recap(second)[0]['units'], 1)

    def test_streamlabs_community_and_recipient_reports_preserve_standalone_gifts(self):
        s = self.session
        def send(subtype, who, qty=1, group=''):
            row = {'platform': 'twitch', 'type': 'subscription', 'sub_type': subtype, 'amount': qty,
                   'name': who, 'gifter': 'Ari', 'created_at': self.now, 'community_gift_id': group}
            s.record_activity(*activity_row(row))
        for reverse in (False, True):
            with self.subTest(recipients_first=reverse):
                session_id = s.start_session()
                if not reverse:
                    send('submysterygift', 'Ari', 2)
                send('subgift', 'Ray')
                send('subgift', 'Kit')
                if reverse:
                    send('submysterygift', 'Ari', 2)
                send('subgift', 'Sunny')
                self.now += 10
                send('submysterygift', 'Ari', 4, 'group-A')
                self.now += 20
                send('subgift', 'Owl', group='group-A')
                send('subgift', 'Pine', group='group-B')
                by_detail = {r['detail']: r['units'] for r in s.recap(session_id)}
                self.assertEqual(sum(by_detail.values()), 8)
                self.assertEqual(by_detail, {'Community gifts without named recipients': 3, 'To Ray': 1,
                    'To Kit': 1, 'To Sunny': 1, 'To Owl': 1, 'To Pine': 1})
                s.end_session()

    def test_session_dialog_normal_controls(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PyQt6.QtWidgets import QApplication
        from session_dialog import SessionDialog
        app = QApplication.instance() or QApplication([])
        dialog = SessionDialog(self.session)
        dialog.open_tools()
        dialog.start.click()
        self.assertTrue(dialog.sync.isEnabled())
        self.assertFalse(dialog.mark.isEnabled())
        with patch('session_dialog.QInputDialog.getText', return_value=('01:02:03', True)):
            dialog.sync.click()
        dialog.mark.click()
        dialog.refresh()
        self.assertEqual(dialog.marker_list.count(), 1)
        self.assertIn('01:02:03', dialog.marker_list.item(0).text())
        dialog.marker_list.setCurrentRow(0)
        with patch('session_dialog.QInputDialog.getText', return_value=('Squad wipe', True)):
            dialog.rename.click()
        self.assertIn('Squad wipe', dialog.marker_list.item(0).text())
        self.session.record_activity('Twitch', *event_row('channel.cheer', {'user_name': 'Lynx', 'bits': 25}))
        self.session.record_activity('Twitch', *event_row('channel.cheer', {'user_name': 'Ari', 'bits': 60}))
        dialog.end.click()
        self.assertEqual(dialog.tabs.tabText(dialog.tabs.currentIndex()), 'Stream recap')
        self.assertFalse(dialog.mark.isEnabled())
        tree = dialog.tree.topLevelItem(0)
        self.assertEqual((tree.text(0), tree.text(1), tree.childCount()), ('Twitch · Bits', '85', 2))
        dialog.close()
        app.processEvents()

    def test_busy_recap_updates_in_place_and_skips_hidden_tabs(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PyQt6.QtWidgets import QApplication
        from session_dialog import SessionDialog
        app = QApplication.instance() or QApplication([])
        dialog = SessionDialog(self.session)
        self.session.start_session()
        dialog.open_tools()
        bits = event_row('channel.cheer', {'user_name': 'Lynx', 'bits': 10})
        self.session.record_activity('Twitch', *bits)
        self.assertEqual(dialog.tree.topLevelItemCount(), 0)
        dialog.tabs.setCurrentIndex(1)
        group = dialog.tree.topLevelItem(0)
        group.setExpanded(True)
        with patch.object(self.session, 'recap', side_effect=AssertionError('full history queried')), \
             patch.object(self.session, 'markers', side_effect=AssertionError('markers queried')):
            for _ in range(25):
                self.session.record_activity('Twitch', *bits)
            app.processEvents()
            self.assertIs(group, dialog.tree.topLevelItem(0))
            self.assertTrue(group.isExpanded())
            self.assertEqual(group.text(1), '260')
            self.assertEqual(group.child(0).text(1), '260')
            dialog.close()
            self.session.record_activity('Twitch', *bits)
            self.assertEqual(group.text(1), '260')
        dialog.open_tools()
        self.assertEqual(dialog.tree.topLevelItem(0).text(1), '270')
        dialog.close()


if __name__ == '__main__':
    unittest.main()
