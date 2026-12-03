"""Private activity for the current run. Alert visibility is independent of pinning."""

from collections import deque
from dataclasses import dataclass
from itertools import count


ACTIVITY_FILTERS = {
    'gift': 'Gifts',
    'gifted_sub': 'Gift subscriptions',
    'subscription': 'Subscriptions and resubscriptions',
    'bits': 'Bits',
    'tip': 'Tips',
    'follow': 'Follows',
    'share': 'Shares',
    'likes': 'Likes',
    'raid': 'Raids',
    'other': 'Other activity',
}
PINNABLE = frozenset(('gift', 'gifted_sub', 'subscription', 'bits', 'tip'))
_KINDS = {
    'gift': 'gift', 'gift sub': 'gifted_sub', 'gift subs': 'gifted_sub',
    'subscription': 'subscription', 'resubscription': 'subscription',
    'bits': 'bits', 'tip': 'tip', 'follow': 'follow', 'share': 'share',
    'likes': 'likes', 'raid': 'raid',
}


@dataclass(frozen=True, slots=True)
class Activity:
    id: int
    platform: str
    kind: str
    summary: str
    category: str


class ActivityFeed:
    def __init__(self, recent_limit=100):
        self._history = deque(maxlen=recent_limit)
        # A flood of likes must never evict an unacknowledged gift.
        self._pending = {}
        self._ids = count(1)

    def add(self, platform, kind, summary, *, pin_types=PINNABLE):
        summary = summary.strip()[:600]
        if not summary:
            return None
        kind = kind.strip() or 'Activity'
        category = _KINDS.get(kind.replace('_', ' ').casefold(), 'other')
        row = Activity(next(self._ids), platform, kind, summary, category)
        self._history.append(row)
        if category in PINNABLE and category in pin_types:
            self._pending[row.id] = row
        return row

    def pinned(self, visible_types=ACTIVITY_FILTERS):
        return [row for row in reversed(self._pending.values()) if row.category in visible_types]

    def recent(self, visible_types=ACTIVITY_FILTERS):
        return [row for row in reversed(self._history)
                if row.category in visible_types and row.id not in self._pending]

    def acknowledge(self, activity_id):
        return self._pending.pop(activity_id, None) is not None

    def set_pin_types(self, pin_types):
        self._pending = {key: row for key, row in self._pending.items() if row.category in pin_types}

    def retain(self, platforms):
        """Remove events from previous accounts when platform or username changes."""
        self._history = deque((row for row in self._history if row.platform in platforms),
                              maxlen=self._history.maxlen)
        self._pending = {key: row for key, row in self._pending.items() if row.platform in platforms}
