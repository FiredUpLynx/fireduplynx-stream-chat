"""Private controls for clip markers and the end-of-stream recap."""

from datetime import datetime
import sqlite3

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QTabWidget,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from stream_session import timecode


def amount_label(units, unknown):
    if not unknown:
        return f'{units:,}'
    missing = f'{unknown:,} unquantified'
    return f'{units:,} + {missing}' if units else missing


class SessionDialog(QDialog):
    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = session
        self.setWindowTitle('Session tools · FiredUpLynx Stream Chat')
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        self.resize(570, 520)
        layout = QVBoxLayout(self)

        self.privacy = QLabel('Start a session to save clip markers and activity on this PC. '
                              'A session resumes when you reopen the app with the same channels. '
                              'Use End session when your stream finishes.')
        self.privacy.setWordWrap(True)
        layout.addWidget(self.privacy)
        session_row = QHBoxLayout()
        self.sessions = QComboBox()
        self.sessions.setAccessibleName('Saved session')
        self.sessions.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        session_row.addWidget(self.sessions, 1)
        self.start = QPushButton('Start session')
        self.end = QPushButton('End session')
        session_row.addWidget(self.start)
        session_row.addWidget(self.end)
        layout.addLayout(session_row)
        self.sessions.currentIndexChanged.connect(self.refresh)
        self.start.clicked.connect(self.start_session)
        self.end.clicked.connect(self.end_session)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        markers_tab = QWidget()
        markers = QVBoxLayout(markers_tab)
        self.clock = QLabel()
        markers.addWidget(self.clock)
        controls = QHBoxLayout()
        self.sync = QPushButton('Start / sync recording clock…')
        self.sync.setToolTip('Enter the elapsed time shown by your recorder. New markers use this clock.')
        self.mark = QPushButton('Mark clip')
        controls.addWidget(self.sync)
        controls.addWidget(self.mark)
        markers.addLayout(controls)
        self.sync.clicked.connect(self.set_clock)
        self.mark.clicked.connect(lambda: session.mark_clip())
        self.marker_list = QListWidget()
        self.marker_list.setAccessibleName('Recording markers')
        markers.addWidget(self.marker_list, 1)
        marker_actions = QHBoxLayout()
        self.rename = QPushButton('Edit label…')
        self.export_mark = QPushButton('Export markers CSV…')
        marker_actions.addWidget(self.rename)
        marker_actions.addStretch()
        marker_actions.addWidget(self.export_mark)
        markers.addLayout(marker_actions)
        self.marker_list.itemDoubleClicked.connect(lambda _: self.edit_label())
        self.marker_list.itemSelectionChanged.connect(lambda: self.rename.setEnabled(bool(self.marker_list.selectedItems())))
        self.rename.clicked.connect(self.edit_label)
        self.export_mark.clicked.connect(lambda: self.export('markers'))
        self.tabs.addTab(markers_tab, 'Clip markers')

        recap_tab = QWidget()
        recap = QVBoxLayout(recap_tab)
        self.note = QLabel('Activity received during this session. Expand a total to see who contributed.')
        self.note.setWordWrap(True)
        recap.addWidget(self.note)
        self.tree = QTreeWidget()
        self.tree.setAccessibleName('Observed activity by platform and viewer')
        self.tree.setHeaderLabels(['Activity / viewer', 'Quantity', 'Detail'])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        recap.addWidget(self.tree, 1)
        self.export_activity = QPushButton('Export recap CSV…')
        self.export_activity.clicked.connect(lambda: self.export('recap'))
        recap.addWidget(self.export_activity, 0, Qt.AlignmentFlag.AlignRight)
        self.tabs.addTab(recap_tab, 'Stream recap')

        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        bottom = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.delete = bottom.addButton('Delete session…', QDialogButtonBox.ButtonRole.ActionRole)
        self.delete.clicked.connect(self.delete_session)
        bottom.rejected.connect(self.reject)
        layout.addWidget(bottom)
        self._sessions = {}
        self._groups = {}
        self._contributors = {}
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(180)
        self._refresh_timer.timeout.connect(self.refresh)
        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(500)
        self._clock_timer.timeout.connect(self.update_clock)
        session.changed.connect(self.schedule_refresh)
        session.activity_updated.connect(self.activity_updated)
        session.error.connect(self.status.setText)
        self.tabs.currentChanged.connect(self.refresh)

    def open_tools(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self._clock_timer.start()

    def hideEvent(self, event):
        self._clock_timer.stop()
        self._refresh_timer.stop()
        super().hideEvent(event)

    def schedule_refresh(self):
        if self.isVisible() and not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def start_session(self):
        active = self.session.start_session()
        self.refresh(desired=active)
        if active is not None:
            self.status.setText('Session started. Set the recording clock when your recorder starts.')

    def end_session(self):
        if self.session.end_session():
            self.tabs.setCurrentIndex(1)
            self.status.setText('Session saved. Your recap and markers are available here.')
        self.refresh()

    def refresh(self, *_args, desired=None):
        selected = self.sessions.currentData() if desired is None else desired
        rows = self.session.list_sessions()
        self._sessions = {row['id']: row for row in rows}
        self.sessions.blockSignals(True)
        self.sessions.clear()
        for row in rows:
            started = datetime.fromtimestamp(row['started']).strftime('%b %d %Y, %H:%M')
            handles = ' · '.join(f'{platform} @{row[field]}' for platform, field in
                                  [('Twitch', 'twitch'), ('TikTok', 'tiktok')] if row[field])
            parts = [started, handles, 'Active' if row['ended'] is None else 'Ended']
            self.sessions.addItem('  ·  '.join(p for p in parts if p), row['id'])
        if not rows:
            self.sessions.addItem('No saved sessions', None)
        self.sessions.setCurrentIndex(max(0, self.sessions.findData(selected)))
        self.sessions.blockSignals(False)
        picked = self.sessions.currentData()
        active = picked is not None and picked == self.session.active_id
        self.start.setEnabled(self.session.active_id is None)
        self.end.setEnabled(active)
        self.sync.setEnabled(active)
        self.delete.setEnabled(picked is not None)
        self.update_clock()
        try:
            marks = self.session.markers(picked) if picked is not None and self.tabs.currentIndex() == 0 else []
            recap = self.session.recap(picked) if picked is not None and self.tabs.currentIndex() == 1 else []
        except (sqlite3.Error, OSError) as exc:
            self.status.setText(f'Could not read session details. {exc}')
            return
        previous = self.marker_list.currentItem()
        marker_id = previous.data(Qt.ItemDataRole.UserRole) if previous else None
        marker_scroll = self.marker_list.verticalScrollBar().value()
        self.marker_list.clear()
        for mark in marks:
            item = QListWidgetItem(f'{timecode(mark["seconds"])}   {mark["label"]}', self.marker_list)
            item.setData(Qt.ItemDataRole.UserRole, mark['id'])
            item.setData(Qt.ItemDataRole.UserRole + 1, mark['label'])
            if mark['id'] == marker_id:
                self.marker_list.setCurrentItem(item)
        self.marker_list.verticalScrollBar().setValue(marker_scroll)
        self.rename.setEnabled(bool(self.marker_list.selectedItems()))
        self.export_mark.setEnabled(bool(marks))
        self.export_activity.setEnabled(bool(recap))
        self.refresh_recap(recap)
        if self.session.last_error:
            self.status.setText(self.session.last_error)

    def refresh_recap(self, rows):
        expanded = {self.tree.topLevelItem(i).text(0) for i in range(self.tree.topLevelItemCount())
                    if self.tree.topLevelItem(i).isExpanded()}
        scroll = self.tree.verticalScrollBar().value()
        self.tree.clear()
        self._groups.clear()
        self._contributors.clear()
        for row in rows:
            self.add_to_recap(row['platform'], row['category'], row['actor'], row['detail'], row['units'], row['unknown'])
        for group in self._groups.values():
            group.setExpanded(group.text(0) in expanded)
        self.tree.verticalScrollBar().setValue(scroll)
        self.note.setText('Activity received during this session. Expand a total to see who contributed.'
                          if rows else 'No activity has been received in this session.')

    def add_to_recap(self, platform, category, actor, detail, units, unknown):
        key = (platform, category)
        if key not in self._groups:
            self._groups[key] = QTreeWidgetItem(self.tree, [f'{platform} · {category}'])
        group = self._groups[key]
        contributor_key = (platform, category, actor, detail)
        if contributor_key not in self._contributors:
            self._contributors[contributor_key] = QTreeWidgetItem(group, [actor or 'Room total', '', detail])
        for item in (group, self._contributors[contributor_key]):
            known, missing = item.data(1, Qt.ItemDataRole.UserRole) or (0, 0)
            known, missing = known + units, missing + unknown
            item.setData(1, Qt.ItemDataRole.UserRole, (known, missing))
            item.setText(1, amount_label(known, missing))
        if units < 0 and not known and not missing:
            contributor = self._contributors.pop(contributor_key)
            group.removeChild(contributor)
            if not group.childCount():
                self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(group))
                del self._groups[key]

    def activity_updated(self, session_id, platform, category, actor, detail, units, unknown):
        # Background events only touch the two visible totals affected by the event.
        # Reopening the tab or selecting a different session takes a fresh snapshot.
        if not self.isVisible() or self.tabs.currentIndex() != 1 or self.sessions.currentData() != session_id:
            return
        if not self._groups:
            self.note.setText('Activity received during this session. Expand a total to see who contributed.')
            self.export_activity.setEnabled(True)
        self.add_to_recap(platform, category, actor, detail, units, unknown)

    def update_clock(self):
        row = self._sessions.get(self.sessions.currentData())
        active = row is not None and row['id'] == self.session.active_id
        origin = row['recording_origin'] if row is not None else None
        self.mark.setEnabled(active and origin is not None)
        if not row:
            self.clock.setText('Start a session to enable the recording clock.')
        elif origin is None:
            self.clock.setText('Recording clock has not been started.')
        else:
            now = self.session.clock() if active else row['ended']
            self.clock.setText(f'Recording clock  {timecode((now or self.session.clock()) - origin)}')

    def set_clock(self):
        row = self._sessions.get(self.session.active_id)
        if row is None:
            return
        origin = row['recording_origin']
        initial = timecode(self.session.clock() - origin) if origin is not None else '00:00:00'
        answer, accepted = QInputDialog.getText(self, 'Recording clock',
            'Enter the elapsed time on your recorder (HH:MM:SS).\nNew markers will use this time.',
            QLineEdit.EchoMode.Normal, initial)
        if not accepted:
            return
        parts = answer.strip().split(':')
        if (len(parts) != 3 or not all(part.isascii() and part.isdigit() and 1 <= len(part) <= 3 for part in parts)
                or int(parts[1]) >= 60 or int(parts[2]) >= 60):
            self.status.setText('Enter a recording time such as 00:12:45.')
            return
        hours, minutes, seconds = map(int, parts)
        if self.session.sync_clock(3600 * hours + 60 * minutes + seconds):
            self.status.setText('Recording clock synced. Existing marker timecodes are preserved.')
        self.refresh()

    def edit_label(self):
        item = self.marker_list.currentItem()
        if not item:
            return
        marker_id = item.data(Qt.ItemDataRole.UserRole)
        label, accepted = QInputDialog.getText(self, 'Edit marker', 'Label (up to 240 characters)',
            QLineEdit.EchoMode.Normal, item.data(Qt.ItemDataRole.UserRole + 1))
        if accepted:
            self.session.rename_marker(marker_id, label)
            self.refresh()

    def export(self, which):
        picked = self.sessions.currentData()
        if picked is None:
            return
        stamp = datetime.fromtimestamp(self._sessions[picked]['started']).strftime('%Y-%m-%d_%H-%M')
        path, _ = QFileDialog.getSaveFileName(self, f'Export {which}', f'{which}_{stamp}.csv', 'CSV files (*.csv)')
        if path:
            try:
                writer = self.session.export_markers if which == 'markers' else self.session.export_recap
                writer(picked, path)
            except (sqlite3.Error, OSError) as exc:
                self.status.setText(f'Could not export {which}. {exc}')
            else:
                self.status.setText(f'Saved {which} to {path}')

    def delete_session(self):
        picked = self.sessions.currentData()
        if picked is not None and QMessageBox.question(self, 'Delete saved session?',
                'Permanently delete this session, including its markers and recap?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes:
            if self.session.delete_session(picked):
                self.status.setText('Session deleted from this PC.')
            self.refresh()
