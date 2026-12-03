import asyncio
from collections import deque
from dataclasses import replace
import json
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qs

import httpx

from chat_feeds import read_twitch
import twitch_activity as tw


ACCOUNT = tw.Account('exampleclient', 'streamer', '123', 'example-access', 'example-refresh')
IDENTITY = {'client_id': ACCOUNT.client_id, 'login': ACCOUNT.login, 'user_id': ACCOUNT.user_id,
            'scopes': list(tw.SCOPES)}


class MemoryStore:
    def __init__(self, account=None):
        self.account = account

    def load(self):
        return self.account

    def save(self, account):
        self.account = account

    def delete(self):
        self.account = None


def fixture_notification(topic, event, message_id='event-1'):
    key = 'to_broadcaster_user_id' if topic == 'channel.raid' else 'broadcaster_user_id'
    return {'metadata': {'message_type': 'notification', 'message_id': message_id},
            'payload': {'subscription': {'type': topic, 'condition': {key: ACCOUNT.user_id}},
                        'event': {key: ACCOUNT.user_id, **event}}}


class EventTests(TestCase):
    def test_maps_only_target_channel_and_deduplicates_delivery(self):
        seen, published = deque(maxlen=10), []
        def publish(*args):
            published.append(args)
        raid = fixture_notification('channel.raid', {'from_broadcaster_user_name': 'Ally', 'viewers': 11})
        tw.receive_event(raid, ACCOUNT, seen, publish)
        tw.receive_event(raid, ACCOUNT, seen, publish)
        raid['payload']['event']['to_broadcaster_user_id'] = '444'
        raid['metadata']['message_id'] = 'other'
        tw.receive_event(raid, ACCOUNT, seen, publish)
        self.assertEqual(published, [('Twitch', 'Raid', 'Ally raided with 11 viewers')])

    def test_anonymous_and_gifted_subscription_semantics(self):
        self.assertEqual(tw.event_row('channel.subscription.gift', {'is_anonymous': True, 'total': 9}),
                         ('Gift subs', 'Anonymous gifted 9 subs'))
        self.assertIsNone(tw.event_row('channel.subscribe', {'is_gift': True}))
        self.assertEqual(tw.event_row('channel.cheer', {'is_anonymous': True, 'bits': 30}),
                         ('Bits', 'Anonymous cheered 30 Bits'))
        self.assertEqual(tw.event_row('channel.subscription.message', {'user_name': 'Lynx', 'cumulative_months': 6}),
                         ('Subscription', 'Lynx resubscribed (6 months)'))

    def test_streamlabs_fallback_tracks_each_topic_and_preserves_distinct_events(self):
        output = Mock()
        router = tw.ActivityRouter(output)
        router.set_topics({'channel.follow'})
        router.local('Twitch', 'Follow', 'Lynx followed')
        router.direct('Twitch', 'Follow', 'Lynx followed')
        router.local('Streamlabs', 'Tip', 'Kit tipped $5')
        router.local('Twitch', 'Bits', 'Kit cheered 10 Bits')
        router.set_topics(set())
        router.local('Twitch', 'Follow', 'Lynx followed')
        router.local('Twitch', 'Follow', 'New followed')
        router.local('Twitch', 'Bits', 'Kit cheered 10 Bits')
        self.assertEqual([call.args[1] for call in output.call_args_list], ['Follow', 'Tip', 'Bits', 'Follow', 'Bits'])


class ProtocolTests(IsolatedAsyncioTestCase):
    async def test_cancel_before_sign_in_starts_allows_retry(self):
        from chat_runtime import FeedRunner
        class Worker:
            _start_auth = FeedRunner._start_auth
            _auth_done = FeedRunner._auth_done
            _cancel_sign_in = FeedRunner._cancel_sign_in
        worker = Worker()
        worker.auth_task = None
        worker.auth_event = Mock()
        worker._auth = AsyncMock()
        worker._start_auth('sign_in', 'example', 'example')
        worker._cancel_sign_in()
        await asyncio.gather(worker.auth_task, return_exceptions=True)
        worker.auth_event.emit.assert_called_once_with('cancelled', '')
        worker._start_auth('sign_in', 'example', 'example')
        await worker.auth_task
        self.assertEqual(worker._auth.await_count, 1)

    async def test_disconnect_during_refresh_cannot_restore_stale_tokens(self):
        store = MemoryStore(ACCOUNT)
        def handle(request):
            if request.url.path.endswith('/token'):
                store.delete()
                return httpx.Response(200, json={'access_token': 'new-access', 'refresh_token': 'new-refresh'})
            return httpx.Response(401)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as web:
            with self.assertRaises(tw.AccountError):
                await tw.valid_account(web, store, ACCOUNT, ACCOUNT.login)
        self.assertIsNone(store.load())

    async def test_public_device_flow_pending_then_approval(self):
        grant_calls = []
        store = MemoryStore()
        codes = []
        def handle(request):
            grant_calls.append(request.url.path)
            fields = parse_qs(request.content.decode())
            self.assertNotIn('client_secret', fields)
            if request.url.path.endswith('/device'):
                self.assertEqual(set(fields['scopes'][0].split()), set(tw.SCOPES))
                return httpx.Response(200, json={'device_code': 'device', 'user_code': 'ABC',
                                      'verification_uri': 'https://www.twitch.tv/activate',
                                      'interval': 1, 'expires_in': 60})
            if request.url.path.endswith('/token'):
                if grant_calls.count('/oauth2/token') == 1:
                    return httpx.Response(400, json={'message': 'authorization_pending'})
                return httpx.Response(200, json={'access_token': ACCOUNT.access, 'refresh_token': ACCOUNT.refresh})
            return httpx.Response(200, json=IDENTITY)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as web:
            with patch('twitch_activity.asyncio.sleep', new_callable=AsyncMock):
                login = await tw.sign_in(web, store, ACCOUNT.client_id, '@StReAmEr', codes.append)
        self.assertEqual(store.account, ACCOUNT)
        self.assertEqual(login, 'streamer')
        self.assertEqual(codes, [{'code': 'ABC', 'url': 'https://www.twitch.tv/activate'}])

    async def test_identity_and_read_scope_binding(self):
        for identity in (dict(IDENTITY, user_id='222'), dict(IDENTITY, scopes=['bits:read']),
                         dict(IDENTITY, client_id='bad'), dict(IDENTITY, login='other')):
            with self.subTest(identity=identity), self.assertRaises(tw.AccountError):
                tw.check_identity(identity, ACCOUNT, ACCOUNT.login)

    async def test_refresh_rotates_both_tokens_and_validates_again(self):
        store = MemoryStore(ACCOUNT)
        def handle(request):
            if request.url.path.endswith('/token'):
                self.assertEqual(parse_qs(request.content.decode())['refresh_token'], [ACCOUNT.refresh])
                return httpx.Response(200, json={'access_token': 'new-access', 'refresh_token': 'new-refresh'})
            if request.headers['Authorization'] == 'OAuth ' + ACCOUNT.access:
                return httpx.Response(401)
            return httpx.Response(200, json=IDENTITY)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as web:
            result = await tw.valid_account(web, store, ACCOUNT, ACCOUNT.login)
        self.assertEqual(result, replace(ACCOUNT, access='new-access', refresh='new-refresh'))
        self.assertEqual(store.load(), result)

    async def test_eventsub_protocol_reconnect_inherits_subscriptions(self):
        calls = []
        def handle(request):
            if request.url.path.endswith('/validate'):
                return httpx.Response(200, json=IDENTITY)
            data = json.loads(request.content)
            calls.append(data)
            return httpx.Response(403 if data['type'] == 'channel.cheer' else 202)
        event = fixture_notification('channel.follow', {'user_name': 'A'})
        def socket(messages):
            fake = AsyncMock()
            fake.recv.side_effect = [*(json.dumps(message) for message in messages), TimeoutError()]
            return fake
        old = socket([{'metadata': {'message_type': 'session_reconnect'},
                       'payload': {'session': {'reconnect_url': 'wss://eventsub.wss.twitch.tv/reconnect'}}}, event])
        new = socket([event, {'metadata': {'message_type': 'revocation'},
                             'payload': {'subscription': {'status': 'authorization_revoked'}}}])
        opened = AsyncMock(side_effect=[(old, {'id': 'first'}), (new, {'id': 'second'})])
        output, ready, status = Mock(), Mock(), Mock()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as web:
            with patch('twitch_activity.open_session', opened), self.assertRaises(tw.AccountError):
                await tw.event_session(web, ACCOUNT, ACCOUNT.login, MemoryStore(ACCOUNT),
                                       deque(maxlen=20), output, status, ready)
        self.assertEqual(len(calls), len(tw.EVENTS))
        self.assertTrue(all(req['transport']['session_id'] == 'first' for req in calls))
        self.assertEqual(next(req for req in calls if req['type'] == 'channel.follow')['version'], '2')
        self.assertEqual(next(req for req in calls if req['type'] == 'channel.raid')['condition'],
                         {'to_broadcaster_user_id': ACCOUNT.user_id})
        ready.assert_called_once_with(set(tw.EVENTS) - {'channel.cheer'})
        old.close.assert_awaited_once()
        new.close.assert_awaited_once()
        output.assert_called_once_with('Twitch', 'Follow', 'A followed')

    async def test_twitch_moderation_on_matching_room_only(self):
        reader = asyncio.StreamReader()
        for line in ('@id=msg;user-id=u;display-name=Viewer :viewer!foo PRIVMSG #streamer :hello',
                     '@target-msg-id=msg :tmi.twitch.tv CLEARMSG #elsewhere :ignore',
                     '@target-msg-id=msg :tmi.twitch.tv CLEARMSG #streamer :hello',
                     '@target-user-id=u :tmi.twitch.tv CLEARCHAT #streamer :viewer',
                     ':tmi.twitch.tv CLEARCHAT #streamer', ':tmi.twitch.tv RECONNECT'):
            reader.feed_data((line + '\r\n').encode())
        reader.feed_eof()
        writer = Mock()
        writer.drain = AsyncMock()
        writer.wait_closed = AsyncMock()
        message, moderate = Mock(), Mock()
        with patch('chat_feeds.asyncio.open_connection', AsyncMock(return_value=(reader, writer))):
            await read_twitch('streamer', Mock(), message, moderate)
        message.assert_called_once_with('Twitch', 'Viewer', 'hello', 'msg', 'u')
        self.assertEqual([call.args for call in moderate.call_args_list], [
            ('Twitch', 'message', 'msg'), ('Twitch', 'user', 'u'), ('Twitch', 'clear', '')])
