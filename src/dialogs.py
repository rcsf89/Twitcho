import os
import threading
from typing import Callable, Optional

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .config import AppConfig, find_executable
from .i18n import SUPPORTED_LANGUAGES, get_language, set_language, tr
from .install_shaders import ensure_upscaler_shader, get_upscaler_shader_path
from .login_dialog import QuickLoginDialog


class FxStudioDialog(QDialog):
    """Live non-blocking Audio & Video Enhancement Studio (applies instantly on MPV)."""

    _shader_download_done = Signal(bool, str, str)

    def __init__(
        self,
        config: AppConfig,
        on_video_fx_change: Callable[[], None],
        on_audio_fx_change: Callable[[], None],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.on_video_fx_change = on_video_fx_change
        self.on_audio_fx_change = on_audio_fx_change

        self.setWindowTitle(tr("fx.title"))
        self.setMinimumWidth(470)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowCloseButtonHint
            | Qt.WindowType.WindowTitleHint
        )

        root = QVBoxLayout(self)
        root.setSpacing(12)

        # --- GPU Video Shaders & Upscaling ---
        grp_vid = QGroupBox(tr("fx.grp_video"))
        vid_layout = QVBoxLayout(grp_vid)

        up_row = QHBoxLayout()
        up_lbl = QLabel(tr("fx.upscaler_lbl"))
        up_lbl.setStyleSheet("font-weight:700;")
        self.cmb_upscaler = QComboBox()
        self.cmb_upscaler.addItem(tr("fx.up_off"), "off")
        self.cmb_upscaler.addItem(tr("fx.up_spline36"), "spline36")
        self.cmb_upscaler.addItem(tr("fx.up_ewa_lanczos"), "ewa_lanczos")
        self.cmb_upscaler.addItem(tr("fx.up_fsr"), "fsr")
        self.cmb_upscaler.addItem(tr("fx.up_fsrcnnx_fast"), "fsrcnnx_fast")
        self.cmb_upscaler.addItem(tr("fx.up_fsrcnnx_ultra"), "fsrcnnx_ultra")
        self.cmb_upscaler.addItem(tr("fx.up_rtx_vsr"), "rtx_vsr")

        cur_up = str(self.config.get("fx_upscaler", "spline36"))
        idx_up = self.cmb_upscaler.findData(cur_up)
        self.cmb_upscaler.setCurrentIndex(idx_up if idx_up >= 0 else 1)
        self.cmb_upscaler.currentIndexChanged.connect(self._on_upscaler_changed)

        up_row.addWidget(up_lbl)
        up_row.addWidget(self.cmb_upscaler, 1)
        vid_layout.addLayout(up_row)

        target_row = QHBoxLayout()
        target_lbl = QLabel(tr("fx.target_lbl"))
        target_lbl.setStyleSheet("font-weight:700;")
        self.cmb_target_res = QComboBox()
        self.cmb_target_res.addItem(tr("fx.target_auto"), "auto")
        self.cmb_target_res.addItem(tr("fx.target_1440p"), "1440p")
        self.cmb_target_res.addItem(tr("fx.target_4k"), "4k")
        cur_t = str(self.config.get("fx_upscale_target", "auto"))
        idx_t = self.cmb_target_res.findData(cur_t)
        self.cmb_target_res.setCurrentIndex(idx_t if idx_t >= 0 else 0)
        self.cmb_target_res.currentIndexChanged.connect(self._on_target_res_changed)

        target_row.addWidget(target_lbl)
        target_row.addWidget(self.cmb_target_res, 1)
        vid_layout.addLayout(target_row)

        self.chk_watermark = QCheckBox(tr("fx.watermark"))
        self.chk_watermark.setChecked(bool(self.config.get("fx_upscale_watermark", True)))
        self.chk_watermark.toggled.connect(lambda v: self._set_vid("fx_upscale_watermark", v))
        vid_layout.addWidget(self.chk_watermark)

        self.chk_split = QCheckBox(tr("fx.split"))
        self.chk_split.setChecked(bool(self.config.get("fx_split_compare", False)))
        self.chk_split.toggled.connect(lambda v: self._set_vid("fx_split_compare", v))
        vid_layout.addWidget(self.chk_split)

        self.lbl_up_status = QLabel(tr("fx.tip"))
        self.lbl_up_status.setWordWrap(True)
        self.lbl_up_status.setStyleSheet("color:#adadb8; font-size:11.5px; margin-bottom:4px;")
        vid_layout.addWidget(self.lbl_up_status)
        self._shader_download_done.connect(self._on_shader_download_done)

        self.chk_cas = QCheckBox(tr("fx.cas"))
        self.chk_cas.setChecked(bool(self.config.get("fx_cas_sharpen", True)))
        self.chk_cas.toggled.connect(lambda v: self._set_vid("fx_cas_sharpen", v))

        self.chk_clarity = QCheckBox(tr("fx.clarity"))
        self.chk_clarity.setChecked(bool(self.config.get("fx_clarity_vibrance", False)))
        self.chk_clarity.toggled.connect(lambda v: self._set_vid("fx_clarity_vibrance", v))

        self.chk_denoise = QCheckBox(tr("fx.denoise"))
        self.chk_denoise.setChecked(bool(self.config.get("fx_denoise", False)))
        self.chk_denoise.toggled.connect(lambda v: self._set_vid("fx_denoise", v))

        self.chk_deband = QCheckBox(tr("fx.deband"))
        self.chk_deband.setChecked(bool(self.config.get("fx_deband", True)))
        self.chk_deband.toggled.connect(lambda v: self._set_vid("fx_deband", v))

        for w in (self.chk_cas, self.chk_clarity, self.chk_denoise, self.chk_deband):
            vid_layout.addWidget(w)

        # Quick Color Presets
        preset_row = QHBoxLayout()
        lbl_p = QLabel(tr("fx.presets_lbl"))
        preset_row.addWidget(lbl_p)

        btn_orig = QPushButton(tr("fx.preset_orig"))
        btn_orig.clicked.connect(lambda: self._apply_color_preset(0, 0, 0, 0))
        btn_fps = QPushButton(tr("fx.preset_fps"))
        btn_fps.clicked.connect(lambda: self._apply_color_preset(4, 6, 12, 18))
        btn_vivid = QPushButton(tr("fx.preset_vivid"))
        btn_vivid.clicked.connect(lambda: self._apply_color_preset(0, 5, 18, 0))

        for b in (btn_orig, btn_fps, btn_vivid):
            preset_row.addWidget(b)
        vid_layout.addLayout(preset_row)

        # Sliders
        sliders_form = QFormLayout()
        self.sl_bright, self.lb_bright = self._make_slider("video_brightness", -50, 50)
        self.sl_cont, self.lb_cont = self._make_slider("video_contrast", -50, 50)
        self.sl_sat, self.lb_sat = self._make_slider("video_saturation", -50, 50)
        self.sl_gamma, self.lb_gamma = self._make_slider("video_gamma", -50, 50)

        sliders_form.addRow(tr("fx.brightness"), self._wrap_slider(self.sl_bright, self.lb_bright))
        sliders_form.addRow(tr("fx.contrast"), self._wrap_slider(self.sl_cont, self.lb_cont))
        sliders_form.addRow(tr("fx.saturation"), self._wrap_slider(self.sl_sat, self.lb_sat))
        sliders_form.addRow(tr("fx.gamma"), self._wrap_slider(self.sl_gamma, self.lb_gamma))
        vid_layout.addLayout(sliders_form)

        root.addWidget(grp_vid)

        # --- Real-Time Audio DSP ---
        grp_aud = QGroupBox(tr("fx.grp_audio"))
        aud_layout = QVBoxLayout(grp_aud)

        self.chk_norm = QCheckBox(tr("fx.norm"))
        self.chk_norm.setChecked(bool(self.config.get("af_normalizer", True)))
        self.chk_norm.toggled.connect(lambda v: self._set_aud("af_normalizer", v))

        self.chk_voice = QCheckBox(tr("fx.voice"))
        self.chk_voice.setChecked(bool(self.config.get("af_voice_clarity", False)))
        self.chk_voice.toggled.connect(lambda v: self._set_aud("af_voice_clarity", v))

        self.chk_bass = QCheckBox(tr("fx.bass"))
        self.chk_bass.setChecked(bool(self.config.get("af_bass_boost", False)))
        self.chk_bass.toggled.connect(lambda v: self._set_aud("af_bass_boost", v))

        for w in (self.chk_norm, self.chk_voice, self.chk_bass):
            aud_layout.addWidget(w)

        root.addWidget(grp_aud)

        close_row = QHBoxLayout()
        close_row.addStretch()
        btn_close = QPushButton(tr("fx.close"))
        btn_close.clicked.connect(self.close)
        close_row.addWidget(btn_close)
        root.addLayout(close_row)

    def _make_slider(self, key: str, min_v: int, max_v: int):
        val = int(self.config.get(key, 0))
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(min_v, max_v)
        sl.setValue(val)
        lb = QLabel(f"{val:+d}" if val != 0 else "0")
        lb.setFixedWidth(36)
        lb.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        def on_change(v: int) -> None:
            lb.setText(f"{v:+d}" if v != 0 else "0")
            self.config.set(key, v)
            self.on_video_fx_change()

        sl.valueChanged.connect(on_change)
        return sl, lb

    def _wrap_slider(self, sl: QSlider, lb: QLabel) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(sl)
        h.addWidget(lb)
        return w

    def _apply_color_preset(self, b: int, c: int, s: int, g: int) -> None:
        self.sl_bright.setValue(b)
        self.sl_cont.setValue(c)
        self.sl_sat.setValue(s)
        self.sl_gamma.setValue(g)

    def _set_vid(self, key: str, val: bool) -> None:
        self.config.set(key, bool(val))
        self.on_video_fx_change()

    def _set_aud(self, key: str, val: bool) -> None:
        self.config.set(key, bool(val))
        self.on_audio_fx_change()

    def _on_target_res_changed(self) -> None:
        target_res = str(self.cmb_target_res.currentData() or "auto")
        self.config.set("fx_upscale_target", target_res)
        self.on_video_fx_change()

    def _on_upscaler_changed(self) -> None:
        mode = str(self.cmb_upscaler.currentData() or "spline36")
        self.config.set("fx_upscaler", mode)

        if mode in ("fsr", "fsrcnnx_fast", "fsrcnnx_ultra") and get_upscaler_shader_path(mode) is None:
            self.cmb_upscaler.setEnabled(False)
            self.lbl_up_status.setText(tr("fx.downloading", mode=mode))

            def worker() -> None:
                try:
                    p = ensure_upscaler_shader(mode)
                    self._shader_download_done.emit(True, mode, p.name)
                except Exception as exc:
                    self._shader_download_done.emit(False, mode, str(exc))

            threading.Thread(target=worker, daemon=True).start()
        else:
            self.lbl_up_status.setText(tr("fx.active", name=self.cmb_upscaler.currentText()))
            self.on_video_fx_change()

    def _on_shader_download_done(self, ok: bool, mode: str, info: str) -> None:
        self.cmb_upscaler.setEnabled(True)
        if ok:
            self.lbl_up_status.setText(tr("fx.download_ok", info=info))
            self.on_video_fx_change()
        else:
            self.lbl_up_status.setText(tr("fx.download_err", info=info))
            self.config.set("fx_upscaler", "ewa_lanczos")
            idx = self.cmb_upscaler.findData("ewa_lanczos")
            if idx >= 0:
                self.cmb_upscaler.blockSignals(True)
                self.cmb_upscaler.setCurrentIndex(idx)
                self.cmb_upscaler.blockSignals(False)
            self.on_video_fx_change()


class SettingsDialog(QDialog):
    """Configuration dialog for Language, Twitch Chat OAuth, 1440p Streamlink codecs/tokens, and binaries."""

    def __init__(self, config: AppConfig, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.config = config
        self.language_changed = False
        self._initial_lang = get_language()

        self.setWindowTitle(tr("settings.title"))
        self.setMinimumWidth(540)

        root = QVBoxLayout(self)
        root.setSpacing(12)

        # 0. Interface & Language
        grp_gen = QGroupBox(tr("settings.grp_general"))
        gen_form = QFormLayout(grp_gen)

        self.cmb_lang = QComboBox()
        for code, label in SUPPORTED_LANGUAGES:
            self.cmb_lang.addItem(label, code)
        idx_lang = self.cmb_lang.findData(str(self.config.get("language", self._initial_lang)))
        self.cmb_lang.setCurrentIndex(idx_lang if idx_lang >= 0 else 0)
        gen_form.addRow(tr("settings.language"), self.cmb_lang)
        root.addWidget(grp_gen)

        # 1. Chat Credentials
        grp_chat = QGroupBox(tr("settings.grp_chat"))
        chat_form = QFormLayout(grp_chat)

        self.ed_chat_user = QLineEdit(str(self.config.get("chat_username", "")))
        self.ed_chat_user.setPlaceholderText(tr("settings.username_placeholder"))

        self.ed_chat_oauth = QLineEdit(str(self.config.get("chat_oauth", "")))
        self.ed_chat_oauth.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_chat_oauth.setPlaceholderText("oauth:xxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")

        btn_get_oauth = QPushButton(tr("settings.auto_login"))
        btn_get_oauth.setObjectName("PrimaryBtn")
        btn_get_oauth.clicked.connect(self._run_quick_login)

        oauth_row = QHBoxLayout()
        oauth_row.addWidget(self.ed_chat_oauth, 1)
        oauth_row.addWidget(btn_get_oauth)

        chat_form.addRow(tr("settings.username"), self.ed_chat_user)
        chat_form.addRow(tr("settings.token"), oauth_row)
        note_chat = QLabel(
            f"<span style='color:#adadb8; font-size:11.5px;'>{tr('settings.chat_note')}</span>"
        )
        note_chat.setWordWrap(True)
        chat_form.addRow("", note_chat)
        root.addWidget(grp_chat)

        # 2. Streamlink 1440p & Playback Settings
        grp_sl = QGroupBox(tr("settings.grp_sl"))
        sl_form = QFormLayout(grp_sl)

        self.ed_codecs = QLineEdit(str(self.config.get("supported_codecs", "h264,h265,av1")))
        self.chk_ll = QCheckBox(tr("settings.low_latency"))
        self.chk_ll.setChecked(bool(self.config.get("low_latency", True)))

        self.chk_noads = QCheckBox(tr("settings.disable_ads"))
        self.chk_noads.setChecked(bool(self.config.get("disable_ads", True)))

        self.ed_sl_token = QLineEdit(str(self.config.get("streamlink_auth_token", "")))
        self.ed_sl_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_sl_token.setPlaceholderText(tr("settings.sl_token_placeholder"))

        self.ed_custom_args = QLineEdit(str(self.config.get("custom_streamlink_args", "")))
        self.ed_custom_args.setPlaceholderText(tr("settings.custom_args_placeholder"))

        btn_open_appdata = QPushButton(tr("settings.open_appdata"))
        btn_open_appdata.clicked.connect(self._open_streamlink_dir)

        sl_form.addRow(tr("settings.codecs"), self.ed_codecs)
        sl_form.addRow("", self.chk_ll)
        sl_form.addRow("", self.chk_noads)
        sl_form.addRow(tr("settings.sl_token"), self.ed_sl_token)
        sl_form.addRow(tr("settings.custom_args"), self.ed_custom_args)
        sl_form.addRow(tr("settings.plugins_config"), btn_open_appdata)
        root.addWidget(grp_sl)

        # 3. Executables
        grp_bin = QGroupBox(tr("settings.grp_bin"))
        bin_form = QFormLayout(grp_bin)

        sl_detected = find_executable("streamlink", str(self.config.get("streamlink_path", ""))) or ""
        mpv_detected = find_executable("mpv", str(self.config.get("mpv_path", ""))) or ""

        self.ed_sl_path = QLineEdit(str(self.config.get("streamlink_path", "")))
        self.ed_sl_path.setPlaceholderText(sl_detected or tr("settings.not_found"))
        btn_sl_browse = QPushButton(tr("settings.browse"))
        btn_sl_browse.clicked.connect(lambda: self._browse_exe(self.ed_sl_path, "streamlink.exe"))

        sl_path_row = QHBoxLayout()
        sl_path_row.addWidget(self.ed_sl_path, 1)
        sl_path_row.addWidget(btn_sl_browse)

        self.ed_mpv_path = QLineEdit(str(self.config.get("mpv_path", "")))
        self.ed_mpv_path.setPlaceholderText(mpv_detected or tr("settings.not_found"))
        btn_mpv_browse = QPushButton(tr("settings.browse"))
        btn_mpv_browse.clicked.connect(lambda: self._browse_exe(self.ed_mpv_path, "mpv.exe"))

        mpv_path_row = QHBoxLayout()
        mpv_path_row.addWidget(self.ed_mpv_path, 1)
        mpv_path_row.addWidget(btn_mpv_browse)

        bin_form.addRow("streamlink.exe:", sl_path_row)
        bin_form.addRow("mpv.exe:", mpv_path_row)
        root.addWidget(grp_bin)

        # Dialog Buttons
        btns = QHBoxLayout()
        btns.addStretch()
        btn_cancel = QPushButton(tr("settings.cancel"))
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton(tr("settings.save"))
        btn_save.setObjectName("PrimaryBtn")
        btn_save.clicked.connect(self._save_and_accept)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_save)
        root.addLayout(btns)

    def _run_quick_login(self) -> None:
        dlg = QuickLoginDialog(self)
        dlg.login_succeeded.connect(self._on_quick_login_info)
        dlg.exec()

    def _on_quick_login_info(self, info: dict) -> None:
        login = str(info.get("login") or "").strip()
        tok = str(info.get("access_token") or "").strip()
        if login:
            self.ed_chat_user.setText(login)
        if tok:
            self.ed_chat_oauth.setText(f"oauth:{tok}")
        self.config.set("twitch_user_id", str(info.get("user_id") or ""), save_now=False)
        self.config.set("twitch_client_id", str(info.get("client_id") or ""), save_now=False)
        self.config.set("twitch_scopes", list(info.get("scopes") or []), save_now=False)

    def _browse_exe(self, target_edit: QLineEdit, title: str) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, tr("settings.select_exe", title=title), "", tr("settings.exe_filter")
        )
        if file_path:
            target_edit.setText(file_path)

    def _open_streamlink_dir(self) -> None:
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            sl_dir = os.path.join(appdata, "streamlink")
            os.makedirs(os.path.join(sl_dir, "plugins"), exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(sl_dir))

    def _save_and_accept(self) -> None:
        new_lang = str(self.cmb_lang.currentData() or "en")
        self.language_changed = new_lang != self._initial_lang
        set_language(new_lang)
        self.config.set("language", new_lang, save_now=False)
        self.config.set("chat_username", self.ed_chat_user.text().strip(), save_now=False)
        self.config.set("chat_oauth", self.ed_chat_oauth.text().strip(), save_now=False)
        self.config.set("supported_codecs", self.ed_codecs.text().strip() or "h264,h265,av1", save_now=False)
        self.config.set("low_latency", self.chk_ll.isChecked(), save_now=False)
        self.config.set("disable_ads", self.chk_noads.isChecked(), save_now=False)
        self.config.set("streamlink_auth_token", self.ed_sl_token.text().strip(), save_now=False)
        self.config.set("custom_streamlink_args", self.ed_custom_args.text().strip(), save_now=False)
        self.config.set("streamlink_path", self.ed_sl_path.text().strip(), save_now=False)
        self.config.set("mpv_path", self.ed_mpv_path.text().strip(), save_now=False)
        self.config.save()
        self.accept()
