"""Read the configured public Twitch and TikTok chats for the local desktop panel."""

import asyncio
from collections import deque
import random
import re
import ssl
import time

from activity_details import ActivityText

from TikTokLive import TikTokLiveClient
from TikTokLive.client.errors import UserNotFoundError, UserOfflineError
from TikTokLive.events import (
    CommentEvent, ConnectEvent, DisconnectEvent, FollowEvent, GiftEvent, LikeEvent,
    ShareEvent, SubNotifyEvent,
)


IRC_ESCAPES = {"s": " ", ":": ";", "r": " ", "n": " ", "\\": "\\"}


def twitch_line(line):
    tags = {}
    if line.startswith("@"):
        header, _, line = line.partition(" ")
        for field in header[1:].split(";"):
            name, _, value = field.partition("=")
            tags[name] = re.sub(r"\\(.)", lambda m: IRC_ESCAPES.get(m[1], m[1]), value)
    prefix = ""
    if line.startswith(":"):
        prefix, _, line = line[1:].partition(" ")
    command, _, args = line.partition(" ")
    return tags, prefix, command, args


async def read_twitch(channel, status, message, moderate=None):
    guest = f"justinfan{random.randrange(10000000, 99999999)}"
    writer = None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("irc.chat.twitch.tv", 6697, ssl=ssl.create_default_context()), 15
        )

        async def send(line):
            writer.write((line + "\r\n").encode())
            await writer.drain()

        await send("CAP REQ :twitch.tv/tags twitch.tv/commands")
        await send(f"NICK {guest}")
        while True:
            try:
                data = await asyncio.wait_for(reader.readline(), 90)
            except TimeoutError:
                await send("PING :chat-panel")
                data = await asyncio.wait_for(reader.readline(), 25)
            if not data:
                return
            tags, prefix, command, args = twitch_line(data.decode(errors="replace").rstrip("\r\n"))
            if command == "PING":
                await send("PONG " + args)
            elif command == "001":
                await send(f"JOIN #{channel}")
            elif command == "ROOMSTATE" and args.split(" ")[0].lower() == "#" + channel:
                status("Twitch", "Connected")
            elif command == "PRIVMSG":
                room, _, body = args.partition(" :")
                if room.lower() == "#" + channel and body:
                    if body.startswith("\x01ACTION ") and body.endswith("\x01"):
                        body = body[8:-1]
                    author = tags.get("display-name") or prefix.partition("!")[0]
                    if moderate:
                        message("Twitch", author, body, tags.get("id", ""), tags.get("user-id", ""))
                    else:
                        message("Twitch", author, body)
            elif moderate and command in ("CLEARMSG", "CLEARCHAT"):
                room, _, target_name = args.partition(" :")
                if room.lower() != "#" + channel:
                    continue
                if command == "CLEARMSG" and tags.get("target-msg-id"):
                    moderate("Twitch", "message", tags["target-msg-id"])
                elif command == "CLEARCHAT":
                    if tags.get("target-user-id"):
                        moderate("Twitch", "user", tags["target-user-id"])
                    elif not target_name:
                        moderate("Twitch", "clear", "")
            elif command in ("RECONNECT", "ERROR"):
                return
    finally:
        if writer:
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), 3)
            except (TimeoutError, OSError):
                pass


async def twitch_loop(channel, status, message, moderate=None):
    while True:
        try:
            status("Twitch", "Connecting")
            await read_twitch(channel, status, message, moderate)
        except (OSError, TimeoutError, ConnectionError):
            pass
        status("Twitch", "Reconnecting")
        await asyncio.sleep(10)


def tiktok_viewer(user):
    return (user.nickname or user.display_id or "A viewer") if user else "A viewer"


def bind_tiktok_activity(client, channel, activity, recap_activity=None):
    """Display public room events without inferring revenue from in-app items."""
    seen = deque(maxlen=512)
    pending_likes = 0
    like_timer = None

    def identity(event, group=None):
        identifier = group or getattr(event.common, "msg_id", 0)
        return f"{type(event).__name__}:{identifier}" if identifier else ""

    def already_seen(event, group=None):
        key = identity(event, group)
        if not key:
            return False
        if key in seen:
            return True
        seen.append(key)
        return False

    @client.on(GiftEvent)
    def gift(event):
        recipient = getattr(event.to_user, "display_id", "")
        if (recipient and recipient.lstrip("@").casefold() != channel.casefold()) or event.streaking:
            return
        if already_seen(event, event.order_id or None):
            return
        item = getattr(event.gift, "name", "") or "gift"
        count = max(1, event.repeat_count)
        viewer = tiktok_viewer(event.user)
        activity("TikTok", "Gift", ActivityText(f"{viewer} sent {item} ×{count}", viewer, count, item,
                                               event_id=identity(event, event.order_id)))

    @client.on(FollowEvent)
    def follow(event):
        if not already_seen(event):
            viewer = tiktok_viewer(event.user)
            activity("TikTok", "Follow", ActivityText(f"{viewer} followed", viewer, event_id=identity(event)))

    @client.on(ShareEvent)
    def share(event):
        if not already_seen(event):
            viewer = tiktok_viewer(event.user)
            activity("TikTok", "Share", ActivityText(f"{viewer} shared the LIVE", viewer, event_id=identity(event)))

    @client.on(SubNotifyEvent)
    def subscription(event):
        if event.message_type.name == "SUB_SUCCESS" and not already_seen(event):
            viewer = tiktok_viewer(event.user)
            activity("TikTok", "Subscription", ActivityText(f"{viewer} subscribed", viewer, event_id=identity(event)))

    def flush_likes():
        nonlocal like_timer, pending_likes
        like_timer = None
        if pending_likes:
            message = f"{pending_likes:,} new {'like' if pending_likes == 1 else 'likes'}"
            activity("TikTok", "Likes", ActivityText(message, quantity=pending_likes))
            pending_likes = 0

    @client.on(LikeEvent)
    def like(event):
        nonlocal like_timer, pending_likes
        if event.count > 0 and not already_seen(event):
            if recap_activity:
                user = getattr(event, 'user', None)
                viewer = getattr(user, 'nickname', '') or getattr(user, 'display_id', '') or ''
                recap_activity('TikTok', 'Likes', ActivityText(
                    f'{event.count:,} likes', viewer, event.count, event_id=identity(event),
                    occurred_at=time.time()))
            pending_likes += event.count
            if like_timer is None:
                like_timer = asyncio.get_running_loop().call_later(30, flush_likes)

    @client.on(DisconnectEvent)
    def disconnected(_event):
        if like_timer is not None:
            like_timer.cancel()
        flush_likes()

    def discard_pending_likes():
        nonlocal like_timer, pending_likes
        if like_timer is not None:
            like_timer.cancel()
            like_timer = None
        pending_likes = 0

    return discard_pending_likes


async def tiktok_loop(channel, status, message, activity=None, recap_activity=None):
    client = TikTokLiveClient(unique_id=channel)
    discard_pending_likes = bind_tiktok_activity(client, channel, activity, recap_activity) if activity else None

    @client.on(ConnectEvent)
    def on_connect(_event):
        status("TikTok", "Connected")

    @client.on(CommentEvent)
    def on_comment(event):
        if event.comment and event.user:
            message("TikTok", tiktok_viewer(event.user), event.comment)

    status("TikTok", "Checking LIVE")
    try:
        while True:
            interval = 45
            try:
                if await asyncio.wait_for(client.is_live(), 20):
                    status("TikTok", "Connecting")
                    stream = await asyncio.wait_for(client.start(), 35)
                    await stream
                status("TikTok", "Waiting for LIVE")
            except UserOfflineError:
                status("TikTok", "Waiting for LIVE")
            except UserNotFoundError:
                status("TikTok", "No LIVE room found")
            except Exception:
                status("TikTok", "Connection unavailable · retrying")
                interval = 90
            await asyncio.sleep(interval)
    finally:
        if discard_pending_likes:
            discard_pending_likes()
        try:
            await client.disconnect()
        finally:
            await client.web.close()


async def collect_feeds(twitch_name, tiktok_name, on_status, on_message, on_activity=None,
                        on_viewers=None, *, local_activity=False, on_moderate=None, account_store=None,
                        on_recap_activity=None):
    """Run only enabled feeds. Cancelling this coroutine also closes their connections."""
    from viewer_counts import tiktok_viewers, twitch_viewers

    twitch_channel = (twitch_name or "").strip().lstrip("@").lower()
    tiktok_channel = (tiktok_name or "").strip().lstrip("@").lower()
    direct = False
    from twitch_activity import ActivityRouter
    router = ActivityRouter(on_activity)
    if twitch_channel and on_activity and account_store:
        from twitch_activity import AccountError
        try:
            account = account_store.load()
            direct = bool(account and account.login == twitch_channel)
            if account and not direct:
                on_status("Twitch activity", "Signed in as @" + account.login + " · different channel")
            elif not account:
                on_status("Twitch activity", "Not signed in")
        except AccountError as error:
            on_status("Twitch activity", str(error))

    async def supervise(operation, *args, on_failure):
        while True:
            try:
                return await operation(*args)
            except Exception:
                on_failure()
                await asyncio.sleep(30)

    async with asyncio.TaskGroup() as group:
        if twitch_channel:
            group.create_task(supervise(
                twitch_loop, twitch_channel, on_status, on_message, on_moderate,
                on_failure=lambda: on_status("Twitch", "Connection unavailable · retrying")))
            if on_viewers:
                group.create_task(supervise(twitch_viewers, twitch_channel, on_viewers,
                                            on_failure=lambda: on_viewers("Twitch", "—")))
            if direct:
                from twitch_activity import twitch_activity_loop
                group.create_task(supervise(twitch_activity_loop, twitch_channel, on_status, router.direct,
                                            account_store, router.set_topics,
                                            on_failure=lambda: on_status("Twitch activity", "Disconnected · retrying")))
        if tiktok_channel:
            group.create_task(supervise(
                tiktok_loop, tiktok_channel, on_status, on_message, on_activity, on_recap_activity,
                on_failure=lambda: on_status("TikTok", "Connection unavailable · retrying")))
            if on_viewers:
                group.create_task(supervise(tiktok_viewers, tiktok_channel, on_viewers,
                                            on_failure=lambda: on_viewers("TikTok", "—")))
        if local_activity and on_activity:
            from streamlabs_events import streamlabs_loop

            def local_event(platform, kind, summary):
                if platform == "Streamlabs" or (platform == "Twitch" and twitch_channel):
                    router.local(platform, kind, summary)

            group.create_task(supervise(
                streamlabs_loop, local_event, on_status,
                on_failure=lambda: on_status("Streamlabs", "Connection unavailable · retrying")))
