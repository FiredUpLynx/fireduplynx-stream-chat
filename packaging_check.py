"""Exercise bundled UI, SVG support and a synthetic event stream without user settings."""

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def run(panel_factory):
    try:
        with TemporaryDirectory() as local:
            os.environ['LOCALAPPDATA'] = local
            return _exercise(panel_factory)
    except Exception as error:
        if sys.stderr is not None:
            print(f'Offline build check failed: {error}', file=sys.stderr)
        return 1


def _exercise(panel_factory):
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    from PyQt6.QtSvg import QSvgRenderer
    from PyQt6.QtWidgets import QApplication

    from chat_settings import ChatPreferences, ChatSettingsDialog
    from overlay_preview import OverlayPreview
    from session_dialog import SessionDialog
    from stream_session import StreamSession
    from activity_details import ActivityText
    from twitch_app import PUBLIC_CLIENT_ID
    from viewer_counts import format_viewer_snapshot

    app = QApplication(['stream-chat-check', '-platform', 'offscreen'])
    if app.platformName() != 'offscreen':
        return 1
    svg = QSvgRenderer(str(Path(__file__).with_name('lynx-header.svg')))
    if not svg.isValid():
        return 1
    panel = panel_factory(ChatPreferences(twitch_channel='sample_channel', show_tiktok=False))
    dialog = ChatSettingsDialog(ChatPreferences())
    preview = OverlayPreview(dialog, panel, panel_factory, lambda window: None)
    session = StreamSession()
    session.configure(twitch='sample_channel')
    tools = SessionDialog(session)
    try:
        # Exercise the packaged sign-in button locally without starting an OAuth request.
        if not PUBLIC_CLIENT_ID.isascii() or not PUBLIC_CLIENT_ID.isalnum() or len(PUBLIC_CLIENT_ID) < 8:
            return 1
        sign_ins = []
        dialog.sign_in_requested.connect(lambda app_id, channel: sign_ins.append((app_id, channel)))
        dialog.twitch_name.setText('sample_channel')
        dialog.sign_in.click()
        if sign_ins != [(PUBLIC_CLIENT_ID, 'sample_channel')]:
            return 1
        dialog.set_account('')
        preview.toggle()
        app.processEvents()
        sample = preview.sample
        if (not sample or sample.grab().isNull() or sample.header_icon.pixmap(24, 24).isNull()
                or set(sample.channels) != {'Twitch', 'TikTok'}
                or not any(row.mention for row in sample.history.entries)):
            return 1
        sample_pins = sample.activities.pinned()
        if not sample_pins:
            return 1
        acknowledged = sample_pins[0].id
        sample.acknowledge(acknowledged)
        panel.add_message('Twitch', 'guest', '@sample_channel hello')
        panel.set_viewers('Twitch', '0')
        panel.set_viewers('Twitch', '—')
        count, stale = format_viewer_snapshot(panel.viewers['Twitch'])
        if (any(row.id == acknowledged for row in sample.activities.pinned()) or len(panel.history.entries) != 1
                or not panel.history.entries[0].mention or not stale or not count.startswith('0 ·')):
            return 1
        panel.toggle_match_mode()
        if not panel.match_mode or panel.rows:
            return 1
        tools.start.click()
        active = session.active_id
        if active is None or not session.sync_clock(60) or not session.mark_clip():
            return 1
        session.record_activity('Twitch', 'Bits', ActivityText('guest cheered 5 Bits', 'guest', 5))
        tools.end.click()
        if (len(session.markers(active)) != 1 or session.recap(active)[0]['units'] != 5
                or tools.tree.topLevelItemCount() != 1):
            return 1
        return 0
    finally:
        tools.close()
        session.close()
        preview.close()
        dialog.close()
        panel.close()
