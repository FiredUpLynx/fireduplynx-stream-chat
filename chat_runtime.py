import asyncio
import threading

import httpx

from PyQt6.QtCore import QObject, pyqtSignal

from chat_feeds import collect_feeds
from twitch_activity import AccountError, WindowsAccountStore, revoke, sign_in


class FeedRunner(QObject):
    event = pyqtSignal(int, str, tuple)
    # UI-only account events; ordinary feed events remain scoped to a generation.
    auth_event = pyqtSignal(str, object)

    def __init__(self):
        super().__init__()
        self.generation = 0
        self.sources = None
        self.loop = asyncio.new_event_loop()
        self.requests = asyncio.Queue()
        self.account_store = WindowsAccountStore()
        self.auth_task = None
        self.auth_event.connect(self._account_changed)
        self.thread = threading.Thread(target=self._run, name='chat-feeds', daemon=True)
        self.thread.start()

    def configure(self, prefs):
        sources = (prefs.twitch_channel.casefold() if prefs.show_twitch else '',
                   prefs.tiktok_channel.casefold() if prefs.show_tiktok else '',
                   prefs.show_streamlabs)
        if sources != self.sources:
            self.sources = sources
            self._reload_sources()

    def _reload_sources(self):
        if self.sources is not None:
            self.generation += 1
            self.loop.call_soon_threadsafe(self.requests.put_nowait, (self.generation, self.sources))

    def _account_changed(self, state, _value):
        if state in ('connected', 'disconnected'):
            self._reload_sources()

    def sign_in_twitch(self, client_id, expected_channel):
        self.loop.call_soon_threadsafe(self._start_auth, 'sign_in', client_id.strip(), expected_channel)

    def disconnect_twitch(self):
        self.loop.call_soon_threadsafe(self._start_auth, 'disconnect', '', '')

    def cancel_twitch_sign_in(self):
        self.loop.call_soon_threadsafe(self._cancel_sign_in)

    def _cancel_sign_in(self):
        if self.auth_task and self.auth_task.get_name() == 'sign_in':
            self.auth_task.cancel()

    def _start_auth(self, action, client_id, channel):
        if self.auth_task and not self.auth_task.done():
            self.auth_event.emit('error', 'A Twitch account action is already in progress.')
            return
        if self.auth_task:
            self._auth_done(self.auth_task)
        self.auth_task = asyncio.create_task(self._auth(action, client_id, channel), name=action)
        self.auth_task.add_done_callback(self._auth_done)

    def _auth_done(self, task):
        if self.auth_task is task:
            self.auth_task = None
            if task.cancelled() and task.get_name() == 'sign_in':
                self.auth_event.emit('cancelled', '')

    async def _auth(self, action, client_id, channel):
        try:
            async with httpx.AsyncClient(timeout=10) as web:
                if action == 'sign_in':
                    login = await sign_in(web, self.account_store, client_id, channel,
                                          lambda value: self.auth_event.emit('code', value))
                    self.auth_event.emit('connected', login)
                else:
                    try:
                        account = self.account_store.load()
                    except AccountError:
                        account = None
                    self.account_store.delete()
                    self.auth_event.emit('disconnected', '')
                    if account:
                        try:
                            await revoke(web, account)
                        except httpx.HTTPError:
                            self.auth_event.emit('error', 'Disconnected locally. Remove the app in Twitch Connections to revoke access.')
        except AccountError as error:
            self.auth_event.emit('error', str(error))
        except (httpx.HTTPError, KeyError, ValueError, OSError):
            self.auth_event.emit('error', 'Twitch sign-in is unavailable. Check your connection and try again.')

    def close(self):
        self.generation += 1
        self.loop.call_soon_threadsafe(self.requests.put_nowait, None)
        self.thread.join(timeout=3)

    def _run(self):
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._run_requests())
            self.loop.run_until_complete(self.loop.shutdown_asyncgens())
        finally:
            self.loop.close()

    async def _run_requests(self):
        active = None
        while True:
            request = await self.requests.get()
            if active is not None:
                active.cancel()
                await asyncio.gather(active, return_exceptions=True)
            # Several quick changes can arrive while old connections are closing.
            while not self.requests.empty():
                request = self.requests.get_nowait()
            if request is None:
                if self.auth_task and not self.auth_task.done():
                    self.auth_task.cancel()
                    await asyncio.gather(self.auth_task, return_exceptions=True)
                return
            active = asyncio.create_task(self._collect(*request))

    async def _collect(self, generation, sources):
        twitch, tiktok, local = sources

        def callback(kind):
            return lambda *args: self.event.emit(generation, kind, args)

        try:
            await collect_feeds(twitch, tiktok, callback('status'), callback('message'),
                                callback('activity'), callback('viewers'), local_activity=local,
                                on_moderate=callback('moderate'), account_store=self.account_store,
                                on_recap_activity=callback('recap_activity'))
        except Exception as exc:
            for platform, channel in [('Twitch', twitch), ('TikTok', tiktok)]:
                if channel:
                    callback('status')(platform, f'Error: {type(exc).__name__}')
