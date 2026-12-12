import threading
import urllib.request
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .config import AppConfig
from .i18n import tr
from .twitch_api import ChannelVodsFetcher


def _fmt_num(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def _fmt_duration(seconds: int) -> str:
    s = max(0, int(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{sec:02d}"
    return f"{m}:{sec:02d}"


def _fmt_date(iso_str: str) -> str:
    if len(iso_str) >= 10:
        return iso_str[:10]
    return iso_str


class _VodCard(QFrame):
    """Clickable Twitch VOD card with thumbnail, duration, views, date, game and title."""

    clicked = Signal(dict)
    _thumb_loaded = Signal(bytes)

    def __init__(self, vod: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.vod = vod
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(285)
        self.setStyleSheet(
            "QFrame { background-color:#181820; border:1px solid #2a2a38; border-radius:8px; }"
            "QFrame:hover { border-color:#9147ff; background-color:#1f1f2b; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.lbl_thumb = QLabel(tr("explore.thumb_loading"))
        self.lbl_thumb.setFixedSize(268, 150)
        self.lbl_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_thumb.setStyleSheet("background-color:#0e0e13; border:none; border-radius:6px; color:#666;")
        layout.addWidget(self.lbl_thumb)

        dur = _fmt_duration(int(vod.get("duration") or 0))
        views = _fmt_num(int(vod.get("views") or 0))
        date_str = _fmt_date(str(vod.get("published_at") or ""))
        game = str(vod.get("game") or "")
        title = str(vod.get("title") or "")

        row1 = QHBoxLayout()
        lbl_dur = QLabel(f"⏱ {dur}")
        lbl_dur.setStyleSheet("border:none; color:#efeff1; font-size:12px; font-weight:700;")
        lbl_meta = QLabel(f"👁 {views}  •  {date_str}")
        lbl_meta.setStyleSheet("border:none; color:#adadb8; font-size:11.5px;")
        row1.addWidget(lbl_dur)
        row1.addStretch(1)
        row1.addWidget(lbl_meta)
        layout.addLayout(row1)

        lbl_title = QLabel(title[:58] + ("..." if len(title) > 58 else ""))
        lbl_title.setStyleSheet("border:none; color:#efeff1; font-size:12.5px; font-weight:600;")
        lbl_title.setToolTip(title)
        layout.addWidget(lbl_title)

        lbl_game = QLabel(game or str(vod.get("display_name") or "Twitch VOD"))
        lbl_game.setStyleSheet("border:none; color:#a970ff; font-size:11.5px; font-weight:600;")
        layout.addWidget(lbl_game)

        self._thumb_loaded.connect(self._apply_thumb)
        thumb_url = str(vod.get("thumbnail") or "")
        if thumb_url:
            threading.Thread(target=self._fetch_thumb, args=(thumb_url,), daemon=True).start()

    def _fetch_thumb(self, url: str) -> None:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "TwitchoDesktop/1.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = resp.read()
            if data:
                self._thumb_loaded.emit(data)
        except Exception:
            pass

    def _apply_thumb(self, data: bytes) -> None:
        pix = QPixmap()
        if pix.loadFromData(data):
            scaled = pix.scaled(
                self.lbl_thumb.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.lbl_thumb.setPixmap(scaled)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.vod)
        super().mousePressEvent(event)


class VodBrowserWidget(QWidget):
    """Browse and launch past broadcasts, highlights and uploads (VODs) for any Twitch channel."""

    vod_selected = Signal(dict)

    def __init__(self, config: AppConfig, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.config = config
        self._current_channel = ""
        self._fetcher = ChannelVodsFetcher(self)
        self._fetcher.vods_loaded.connect(self._render_results)

        self.setStyleSheet("background-color:#0e0e13;")
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header & Search Bar
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self.lbl_title = QLabel(tr("vod.browser_title"))
        self.lbl_title.setStyleSheet("font-size:18px; font-weight:800; color:#efeff1;")
        hdr.addWidget(self.lbl_title)
        hdr.addStretch(1)

        self.ed_channel = QLineEdit()
        self.ed_channel.setPlaceholderText(tr("vod.search_placeholder"))
        self.ed_channel.setMinimumWidth(210)
        self.ed_channel.setMaximumWidth(280)
        self.ed_channel.returnPressed.connect(self._on_search)
        hdr.addWidget(self.ed_channel)

        self.cmb_type = QComboBox()
        self.cmb_type.setMinimumWidth(145)
        self._populate_types()
        self.cmb_type.currentIndexChanged.connect(self._on_search)
        hdr.addWidget(self.cmb_type)

        self.btn_search = QPushButton(tr("vod.search_btn"))
        self.btn_search.setObjectName("PrimaryBtn")
        self.btn_search.clicked.connect(self._on_search)
        hdr.addWidget(self.btn_search)
        root.addLayout(hdr)

        self.lbl_status = QLabel(tr("vod.hint"))
        self.lbl_status.setStyleSheet("color:#adadb8; font-size:12.5px;")
        root.addWidget(self.lbl_status)

        # Scrollable VOD Grid
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea { border:none; background:transparent; }")
        self.grid_host = QWidget()
        self.grid_host.setStyleSheet("background:transparent;")
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 4, 0, 12)
        self.grid.setSpacing(12)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.scroll.setWidget(self.grid_host)
        root.addWidget(self.scroll, 1)

    def _populate_types(self) -> None:
        current = self.cmb_type.currentData() or "ARCHIVE"
        self.cmb_type.blockSignals(True)
        self.cmb_type.clear()
        self.cmb_type.addItem(tr("vod.type_archive"), "ARCHIVE")
        self.cmb_type.addItem(tr("vod.type_highlight"), "HIGHLIGHT")
        self.cmb_type.addItem(tr("vod.type_upload"), "UPLOAD")
        self.cmb_type.addItem(tr("vod.type_all"), "ALL")
        idx = self.cmb_type.findData(current)
        if idx >= 0:
            self.cmb_type.setCurrentIndex(idx)
        self.cmb_type.blockSignals(False)

    def retranslate_ui(self) -> None:
        self.lbl_title.setText(tr("vod.browser_title"))
        self.ed_channel.setPlaceholderText(tr("vod.search_placeholder"))
        self.btn_search.setText(tr("vod.search_btn"))
        self._populate_types()
        if not self._current_channel:
            self.lbl_status.setText(tr("vod.hint"))

    def load_channel(self, channel: str) -> None:
        clean = channel.strip().lower()
        if not clean:
            return
        self.ed_channel.setText(clean)
        self._on_search()

    def _on_search(self) -> None:
        ch = self.ed_channel.text().strip()
        if not ch:
            return
        self._current_channel = ch
        btype = str(self.cmb_type.currentData() or "ARCHIVE")
        self.lbl_status.setText(tr("vod.fetching", channel=ch))
        self._clear_grid()
        self._fetcher.fetch(ch, broadcast_type=btype, limit=30)

    def _clear_grid(self) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _render_results(self, channel: str, vods: List[Dict[str, Any]], err: str) -> None:
        self._clear_grid()
        if err:
            self.lbl_status.setText(tr("vod.fetch_err", err=err))
            return
        if not vods:
            self.lbl_status.setText(tr("vod.empty", channel=channel))
            return

        self.lbl_status.setText(tr("vod.found_count", count=len(vods), channel=channel))
        cols = max(2, (self.width() - 40) // 300)
        for idx, vod in enumerate(vods):
            card = _VodCard(vod, self.grid_host)
            card.clicked.connect(self.vod_selected.emit)
            self.grid.addWidget(card, idx // cols, idx % cols)
