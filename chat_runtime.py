import asyncio
import threading

from PyQt6.QtCore import QObject, pyqtSignal

from chat_feeds import collect_feeds


class FeedRunner(QObject):
    event = pyqtSignal(int, str, tuple)

    def __init__(self):
        super().__init__()
        self.generation = 0
        self.sources = None
        self.loop = asyncio.new_event_loop()
        self.requests = asyncio.Queue()
        self.thread = threading.Thread(target=self._run, name='chat-feeds', daemon=True)
        self.thread.start()

    def configure(self, prefs):
        sources = (prefs.twitch_channel.casefold() if prefs.show_twitch else '',
                   prefs.tiktok_channel.casefold() if prefs.show_tiktok else '',
                   prefs.show_streamlabs)
        if sources != self.sources:
            self.sources = sources
            self.generation += 1
            self.loop.call_soon_threadsafe(self.requests.put_nowait, (self.generation, sources))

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
                return
            active = asyncio.create_task(self._collect(*request))

    async def _collect(self, generation, sources):
        twitch, tiktok, local = sources

        def callback(kind):
            return lambda *args: self.event.emit(generation, kind, args)

        try:
            await collect_feeds(twitch, tiktok, callback('status'), callback('message'),
                                callback('activity'), callback('viewers'), local_activity=local)
        except Exception as exc:
            for platform, channel in [('Twitch', twitch), ('TikTok', tiktok)]:
                if channel:
                    callback('status')(platform, f'Error: {type(exc).__name__}')
