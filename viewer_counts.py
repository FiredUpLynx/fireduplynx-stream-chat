"""Read public audience snapshots independently of the two chat connections."""

import asyncio

import httpx
from TikTokLive import TikTokLiveClient
from TikTokLive.client.web.routes.fetch_room_id_api import FetchRoomIdAPIRoute


def format_count(value):
    if type(value) is int and value >= 0:
        return f"{value:,}"
    return "—"


async def twitch_count(web, channel):
    response = await web.get("https://api.ivr.fi/v2/twitch/user", params={"login": channel})
    response.raise_for_status()
    for user in response.json():
        if user["login"].casefold() == channel.casefold():
            stream = user["stream"]
            return "Offline" if stream is None else format_count(stream.get("viewersCount"))
    return "—"


async def tiktok_count(web, channel):
    payload = await FetchRoomIdAPIRoute.fetch_user_room_data(web, channel)
    room = payload["data"]["liveRoom"]
    if room["status"] == 4:
        return "Offline"
    if room["status"] == 2:
        return format_count((room.get("liveRoomStats") or {}).get("userCount"))
    return "—"


async def poll_count(platform, fetch, web, channel, publish):
    while True:
        delay = 45
        try:
            count = await asyncio.wait_for(fetch(web, channel), timeout=10)
        except Exception as error:
            count = "—"
            delay = 90
            if isinstance(error, httpx.HTTPStatusError):
                retry = error.response.headers.get("Retry-After", "")
                if retry.isascii() and retry.isdigit():
                    delay = max(delay, int(retry))
        publish(platform, count)
        await asyncio.sleep(delay)


async def twitch_viewers(channel, publish):
    async with httpx.AsyncClient(timeout=8) as web:
        await poll_count("Twitch", twitch_count, web, channel, publish)


async def tiktok_viewers(channel, publish):
    # Public HTTP room lookup uses the same username as the chat feed.
    web = TikTokLiveClient(unique_id=channel).web
    try:
        await poll_count("TikTok", tiktok_count, web, channel, publish)
    finally:
        await web.close()
