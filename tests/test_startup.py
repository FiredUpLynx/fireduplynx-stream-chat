"""Exercise the ordinary entry point offscreen, with a temporary settings file."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


class StartupTests(unittest.TestCase):
    def test_offline_startup_gear_preview_and_catch_up(self):
        script = r"""
import runpy, tempfile
from pathlib import Path
from unittest.mock import patch
from PyQt6.QtCore import QSettings, QTimer
from PyQt6.QtWidgets import QApplication
ns = runpy.run_path('chat_overlay.pyw')
gl = ns['main'].__globals__
app_type = gl['QApplication']
history_type = gl['HistoryDialog']
with tempfile.TemporaryDirectory() as location:
    store = QSettings(str(Path(location)/'test.ini'), QSettings.Format.IniFormat)
    store.setValue('historyHotkey', '')
    checks = []
    def exercise():
        app = QApplication.instance()
        try:
            gear = next(w for w in app.topLevelWidgets() if isinstance(w, ns['SettingsGear']))
            gear.click()
            app.processEvents()
            dialog = next(w for w in app.topLevelWidgets() if isinstance(w, ns['ChatSettingsDialog']))
            dialog.preview_button.click()
            sample = next(w for w in app.topLevelWidgets() if isinstance(w, ns['ChatPanel']) and w.preview)
            assert sample.isVisible() and sample.activities.pinned()
            dialog.catch_up_requested.emit()
            history = next(w for w in app.topLevelWidgets() if isinstance(w, history_type))
            assert history.isVisible()
            history.close()
            dialog.reject()
            assert gear.isVisible() and not sample.isVisible()
            checks.append('ok')
        except BaseException as exc:
            checks.append(repr(exc))
        finally:
            app.quit()
    class StartupApp(app_type):
        def __init__(self, *args):
            super().__init__(*args)
            QTimer.singleShot(0, exercise)
    with patch.dict(gl, QApplication=StartupApp, QSettings=lambda *_:store, acquire_instance=lambda:1,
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
