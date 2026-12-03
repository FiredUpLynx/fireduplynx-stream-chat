"""Exercise only temporary executables and records; no installed overlay is involved."""
from contextlib import contextmanager
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import httpx
from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QTextDocument
from PyQt6.QtWidgets import QApplication
import chat_updates as u


def metadata(payload=b'new'):
    tag = 'v9.1.0'
    return {'draft': False, 'prerelease': False, 'tag_name': tag, 'body': 'User-facing notes',
            'assets': [{'name': u.ASSET, 'browser_download_url': f'{u.RELEASES}/download/{tag}/{u.ASSET}',
                        'state': 'uploaded', 'size': len(payload),
                        'digest': 'sha256:' + hashlib.sha256(payload).hexdigest()}]}


class UpdatesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.target = self.root / 'Overlay.exe'
        self.target.write_bytes(b'old')
        self.stage = self.root / ('.fireduplynx-update-' + 'a' * 32 + '.exe')
        self.release = u.Release.from_api(metadata())
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.root)))
        self.pop = self.enterContext(patch.object(u.subprocess, 'Popen'))
        self.pool = self.enterContext(patch.object(u.QThreadPool, 'globalInstance')).return_value
        self.pool.start.side_effect = lambda work: work()

    def make_service(self):
        with patch.object(u.sys, 'frozen', True, create=True), patch.object(u.sys, 'executable', str(self.target)):
            service = u.UpdateService(self.app)
        self.addCleanup(self.app.aboutToQuit.disconnect, service.on_quit)
        return service

    def stage_update(self, version=None):
        self.stage.write_bytes(b'new')
        record = dict(state='queued', stage=self.stage.name, original=u.file_hash(self.target),
                      digest=u.file_hash(self.stage), version=version or self.release.version)
        u.save_record(u.update_record(self.target), record)
        return record

    def test_release_parser_rejects_invalid_tags_and_assets(self):
        for field, value in [('draft', True), ('prerelease', True), ('draft', None), ('tag_name', None),
                             ('tag_name', 'v1.2'), ('tag_name', 'v1.2.3-beta'), ('assets', 'invalid')]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                u.Release.from_api({**metadata(), field: value})
        for field, value in [('state', 'new'), ('digest', None), ('size', False), ('size', u.LIMIT + 1),
                             ('browser_download_url', 'https://example.com/wrong.exe')]:
            data = metadata()
            data['assets'][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                u.Release.from_api(data)
        data = metadata()
        data['assets'] *= 2
        with self.assertRaises(ValueError):
            u.Release.from_api(data)
        self.assertEqual(self.release.notes, 'User-facing notes')

    def test_download_integrity_cancellation_and_filename_collision(self):
        @contextmanager
        def response(*args, **kwargs):
            yield httpx.Response(200, request=httpx.Request('GET', self.release.download), content=b'new')

        cancel = threading.Event()
        with patch.object(u.httpx, 'stream', response):
            stage = u.download_update(self.release, self.target, cancel)
            self.assertEqual(stage.read_bytes(), b'new')
            stage.unlink()
            for invalid in [replace(self.release, size=2), replace(self.release, digest='0' * 64)]:
                with self.assertRaises(ValueError):
                    u.download_update(invalid, self.target, cancel)
                self.assertFalse(list(self.root.glob('.fireduplynx-update-*.exe')))
            self.stage.write_bytes(b'pre-existing')
            with patch.object(u, 'uuid4', return_value=Mock(hex='a' * 32)), self.assertRaises(FileExistsError):
                u.download_update(self.release, self.target, cancel)
            self.assertEqual(self.stage.read_bytes(), b'pre-existing')
            cancel.set()
            with self.assertRaises(InterruptedError):
                u.download_update(self.release, self.target, cancel)

    def test_record_rejects_unsafe_paths_and_wrong_states_or_versions(self):
        record = self.stage_update()
        for values in [dict(stage='../Overlay.exe'), dict(stage=str(self.stage)), dict(state='unknown'),
                       dict(version=None), dict(version='tomorrow'), dict(original='x'), dict(detail=[])]:
            with self.subTest(values=values):
                u.save_record(u.update_record(self.target), {**record, **values})
                self.assertEqual(u.read_record(self.target), {})
        u.save_record(u.update_record(self.target), record)
        self.assertEqual(u.finish_update(self.stage, self.stage, retries=1), 1)

    def test_check_queue_cancel_and_display(self):
        service = self.make_service()
        with patch.object(u, 'fetch_release', return_value=self.release):
            service.check()
            self.app.processEvents()
        with patch.object(u, 'update_service', return_value=service):
            widget = u.UpdatesWidget()
        self.addCleanup(widget.close)
        self.assertIn(self.release.version, widget.latest.text())
        self.assertIn(self.release.notes, widget.notes.toPlainText())
        self.assertFalse(widget.install.isHidden())
        self.stage.write_bytes(b'new')
        with patch.object(u, 'download_update', return_value=self.stage):
            service.queue()
            self.app.processEvents()
        self.assertEqual(u.read_record(self.target), service.pending)
        self.assertEqual(service.pending['state'], 'queued')
        self.assertFalse(widget.cancel_install.isHidden())
        service.cancel_install()
        self.assertFalse(service.pending)
        self.assertFalse(self.stage.exists())
        self.assertEqual(u.read_record(self.target), {})
        service.on_quit()
        self.pop.assert_not_called()

    def test_release_notes_render_markdown_and_refuse_embedded_resources(self):
        widget = u.ReleaseNotes()
        self.addCleanup(widget.close)
        image_url = 'https://example.invalid/tracker.png'
        local_url = QUrl.fromLocalFile(str(self.target))
        notes = (f'[Download Stream Chat]({self.release.download})\n\n### What changed\n\n'
                 f'- Check for updates\n\nSHA-256: `{self.release.digest}`\n\n![external picture]({image_url})')
        with patch.object(u.QTextBrowser, 'loadResource', side_effect=AssertionError('Unexpected resource access')):
            widget.setMarkdown(notes)
            widget.show()
            self.app.processEvents()
            for url in (QUrl(image_url), local_url):
                image = widget.document().resource(QTextDocument.ResourceType.ImageResource, url)
                self.assertEqual((image.width(), image.height(), image.pixelColor(0, 0).alpha()), (1, 1, 0))
                style_url = QUrl(url)
                style_url.setQuery('type=css')
                sheet = widget.document().resource(QTextDocument.ResourceType.StyleSheetResource, style_url)
                self.assertEqual(bytes(sheet), b'')
        self.assertIn('Download Stream Chat', widget.toPlainText())
        self.assertIn('What changed', widget.toPlainText())
        self.assertIn(self.release.digest, widget.toPlainText())
        self.assertNotIn(self.release.download, widget.toPlainText())
        self.assertNotIn('###', widget.toPlainText())
        self.assertFalse(widget.openLinks())
        self.assertFalse(widget.openExternalLinks())

    def test_quit_during_or_after_download_cleans_stage(self):
        for before_worker_returns in (True, False):
            service = self.make_service()
            service.release = self.release
            def get(*_):
                self.stage.write_bytes(b'new')
                if before_worker_returns:
                    service.on_quit()
                return self.stage
            with patch.object(u, 'download_update', side_effect=get):
                service.queue()
                if not before_worker_returns:
                    self.assertTrue(self.stage.exists())
                    service.on_quit()
                self.app.processEvents()
            self.assertFalse(self.stage.exists())
            self.assertFalse(u.read_record(self.target))
        self.pop.assert_not_called()

    def test_busy_cancel_and_failed_cancel(self):
        service = self.make_service()
        service.release = self.release
        self.stage.write_bytes(b'new')
        with patch.object(u, 'download_update', return_value=self.stage):
            service.queue()
            service.cancel_install()
            self.app.processEvents()
        self.assertFalse(self.stage.exists())
        self.assertFalse(service.pending)
        service.pending = self.stage_update()
        with patch.object(u, 'save_record', side_effect=PermissionError('in use')):
            service.cancel_install()
        self.assertIn('still scheduled', service.status)
        self.assertEqual(service.pending['state'], 'queued')
        self.assertEqual(u.read_record(self.target), service.pending)
        service.cancel_install()
        self.assertFalse(self.stage.exists())
        self.assertFalse(service.pending)

    def test_canceled_locked_stage_cleaned_on_next_launch(self):
        self.stage_update()
        service = self.make_service()
        real_unlink = Path.unlink
        def locked(path, *args, **kwargs):
            if path == self.stage:
                raise PermissionError('in use')
            return real_unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', locked):
            service.cancel_install()
            self.assertFalse(service.pending)
            self.assertEqual(u.read_record(self.target)['state'], 'canceled')
            service.release = self.release
            service.queue()
            self.assertIn('still using', service.status)
            self.pool.start.assert_not_called()
            service.on_quit()
        self.pop.assert_not_called()
        restarted = self.make_service()
        self.assertFalse(self.stage.exists())
        self.assertFalse(restarted.pending)

    def test_quit_launches_only_the_queued_verified_stage(self):
        record = self.stage_update()
        service = self.make_service()
        service.on_quit()
        self.assertEqual(self.pop.call_args.args[0], [str(self.stage), '--finish-update', str(self.target)])
        self.assertEqual(self.pop.call_args.kwargs['env']['PYINSTALLER_RESET_ENVIRONMENT'], '1')
        service.on_quit()
        self.pop.assert_called_once()
        self.stage.write_bytes(b'unexpected')
        restarted = self.make_service()
        restarted.on_quit()
        self.assertEqual(u.read_record(self.target)['state'], 'failed')
        self.assertEqual(self.target.read_bytes(), b'old')
        self.assertEqual(record['original'], u.file_hash(self.target))
        self.pop.assert_called_once()

    def test_atomic_helper_installs_and_original_remains_on_failure(self):
        self.stage_update(u.VERSION)
        self.assertEqual(u.finish_update(self.stage, self.target, retries=1), 0)
        self.assertEqual(self.target.read_bytes(), b'new')
        self.assertEqual(u.read_record(self.target)['state'], 'installed')
        self.target.write_bytes(b'old')
        self.stage_update(u.VERSION)
        real_replace = os.replace
        def fail_replace(source, dest):
            if dest == self.target:
                raise PermissionError('in use')
            return real_replace(source, dest)
        with patch.object(os, 'replace', side_effect=fail_replace):
            self.assertEqual(u.finish_update(self.stage, self.target, retries=1), 1)
        self.assertEqual(u.read_record(self.target)['state'], 'failed')
        self.assertEqual(self.target.read_bytes(), b'old')
        self.assertEqual(set(self.root.glob('tmp*')), set())
        self.stage_update('0.0.1')
        self.assertEqual(u.finish_update(self.stage, self.target, retries=1), 1)
        self.assertEqual(self.target.read_bytes(), b'old')

    def test_http_errors_omit_urls_and_signed_query_parameters(self):
        for status in (403, 404, 429, 503):
            response = httpx.Response(status, request=httpx.Request('GET', 'https://example.org/?token=secret'))
            with self.assertRaises(httpx.HTTPStatusError) as raised:
                response.raise_for_status()
            result = u.error_text(raised.exception)
            self.assertNotIn('secret', result)
            self.assertIn('GitHub', result)


if __name__ == '__main__':
    unittest.main()
