from typing import Any, Dict, List, Optional, Set

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QColor, QFont, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QPushButton,
    QSlider,
    QSplitter,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .chat_widget import TwitchChatWidget
from .config import AppConfig
from .dialogs import FxStudioDialog, SettingsDialog
from .explore_widget import ExploreWidget
from .i18n import tr
from .login_dialog import QuickLoginDialog
from .multistream import MultiStreamDialog
from .player_engine import PlayerEngine
from .twitch_api import ChannelStatusFetcher, FollowedStreamsFetcher
from .vod_widget import VodBrowserWidget, _fmt_duration


def _make_app_icon() -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#9147ff"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(2, 2, 60, 60, 14, 14)
    p.setPen(QColor("#ffffff"))
    p.setFont(QFont("Segoe UI", 24, QFont.Weight.Bold))
    p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "TW")
    p.end()
    return QIcon(pix)


def _format_viewers(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


class TwitchoMainWindow(QMainWindow):
    """Main unified desktop window: Favorites Sidebar + 1440p MPV/Streamlink Player + 7TV/BTTV Chat."""

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self.setWindowTitle(tr("app.title"))
        self.setWindowIcon(_make_app_icon())
        self.resize(1460, 840)

        self._theater_mode = False
        self._video_fullscreen = False
        self._pip_mode = False
        self._pre_pip_geometry: Optional[QRect] = None
        self._fx_dialog: Optional[FxStudioDialog] = None
        self._multi_dialog: Optional[MultiStreamDialog] = None
        self._chat_overlay_win: Optional[QWidget] = None
        self._last_status_cache: List[Dict[str, Any]] = []
        self._followed_cache: List[Dict[str, Any]] = []
        self._known_live_channels: Set[str] = set()
        self._initial_poll_done = False
        self._last_notified_channel: str = ""

        # Root container
        central = QWidget(self)
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # 1. Top Bar
        self.top_bar = self._build_top_bar()
        root_layout.addWidget(self.top_bar)

        # 2. Main 3-column Splitter
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)

        self.sidebar = self._build_sidebar()
        self.center_pane = self._build_center_pane()
        self.chat_widget = TwitchChatWidget(self.config, self)
        self.chat_widget.setMinimumWidth(280)

        self.splitter.addWidget(self.sidebar)
        self.splitter.addWidget(self.center_pane)
        self.splitter.addWidget(self.chat_widget)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([225, 895, 340])

        root_layout.addWidget(self.splitter, 1)

        # Background Live Status Polling for Favorites & Followed Channels
        self.status_fetcher = ChannelStatusFetcher(self)
        self.status_fetcher.status_updated.connect(self._on_favorites_status)

        self.followed_fetcher = FollowedStreamsFetcher(self)
        self.followed_fetcher.followed_updated.connect(self._on_followed_status)

        self._fav_timer = QTimer(self)
        self._fav_timer.setInterval(60_000)
        self._fav_timer.timeout.connect(self.refresh_all_channels)
        self._fav_timer.start()

        self._setup_shortcuts()
        self._setup_tray()
        self._update_account_button()
        self._render_favorites_initial()
        self.refresh_all_channels()

        # Optionally restore last channel name into search input for quick resume
        last_ch = str(self.config.get("last_channel", "")).strip()
        if last_ch:
            self.ed_channel.setText(last_ch)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_top_bar(self) -> QWidget:
        bar = QWidget(self)
        bar.setObjectName("TopBar")
        bar.setFixedHeight(50)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(8)

        self.btn_toggle_side = QPushButton("☰")
        self.btn_toggle_side.setToolTip(tr("nav.toggle_sidebar_tip"))
        self.btn_toggle_side.setFixedWidth(36)
        self.btn_toggle_side.clicked.connect(self.toggle_sidebar)
        layout.addWidget(self.btn_toggle_side)

        brand = QLabel("TWITCHO")
        brand.setObjectName("BrandLabel")
        layout.addWidget(brand)

        self.ed_channel = QLineEdit()
        self.ed_channel.setPlaceholderText(tr("nav.channel_placeholder"))
        self.ed_channel.setMinimumWidth(250)
        self.ed_channel.setMaximumWidth(360)
        self.ed_channel.returnPressed.connect(self._on_open_from_input)
        layout.addWidget(self.ed_channel)

        self.btn_watch = QPushButton(tr("nav.watch"))
        self.btn_watch.setObjectName("PrimaryBtn")
        self.btn_watch.clicked.connect(self._on_open_from_input)
        layout.addWidget(self.btn_watch)

        self.btn_fav = QPushButton(tr("nav.fav"))
        self.btn_fav.setToolTip(tr("nav.fav_tip"))
        self.btn_fav.clicked.connect(self._toggle_current_favorite)
        layout.addWidget(self.btn_fav)

        self.btn_explore = QPushButton(tr("nav.explore"))
        self.btn_explore.setToolTip(tr("nav.explore_tip"))
        self.btn_explore.clicked.connect(self.toggle_explore)
        layout.addWidget(self.btn_explore)

        self.btn_vods = QPushButton(tr("nav.vods"))
        self.btn_vods.setToolTip(tr("nav.vods_tip"))
        self.btn_vods.clicked.connect(self.toggle_vods)
        layout.addWidget(self.btn_vods)

        self.btn_multi = QPushButton(tr("nav.multi"))
        self.btn_multi.setToolTip(tr("nav.multi_tip"))
        self.btn_multi.clicked.connect(self.open_multistream)
        layout.addWidget(self.btn_multi)

        layout.addStretch(1)

        self.lbl_telemetry = QLabel("")
        self.lbl_telemetry.setObjectName("TelemetryBadge")
        self.lbl_telemetry.setVisible(False)
        layout.addWidget(self.lbl_telemetry)

        self.cmb_quality = QComboBox()
        self.cmb_quality.setMinimumWidth(165)
        self._reset_quality_dropdown()
        self.cmb_quality.currentIndexChanged.connect(self._on_quality_selected)
        layout.addWidget(self.cmb_quality)

        self.btn_fx = QPushButton(tr("nav.fx"))
        self.btn_fx.setObjectName("AccentBtn")
        self.btn_fx.setToolTip(tr("nav.fx_tip"))
        self.btn_fx.clicked.connect(self.open_fx_studio)
        layout.addWidget(self.btn_fx)

        self.btn_account = QPushButton(tr("nav.login"))
        self.btn_account.setObjectName("PrimaryBtn")
        self.btn_account.setToolTip(tr("nav.login_tip"))
        self.btn_account.clicked.connect(self._on_account_button_clicked)
        layout.addWidget(self.btn_account)

        self.btn_settings = QPushButton("⚙")
        self.btn_settings.setToolTip(tr("nav.settings_tip"))
        self.btn_settings.setFixedWidth(36)
        self.btn_settings.clicked.connect(self.open_settings)
        layout.addWidget(self.btn_settings)

        self.btn_toggle_chat = QPushButton("💬")
        self.btn_toggle_chat.setToolTip(tr("nav.toggle_chat_tip"))
        self._reset_quality_dropdown(getattr(self, "_detected_qualities", None))
        self.btn_toggle_chat.setFixedWidth(38)
        self.btn_toggle_chat.clicked.connect(self.toggle_chat)
        layout.addWidget(self.btn_toggle_chat)

        return bar

    def _build_sidebar(self) -> QWidget:
        side = QWidget(self)
        side.setObjectName("Sidebar")
        side.setMinimumWidth(185)
        side.setMaximumWidth(310)
        layout = QVBoxLayout(side)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        hdr = QHBoxLayout()
        self.lbl_side_favs = QLabel(tr("sidebar.favorites"))
        self.lbl_side_favs.setStyleSheet("font-weight:700; font-size:11.5px; color:#adadb8; letter-spacing:0.6px;")
        hdr.addWidget(self.lbl_side_favs)
        hdr.addStretch()

        self.btn_side_ref = QPushButton("↻")
        self.btn_side_ref.setFixedSize(28, 26)
        self.btn_side_ref.setToolTip(tr("sidebar.refresh_tip"))
        self.btn_side_ref.clicked.connect(self.refresh_all_channels)
        hdr.addWidget(self.btn_side_ref)
        layout.addLayout(hdr)

        add_row = QHBoxLayout()
        self.ed_add_fav = QLineEdit()
        self.ed_add_fav.setPlaceholderText(tr("sidebar.add_placeholder"))
        self.ed_add_fav.returnPressed.connect(self._add_favorite_from_sidebar)
        btn_add = QPushButton("+")
        btn_add.setFixedWidth(30)
        btn_add.clicked.connect(self._add_favorite_from_sidebar)
        add_row.addWidget(self.ed_add_fav, 1)
        add_row.addWidget(btn_add)
        layout.addLayout(add_row)

        self.fav_list = QListWidget(side)
        self.fav_list.itemClicked.connect(self._on_favorite_clicked)
        self.fav_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.fav_list.customContextMenuRequested.connect(self._on_favorite_context_menu)
        layout.addWidget(self.fav_list, 1)

        return side

    def _build_center_pane(self) -> QWidget:
        pane = QWidget(self)
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.center_stack = QStackedWidget(pane)

        self.player = PlayerEngine(self.config, pane)
        self.player.status_changed.connect(self._on_player_status)
        self.player.stats_changed.connect(self._on_player_stats)
        self.player.qualities_detected.connect(self._on_qualities_detected)
        self.player.pause_state_changed.connect(self._on_pause_changed)
        self.player.playback_time_changed.connect(self._on_vod_time_changed)
        self.player.vod_mode_changed.connect(self._on_vod_mode_changed)

        self.explore_widget = ExploreWidget(self.config, pane)
        self.explore_widget.channel_selected.connect(self.open_channel)
        self.explore_widget.login_requested.connect(self.open_quick_login)

        self.vod_widget = VodBrowserWidget(self.config, pane)
        self.vod_widget.vod_selected.connect(self.open_vod)

        self.center_stack.addWidget(self.player)
        self.center_stack.addWidget(self.explore_widget)
        self.center_stack.addWidget(self.vod_widget)
        self.center_stack.setCurrentWidget(self.player)
        layout.addWidget(self.center_stack, 1)

        # VOD Seek Bar (visible only during VOD playback)
        self._vod_seeking = False
        self._vod_duration = 0.0
        self.vod_bar = QWidget(pane)
        self.vod_bar.setObjectName("ControlBar")
        self.vod_bar.setFixedHeight(34)
        self.vod_bar.setVisible(False)
        vctrl = QHBoxLayout(self.vod_bar)
        vctrl.setContentsMargins(10, 2, 10, 2)
        vctrl.setSpacing(8)

        self.btn_seek_back = QPushButton("⏪ 10s")
        self.btn_seek_back.setFixedHeight(24)
        self.btn_seek_back.clicked.connect(lambda: self.player.seek_relative(-10.0))
        vctrl.addWidget(self.btn_seek_back)

        self.lbl_vod_pos = QLabel("0:00")
        self.lbl_vod_pos.setStyleSheet("color:#efeff1; font-size:11.5px; font-weight:600;")
        self.lbl_vod_pos.setFixedWidth(54)
        self.lbl_vod_pos.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        vctrl.addWidget(self.lbl_vod_pos)

        self.sl_vod_seek = QSlider(Qt.Orientation.Horizontal)
        self.sl_vod_seek.setRange(0, 1000)
        self.sl_vod_seek.sliderPressed.connect(self._on_vod_slider_pressed)
        self.sl_vod_seek.sliderReleased.connect(self._on_vod_slider_released)
        self.sl_vod_seek.sliderMoved.connect(self._on_vod_slider_moved)
        vctrl.addWidget(self.sl_vod_seek, 1)

        self.lbl_vod_dur = QLabel("0:00")
        self.lbl_vod_dur.setStyleSheet("color:#adadb8; font-size:11.5px;")
        self.lbl_vod_dur.setFixedWidth(54)
        vctrl.addWidget(self.lbl_vod_dur)

        self.btn_seek_fwd = QPushButton("10s ⏩")
        self.btn_seek_fwd.setFixedHeight(24)
        self.btn_seek_fwd.clicked.connect(lambda: self.player.seek_relative(10.0))
        vctrl.addWidget(self.btn_seek_fwd)

        self.cmb_vod_speed = QComboBox()
        self.cmb_vod_speed.setFixedWidth(68)
        for spd in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            self.cmb_vod_speed.addItem(f"{spd:g}x", spd)
        self.cmb_vod_speed.setCurrentIndex(2)
        self.cmb_vod_speed.currentIndexChanged.connect(self._on_vod_speed_changed)
        vctrl.addWidget(self.cmb_vod_speed)

        layout.addWidget(self.vod_bar)

        # Bottom Controls
        self.control_bar = QWidget(pane)
        self.control_bar.setObjectName("ControlBar")
        self.control_bar.setFixedHeight(44)
        ctrl = QHBoxLayout(self.control_bar)
        ctrl.setContentsMargins(10, 4, 10, 4)
        ctrl.setSpacing(8)

        self.btn_pause = QPushButton("⏸")
        self.btn_pause.setFixedWidth(36)
        self.btn_pause.setToolTip(tr("controls.pause_tip"))
        self.btn_pause.clicked.connect(self.player.toggle_pause)
        ctrl.addWidget(self.btn_pause)

        self.btn_reload = QPushButton(tr("controls.live"))
        self.btn_reload.setToolTip(tr("controls.live_tip"))
        self.btn_reload.clicked.connect(self.player.reload_stream)
        ctrl.addWidget(self.btn_reload)

        self.btn_mute = QPushButton("🔇" if self.config.get("muted", False) else "🔊")
        self.btn_mute.setFixedWidth(36)
        self.btn_mute.clicked.connect(self._toggle_mute)
        ctrl.addWidget(self.btn_mute)

        self.sl_volume = QSlider(Qt.Orientation.Horizontal)
        self.sl_volume.setRange(0, 150)
        init_vol = int(self.config.get("volume", 85))
        self.sl_volume.setValue(init_vol)
        self.sl_volume.setFixedWidth(115)
        self.sl_volume.setToolTip(tr("controls.volume_tip"))
        self.sl_volume.valueChanged.connect(self._on_volume_slider)
        ctrl.addWidget(self.sl_volume)

        self.lbl_vol = QLabel(f"{init_vol}%")
        self.lbl_vol.setFixedWidth(38)
        self.lbl_vol.setStyleSheet("color:#adadb8; font-size:12px;")
        ctrl.addWidget(self.lbl_vol)

        self.lbl_status = QLabel(tr("controls.ready"))
        self.lbl_status.setStyleSheet("color:#adadb8; font-size:12px; padding-left:6px;")
        ctrl.addWidget(self.lbl_status, 1)

        self.btn_stats = QPushButton(tr("controls.osd"))
        self.btn_stats.setToolTip(tr("controls.osd_tip"))
        self.btn_stats.clicked.connect(self.player.toggle_stats_osd)
        ctrl.addWidget(self.btn_stats)

        self.btn_pip = QPushButton(tr("controls.pip"))
        self.btn_pip.setToolTip(tr("controls.pip_tip"))
        self.btn_pip.clicked.connect(self.toggle_pip_mode)
        ctrl.addWidget(self.btn_pip)

        self.btn_fs_overlay = QPushButton(tr("controls.fs_overlay"))
        self.btn_fs_overlay.setCheckable(True)
        self.btn_fs_overlay.setChecked(bool(self.config.get("fullscreen_chat_overlay", True)))
        self.btn_fs_overlay.setToolTip(tr("controls.fs_overlay_tip"))
        self.btn_fs_overlay.toggled.connect(self._on_fs_overlay_toggled)
        ctrl.addWidget(self.btn_fs_overlay)

        self.btn_theater = QPushButton(tr("controls.theater"))
        self.btn_theater.setToolTip(tr("controls.theater_tip"))
        self.btn_theater.clicked.connect(self.toggle_theater_mode)
        ctrl.addWidget(self.btn_theater)

        self.btn_fs = QPushButton(tr("controls.fullscreen"))
        self.btn_fs.setToolTip(tr("controls.fullscreen_tip"))
        self.btn_fs.clicked.connect(self.toggle_video_fullscreen)
        ctrl.addWidget(self.btn_fs)

        layout.addWidget(self.control_bar)
        return pane

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("F11"), self, activated=self.toggle_video_fullscreen)
        QShortcut(QKeySequence("Escape"), self, activated=self._exit_immersive_modes)
        QShortcut(QKeySequence("Alt+T"), self, activated=self.toggle_theater_mode)
        QShortcut(QKeySequence("Alt+P"), self, activated=self.toggle_pip_mode)
        QShortcut(QKeySequence("Alt+O"), self, activated=self._shortcut_toggle_overlay)
        QShortcut(QKeySequence("Alt+C"), self, activated=self.toggle_chat)
        QShortcut(QKeySequence("Alt+S"), self, activated=self.toggle_sidebar)
        QShortcut(QKeySequence("Alt+R"), self, activated=self.player.reload_stream)

    # ------------------------------------------------------------------
    # Channel Opening & Quality Management
    # ------------------------------------------------------------------
    def _clean_channel_name(self, text: str) -> str:
        s = text.strip().lower()
        for p in ("https://www.twitch.tv/", "http://www.twitch.tv/", "twitch.tv/"):
            if s.startswith(p):
                s = s[len(p) :]
        return s.split("/")[0].split("?")[0].strip()

    def _on_open_from_input(self) -> None:
        raw = self.ed_channel.text().strip()
        if "twitch.tv/videos/" in raw.lower():
            vid = raw.lower().split("twitch.tv/videos/", 1)[1].split("?")[0].split("/")[0].strip()
            vid = "".join(c for c in vid if c.isdigit())
            if vid:
                self.open_vod({"id": vid, "title": f"VOD #{vid}", "channel": ""})
                return
        ch = self._clean_channel_name(raw)
        if ch:
            self.open_channel(ch)

    def _set_nav_active(self, active_btn: Optional[QPushButton] = None) -> None:
        for btn in (self.btn_explore, self.btn_vods):
            btn.setObjectName("PrimaryBtn" if btn is active_btn else "")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def open_channel(self, channel: str) -> None:
        clean = self._clean_channel_name(channel)
        if not clean:
            return
        self.center_stack.setCurrentWidget(self.player)
        self._set_nav_active(None)

        self.ed_channel.setText(clean)
        self.config.set("last_channel", clean)
        self._update_fav_button(clean)

        qual_code = str(self.cmb_quality.currentData() or "best")
        self.player.play_channel(clean, qual_code)
        self.chat_widget.join_channel(clean)

    def open_vod(self, vod: Dict[str, Any]) -> None:
        vid = str(vod.get("id") or "").strip()
        if not vid:
            return
        channel = str(vod.get("channel") or "").strip().lower()
        title = str(vod.get("title") or f"VOD #{vid}")
        self.center_stack.setCurrentWidget(self.player)
        self._set_nav_active(None)

        if channel:
            self.ed_channel.setText(channel)
            self._update_fav_button(channel)
        else:
            self.ed_channel.setText(f"https://www.twitch.tv/videos/{vid}")

        qual_code = str(self.cmb_quality.currentData() or "best")
        self.cmb_vod_speed.blockSignals(True)
        self.cmb_vod_speed.setCurrentIndex(2)
        self.cmb_vod_speed.blockSignals(False)
        self.player.play_vod(vid, qual_code, channel=channel, title=title)

    def toggle_explore(self) -> None:
        if self.center_stack.currentWidget() is self.explore_widget:
            self.center_stack.setCurrentWidget(self.player)
            self._set_nav_active(None)
        else:
            self.center_stack.setCurrentWidget(self.explore_widget)
            self._set_nav_active(self.btn_explore)
            self.explore_widget.refresh()

    def toggle_vods(self) -> None:
        if self.center_stack.currentWidget() is self.vod_widget:
            self.center_stack.setCurrentWidget(self.player)
            self._set_nav_active(None)
        else:
            self.center_stack.setCurrentWidget(self.vod_widget)
            self._set_nav_active(self.btn_vods)
            ch = self.player.current_channel or self._clean_channel_name(self.ed_channel.text())
            if ch and not self.vod_widget.ed_channel.text().strip():
                self.vod_widget.load_channel(ch)

    def open_channel_vods(self, channel: str) -> None:
        clean = self._clean_channel_name(channel)
        if not clean:
            return
        self.center_stack.setCurrentWidget(self.vod_widget)
        self._set_nav_active(self.btn_vods)
        self.vod_widget.load_channel(clean)

    def _on_vod_mode_changed(self, is_vod: bool) -> None:
        self.vod_bar.setVisible(is_vod)
        if not is_vod:
            self._vod_duration = 0.0
            self.lbl_vod_pos.setText("0:00")
            self.lbl_vod_dur.setText("0:00")
            self.sl_vod_seek.setValue(0)

    def _on_vod_time_changed(self, pos: float, dur: float) -> None:
        self._vod_duration = max(0.0, dur)
        if not self._vod_seeking:
            self.lbl_vod_pos.setText(_fmt_duration(int(pos)))
            self.lbl_vod_dur.setText(_fmt_duration(int(dur)))
            if dur > 0:
                val = int(min(1000, max(0, (pos / dur) * 1000)))
                self.sl_vod_seek.blockSignals(True)
                self.sl_vod_seek.setValue(val)
                self.sl_vod_seek.blockSignals(False)

    def _on_vod_slider_pressed(self) -> None:
        self._vod_seeking = True

    def _on_vod_slider_moved(self, val: int) -> None:
        if self._vod_duration > 0:
            target = (val / 1000.0) * self._vod_duration
            self.lbl_vod_pos.setText(_fmt_duration(int(target)))

    def _on_vod_slider_released(self) -> None:
        self._vod_seeking = False
        if self._vod_duration > 0:
            target = (self.sl_vod_seek.value() / 1000.0) * self._vod_duration
            self.player.seek_to(target)

    def _on_vod_speed_changed(self) -> None:
        spd = float(self.cmb_vod_speed.currentData() or 1.0)
        self.player.set_playback_speed(spd)

    def open_multistream(self) -> None:
        if self._multi_dialog is None or not self._multi_dialog.isVisible():
            self._multi_dialog = MultiStreamDialog(
                self.config,
                initial_channel=self.player.current_channel,
                parent=None,
            )
        self._multi_dialog.show()
        self._multi_dialog.raise_()
        self._multi_dialog.activateWindow()

    def _reset_quality_dropdown(self, detected: Optional[List[str]] = None) -> None:
        self._detected_qualities = detected
        saved_pref = str(self.config.get("preferred_quality", "best"))
        self.cmb_quality.blockSignals(True)
        self.cmb_quality.clear()

        self.cmb_quality.addItem(tr("quality.best"), "best")
        if detected:
            for q in detected:
                if q == "audio_only":
                    self.cmb_quality.addItem(tr("quality.audio_only"), "audio_only")
                elif "1440p" in q:
                    self.cmb_quality.addItem(f"✨ {q} (2K HEVC)", q)
                else:
                    self.cmb_quality.addItem(q, q)
        else:
            self.cmb_quality.addItem("✨ 1440p60 (2K HEVC)", "1440p60")
            self.cmb_quality.addItem("1080p60 (Source)", "1080p60")
            self.cmb_quality.addItem("720p60", "720p60")
            self.cmb_quality.addItem("480p", "480p")
            self.cmb_quality.addItem(tr("quality.audio_only"), "audio_only")

        idx = self.cmb_quality.findData(saved_pref)
        self.cmb_quality.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_quality.blockSignals(False)

    def _on_qualities_detected(self, qualities: List[str]) -> None:
        self._reset_quality_dropdown(qualities)

    def _on_quality_selected(self) -> None:
        qual = str(self.cmb_quality.currentData() or "best")
        self.config.set("preferred_quality", qual)
        if self.player.is_vod and self.player.current_vod_id:
            self.player.play_vod(
                self.player.current_vod_id,
                qual,
                channel=self.player.current_channel,
                title=self.player.current_vod_title,
            )
        elif self.player.current_channel:
            self.player.play_channel(self.player.current_channel, qual)

    # ------------------------------------------------------------------
    # Favorites Sidebar Management
    # ------------------------------------------------------------------
    def _get_favorites(self) -> List[str]:
        raw = self.config.get("favorites", [])
        if not isinstance(raw, list):
            return []
        return [str(x).strip().lower() for x in raw if str(x).strip()]

    def _update_fav_button(self, channel: str) -> None:
        is_fav = channel.lower() in self._get_favorites()
        self.btn_fav.setText(tr("nav.fav_active") if is_fav else tr("nav.fav"))

    def _toggle_current_favorite(self) -> None:
        ch = self.player.current_channel or self._clean_channel_name(self.ed_channel.text())
        if not ch:
            return
        favs = self._get_favorites()
        if ch in favs:
            favs.remove(ch)
        else:
            favs.append(ch)
        self.config.set("favorites", favs)
        self._update_fav_button(ch)
        self._render_favorites_initial()
        self.refresh_favorites_status()

    def _add_favorite_from_sidebar(self) -> None:
        ch = self._clean_channel_name(self.ed_add_fav.text())
        if not ch:
            return
        self.ed_add_fav.clear()
        favs = self._get_favorites()
        if ch not in favs:
            favs.append(ch)
            self.config.set("favorites", favs)
            self._update_fav_button(self.player.current_channel)
            self._render_favorites_initial()
            self.refresh_favorites_status()

    def _render_favorites_initial(self) -> None:
        favs = self._get_favorites()
        self.fav_list.clear()
        if not favs:
            hint = QListWidgetItem(tr("sidebar.empty_hint"))
            hint.setFlags(Qt.ItemFlag.NoItemFlags)
            hint.setForeground(QColor("#7a7a8c"))
            self.fav_list.addItem(hint)
            return
        for ch in favs:
            item = QListWidgetItem(f"• {ch}")
            item.setData(Qt.ItemDataRole.UserRole, ch)
            self.fav_list.addItem(item)

    def refresh_all_channels(self) -> None:
        self.refresh_favorites_status()
        self.refresh_followed_status()

    def refresh_favorites_status(self) -> None:
        favs = self._get_favorites()
        if favs:
            self.status_fetcher.refresh(favs)

    def refresh_followed_status(self) -> None:
        uid = str(self.config.get("twitch_user_id", "")).strip()
        cid = str(self.config.get("twitch_client_id", "")).strip()
        tok = str(self.config.get("chat_oauth", "")).strip()
        scopes = self.config.get("twitch_scopes", [])
        has_scope = not scopes or ("user:read:follows" in scopes)
        if uid and cid and tok and has_scope:
            self.followed_fetcher.refresh(uid, cid, tok)
        else:
            self._followed_cache = []

    def _on_followed_status(self, streams: List[Dict[str, Any]]) -> None:
        self._followed_cache = streams
        self._check_and_notify_live(streams)
        self._rebuild_sidebar_list()

    def _on_favorites_status(self, statuses: List[Dict[str, Any]]) -> None:
        self._last_status_cache = statuses
        self._check_and_notify_live([s for s in statuses if s.get("online")])
        self._rebuild_sidebar_list()

    def _rebuild_sidebar_list(self) -> None:
        favs = self._get_favorites()
        self.fav_list.clear()

        if self._followed_cache:
            hdr_f = QListWidgetItem(tr("sidebar.section_followed"))
            hdr_f.setFlags(Qt.ItemFlag.NoItemFlags)
            hdr_f.setForeground(QColor("#a970ff"))
            self.fav_list.addItem(hdr_f)

            for info in self._followed_cache:
                login = info["login"]
                disp = info["display_name"]
                v_str = _format_viewers(int(info["viewers"]))
                game = info.get("game") or "Live"
                title = info.get("title") or ""
                item = QListWidgetItem(f"🟢 {disp}   • {v_str}")
                item.setData(Qt.ItemDataRole.UserRole, login)
                v_num = f"{int(info['viewers']):,}"
                item.setToolTip(f"{disp} — {game}\n{title}\n{tr('sidebar.viewers', count=v_num)}")
                item.setForeground(QColor("#efeff1"))
                self.fav_list.addItem(item)

        if favs:
            if self._followed_cache:
                hdr_s = QListWidgetItem(tr("sidebar.section_favs"))
                hdr_s.setFlags(Qt.ItemFlag.NoItemFlags)
                hdr_s.setForeground(QColor("#adadb8"))
                self.fav_list.addItem(hdr_s)

            rendered_favs = set()
            for info in self._last_status_cache:
                login = info["login"]
                if login not in favs:
                    continue
                rendered_favs.add(login)
                disp = info["display_name"]
                if info["online"]:
                    v_str = _format_viewers(int(info["viewers"]))
                    label = f"🟢 {disp}   • {v_str}"
                    game = info.get("game") or "Live"
                    title = info.get("title") or ""
                    v_num = f"{int(info['viewers']):,}"
                    tooltip = f"{disp} — {game}\n{title}\n{tr('sidebar.viewers', count=v_num)}"
                    color = QColor("#efeff1")
                else:
                    label = f"⚫ {disp}"
                    tooltip = f"{disp} ({tr('sidebar.offline')})"
                    color = QColor("#8a8a99")

                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, login)
                item.setToolTip(tooltip)
                item.setForeground(color)
                self.fav_list.addItem(item)

            for ch in favs:
                if ch not in rendered_favs:
                    item = QListWidgetItem(f"• {ch}")
                    item.setData(Qt.ItemDataRole.UserRole, ch)
                    self.fav_list.addItem(item)
        elif not self._followed_cache:
            hint = QListWidgetItem(tr("sidebar.empty_hint"))
            hint.setFlags(Qt.ItemFlag.NoItemFlags)
            hint.setForeground(QColor("#7a7a8c"))
            self.fav_list.addItem(hint)

    def _on_favorite_clicked(self, item: QListWidgetItem) -> None:
        ch = item.data(Qt.ItemDataRole.UserRole)
        if ch:
            self.open_channel(str(ch))

    def _on_favorite_context_menu(self, pos: QPoint) -> None:
        item = self.fav_list.itemAt(pos)
        if not item:
            return
        ch = item.data(Qt.ItemDataRole.UserRole)
        if not ch:
            return

        menu = QMenu(self)
        act_open = QAction(tr("sidebar.ctx_open", channel=ch), self)
        act_open.triggered.connect(lambda: self.open_channel(str(ch)))
        act_vods = QAction(tr("sidebar.ctx_vods", channel=ch), self)
        act_vods.triggered.connect(lambda: self.open_channel_vods(str(ch)))
        act_rem = QAction(tr("sidebar.ctx_remove"), self)
        act_rem.triggered.connect(lambda: self._remove_favorite(str(ch)))
        menu.addAction(act_open)
        menu.addAction(act_vods)
        menu.addSeparator()
        menu.addAction(act_rem)
        menu.exec(self.fav_list.mapToGlobal(pos))

    def _remove_favorite(self, channel: str) -> None:
        favs = self._get_favorites()
        if channel in favs:
            favs.remove(channel)
            self.config.set("favorites", favs)
            self._update_fav_button(self.player.current_channel)
            self._render_favorites_initial()
            self.refresh_favorites_status()

    # ------------------------------------------------------------------
    # Player Signals & Window Modes
    # ------------------------------------------------------------------
    def _on_player_status(self, msg: str) -> None:
        self.lbl_status.setText(msg)

    def _on_player_stats(self, telemetry: str) -> None:
        if telemetry:
            self.lbl_telemetry.setText(telemetry)
            self.lbl_telemetry.setVisible(True)
        else:
            self.lbl_telemetry.setVisible(False)

    def _on_pause_changed(self, paused: bool) -> None:
        self.btn_pause.setText("▶" if paused else "⏸")

    def _toggle_mute(self) -> None:
        new_mute = not bool(self.config.get("muted", False))
        self.player.set_muted(new_mute)
        self.btn_mute.setText("🔇" if new_mute else "🔊")

    def _on_volume_slider(self, val: int) -> None:
        self.lbl_vol.setText(f"{val}%")
        if val > 0 and self.config.get("muted", False):
            self.player.set_muted(False)
            self.btn_mute.setText("🔊")
        self.player.set_volume(val)

    def toggle_sidebar(self) -> None:
        self.sidebar.setVisible(not self.sidebar.isVisible())

    def toggle_chat(self) -> None:
        self.chat_widget.setVisible(not self.chat_widget.isVisible())

    def toggle_theater_mode(self) -> None:
        if self._pip_mode:
            self.toggle_pip_mode()
        if self._video_fullscreen:
            self.toggle_video_fullscreen()
        self._theater_mode = not self._theater_mode
        if self._theater_mode:
            self.sidebar.setVisible(False)
            self.top_bar.setVisible(False)
            self.chat_widget.setVisible(True)
        else:
            self.sidebar.setVisible(True)
            self.top_bar.setVisible(True)

    def toggle_pip_mode(self) -> None:
        if self._video_fullscreen:
            self.toggle_video_fullscreen()
        self._pip_mode = not self._pip_mode
        if self._pip_mode:
            self._pre_pip_geometry = self.geometry()
            self.center_stack.setCurrentWidget(self.player)
            self.top_bar.setVisible(False)
            self.sidebar.setVisible(False)
            self.chat_widget.setVisible(False)
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            self.resize(520, 325)
            self.show()
            self.btn_pip.setText(tr("controls.pip_exit"))
            self.btn_pip.setObjectName("PrimaryBtn")
        else:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, False)
            self.top_bar.setVisible(not self._theater_mode)
            self.sidebar.setVisible(not self._theater_mode)
            self.chat_widget.setVisible(True)
            if self._pre_pip_geometry is not None:
                self.setGeometry(self._pre_pip_geometry)
            self.show()
            self.btn_pip.setText(tr("controls.pip"))
            self.btn_pip.setObjectName("")
        self.btn_pip.style().unpolish(self.btn_pip)
        self.btn_pip.style().polish(self.btn_pip)

    def _on_fs_overlay_toggled(self, checked: bool) -> None:
        self.config.set("fullscreen_chat_overlay", bool(checked))
        if self._video_fullscreen:
            if checked:
                self._show_fullscreen_chat_overlay()
            else:
                self._hide_fullscreen_chat_overlay()

    def _shortcut_toggle_overlay(self) -> None:
        self.btn_fs_overlay.setChecked(not self.btn_fs_overlay.isChecked())

    def _show_fullscreen_chat_overlay(self) -> None:
        if self._chat_overlay_win is None:
            ov = QWidget(
                None,
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.Tool
                | Qt.WindowType.WindowStaysOnTopHint,
            )
            ov.setStyleSheet("background-color:#141419; border:1px solid #4a3378;")
            ov.setWindowOpacity(0.84)
            ov_layout = QVBoxLayout(ov)
            ov_layout.setContentsMargins(1, 1, 1, 1)
            self._chat_overlay_win = ov

        screen = self.screen() or QApplication.primaryScreen()
        geo = screen.geometry()
        ov_w = 330
        ov_h = max(360, geo.height() - 80)
        self._chat_overlay_win.setGeometry(geo.right() - ov_w - 16, geo.top() + 40, ov_w, ov_h)

        self.chat_widget.setParent(self._chat_overlay_win)
        self._chat_overlay_win.layout().addWidget(self.chat_widget)
        self.chat_widget.setVisible(True)
        self._chat_overlay_win.show()
        self._chat_overlay_win.raise_()

    def _hide_fullscreen_chat_overlay(self) -> None:
        if self._chat_overlay_win is not None:
            self._chat_overlay_win.hide()
        if self.chat_widget.parent() is not self.splitter:
            self.chat_widget.setParent(self.splitter)
            self.splitter.addWidget(self.chat_widget)
            self.splitter.setStretchFactor(2, 0)
        self.chat_widget.setVisible(not self._video_fullscreen)

    def toggle_video_fullscreen(self) -> None:
        if self._pip_mode:
            self.toggle_pip_mode()
        self._video_fullscreen = not self._video_fullscreen
        if self._video_fullscreen:
            self.center_stack.setCurrentWidget(self.player)
            self.top_bar.setVisible(False)
            self.sidebar.setVisible(False)
            self.control_bar.setVisible(False)
            self.showFullScreen()
            if self.btn_fs_overlay.isChecked():
                QTimer.singleShot(120, self._show_fullscreen_chat_overlay)
            else:
                self.chat_widget.setVisible(False)
        else:
            self._hide_fullscreen_chat_overlay()
            self.showNormal()
            self.top_bar.setVisible(not self._theater_mode)
            self.sidebar.setVisible(not self._theater_mode)
            self.chat_widget.setVisible(True)
            self.control_bar.setVisible(True)

    def _exit_immersive_modes(self) -> None:
        if self._video_fullscreen:
            self.toggle_video_fullscreen()
        elif self._pip_mode:
            self.toggle_pip_mode()
        elif self._theater_mode:
            self.toggle_theater_mode()

    # ------------------------------------------------------------------
    # Dialogs & Shutdown
    # ------------------------------------------------------------------
    def open_fx_studio(self) -> None:
        if self._fx_dialog is None:
            self._fx_dialog = FxStudioDialog(
                self.config,
                on_video_fx_change=self.player.apply_video_fx,
                on_audio_fx_change=self.player.apply_audio_fx,
                parent=self,
            )
        self._fx_dialog.show()
        self._fx_dialog.raise_()
        self._fx_dialog.activateWindow()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(tr("app.title"))
        self.btn_toggle_side.setToolTip(tr("nav.toggle_sidebar_tip"))
        self.ed_channel.setPlaceholderText(tr("nav.channel_placeholder"))
        self.btn_watch.setText(tr("nav.watch"))
        self._update_fav_button(self.player.current_channel)
        self.btn_fav.setToolTip(tr("nav.fav_tip"))
        self.btn_explore.setText(tr("nav.explore"))
        self.btn_explore.setToolTip(tr("nav.explore_tip"))
        self.btn_vods.setText(tr("nav.vods"))
        self.btn_vods.setToolTip(tr("nav.vods_tip"))
        self.btn_multi.setText(tr("nav.multi"))
        self.btn_multi.setToolTip(tr("nav.multi_tip"))
        self.btn_fx.setText(tr("nav.fx"))
        self.btn_fx.setToolTip(tr("nav.fx_tip"))
        self._update_account_button()
        self.btn_account.setToolTip(tr("nav.login_tip"))
        self.btn_settings.setToolTip(tr("nav.settings_tip"))
        self.btn_toggle_chat.setToolTip(tr("nav.toggle_chat_tip"))
        self._reset_quality_dropdown(getattr(self, "_detected_qualities", None))

        self.lbl_side_favs.setText(tr("sidebar.favorites"))
        self.btn_side_ref.setToolTip(tr("sidebar.refresh_tip"))
        self.ed_add_fav.setPlaceholderText(tr("sidebar.add_placeholder"))
        self._rebuild_sidebar_list()

        self.btn_pause.setToolTip(tr("controls.pause_tip"))
        self.btn_reload.setText(tr("controls.live"))
        self.btn_reload.setToolTip(tr("controls.live_tip"))
        self.sl_volume.setToolTip(tr("controls.volume_tip"))
        self.btn_stats.setText(tr("controls.osd"))
        self.btn_stats.setToolTip(tr("controls.osd_tip"))
        self.btn_pip.setText(tr("controls.pip_exit") if self._pip_mode else tr("controls.pip"))
        self.btn_pip.setToolTip(tr("controls.pip_tip"))
        self.btn_fs_overlay.setText(tr("controls.fs_overlay"))
        self.btn_fs_overlay.setToolTip(tr("controls.fs_overlay_tip"))
        self.btn_theater.setText(tr("controls.theater"))
        self.btn_theater.setToolTip(tr("controls.theater_tip"))
        self.btn_fs.setText(tr("controls.fullscreen"))
        self.btn_fs.setToolTip(tr("controls.fullscreen_tip"))

        if self._fx_dialog is not None:
            self._fx_dialog.close()
            self._fx_dialog = None

        self.explore_widget.retranslate_ui()
        self.vod_widget.retranslate_ui()
        self.player.retranslate_ui()
        self.chat_widget.refresh_language()

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.config, self)
        if dlg.exec():
            if dlg.language_changed:
                self.retranslate_ui()
            self._update_account_button()
            self.chat_widget.refresh_credentials()
            self.refresh_all_channels()
            self.player.ensure_mpv_started()
            if self.player.current_channel:
                self.player.reload_stream()

    # ------------------------------------------------------------------
    # Quick Twitch Account Login / Logout
    # ------------------------------------------------------------------
    def _update_account_button(self) -> None:
        user = str(self.config.get("chat_username", "")).strip()
        tok = str(self.config.get("chat_oauth", "")).strip()
        if user and tok:
            self.btn_account.setText(f"🟣 {user}")
            self.btn_account.setObjectName("AccentBtn")
        else:
            self.btn_account.setText(tr("nav.login"))
            self.btn_account.setObjectName("PrimaryBtn")
        self.btn_account.style().unpolish(self.btn_account)
        self.btn_account.style().polish(self.btn_account)

    def _on_account_button_clicked(self) -> None:
        user = str(self.config.get("chat_username", "")).strip()
        tok = str(self.config.get("chat_oauth", "")).strip()
        if not (user and tok):
            self.open_quick_login()
            return

        menu = QMenu(self)
        act_ref = QAction(tr("account.refresh_followed"), self)
        act_ref.triggered.connect(self.refresh_all_channels)
        act_switch = QAction(tr("account.switch"), self)
        act_switch.triggered.connect(self.open_quick_login)
        act_logout = QAction(f"{tr('account.logout')} ({user})", self)
        act_logout.triggered.connect(self._logout_account)
        menu.addAction(act_ref)
        menu.addAction(act_switch)
        menu.addSeparator()
        menu.addAction(act_logout)
        menu.exec(self.btn_account.mapToGlobal(QPoint(0, self.btn_account.height())))

    def open_quick_login(self) -> None:
        dlg = QuickLoginDialog(self)
        dlg.login_succeeded.connect(self._on_quick_login_succeeded)
        dlg.exec()

    def _on_quick_login_succeeded(self, info: Dict[str, Any]) -> None:
        login = str(info.get("login") or "").strip()
        tok = str(info.get("access_token") or "").strip()
        if not (login and tok):
            return
        self.config.set("chat_username", login, save_now=False)
        self.config.set("chat_oauth", f"oauth:{tok}", save_now=False)
        self.config.set("twitch_user_id", str(info.get("user_id") or ""), save_now=False)
        self.config.set("twitch_client_id", str(info.get("client_id") or ""), save_now=False)
        self.config.set("twitch_scopes", list(info.get("scopes") or []), save_now=True)

        self._update_account_button()
        self.chat_widget.refresh_credentials()
        self.refresh_all_channels()
        self.lbl_status.setText(tr("account.logged_in", login=login))

    def _logout_account(self) -> None:
        self.config.set("chat_username", "", save_now=False)
        self.config.set("chat_oauth", "", save_now=False)
        self.config.set("twitch_user_id", "", save_now=False)
        self.config.set("twitch_client_id", "", save_now=False)
        self.config.set("twitch_scopes", [], save_now=True)
        self._followed_cache = []
        self._update_account_button()
        self.chat_widget.refresh_credentials()
        self._rebuild_sidebar_list()
        self.lbl_status.setText(tr("account.logged_out"))

    # ------------------------------------------------------------------
    # System Tray & Windows Live Notifications
    # ------------------------------------------------------------------
    def _setup_tray(self) -> None:
        self.tray_icon = QSystemTrayIcon(self.windowIcon(), self)
        self.tray_icon.setToolTip(tr("tray.tooltip"))

        tray_menu = QMenu(self)
        act_show = QAction(tr("tray.show"), self)
        act_show.triggered.connect(self._restore_from_tray)
        act_ref = QAction(tr("tray.refresh"), self)
        act_ref.triggered.connect(self.refresh_all_channels)
        act_quit = QAction(tr("tray.quit"), self)
        act_quit.triggered.connect(self.close)
        tray_menu.addAction(act_show)
        tray_menu.addAction(act_ref)
        tray_menu.addSeparator()
        tray_menu.addAction(act_quit)

        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.messageClicked.connect(self._on_tray_notification_clicked)
        self.tray_icon.show()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._restore_from_tray()

    def _on_tray_notification_clicked(self) -> None:
        self._restore_from_tray()
        if self._last_notified_channel:
            self.open_channel(self._last_notified_channel)

    def _check_and_notify_live(self, online_streams: List[Dict[str, Any]]) -> None:
        live_now = {str(s.get("login", "")).lower(): s for s in online_streams if s.get("login")}
        if not self._initial_poll_done:
            self._known_live_channels.update(live_now.keys())
            self._initial_poll_done = True
            return

        if self.config.get("notify_live", True) and self.tray_icon.isVisible():
            newly_live = [info for login, info in live_now.items() if login not in self._known_live_channels]
            if newly_live:
                first = newly_live[0]
                self._last_notified_channel = first["login"]
                disp = first.get("display_name") or first["login"]
                game = first.get("game") or "Live"
                title = first.get("title") or ""
                extra = f" (+{len(newly_live) - 1})" if len(newly_live) > 1 else ""
                self.tray_icon.showMessage(
                    f"{tr('tray.live_title', name=disp)}{extra}",
                    tr("tray.live_body", game=game, title=title[:80]),
                    QSystemTrayIcon.MessageIcon.Information,
                    6000,
                )

        self._known_live_channels.update(live_now.keys())

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._chat_overlay_win is not None:
            self._chat_overlay_win.close()
        if self._multi_dialog is not None:
            self._multi_dialog.close()
        if hasattr(self, "tray_icon"):
            self.tray_icon.hide()
        self.player.shutdown()
        super().closeEvent(event)
