"""Optional broadcaster-authorized activity. Secrets belong to Windows Credential Manager."""

import asyncio
from collections import deque
import ctypes
from ctypes import wintypes as wt
from dataclasses import asdict, dataclass, replace
import json
import re
import time
from urllib.parse import urlsplit

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from activity_details import ActivityText

OAUTH = 'https://id.twitch.tv/oauth2'
EVENTSUB = 'https://api.twitch.tv/helix/eventsub/subscriptions'
SOCKET = 'wss://eventsub.wss.twitch.tv/ws'
SCOPES = ('moderator:read:followers', 'channel:read:subscriptions', 'bits:read')
EVENTS = {
    'channel.follow': 'follows', 'channel.subscribe': 'subscriptions',
    'channel.subscription.gift': 'gift subs', 'channel.subscription.message': 'resubs',
    'channel.cheer': 'Bits', 'channel.raid': 'raids',
}


class AccountError(Exception):
    """Message safe to display. Never attach raw token responses."""


@dataclass(frozen=True, repr=False)
class Account:
    client_id: str
    login: str
    user_id: str
    access: str
    refresh: str


class Credential(ctypes.Structure):
    _fields_ = [('Flags', wt.DWORD), ('Type', wt.DWORD), ('TargetName', wt.LPWSTR),
                ('Comment', wt.LPWSTR), ('LastWritten', wt.FILETIME),
                ('CredentialBlobSize', wt.DWORD), ('CredentialBlob', ctypes.c_void_p),
                ('Persist', wt.DWORD), ('AttributeCount', wt.DWORD),
                ('Attributes', ctypes.c_void_p), ('TargetAlias', wt.LPWSTR),
                ('UserName', wt.LPWSTR)]


class WindowsAccountStore:
    """CRED_TYPE_GENERIC with local-machine persistence for the current Windows user."""

    def __init__(self, target='FiredUpLynx Stream Chat/Twitch broadcaster'):
        self.target = target
        dll = self.api = ctypes.WinDLL('Advapi32', use_last_error=True)
        dll.CredReadW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD,
                                  ctypes.POINTER(ctypes.POINTER(Credential))]
        dll.CredWriteW.argtypes = [ctypes.POINTER(Credential), wt.DWORD]
        dll.CredDeleteW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD]
        dll.CredFree.argtypes = [ctypes.c_void_p]
        dll.CredFree.restype = None

    def load(self):
        ptr = ctypes.POINTER(Credential)()
        if not self.api.CredReadW(self.target, 1, 0, ctypes.byref(ptr)):
            if ctypes.get_last_error() == 1168:  # ERROR_NOT_FOUND
                return None
            raise AccountError('Windows Credential Manager could not read the Twitch sign-in.')
        try:
            item = ptr.contents
            raw = ctypes.string_at(item.CredentialBlob, item.CredentialBlobSize)
            data = json.loads(raw.decode('utf-8'))
            account = Account(**data)
            if not all(isinstance(value, str) and value for value in asdict(account).values()):
                raise ValueError('Invalid credential')
            return account
        except (ValueError, TypeError):
            raise AccountError('Saved Twitch sign-in is unreadable. Disconnect it and sign in again.') from None
        finally:
            self.api.CredFree(ptr)

    def save(self, account):
        raw = json.dumps(asdict(account)).encode('utf-8')
        buffer = ctypes.create_string_buffer(raw)
        cred = Credential(Type=1, TargetName=self.target, Persist=2, UserName=account.login,
                          CredentialBlobSize=len(raw), CredentialBlob=ctypes.addressof(buffer))
        if not self.api.CredWriteW(ctypes.byref(cred), 0):
            raise AccountError('Windows Credential Manager could not save the Twitch sign-in.')

    def delete(self):
        if not self.api.CredDeleteW(self.target, 1, 0) and ctypes.get_last_error() != 1168:
            raise AccountError('Windows Credential Manager could not remove the Twitch sign-in.')


def connected_account():
    try:
        account = WindowsAccountStore().load()
        return account.login if account else ''
    except AccountError:
        return ''


def check_identity(data, account, expected_login):
    if data.get('client_id') != account.client_id or (
            account.user_id and account.user_id != data.get('user_id')):
        raise AccountError('Twitch returned a different account or application. Sign in again.')
    login = str(data.get('login') or '').casefold()
    if not login or login != expected_login:
        raise AccountError(f'Sign in with the configured Twitch channel @{expected_login}.')
    if not data.get('user_id') or not set(SCOPES).issubset(data.get('scopes') or []):
        raise AccountError('Twitch did not grant all required read permissions. Sign in again.')
    return replace(account, login=login, user_id=data['user_id'])


async def validate(web, account):
    return await web.get(f'{OAUTH}/validate', headers={'Authorization': 'OAuth ' + account.access})


async def revoke(web, account):
    response = await web.post(f'{OAUTH}/revoke', data={'client_id': account.client_id, 'token': account.access})
    # An already-revoked token does not need another revocation.
    if response.status_code == 400 and 'invalid token' in response.text.lower():
        return
    response.raise_for_status()


async def sign_in(web, store, client_id, channel, show_code):
    channel = channel.strip().lstrip('@').casefold()
    if not re.fullmatch(r'[a-z0-9_]{1,25}', channel):
        raise AccountError('Enter the Twitch channel you own before signing in.')
    if not re.fullmatch(r'[A-Za-z0-9]{8,128}', client_id):
        raise AccountError('This copy of Stream Chat is missing its Twitch registration. Install the latest release.')
    if store.load():
        raise AccountError('Disconnect the saved Twitch account before signing in again.')
    fields = {'client_id': client_id, 'scopes': ' '.join(SCOPES)}
    response = await web.post(f'{OAUTH}/device', data=fields)
    if response.status_code in (400, 401, 403):
        raise AccountError('Twitch rejected the Stream Chat registration. Check for an app update or report the issue on GitHub.')
    response.raise_for_status()
    device = response.json()
    url = device['verification_uri']
    if urlsplit(url).scheme != 'https' or urlsplit(url).hostname not in ('twitch.tv', 'www.twitch.tv'):
        raise AccountError('Twitch returned an unrecognized approval address.')
    code, interval = device['user_code'], max(1, int(device['interval']))
    deadline = asyncio.get_running_loop().time() + int(device['expires_in'])
    show_code({'code': code, 'url': url})
    while asyncio.get_running_loop().time() + interval < deadline:
        await asyncio.sleep(interval)
        response = await web.post(f'{OAUTH}/token', data={**fields, 'device_code': device['device_code'],
                                  'grant_type': 'urn:ietf:params:oauth:grant-type:device_code'})
        if response.status_code == 200:
            tokens = response.json()
            account = Account(client_id, '', '', tokens['access_token'], tokens['refresh_token'])
            try:
                validation = await validate(web, account)
                validation.raise_for_status()
                account = check_identity(validation.json(), account, channel)
                store.save(account)
            except (Exception, asyncio.CancelledError):
                try:
                    await revoke(web, account)
                except httpx.HTTPError:
                    pass
                raise
            return account.login
        if response.status_code not in (400, 403, 429):
            response.raise_for_status()
        reason = response.json().get('message', '')
        if reason == 'authorization_pending':
            continue
        if reason == 'slow_down' or response.status_code == 429:
            interval += 5
            continue
        raise AccountError('Twitch approval was declined or expired. Start sign-in again.')
    raise AccountError('The Twitch sign-in code expired. Start sign-in again.')


async def valid_account(web, store, account, channel):
    response = await validate(web, account)
    if response.status_code == 401:
        old_refresh = account.refresh
        refresh = await web.post(f'{OAUTH}/token', data={'client_id': account.client_id,
                                 'grant_type': 'refresh_token', 'refresh_token': account.refresh})
        if refresh.status_code in (400, 401, 403):
            raise AccountError('Twitch authorization expired. Disconnect and sign in again.')
        refresh.raise_for_status()
        tokens = refresh.json()
        account = replace(account, access=tokens['access_token'], refresh=tokens['refresh_token'])
        # Public refresh tokens are single use; keep the new pair before further network I/O.
        # A disconnect or account switch may have happened during the refresh.
        current = store.load()
        if not current or (current.user_id, current.client_id, current.refresh) != (
                account.user_id, account.client_id, old_refresh):
            raise AccountError('Twitch account changed.')
        store.save(account)
        response = await validate(web, account)
    response.raise_for_status()
    return check_identity(response.json(), account, channel)


def event_row(event_type, data):
    viewer = ('Anonymous' if data.get('is_anonymous') else
              data.get('user_name') or data.get('user_login') or 'A viewer')
    if event_type == 'channel.follow':
        return 'Follow', ActivityText(f'{viewer} followed', viewer)
    if event_type == 'channel.subscribe' and not data.get('is_gift'):
        return 'Subscription', ActivityText(f'{viewer} subscribed', viewer)
    if event_type == 'channel.subscription.gift':
        count = data['total']
        return 'Gift subs', ActivityText(f'{viewer} gifted {count} {"sub" if count == 1 else "subs"}', viewer, count)
    if event_type == 'channel.subscription.message':
        return 'Subscription', ActivityText(f'{viewer} resubscribed ({data["cumulative_months"]} months)', viewer)
    if event_type == 'channel.cheer':
        return 'Bits', ActivityText(f'{viewer} cheered {data["bits"]} Bits', viewer, data['bits'])
    if event_type == 'channel.raid':
        raider = data['from_broadcaster_user_name']
        return 'Raid', ActivityText(f'{raider} raided with {data["viewers"]} viewers', raider, detail=f'{data["viewers"]} viewers')
    return None


async def subscribe(web, account, session_id):
    missing = []
    for topic, label in EVENTS.items():
        condition = {'broadcaster_user_id': account.user_id}
        if topic == 'channel.follow':
            condition['moderator_user_id'] = account.user_id
        elif topic == 'channel.raid':
            condition = {'to_broadcaster_user_id': account.user_id}
        response = await web.post(EVENTSUB, headers={'Authorization': 'Bearer ' + account.access,
                                  'Client-Id': account.client_id}, json={
            'type': topic, 'version': '2' if topic == 'channel.follow' else '1',
            'condition': condition, 'transport': {'method': 'websocket', 'session_id': session_id},
        })
        if response.status_code == 403:
            missing.append(label)
        else:
            response.raise_for_status()
    if len(missing) == len(EVENTS):
        raise AccountError('Twitch refused all event subscriptions. Verify account permissions.')
    return missing


async def open_session(url):
    socket = await connect(url, ping_interval=None, open_timeout=12, close_timeout=2)
    try:
        message = json.loads(await asyncio.wait_for(socket.recv(), 12))
        if message['metadata']['message_type'] != 'session_welcome':
            raise ValueError('Expected EventSub welcome')
        return socket, message['payload']['session']
    except BaseException:
        await socket.close()
        raise


def receive_event(message, account, seen, publish):
    payload = message['payload']
    subscription, event = payload['subscription'], payload['event']
    user_key = 'to_broadcaster_user_id' if subscription['type'] == 'channel.raid' else 'broadcaster_user_id'
    if (subscription['condition'].get(user_key) != account.user_id
            or event.get(user_key) != account.user_id):
        return
    msg_id = message['metadata']['message_id']
    if msg_id in seen:
        return
    seen.append(msg_id)
    row = event_row(subscription['type'], event)
    if row:
        row[1].event_id = f'EventSub:{msg_id}'
        publish('Twitch', *row)


async def event_session(web, account, channel, store, seen, publish, status, ready_topics):
    account = await valid_account(web, store, account, channel)
    socket, session = await open_session(SOCKET)
    clock = asyncio.get_running_loop().time
    validate_at = clock() + 3600
    try:
        missing = await subscribe(web, account, session['id'])
        ready_topics({topic for topic, label in EVENTS.items() if label not in missing})
        status('Twitch activity', 'Connected' if not missing else 'Connected · unavailable: ' + ', '.join(missing))
        while True:
            timeout = (session.get('keepalive_timeout_seconds') or 10) + 2
            packet = json.loads(await asyncio.wait_for(socket.recv(), timeout))
            kind = packet['metadata']['message_type']
            if kind == 'notification':
                receive_event(packet, account, seen, publish)
            elif kind == 'session_reconnect':
                url = packet['payload']['session']['reconnect_url']
                parts = urlsplit(url)
                if parts.scheme != 'wss' or not (parts.hostname or '').endswith('.twitch.tv'):
                    raise ValueError('Unexpected EventSub reconnect address')
                # Twitch continues sending on the old socket until the new welcome.
                old = socket
                socket, session = await open_session(url)
                try:
                    while True:
                        pending = json.loads(await asyncio.wait_for(old.recv(), 0.05))
                        if pending['metadata']['message_type'] == 'notification':
                            receive_event(pending, account, seen, publish)
                except (TimeoutError, WebSocketException):
                    pass
                finally:
                    await old.close()
            elif kind == 'revocation':
                reason = packet['payload']['subscription'].get('status')
                if reason in ('authorization_revoked', 'user_removed'):
                    raise AccountError('Twitch authorization was revoked. Disconnect and sign in again.')
                raise ValueError('Event subscription changed')
            if clock() >= validate_at:
                account = await valid_account(web, store, account, channel)
                validate_at = clock() + 3600
    finally:
        await socket.close()


async def twitch_activity_loop(channel, status, publish, store, ready_topics):
    seen = deque(maxlen=4096)
    async with httpx.AsyncClient(timeout=10) as web:
        while True:
            try:
                account = store.load()
                if not account or account.login != channel:
                    return
                status('Twitch activity', 'Connecting')
                try:
                    await event_session(web, account, channel, store, seen, publish, status, ready_topics)
                finally:
                    ready_topics(set())
            except AccountError as error:
                status('Twitch activity', str(error))
                return
            except (httpx.HTTPError, WebSocketException, OSError, ValueError, KeyError):
                status('Twitch activity', 'Disconnected · retrying')
                await asyncio.sleep(10)


class ActivityRouter:
    """Use a healthy direct subscription for its event types; keep local tips and fallback."""

    def __init__(self, publish):
        self.publish = publish
        self.active = set()
        self.recent = deque(maxlen=256)

    def set_topics(self, topics):
        self.active = topics

    def local(self, platform, kind, summary):
        topic = {'Follow': 'channel.follow', 'Gift sub': 'channel.subscription.gift',
                 'Gift subs': 'channel.subscription.gift', 'Bits': 'channel.cheer',
                 'Raid': 'channel.raid'}.get(kind)
        if kind == 'Subscription':
            topic = 'channel.subscription.message' if ' resubscribed' in summary else 'channel.subscribe'
        if platform != 'Twitch':
            self.publish(platform, kind, summary)
        elif topic not in self.active:
            self._deliver('local', platform, kind, summary)

    def direct(self, platform, kind, summary):
        self._deliver('direct', platform, kind, summary)

    def _deliver(self, source, platform, kind, summary):
        key = summary.casefold().replace(' community subs', ' subs')
        now = time.monotonic()
        # Suppress matching replays from the other source at a reconnect boundary.
        for entry in self.recent:
            then, other, old_key = entry
            if now - then < 20 and old_key == key and other != source:
                self.recent.remove(entry)
                return
        self.recent.append((now, source, key))
        self.publish(platform, kind, summary)
