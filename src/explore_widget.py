import json
import threading
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .config import AppConfig
from .i18n import SUPPORTED_LANGUAGES, get_language, tr


def _fmt_num(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def _lang_display_name(code: str) -> str:
    for c, name in SUPPORTED_LANGUAGES:
        if c == code:
            return name
    return code.upper()


class _StreamCard(QFrame):
    """Clickable live stream card with real-time thumbnail, viewer badge, game and title."""

    clicked = Signal(str)
    _thumb_loaded = Signal(bytes)

    def __init__(self, stream: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.login = str(stream.get("user_login") or "").lower()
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

        name = str(stream.get("user_name") or self.login)
        viewers = _fmt_num(int(stream.get("viewer_count") or 0))
        game = str(stream.get("game_name") or "")
        title = str(stream.get("title") or "")

        row1 = QHBoxLayout()
        lbl_name = QLabel(f"<b>{name}</b>")
        lbl_name.setStyleSheet("border:none; color:#efeff1; font-size:13px;")
        lbl_view = QLabel(f"🔴 {viewers}")
        lbl_view.setStyleSheet("border:none; color:#ff6b6b; font-size:12px; font-weight:700;")
        row1.addWidget(lbl_name, 1)
        row1.addWidget(lbl_view)
        layout.addLayout(row1)

        lbl_title = QLabel(title[:58] + ("..." if len(title) > 58 else ""))
        lbl_title.setStyleSheet("border:none; color:#c8c8d4; font-size:12px;")
        lbl_title.setToolTip(title)
        layout.addWidget(lbl_title)

        lbl_game = QLabel(game or "Twitch")
        lbl_game.setStyleSheet("border:none; color:#a970ff; font-size:11.5px; font-weight:600;")
        layout.addWidget(lbl_game)

        self._thumb_loaded.connect(self._apply_thumb)
        thumb_tmpl = str(stream.get("thumbnail_url") or "")
        if thumb_tmpl:
            thumb_url = thumb_tmpl.replace("{width}", "320").replace("{height}", "180")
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
            self.lbl_thumb.setPixmap(
                pix.scaled(
                    self.lbl_thumb.size(),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.login:
            self.clicked.emit(self.login)
        super().mousePressEvent(event)


class ExploreWidget(QWidget):
    """Visual Twitch Directory / Top Live Streams explorer using official Helix API."""

    channel_selected = Signal(str)
    login_requested = Signal()
    _data_loaded = Signal(list, list, str)

    def __init__(self, config: AppConfig, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.config = config
        self._lang = ""
        self._game_id = ""
        self._busy = False

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Header + Language Filters
        hdr = QHBoxLayout()
        self.lbl_title = QLabel()
        hdr.addWidget(self.lbl_title)
        hdr.addStretch()

        self.btn_global = QPushButton()
        self.btn_global.setObjectName("PrimaryBtn")
        self.btn_global.clicked.connect(lambda: self._set_filter("", ""))

        self.btn_lang = QPushButton()
        self.btn_lang.clicked.connect(lambda: self._set_filter(get_language(), ""))

        self.btn_ref = QPushButton()
        self.btn_ref.clicked.connect(self.refresh)

        for b in (self.btn_global, self.btn_lang, self.btn_ref):
            hdr.addWidget(b)
        root.addLayout(hdr)

        # Top Categories Bar
        self.games_row = QHBoxLayout()
        self.games_row.setSpacing(6)
        root.addLayout(self.games_row)

        self.lbl_info = QLabel()
        self.lbl_info.setStyleSheet("color:#adadb8; font-size:12px;")
        root.addWidget(self.lbl_info)

        # Scrollable Grid of Stream Cards
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea { border:none; background:transparent; }")

        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setSpacing(12)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.scroll.setWidget(self.grid_host)
        root.addWidget(self.scroll, 1)

        self._data_loaded.connect(self._render_results)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.lbl_title.setText(f"<h3 style='color:#a970ff; margin:0;'>{tr('explore.title')}</h3>")
        self.btn_global.setText(tr("explore.btn_global"))
        self.btn_lang.setText(tr("explore.btn_lang", lang_name=_lang_display_name(get_language())))
        self.btn_ref.setText(tr("explore.btn_refresh"))
        if not self._busy and not self.lbl_info.text():
            self.lbl_info.setText(tr("explore.loading_init"))

    def _set_filter(self, lang: str, game_id: str) -> None:
        self._lang = lang
        self._game_id = game_id
        self.btn_global.setObjectName("PrimaryBtn" if (lang == "" and not game_id) else "")
        self.btn_lang.setObjectName("PrimaryBtn" if (lang != "" and not game_id) else "")
        for b in (self.btn_global, self.btn_lang):
            b.style().unpolish(b)
            b.style().polish(b)
        self.refresh()

    def refresh(self) -> None:
        tok = str(self.config.get("chat_oauth", "")).strip()
        if tok.lower().startswith("oauth:"):
            tok = tok[6:].strip()
        cid = str(self.config.get("twitch_client_id", "")).strip()

        if not (tok and cid):
            self._show_login_prompt()
            return
        if self._busy:
            return
        self._busy = True
        self.lbl_info.setText(tr("explore.loading"))
        threading.Thread(
            target=self._worker,
            args=(tok, cid, self._lang, self._game_id),
            daemon=True,
        ).start()

    def _worker(self, tok: str, cid: str, lang: str, game_id: str) -> None:
        headers = {
            "Authorization": f"Bearer {tok}",
            "Client-Id": cid,
            "User-Agent": "TwitchoDesktop/1.0",
        }
        streams: List[Dict[str, Any]] = []
        games: List[Dict[str, Any]] = []
        err = ""
        try:
            params = ["first=24"]
            if lang:
                params.append(f"language={urllib.parse.quote(lang)}")
            if game_id:
                params.append(f"game_id={urllib.parse.quote(game_id)}")
            s_url = "https://api.twitch.tv/helix/streams?" + "&".join(params)
            with urllib.request.urlopen(urllib.request.Request(s_url, headers=headers), timeout=10) as r:
                streams = json.loads(r.read().decode("utf-8")).get("data") or []

            g_url = "https://api.twitch.tv/helix/games/top?first=8"
            with urllib.request.urlopen(urllib.request.Request(g_url, headers=headers), timeout=10) as r:
                games = json.loads(r.read().decode("utf-8")).get("data") or []
        except Exception as exc:
            err = str(exc)
        finally:
            self._busy = False
        self._data_loaded.emit(streams, games, err)

    def _clear_grid(self) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w:
                w.setParent(None)
                w.deleteLater()

    def _clear_games(self) -> None:
        while self.games_row.count():
            item = self.games_row.takeAt(0)
            w = item.widget()
            if w:
                w.setParent(None)
                w.deleteLater()

    def _show_login_prompt(self) -> None:
        self._clear_grid()
        self._clear_games()
        self.lbl_info.setText(tr("explore.login_prompt"))
        btn = QPushButton(tr("explore.login_btn"))
        btn.setObjectName("PrimaryBtn")
        btn.setFixedHeight(38)
        btn.clicked.connect(self.login_requested.emit)
        self.grid.addWidget(btn, 0, 0)

    def _render_results(self, streams: List[Dict[str, Any]], games: List[Dict[str, Any]], err: str) -> None:
        self._clear_grid()
        self._clear_games()

        if err:
            self.lbl_info.setText(tr("explore.err", err=err))
            return

        for g in games:
            gid = str(g.get("id") or "")
            gname = str(g.get("name") or "")
            if not gid or not gname:
                continue
            pill = QPushButton(gname[:18])
            if gid == self._game_id:
                pill.setObjectName("AccentBtn")
            pill.clicked.connect(lambda _=False, target=gid: self._set_filter(self._lang, target))
            self.games_row.addWidget(pill)
        self.games_row.addStretch()

        if not streams:
            self.lbl_info.setText(tr("explore.empty"))
            return

        self.lbl_info.setText(tr("explore.found", count=len(streams)))
        cols = max(1, (self.width() - 40) // 300)
        for idx, st in enumerate(streams):
            card = _StreamCard(st, self.grid_host)
            card.clicked.connect(self.channel_selected.emit)
            self.grid.addWidget(card, idx // cols, idx % cols)
