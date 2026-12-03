import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from activity_panel import ACTIVITY_FILTERS, PINNABLE, ActivityFeed
from chat_feeds import bind_tiktok_activity, DisconnectEvent, LikeEvent
from stream_session import StreamSession
from viewer_counts import ViewerSnapshot, format_count, format_viewer_snapshot, merge_viewer_snapshot, poll_count


class ActivityTests(unittest.TestCase):
    def test_busy_feed_keeps_pins_until_acknowledged(self):
        feed = ActivityFeed(recent_limit=2)
        gift = feed.add('TikTok', 'Gift', 'Ari sent a rose')
        sub = feed.add('Twitch', 'Gift subs', 'Max gifted five subs')
        for _ in range(5):
            feed.add('TikTok', 'Likes', '40 likes')
        self.assertEqual(feed.pinned(), [sub, gift])
        self.assertEqual(feed.pinned({'gift'}), [gift])
        self.assertEqual([row.category for row in feed.recent()], ['likes', 'likes'])
        self.assertTrue(feed.acknowledge(gift.id))
        self.assertFalse(feed.acknowledge(gift.id))
        self.assertEqual(feed.pinned(), [sub])
        self.assertFalse(feed.recent({'gifted_sub'}))

    def test_filter_categories_and_pin_settings_are_independent(self):
        feed = ActivityFeed()
        follow = feed.add('Twitch', 'Follow', 'Ari followed')
        tip = feed.add('Streamlabs', 'Tip', 'Ari tipped', pin_types=())
        bits = feed.add('Twitch', 'Bits', 'Max cheered')
        self.assertEqual(feed.pinned({'follow', 'tip'}), [])
        self.assertEqual(feed.pinned({'bits'}), [bits])
        self.assertEqual(feed.recent({'follow', 'bits'}), [follow])
        self.assertEqual(feed.recent({'tip'}), [tip])
        feed.set_pin_types(PINNABLE - {'bits'})
        self.assertEqual(feed.pinned(), [])
        self.assertEqual(feed.recent({'bits'}), [bits])

    def test_channel_switch_purges_old_history_and_pending_pins(self):
        feed = ActivityFeed()
        feed.add('TikTok', 'Gift', 'Old gift')
        feed.add('TikTok', 'Share', 'Old share')
        gift = feed.add('Twitch', 'Gift sub', 'Current sub')
        follow = feed.add('Twitch', 'Follow', 'Current follow')
        feed.retain({'Twitch'})
        self.assertEqual(feed.pinned(), [gift])
        self.assertEqual(feed.recent(), [follow])

    def test_each_feed_event_can_be_filtered(self):
        feed = ActivityFeed()
        kinds = ('Gift', 'Gift subs', 'Subscription', 'Bits', 'Tip', 'Follow', 'Share', 'Likes', 'Raid', 'Other')
        for kind in kinds:
            feed.add('Twitch', kind, kind, pin_types=())
        for category in ACTIVITY_FILTERS:
            self.assertEqual([r.category for r in feed.recent({category})], [category])
        self.assertEqual(feed.add('Twitch', 'Gift', '   '), None)


class ViewerTests(unittest.IsolatedAsyncioTestCase):
    async def test_likes_reach_the_active_recap_before_the_display_batch(self):
        handlers, displayed = {}, []
        def on(kind):
            return lambda handle: handlers.setdefault(kind, handle)
        client = SimpleNamespace(on=on)
        with TemporaryDirectory() as temp:
            session = StreamSession(Path(temp) / 'test.db')
            try:
                session.configure(tiktok='lynx')
                bind_tiktok_activity(client, 'lynx', lambda *row: displayed.append(row), session.record_activity)
                first = session.start_session()
                likes = SimpleNamespace(count=42, common=SimpleNamespace(msg_id=94),
                                        user=SimpleNamespace(nickname='Ari'))
                handlers[LikeEvent](likes)
                handlers[LikeEvent](likes)
                self.assertFalse(displayed)
                self.assertEqual([(r['actor'], r['units']) for r in session.recap(first)], [('Ari', 42)])
                session.end_session()
                second = session.start_session()
                handlers[LikeEvent](SimpleNamespace(count=3, common=SimpleNamespace(msg_id=95), user=None))
                handlers[DisconnectEvent](None)
                self.assertEqual([(r['actor'], r['units']) for r in session.recap(second)], [('', 3)])
                self.assertEqual([(r['actor'], r['units']) for r in session.recap(first)], [('Ari', 42)])
                self.assertEqual([(platform, kind, value.quantity) for platform, kind, value in displayed],
                                 [('TikTok', 'Likes', 45)])
            finally:
                session.close()

    def test_age_and_first_miss(self):
        first = merge_viewer_snapshot(None, '—', now=5)
        self.assertEqual(format_viewer_snapshot(first, now=10), ('—', True))
        previous = merge_viewer_snapshot(first, '12', now=20)
        self.assertEqual(format_viewer_snapshot(previous, now=40), ('12', False))
        stale = merge_viewer_snapshot(previous, ViewerSnapshot(), now=140)
        self.assertEqual(format_viewer_snapshot(stale, now=145), ('12 · 2m ago', True))
        self.assertEqual(format_viewer_snapshot(previous, now=7200), ('12 · 1h ago', True))
        self.assertEqual(format_count(0), '0')
        self.assertEqual(format_count(None), '—')

    async def test_poll_sequence_without_network(self):
        fetch = AsyncMock(side_effect=['12', OSError('offline'), '—', '0', 'Offline'])
        reports = []

        async def sleep(_delay):
            if len(reports) == 5:
                raise asyncio.CancelledError()

        with patch('viewer_counts.asyncio.sleep', sleep):
            with self.assertRaises(asyncio.CancelledError):
                await poll_count('Twitch', fetch, None, 'test', lambda _, value: reports.append(value))
        self.assertEqual([r.value for r in reports], ['12', '12', '12', '0', 'Offline'])
        self.assertEqual([r.stale for r in reports], [False, True, True, False, False])
        self.assertEqual(len({r.updated_at for r in reports[:3]}), 1)


if __name__ == '__main__':
    unittest.main()
