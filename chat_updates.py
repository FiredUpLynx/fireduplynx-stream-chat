"""User-initiated checks for the project's official Windows release."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from uuid import uuid4

import httpx
from PyQt6.QtCore import QByteArray, QObject, QThreadPool, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QImage, QTextDocument
from PyQt6.QtWidgets import QApplication, QLabel, QPushButton, QTextBrowser, QVBoxLayout, QWidget

from chat_version import VERSION

REPO = 'FiredUpLynx/fireduplynx-stream-chat'
RELEASES = f'https://github.com/{REPO}/releases'
LATEST_API = f'https://api.github.com/repos/{REPO}/releases/latest'
ASSET = 'FiredUpLynx-Stream-Chat-Windows-x64.exe'
LIMIT = 250 * 1024 * 1024
STAGE_NAME = re.compile(r'\.fireduplynx-update-[0-9a-f]{32}\.exe')
DIGEST = re.compile(r'[0-9a-f]{64}')


def version_parts(text):
    if not isinstance(text, str) or not re.fullmatch(r'[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}', text):
        raise ValueError('GitHub returned an unrecognized release version.')
    return tuple(map(int, text.split('.')))


@dataclass(frozen=True)
class Release:
    version: str
    notes: str
    download: str
    size: int
    digest: str

    @property
    def page(self):
        return f'{RELEASES}/tag/v{self.version}'

    @classmethod
    def from_api(cls, data):
        if not isinstance(data, dict) or data.get('draft') is not False or data.get('prerelease') is not False:
            raise ValueError('GitHub did not return a stable release.')
        tag = data.get('tag_name')
        if not isinstance(tag, str) or not tag.startswith('v'):
            raise ValueError('GitHub did not return a release version.')
        version = tag[1:]
        version_parts(version)
        url = f'{RELEASES}/download/{tag}/{ASSET}'
        assets = data.get('assets')
        matches = [a for a in assets if isinstance(a, dict) and a.get('name') == ASSET] if isinstance(assets, list) else []
        asset = matches[0] if len(matches) == 1 else {}
        digest = asset.get('digest')
        size = asset.get('size')
        if (asset.get('browser_download_url') != url or asset.get('state') != 'uploaded'
                or not isinstance(digest, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest)
                or type(size) is not int or not 0 < size <= LIMIT):
            raise ValueError('This release has no verifiable Windows download. See the release page.')
        return cls(version, str(data.get('body') or '').strip()[:16000], url, asset['size'], digest[7:])


def fetch_release():
    response = httpx.get(LATEST_API, headers={'Accept': 'application/vnd.github+json'}, timeout=12)
    response.raise_for_status()
    return Release.from_api(response.json())


def error_text(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status in (403, 429):
            return f'GitHub declined the request (HTTP {status}). Try again later.'
        if status == 404:
            return 'GitHub could not find this release or download.'
        return f'GitHub returned HTTP {status}. Try again later.'
    if isinstance(exc, httpx.TimeoutException):
        return 'The connection to GitHub timed out. Try again.'
    if isinstance(exc, httpx.HTTPError):
        return 'Could not reach GitHub. Check your connection and try again.'
    if isinstance(exc, json.JSONDecodeError):
        return 'GitHub returned an unreadable release response.'
    return str(exc)


def file_hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def download_update(release, target, cancelled):
    stage = target.with_name(f'.fireduplynx-update-{uuid4().hex}.exe')
    if cancelled.is_set():
        raise InterruptedError('Update download canceled.')
    # Open exclusively before cleanup is armed. A filename collision must leave
    # the pre-existing file intact.
    out = stage.open('xb')
    try:
        digest, size = hashlib.sha256(), 0
        with out, httpx.stream('GET', release.download, follow_redirects=True, timeout=20) as response:
            response.raise_for_status()
            if any(r.url.scheme != 'https' for r in (*response.history, response)):
                raise ValueError('The release download requires HTTPS.')
            for block in response.iter_bytes(256 * 1024):
                if cancelled.is_set():
                    raise InterruptedError('Update download canceled.')
                size += len(block)
                if size > release.size:
                    raise ValueError('The download exceeded the expected release size.')
                digest.update(block)
                out.write(block)
        if digest.hexdigest() != release.digest or size != release.size:
            raise ValueError('The download did not match the official release checksum.')
        if cancelled.is_set():
            raise InterruptedError('Update download canceled.')
        return stage
    except BaseException:
        stage.unlink(missing_ok=True)
        raise


def update_record(target):
    identity = hashlib.sha256(os.path.normcase(str(target.resolve())).encode()).hexdigest()[:24]
    return Path(os.environ['LOCALAPPDATA']) / 'FiredUpLynx' / 'StreamChat' / 'updates' / (identity + '.json')


def save_record(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf8', dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            json.dump(data, out)
            out.flush()
        except BaseException:
            out.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read_record(target):
    try:
        data = json.loads(update_record(target).read_text(encoding='utf8'))
        if (not isinstance(data, dict) or data.get('state') not in ('queued', 'canceled', 'installed', 'failed')
                or not STAGE_NAME.fullmatch(data.get('stage', '')) or data['stage'].casefold() == target.name.casefold()
                or not all(DIGEST.fullmatch(data.get(k, '')) for k in ('original', 'digest'))):
            return {}
        version_parts(data.get('version'))
        if 'detail' in data and not isinstance(data['detail'], str):
            return {}
        return data
    except (ValueError, OSError, TypeError):
        return {}


def regular_exe(path):
    return path.is_absolute() and path.suffix.lower() == '.exe' and path.is_file() and not path.is_symlink() and not path.is_junction()


def finish_update(stage, target, *, retries=120):
    """Run from the verified staged executable after Quit. Replace the same installed file."""
    try:
        valid = (regular_exe(target) and regular_exe(stage) and STAGE_NAME.fullmatch(stage.name)
                 and stage.parent.resolve() == target.parent.resolve() and not stage.samefile(target))
    except OSError:
        return 1
    if not valid:
        return 1
    record = read_record(target)
    if record.get('state') != 'queued' or record['stage'] != stage.name:
        return 1
    replacement = None
    try:
        if record['version'] != VERSION:
            raise ValueError('The staged executable has a different version than the scheduled release.')
        original_stat = target.stat()
        if file_hash(stage) != record['digest'] or file_hash(target) != record['original']:
            raise ValueError('The downloaded update or installed file changed.')
        # The helper is itself the new executable and Windows may hold its image open.
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
            replacement = Path(out.name)
            with stage.open('rb') as source:
                shutil.copyfileobj(source, out)
        if file_hash(replacement) != record['digest']:
            raise ValueError('The staged update failed its final checksum.')
        for attempt in range(max(1, retries)):
            if read_record(target) != record:
                return 1  # A canceled or superseded install must keep its own record.
            if target.stat() != original_stat:
                if not regular_exe(target) or file_hash(target) != record['original']:
                    raise ValueError('The installed file changed while waiting for it to close.')
                original_stat = target.stat()
            try:
                os.replace(replacement, target)
                break
            except PermissionError:
                if attempt + 1 >= retries:
                    raise
                time.sleep(.5)
        record.update(state='installed', detail=f'Installed v{record["version"]}.')
    except (OSError, ValueError) as error:
        record.update(state='failed', detail=f'Update could not be applied: {error}')
    finally:
        if replacement is not None:
            replacement.unlink(missing_ok=True)
    try:
        save_record(update_record(target), record)
    except OSError:
        return 1
    return 0 if record['state'] == 'installed' else 1


class UpdateService(QObject):
    changed = pyqtSignal()
    result = pyqtSignal(str, object)

    def __init__(self, app):
        super().__init__(app)
        target = Path(sys.executable)
        self.target = target if getattr(sys, 'frozen', False) and regular_exe(target) else None
        self.release = None
        self.busy = ''
        self.cancel = threading.Event()
        self._handoff = threading.Lock()
        self._downloaded = None
        self._quitting = False
        self.status = ''
        self.pending = read_record(self.target) if self.target else {}
        if self.pending:
            stage = self.target.with_name(self.pending['stage'])
            if self.pending['state'] != 'queued':
                self.status = self.pending.get('detail', '')
                self._clean_terminal(self.pending)
                self.pending = {}
            elif version_parts(self.pending['version']) <= version_parts(VERSION) or not regular_exe(stage):
                self._end_queue('canceled', 'The previously queued update is no longer applicable.')
        self.result.connect(self._complete, Qt.ConnectionType.QueuedConnection)
        app.aboutToQuit.connect(self.on_quit)

    def _clean_terminal(self, record):
        try:
            self.target.with_name(record['stage']).unlink(missing_ok=True)
            # An installed image may still be locked by its helper. If so, the
            # terminal record remains in place for cleanup on the next launch.
            if read_record(self.target) == record:
                update_record(self.target).unlink(missing_ok=True)
        except OSError:
            pass

    def _end_queue(self, state, detail):
        record = {**self.pending, 'state': state, 'detail': detail}
        try:
            save_record(update_record(self.target), record)
        except OSError as exc:
            self.status = f'Could not save the update status. The update is still scheduled. {exc}'
            return
        self.pending = {}
        self.status = detail
        self._clean_terminal(record)

    def _abandon_download(self, record):
        if not record:
            return
        try:
            self.target.with_name(record['stage']).unlink(missing_ok=True)
        except OSError:
            # Keep a cleanup receipt for Windows if a scanner has the file open.
            try:
                save_record(update_record(self.target), {**record, 'state': 'canceled',
                                                         'detail': 'Update download canceled.'})
            except OSError:
                pass

    def _start(self, kind, action):
        if self.busy or self.pending or self._quitting:
            return
        self.busy = kind
        self.cancel.clear()
        self.status = 'Checking GitHub...' if kind == 'check' else 'Downloading and verifying the update...'
        self.changed.emit()

        def work():
            try:
                value = action()
            except (OSError, ValueError, httpx.HTTPError) as exc:
                self.result.emit('error', error_text(exc))
            else:
                self.result.emit(kind, value)

        QThreadPool.globalInstance().start(work)

    def check(self):
        self._start('check', fetch_release)

    def queue(self):
        release = self.release
        if not release or not self.target or version_parts(release.version) <= version_parts(VERSION):
            return
        previous = read_record(self.target)
        if previous and previous['state'] != 'queued':
            self._clean_terminal(previous)
            if read_record(self.target) == previous:
                self.status = 'Windows is still using the previous update file. Try again shortly.'
                self.changed.emit()
                return

        def get():
            original = file_hash(self.target)
            stage = download_update(release, self.target, self.cancel)
            record = {'state': 'queued', 'version': release.version, 'stage': stage.name,
                      'digest': release.digest, 'original': original}
            # The worker or the GUI owns the stage at all times, including when
            # the event loop quits before the queued completion signal runs.
            with self._handoff:
                if not self.cancel.is_set():
                    self._downloaded = record
                    return
            self._abandon_download(record)
            raise InterruptedError('Update download canceled.')

        self._start('download', get)

    def _complete(self, kind, value):
        self.busy = ''
        if self._quitting:
            return
        if self.cancel.is_set():
            self.status = 'Update download canceled.'
        elif kind == 'check':
            self.release = value
            self.status = ('An update is available.' if version_parts(value.version) > version_parts(VERSION)
                           else 'Your installed version is current.')
        elif kind == 'download':
            with self._handoff:
                record, self._downloaded = self._downloaded, None
            try:
                save_record(update_record(self.target), record)
            except OSError as exc:
                self._abandon_download(record)
                self.status = f'Could not queue the update. {exc}'
            else:
                self.pending = record
                self.status = ''
        else:
            self.status = str(value)
        self.changed.emit()

    def _stop_download(self):
        with self._handoff:
            self.cancel.set()
            record, self._downloaded = self._downloaded, None
        self._abandon_download(record)

    def cancel_install(self):
        if self.busy == 'download':
            self._stop_download()
            self.status = 'Canceling the download...'
        elif self.pending.get('state') == 'queued':
            self._end_queue('canceled', 'Scheduled update canceled.')
        self.changed.emit()

    def on_quit(self):
        if self._quitting:
            return
        self._quitting = True
        self._stop_download()
        if self.pending.get('state') != 'queued':
            return
        if read_record(self.target) != self.pending:
            return
        stage = self.target.with_name(self.pending['stage'])
        try:
            if (not regular_exe(self.target) or not regular_exe(stage)
                    or version_parts(self.pending['version']) <= version_parts(VERSION)
                    or file_hash(stage) != self.pending['digest'] or file_hash(self.target) != self.pending['original']):
                raise ValueError('The downloaded update or installed file changed.')
            env = {**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'}
            subprocess.Popen([str(stage), '--finish-update', str(self.target)], cwd=self.target.parent,
                             env=env, close_fds=True)
        except (OSError, ValueError) as exc:
            record = {**self.pending, 'state': 'failed', 'detail': error_text(exc)}
            try:
                save_record(update_record(self.target), record)
            except OSError:
                pass


def update_service():
    app = QApplication.instance()
    if not hasattr(app, '_stream_chat_updates'):
        app._stream_chat_updates = UpdateService(app)
    return app._stream_chat_updates


class ReleaseNotes(QTextBrowser):
    def __init__(self):
        super().__init__()
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setAccessibleName('Release notes')
        self._blank_image = QImage(1, 1, QImage.Format.Format_ARGB32)
        self._blank_image.fill(Qt.GlobalColor.transparent)

    def loadResource(self, kind, url):
        # Markdown comes from GitHub. Draw its text and lists locally, without
        # fetching images, stylesheets, or files named by an embedded URL.
        # Return usable, local values. Returning None lets Qt fall back to
        # reading the URL, as does an undecodable byte array for an image.
        if kind == QTextDocument.ResourceType.ImageResource.value:
            return self._blank_image
        return QByteArray(b'')


class UpdatesWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.service = update_service()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f'Installed version: {VERSION}'))
        self.latest = QLabel()
        layout.addWidget(self.latest)
        self.check_button = QPushButton('Check for updates')
        self.check_button.clicked.connect(self.service.check)
        layout.addWidget(self.check_button)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.notes = ReleaseNotes()
        layout.addWidget(self.notes, 1)
        self.install = QPushButton('Download and install when I quit')
        self.install.clicked.connect(self.service.queue)
        self.cancel_install = QPushButton('Cancel scheduled update')
        self.cancel_install.clicked.connect(self.service.cancel_install)
        self.page = QPushButton('View release on GitHub')
        self.page.clicked.connect(self.open_page)
        for button in (self.install, self.cancel_install, self.page):
            layout.addWidget(button)
        self.service.changed.connect(self.refresh)
        self.refresh()

    def open_page(self):
        release = self.service.release
        QDesktopServices.openUrl(QUrl(release.page if release else RELEASES + '/latest'))

    def refresh(self):
        service = self.service
        queued = service.pending.get('state') == 'queued'
        self.check_button.setEnabled(not service.busy and not queued)
        scheduled = f'Version {service.pending["version"]} will install when you quit Stream Chat.' if queued else ''
        self.status.setText(service.status or scheduled)
        release = service.release
        self.latest.setVisible(bool(release))
        self.latest.setText(f'Latest GitHub version: {release.version}' if release else '')
        self.notes.setVisible(bool(release))
        if release:
            self.notes.setMarkdown(release.notes)
        self.install.setVisible(bool(service.target and release and not queued
                                     and version_parts(release.version) > version_parts(VERSION)))
        self.install.setEnabled(not service.busy)
        self.cancel_install.setText('Cancel download' if service.busy == 'download' else 'Cancel scheduled update')
        self.cancel_install.setVisible(queued or service.busy == 'download')
        self.cancel_install.setEnabled(not (service.busy == 'download' and service.cancel.is_set()))
