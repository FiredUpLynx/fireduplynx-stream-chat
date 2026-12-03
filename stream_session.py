"""A local, opt-in timeline for recording markers and observed stream activity."""

from contextlib import contextmanager
import csv
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
import time

from PyQt6.QtCore import QObject, pyqtSignal

from activity_details import ActivityText


CATEGORIES = {
    'Follow': 'Follows', 'Subscription': 'Subscriptions', 'Gift': 'Gifts',
    'Gift sub': 'Gift subs', 'Gift subs': 'Gift subs', 'Bits': 'Bits', 'Likes': 'Likes',
    'Share': 'Shares', 'Tip': 'Tips', 'Raid': 'Raids',
}


def timecode(seconds):
    hours, remainder = divmod(max(0, int(seconds)), 3600)
    minutes, seconds = divmod(remainder, 60)
    return f'{hours:02}:{minutes:02}:{seconds:02}'


def local_date(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).astimezone().isoformat(timespec='seconds')


def _csv_text(value):
    # Spreadsheet apps can treat viewer-supplied display names or labels as formulas.
    if isinstance(value, str) and (value[:1] in ('\t', '\r', '\n') or value.lstrip()[:1] in ('=', '+', '-', '@')):
        return "'" + value
    return value


def write_csv(path, header, rows):
    destination = Path(path)
    # Keep an earlier export intact if writing or replacing its file fails.
    handle = NamedTemporaryFile(mode='w', encoding='utf-8-sig', newline='',
                                dir=destination.parent, delete=False)
    try:
        with handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            for row in rows:
                writer.writerow([_csv_text(value) for value in row])
        os.replace(handle.name, destination)
    finally:
        Path(handle.name).unlink(missing_ok=True)


class StreamSession(QObject):
    changed = pyqtSignal()
    activity_updated = pyqtSignal(int, str, str, str, str, int, int)
    error = pyqtSignal(str)

    def __init__(self, path=None, *, clock=time.time):
        super().__init__()
        local = Path(os.environ.get('LOCALAPPDATA') or Path.home())
        self.path = Path(path) if path is not None else local / 'FiredUpLynx Stream Chat' / 'sessions.sqlite3'
        self.clock = clock
        self._db = None
        self.active_id = None
        self.active_since = None
        self.tiktok = ''
        self.twitch = ''
        self.last_error = ''

    @property
    def db(self):
        if self._db is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self.path, timeout=1)
            try:
                db.row_factory = sqlite3.Row
                db.executescript('''
                    PRAGMA foreign_keys=ON;
                    PRAGMA secure_delete=ON;
                    CREATE TABLE IF NOT EXISTS sessions (
                        id INTEGER PRIMARY KEY, started REAL NOT NULL, ended REAL,
                        tiktok TEXT NOT NULL, twitch TEXT NOT NULL, recording_origin REAL
                    );
                    CREATE UNIQUE INDEX IF NOT EXISTS only_one_open_session
                        ON sessions ((1)) WHERE ended IS NULL;
                    CREATE TABLE IF NOT EXISTS markers (
                        id INTEGER PRIMARY KEY, session INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE,
                        recorded REAL NOT NULL, seconds INTEGER NOT NULL, label TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS recap (
                        session INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE, platform TEXT NOT NULL,
                        category TEXT NOT NULL, actor TEXT NOT NULL, detail TEXT NOT NULL, units INTEGER NOT NULL,
                        unknown INTEGER NOT NULL, PRIMARY KEY (session, platform, category, actor, detail)
                    );
                    CREATE TABLE IF NOT EXISTS seen_events (
                        session INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE,
                        platform TEXT NOT NULL, identifier TEXT NOT NULL, PRIMARY KEY(session, platform, identifier)
                    );
                    CREATE TABLE IF NOT EXISTS unmatched_gifts (
                        id INTEGER PRIMARY KEY, session INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE,
                        giver TEXT NOT NULL, kind TEXT NOT NULL, group_id TEXT NOT NULL, reported REAL NOT NULL,
                        amount INTEGER NOT NULL, actor TEXT NOT NULL, detail TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS gift_lookup ON unmatched_gifts(session,giver,kind,reported);
                ''')
            except BaseException:
                db.close()
                raise
            self._db = db
        return self._db

    def _report_error(self, exc):
        message = f'Session data could not be read or saved. {exc}'
        if self.last_error != message:
            self.last_error = message
            self.error.emit(message)

    @contextmanager
    def _transaction(self, *, notify=True):
        try:
            yield
            self.db.commit()
        except (sqlite3.Error, OSError) as exc:
            if self._db is not None:
                self._db.rollback()
            self._report_error(exc)
        except BaseException:
            if self._db is not None:
                self._db.rollback()
            raise
        else:
            self.last_error = ''
            if notify:
                self.changed.emit()

    def configure(self, *, tiktok='', twitch=''):
        self.tiktok = (tiktok or '').strip().lstrip('@').casefold()
        self.twitch = (twitch or '').strip().lstrip('@').casefold()
        self.active_id = None
        self.active_since = None
        if not self.path.exists():
            return
        with self._transaction():
            active = self.db.execute('SELECT * FROM sessions WHERE ended IS NULL').fetchone()
            if active:
                if (active['tiktok'], active['twitch']) == (self.tiktok, self.twitch):
                    self.active_id = active['id']
                    self.active_since = active['started']
                else:
                    self.db.execute('UPDATE sessions SET ended=? WHERE id=?', (self.clock(), active['id']))

    def list_sessions(self):
        if not self.path.exists():
            return []
        try:
            return list(self.db.execute('SELECT * FROM sessions ORDER BY id DESC'))
        except (sqlite3.Error, OSError) as exc:
            self._report_error(exc)
            return []

    def start_session(self):
        if self.active_id is not None:
            return self.active_id
        started = self.clock()
        with self._transaction(notify=False):
            cursor = self.db.execute('INSERT INTO sessions(started,tiktok,twitch) VALUES(?,?,?)',
                                     (started, self.tiktok, self.twitch))
            new_id = cursor.lastrowid
        if self.last_error:
            return None
        self.active_id = new_id
        self.active_since = started
        self.changed.emit()
        return new_id

    def end_session(self):
        if self.active_id is None:
            return False
        with self._transaction(notify=False):
            self.db.execute('UPDATE sessions SET ended=? WHERE id=?', (self.clock(), self.active_id))
        if self.last_error:
            return False
        self.active_id = None
        self.active_since = None
        self.changed.emit()
        return True

    def delete_session(self, session_id):
        with self._transaction(notify=False):
            self.db.execute('DELETE FROM sessions WHERE id=?', (session_id,))
        if self.last_error:
            return False
        if session_id == self.active_id:
            self.active_id = None
            self.active_since = None
        self.changed.emit()
        return True

    def sync_clock(self, elapsed=0):
        if self.active_id is None:
            return False
        with self._transaction():
            self.db.execute('UPDATE sessions SET recording_origin=? WHERE id=?',
                            (self.clock() - max(0, int(elapsed)), self.active_id))
        return not self.last_error

    def mark_clip(self, label=''):
        """Save immediately without opening or focusing any window."""
        if self.active_id is None:
            return False
        with self._transaction():
            origin = self.db.execute('SELECT recording_origin FROM sessions WHERE id=? AND ended IS NULL',
                                     (self.active_id,)).fetchone()
            if origin is None or origin[0] is None:
                return False
            now = self.clock()
            seconds = max(0, int(now - origin[0]))
            label = label.strip()[:240] or 'Clip marker'
            self.db.execute('INSERT INTO markers(session,recorded,seconds,label) VALUES(?,?,?,?)',
                            (self.active_id, now, seconds, label))
        return not self.last_error

    def rename_marker(self, marker_id, label):
        label = label.strip()[:240] or 'Clip marker'
        with self._transaction():
            self.db.execute('UPDATE markers SET label=? WHERE id=?', (label, marker_id))
        return not self.last_error

    def record_activity(self, platform, kind, summary):
        if self.active_id is None or kind not in CATEGORIES or not isinstance(summary, ActivityText):
            return
        if platform not in ('TikTok', 'Twitch', 'Streamlabs'):
            return
        if (platform == 'TikTok' and not self.tiktok) or (platform == 'Twitch' and not self.twitch):
            return
        if summary.occurred_at is not None and summary.occurred_at < self.active_since:
            return
        category, actor, detail = CATEGORIES[kind], summary.actor[:150], summary.detail[:240]
        units, unknown = summary.quantity or 0, int(summary.quantity is None)
        changes = []
        with self._transaction(notify=False):
            if summary.event_id:
                added = self.db.execute('INSERT OR IGNORE INTO seen_events VALUES(?,?,?)',
                                        (self.active_id, platform, summary.event_id)).rowcount
                if not added:
                    return
            if summary.gift_report and units:
                units = self.reconcile_gift(summary, actor, detail, units, changes)
            if units or unknown:
                changes.append((actor, detail, units, unknown))
            for name, item, amount, missing in changes:
                self.db.execute('''
                    INSERT INTO recap(session,platform,category,actor,detail,units,unknown)
                    VALUES(?,?,?,?,?,?,?) ON CONFLICT(session,platform,category,actor,detail) DO UPDATE SET
                    units=units+excluded.units, unknown=unknown+excluded.unknown''',
                    (self.active_id, platform, category, name, item, amount, missing))
                if amount < 0:
                    self.db.execute('''DELETE FROM recap WHERE session=? AND platform=? AND category=?
                        AND actor=? AND detail=? AND units=0 AND unknown=0''',
                        (self.active_id, platform, category, name, item))
        if not self.last_error:
            for name, item, amount, missing in changes:
                self.activity_updated.emit(self.active_id, platform, category, name, item, amount, missing)

    def reconcile_gift(self, summary, actor, detail, quantity, changes):
        # The Mini Feed can report a batch total and each recipient independently,
        # in either order. Allocate already-counted batch units to named recipients.
        kind, group = summary.gift_report, summary.gift_group
        when = self.clock() if summary.occurred_at is None else summary.occurred_at
        other = 'recipient' if kind == 'community' else 'community'
        rows = self.db.execute('''SELECT * FROM unmatched_gifts WHERE session=? AND giver=? AND kind=?
            AND ((group_id != '' AND group_id=?) OR
                 ((group_id='' OR ?='') AND ABS(reported-?) <= 5))
            ORDER BY (group_id != '' AND group_id=?) DESC, ABS(reported-?), id''',
            (self.active_id, actor.casefold(), other, group, group, when, group, when)).fetchall()
        remaining = quantity
        for row in rows:
            matched = min(remaining, row['amount'])
            if kind == 'recipient':
                changes.append((row['actor'], row['detail'], -matched, 0))
            if matched == row['amount']:
                self.db.execute('DELETE FROM unmatched_gifts WHERE id=?', (row['id'],))
            else:
                self.db.execute('UPDATE unmatched_gifts SET amount=amount-? WHERE id=?', (matched, row['id']))
            remaining -= matched
            if not remaining:
                break
        if remaining:
            self.db.execute('''INSERT INTO unmatched_gifts(session,giver,kind,group_id,reported,amount,actor,detail)
                VALUES(?,?,?,?,?,?,?,?)''', (self.active_id, actor.casefold(), kind, group, when, remaining, actor, detail))
        return remaining if kind == 'community' else quantity

    def markers(self, session_id):
        return list(self.db.execute('SELECT * FROM markers WHERE session=? ORDER BY id', (session_id,)))

    def recap(self, session_id):
        return list(self.db.execute('SELECT * FROM recap WHERE session=? ORDER BY platform,category,actor,detail',
                                    (session_id,)))

    def export_markers(self, session_id, path):
        rows = ((timecode(m['seconds']), m['seconds'], m['label'], local_date(m['recorded']))
                for m in self.markers(session_id))
        write_csv(path, ('Recording time', 'Seconds', 'Label', 'Local timestamp'), rows)

    def export_recap(self, session_id, path):
        session = self.db.execute('SELECT * FROM sessions WHERE id=?', (session_id,)).fetchone()
        channels = {'Twitch': session['twitch'], 'TikTok': session['tiktok']}
        rows = ((local_date(session['started']), r['platform'], channels.get(r['platform'], ''),
                 r['category'], r['actor'], r['detail'], r['units'], r['unknown']) for r in self.recap(session_id))
        write_csv(path, ('Session started', 'Platform', 'Channel', 'Activity', 'Viewer', 'Detail',
                         'Known quantity', 'Events with unknown quantity'), rows)

    def close(self):
        if self._db is not None:
            self._db.close()
            self._db = None
