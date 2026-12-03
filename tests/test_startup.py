"""Exercise the ordinary entry point offscreen, with a temporary settings file."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


class StartupTests(unittest.TestCase):
    def test_offline_startup_gear_preview_and_catch_up(self):
        script = r"""
import os, runpy, tempfile, traceback
from pathlib import Path
from unittest.mock import patch
from PyQt6.QtCore import QSettings, QTimer
from PyQt6.QtWidgets import QApplication
from activity_details import ActivityText
ns = runpy.run_path('chat_overlay.pyw')
gl = ns['main'].__globals__
app_type = gl['QApplication']
history_type = gl['HistoryDialog']
with tempfile.TemporaryDirectory() as location:
    os.environ['LOCALAPPDATA'] = location
    store = QSettings(str(Path(location)/'test.ini'), QSettings.Format.IniFormat)
    for binding in ('historyHotkey', 'layoutHotkey', 'markerHotkey'):
        store.setValue(binding, '')
    store.setValue('twitchChannel', 'offline_channel')
    store.setValue('tiktokChannel', 'offline_channel')
    store.setValue('showTikTok', True)
    checks = []
    class TestFeeds(gl['FeedRunner']):
        def configure(self, prefs):
            self.generation += 1
            self.__class__.current = self
    class TestShortcuts(gl['GlobalHotkeys']):
        def start(self, *keys):
            self.__class__.current = self
            return super().start(*keys)
    def exercise():
        app = QApplication.instance()
        try:
            gear = next(w for w in app.topLevelWidgets() if isinstance(w, ns['SettingsGear']))
            gear.click()
            app.processEvents()
            dialog = next(w for w in app.topLevelWidgets() if isinstance(w, ns['ChatSettingsDialog']))
            panel = next(w for w in app.topLevelWidgets() if isinstance(w, ns['ChatPanel']) and not w.preview)
            dialog.session_button.click()
            tools = next(w for w in app.topLevelWidgets() if isinstance(w, ns['SessionDialog']))
            assert tools.isVisible()
            tools.start.click()
            active = tools.session.active_id
            assert active is not None and tools.session.sync_clock(36)
            TestShortcuts.current.activated.emit('marker')
            assert tools.session.markers(active)[0]['seconds'] in (36, 37)
            feed = TestFeeds.current
            detail = ActivityText('Lynx cheered 20 Bits', 'Lynx', 20, event_id='sample')
            for generation in (feed.generation - 1, feed.generation):
                feed.event.emit(generation, 'activity', ('Twitch', 'Bits', detail))
            app.processEvents()
            row, = tools.session.recap(active)
            assert row['actor'] == 'Lynx' and row['units'] == 20
            like = ActivityText('3 likes', 'Guest', 3)
            feed.event.emit(feed.generation, 'recap_activity', ('TikTok', 'Likes', like))
            feed.event.emit(feed.generation, 'activity', ('TikTok', 'Likes', ActivityText('3 new likes', quantity=3)))
            app.processEvents()
            likes, = [r for r in tools.session.recap(active) if r['category'] == 'Likes']
            assert likes['actor'] == 'Guest' and likes['units'] == 3
            TestShortcuts.current.activated.emit('layout')
            assert panel.match_mode and dialog.layout_button.text() == 'Switch to Lobby'
            dialog.preview_button.click()
            sample = next(w for w in app.topLevelWidgets() if isinstance(w, ns['ChatPanel']) and w.preview)
            assert sample.isVisible() and sample.activities.pinned()
            assert len(tools.session.recap(active)) == 2
            tools.end.click()
            assert tools.session.active_id is None
            tools.close()
            dialog.layout_button.click()
            assert not panel.match_mode
            dialog.catch_up_requested.emit()
            history = next(w for w in app.topLevelWidgets() if isinstance(w, history_type))
            assert history.isVisible()
            history.close()
            dialog.reject()
            assert gear.isVisible() and not sample.isVisible()
            checks.append('ok')
        except BaseException as exc:
            checks.append(traceback.format_exc())
        finally:
            app.quit()
    class StartupApp(app_type):
        def __init__(self, *args):
            super().__init__(*args)
            QTimer.singleShot(0, exercise)
    with patch.dict(gl, QApplication=StartupApp, QSettings=lambda *_:store, acquire_instance=lambda:1,
                    FeedRunner=TestFeeds, GlobalHotkeys=TestShortcuts,
                    connected_account=lambda:'', configure_native_window=lambda widget:True,
                    exclude_from_capture=lambda widget:True):
        gl['QSettings'].Format = QSettings.Format
        gl['QSettings'].Scope = QSettings.Scope
        assert ns['main']() == 0
    assert checks == ['ok'], checks
"""
        result = subprocess.run([sys.executable, '-B', '-c', script], capture_output=True, text=True,
                                cwd=Path(__file__).resolve().parents[1], timeout=25,
                                env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'})
        self.assertEqual(result.returncode, 0, result.stderr)
