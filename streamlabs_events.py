"""Read activity already received by the local Streamlabs Desktop Mini Feed."""

import asyncio
import json
import time
from collections import Counter, deque
from datetime import datetime, timezone

from activity_details import ActivityText


async def read_recent_events():
    reader, writer = await asyncio.open_connection("127.0.0.1", 28194, limit=16 * 1024 * 1024)
    try:
        request = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "state",
            "params": {"resource": "RecentEventsService", "args": []},
        }
        writer.write(json.dumps(request).encode() + b"\n")
        await writer.drain()
        response = json.loads(await reader.readline())
        events = response.get("result", {}).get("recentEvents")
        if not isinstance(events, list):
            raise ValueError("Streamlabs Mini Feed is unavailable")
        return [item for item in events[:200] if isinstance(item, dict)]
    finally:
        writer.close()


def text_value(event, *fields):
    for field in fields:
        value = event.get(field)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            text = " ".join(str(value).split())
            if text:
                return text[:100]
    return ""


def activity_row(event):
    if any(event.get(flag) for flag in ("isTest", "isPreview", "repeat")):
        return None
    event_type = event.get("type")
    viewer = text_value(event, "display_name", "name", "from_display_name", "from") or "Anonymous"
    when = timestamp(event)
    if event_type == "donation":
        amount = text_value(event, "formatted_amount", "formattedAmount")
        if not amount:
            amount = " ".join(filter(None, [text_value(event, "amount"), text_value(event, "currency")]))
        return "Streamlabs", "Tip", ActivityText(f"{viewer} tipped {amount}".rstrip(), viewer, detail=amount,
                                                 occurred_at=when)
    if event.get("platform") not in ("twitch", "twitch_account"):
        return None
    if event_type == "follow":
        return "Twitch", "Follow", ActivityText(f"{viewer} followed", viewer, occurred_at=when)
    if event_type == "bits":
        amount = text_value(event, "amount")
        summary = f"{viewer} cheered {amount} Bits" if amount else f"{viewer} cheered"
        return "Twitch", "Bits", ActivityText(summary, viewer, amount, occurred_at=when)
    if event_type == "subscription":
        gifter = text_value(event, "gifter")
        subtype = text_value(event, "sub_type").casefold()
        group = text_value(event, "community_gift_id", "communityGiftId", "origin_id", "msg-param-community-gift-id",
                           "msg-param-origin-id")
        if subtype in ("submysterygift", "anonsubmysterygift"):
            giver = "Anonymous" if subtype.startswith("anon") else gifter or viewer
            amount = text_value(event, "amount")
            count = f"{amount} " if amount.isdecimal() and int(amount) > 0 else ""
            return "Twitch", "Gift subs", ActivityText(f"{giver} gifted {count}community subs", giver, amount,
                "Community gifts without named recipients", occurred_at=when, gift_report="community", gift_group=group)
        if gifter or "gift" in subtype:
            giver = gifter or 'Anonymous'
            return "Twitch", "Gift sub", ActivityText(f"{giver} gifted a sub to {viewer}", giver, detail=f"To {viewer}",
                occurred_at=when, gift_report="recipient", gift_group=group)
        months = text_value(event, "months")
        if months.isdecimal() and int(months) > 1:
            return "Twitch", "Subscription", ActivityText(f"{viewer} resubscribed ({months} months)", viewer, occurred_at=when)
        return "Twitch", "Subscription", ActivityText(f"{viewer} subscribed", viewer, occurred_at=when)
    return None


def timestamp(event):
    value = text_value(event, "created_at", "iso8601Created", "createdAt")
    try:
        if value.replace(".", "", 1).isdigit():
            numeric = float(value)
            return numeric / 1000 if numeric >= 100_000_000_000 else numeric
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return date.timestamp()
    except (OverflowError, OSError, ValueError):
        return None


class RecentActivity:
    def __init__(self):
        self.started = time.time()
        self.initialized = False
        self.seen = set()
        self.order = deque()

    def update(self, events, on_activity):
        occurrences = Counter()
        for event in reversed(events):
            row = activity_row(event)
            if not row:
                continue
            when = timestamp(event)
            keys = []
            for field in ("_id", "uuid"):
                if identifier := text_value(event, field):
                    keys.append((row[0], field, identifier))
            if when is not None:
                # Live events carry millisecond times; server history may contain whole
                # seconds and regenerate UUIDs. Count indistinguishable rows in order
                # so two real, identical gifts in one second can still both appear.
                signature = (row, int(when))
                occurrences[signature] += 1
                keys.append((signature, occurrences[signature]))
            if not keys and (raw_hash := text_value(event, "hash")):
                keys.append((row, raw_hash))
            if not keys:
                continue
            identifier = text_value(event, "_id", "uuid", "hash")
            if identifier:
                row[2].event_id = "Streamlabs:" + identifier
            familiar = any(key in self.seen for key in keys)
            for key in keys:
                if key not in self.seen:
                    self.order.append(key)
                    self.seen.add(key)
            while len(self.order) > 4096:
                self.seen.discard(self.order.popleft())
            if not familiar and self.initialized and (when is None or when >= int(self.started)):
                on_activity(*row)
        self.initialized = True


async def streamlabs_loop(on_activity, on_status=None):
    activity = RecentActivity()
    previous = None
    while True:
        try:
            events = await asyncio.wait_for(read_recent_events(), 5)
            activity.update(events, on_activity)
            current = "Connected"
            delay = 2
        except (OSError, TimeoutError, ValueError, AttributeError):
            current = "Desktop unavailable · retrying"
            delay = 6
        if on_status and current != previous:
            on_status("Streamlabs", current)
        previous = current
        await asyncio.sleep(delay)
