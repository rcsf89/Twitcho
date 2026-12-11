from typing import List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .config import AppConfig
from .i18n import tr
from .player_engine import PlayerEngine


class _StreamTile(QWidget):
    """Single tile inside the Multi-Stream grid with embedded MPV player and 1-click audio focus."""

    def __init__(self, config: AppConfig, index: int, on_focus_audio, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.index = index
        self.on_focus_audio = on_focus_audio
        self.setStyleSheet("background-color:#111117; border:1px solid #282834; border-radius:6px;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        hdr = QHBoxLayout()
        hdr.setContentsMargins(4, 2, 4, 2)
        self.lbl_name = QLabel(f"Stream #{index + 1}")
        self.lbl_name.setStyleSheet("font-weight:700; color:#efeff1; border:none;")
        hdr.addWidget(self.lbl_name, 1)

        self.btn_audio = QPushButton(tr("multi.muted"))
        self.btn_audio.setFixedHeight(26)
        self.btn_audio.clicked.connect(lambda: self.on_focus_audio(self.index))
        hdr.addWidget(self.btn_audio)
        layout.addLayout(hdr)

        self.player = PlayerEngine(config, self)
        layout.addWidget(self.player, 1)

    def start_channel(self, channel: str, quality: str, muted: bool) -> None:
        self.lbl_name.setText(f"🟢 {channel}")
        self.player.play_channel(channel, quality)
        self.set_audio_active(not muted)

    def set_audio_active(self, active: bool) -> None:
        self.player.set_muted(not active)
        if active:
            self.btn_audio.setText(tr("multi.audio_active"))
            self.btn_audio.setObjectName("PrimaryBtn")
        else:
            self.btn_audio.setText(tr("multi.muted"))
            self.btn_audio.setObjectName("")
        self.btn_audio.style().unpolish(self.btn_audio)
        self.btn_audio.style().polish(self.btn_audio)

    def shutdown(self) -> None:
        self.player.shutdown()


class MultiStreamDialog(QDialog):
    """Watch 2 to 4 Twitch streams simultaneously in a GPU-accelerated grid."""

    def __init__(self, config: AppConfig, initial_channel: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.config = config
        self.setWindowTitle(tr("multi.title"))
        self.resize(1360, 800)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowMinMaxButtonsHint
            | Qt.WindowType.WindowCloseButtonHint
        )

        self._tiles: List[_StreamTile] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.addWidget(QLabel(tr("multi.channels_lbl")))

        self.ed_channels = QLineEdit()
        self.ed_channels.setPlaceholderText(tr("multi.channels_placeholder"))
        if initial_channel:
            self.ed_channels.setText(initial_channel)
        self.ed_channels.returnPressed.connect(self.load_grid)
        bar.addWidget(self.ed_channels, 1)

        self.cmb_qual = QComboBox()
        self.cmb_qual.addItem(tr("multi.qual_720"), "720p60")
        self.cmb_qual.addItem("1080p60", "1080p60")
        self.cmb_qual.addItem(tr("multi.qual_480"), "480p")
        self.cmb_qual.addItem(tr("multi.qual_best"), "best")
        bar.addWidget(self.cmb_qual)

        btn_go = QPushButton(tr("multi.load"))
        btn_go.setObjectName("PrimaryBtn")
        btn_go.clicked.connect(self.load_grid)
        bar.addWidget(btn_go)

        root.addLayout(bar)

        self.grid_container = QWidget(self)
        self.grid_layout = QGridLayout(self.grid_container)
        self.grid_layout.setContentsMargins(0, 0, 0, 0)
        self.grid_layout.setSpacing(6)
        root.addWidget(self.grid_container, 1)

        hint = QLabel(tr("multi.hint"))
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.grid_layout.addWidget(hint, 0, 0)

    def _clear_tiles(self) -> None:
        for t in self._tiles:
            t.shutdown()
            t.setParent(None)
            t.deleteLater()
        self._tiles.clear()
        while self.grid_layout.count():
            item = self.grid_layout.takeAt(0)
            w = item.widget()
            if w:
                w.setParent(None)
                w.deleteLater()

    def load_grid(self) -> None:
        raw = self.ed_channels.text().replace(",", " ")
        channels = []
        for token in raw.split():
            c = token.strip().lower()
            for p in ("https://www.twitch.tv/", "http://www.twitch.tv/", "twitch.tv/"):
                if c.startswith(p):
                    c = c[len(p) :]
            c = c.split("/")[0].split("?")[0].strip()
            if c and c not in channels:
                channels.append(c)
        channels = channels[:4]
        if not channels:
            return

        self._clear_tiles()
        qual = str(self.cmb_qual.currentData() or "720p60")

        cols = 2 if len(channels) >= 2 else 1
        for idx, ch in enumerate(channels):
            tile = _StreamTile(self.config, idx, self._focus_audio, self.grid_container)
            r = idx // cols
            c = idx % cols
            self.grid_layout.addWidget(tile, r, c)
            self._tiles.append(tile)
            tile.start_channel(ch, qual, muted=(idx != 0))

    def _focus_audio(self, active_idx: int) -> None:
        for i, tile in enumerate(self._tiles):
            tile.set_audio_active(i == active_idx)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._clear_tiles()
        super().closeEvent(event)
