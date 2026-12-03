from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget


class ActivityInbox(QWidget):
    """Compact private activity list inside Catch up; never takes clicks from the game panel."""

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setMaximumHeight(165)
        self.kind = QComboBox()
        self.kind.addItems(['Pinned', 'Recent'])
        self.kind.setAccessibleName('Activity list')
        self.ack = QPushButton('Acknowledge')
        self.ack.setAccessibleName('Acknowledge selected pinned activity')
        self.ack.clicked.connect(self._acknowledge)
        header = QHBoxLayout()
        header.addWidget(QLabel('Activity'))
        header.addWidget(self.kind)
        header.addStretch()
        header.addWidget(self.ack)
        self.list = QListWidget()
        self.list.setAccessibleName('Private activity')
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(header)
        layout.addWidget(self.list)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(90)
        self.timer.timeout.connect(self.refresh)
        self.kind.currentIndexChanged.connect(self.refresh)
        self.list.currentItemChanged.connect(self._sync_button)
        panel.activity_changed.connect(self._schedule_refresh)
        self.refresh()

    def _schedule_refresh(self):
        if self.isVisible() and not self.timer.isActive():
            self.timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def refresh(self, *_):
        selected = self.list.currentItem()
        selected_id = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        scrollbar = self.list.verticalScrollBar()
        offset = scrollbar.value()
        visible = self.panel.preferences.activity_types
        pins = self.panel.activities.pinned(visible)
        pinned_view = self.kind.currentIndex() == 0
        self.kind.setItemText(0, f'Pinned ({len(pins)})')
        self.ack.setVisible(pinned_view)
        rows = pins if pinned_view else self.panel.activities.recent(visible)
        self.list.clear()
        for row in rows:
            item = QListWidgetItem(f'{row.platform} · {row.kind}   {row.summary}', self.list)
            item.setData(Qt.ItemDataRole.UserRole, row.id)
            if row.id == selected_id:
                self.list.setCurrentItem(item)
        if rows and self.list.currentItem() is None:
            self.list.setCurrentRow(0)
        if not rows:
            item = QListWidgetItem('No pinned activity' if pinned_view else 'No recent activity', self.list)
            item.setFlags(Qt.ItemFlag.NoItemFlags)
        scrollbar.setValue(offset)
        self._sync_button()

    def _sync_button(self, *_):
        item = self.list.currentItem()
        self.ack.setEnabled(self.kind.currentIndex() == 0 and item is not None
                            and item.data(Qt.ItemDataRole.UserRole) is not None)

    def _acknowledge(self):
        item = self.list.currentItem()
        if self.kind.currentIndex() == 0 and item is not None:
            key = item.data(Qt.ItemDataRole.UserRole)
            if key is not None:
                self.panel.acknowledge(key)
                self.refresh()
