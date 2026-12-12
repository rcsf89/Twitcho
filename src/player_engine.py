import json
import os
import shlex
import socket
import subprocess
import threading
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QByteArray, QObject, QProcess, Qt, QTimer, Signal
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtWidgets import QLabel, QPushButton, QStackedLayout, QVBoxLayout, QWidget

from .config import DATA_DIR, SHADERS_DIR, AppConfig, find_executable
from .i18n import tr
from .install_mpv import install_mpv_portable
from .install_shaders import get_effective_upscaler_shader


def _split_windows_args(raw: str) -> List[str]:
    if not raw or not raw.strip():
        return []
    try:
        return [part.strip('"') for part in shlex.split(raw, posix=False) if part.strip('"')]
    except Exception:
        return raw.split()


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class PlayerEngine(QWidget):
    """Embedded MPV video surface fed by Streamlink (supports 1440p60 HEVC/AV1, GLSL shaders & Audio DSP)."""

    status_changed = Signal(str)
    stats_changed = Signal(str)
    qualities_detected = Signal(list)
    pause_state_changed = Signal(bool)
    playback_time_changed = Signal(float, float)
    vod_mode_changed = Signal(bool)
    _vod_url_resolved = Signal(int, str, str, str)
    _mpv_install_progress = Signal(str)
    _mpv_install_done = Signal(bool, str)

    def __init__(self, config: AppConfig, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.config = config
        self.current_channel: str = ""
        self.current_vod_id: str = ""
        self.current_vod_title: str = ""
        self.is_vod: bool = False
        self._vod_req_id: int = 0
        self._time_pos: float = 0.0
        self._duration: float = 0.0
        self.current_quality: str = str(self.config.get("preferred_quality", "best"))
        self._stream_port: int = 0
        self._stream_loaded_for_port: int = 0
        self._is_paused: bool = False
        self._sl_last_lines: List[str] = []
        self._retry_without_codecs: bool = False

        # Live technical telemetry from MPV
        self._vid_w: int = 0
        self._vid_h: int = 0
        self._osd_w: int = 0
        self._osd_h: int = 0
        self._vid_codec: str = ""
        self._vid_fps: float = 0.0
        self._vid_bitrate: float = 0.0
        self._hwdec: str = ""

        # IPC state (unique per PlayerEngine instance so Multi-Stream works cleanly)
        self._pipe_short = f"twitcho_mpv_{os.getpid()}_{id(self)}"
        self._pipe_full = rf"\\.\pipe\{self._pipe_short}"
        self._ipc_attempts = 0
        self._ipc_buffer = b""
        self._pending_ipc: List[List[Any]] = []

        # UI Surface (StackAll keeps native MPV HWND always visible & properly sized on Windows)
        self.setStyleSheet("background-color: #09090e;")
        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.setStackingMode(QStackedLayout.StackingMode.StackAll)

        self._placeholder = QWidget(self)
        self._placeholder.setStyleSheet("background-color: #09090e;")
        ph_layout = QVBoxLayout(self._placeholder)
        ph_layout.setContentsMargins(32, 32, 32, 32)
        ph_layout.setSpacing(14)
        ph_layout.addStretch(1)
        self._placeholder_label = QLabel(self._welcome_html())
        self._placeholder_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder_label.setWordWrap(True)
        ph_layout.addWidget(self._placeholder_label)

        self._btn_install_mpv = QPushButton(tr("player.install_mpv_btn"))
        self._btn_install_mpv.setObjectName("PrimaryBtn")
        self._btn_install_mpv.setFixedHeight(38)
        self._btn_install_mpv.setMaximumWidth(340)
        self._btn_install_mpv.setVisible(False)
        self._btn_install_mpv.clicked.connect(self._start_mpv_download)
        ph_layout.addWidget(self._btn_install_mpv, 0, Qt.AlignmentFlag.AlignHCenter)
        ph_layout.addStretch(1)

        self._mpv_install_progress.connect(self._on_mpv_install_progress)
        self._mpv_install_done.connect(self._on_mpv_install_done)
        self._vod_url_resolved.connect(self._on_vod_url_resolved)

        self.video_surface = QWidget(self)
        self.video_surface.setStyleSheet("background-color: #000000;")
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

        self._stack.addWidget(self.video_surface)
        self._stack.addWidget(self._placeholder)
        self._placeholder.raise_()
        self._placeholder.setVisible(True)

        # Processes & IPC Socket
        self.mpv_proc = QProcess(self)
        self.mpv_proc.finished.connect(self._on_mpv_finished)

        self.streamlink_proc = QProcess(self)
        self.streamlink_proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.streamlink_proc.readyReadStandardOutput.connect(self._on_streamlink_output)
        self.streamlink_proc.finished.connect(self._on_streamlink_finished)

        self.ipc_socket = QLocalSocket(self)
        self.ipc_socket.connected.connect(self._on_ipc_connected)
        self.ipc_socket.readyRead.connect(self._on_ipc_ready_read)

        self._ipc_timer = QTimer(self)
        self._ipc_timer.setInterval(220)
        self._ipc_timer.timeout.connect(self._try_connect_ipc)

        # Defer MPV startup slightly so video_surface HWND is realized
        QTimer.singleShot(250, self.ensure_mpv_started)

    # ------------------------------------------------------------------
    # Binaries & MPV Lifecycle
    # ------------------------------------------------------------------
    def get_mpv_exe(self) -> Optional[str]:
        return find_executable("mpv", str(self.config.get("mpv_path", "")))

    def get_streamlink_exe(self) -> Optional[str]:
        return find_executable("streamlink", str(self.config.get("streamlink_path", "")))

    def ensure_mpv_started(self) -> bool:
        if self.mpv_proc.state() == QProcess.ProcessState.Running:
            return True

        mpv_exe = self.get_mpv_exe()
        sl_exe = self.get_streamlink_exe()
        if not mpv_exe or not sl_exe:
            missing = []
            if not sl_exe:
                missing.append("<b>Streamlink</b>")
            if not mpv_exe:
                missing.append("<b>mpv</b>")
            self._show_placeholder(
                "<div style='text-align:center;'>"
                f"<h2 style='color:#ff6b6b;'>{tr('player.missing_mpv_title') if not mpv_exe else tr('player.missing_sl_title')}</h2>"
                f"<p style='color:#efeff1; font-size:14px;'>{' / '.join(missing)}</p>"
                f"<p style='color:#adadb8; font-size:13px;'>{tr('player.missing_mpv_body') if not mpv_exe else tr('player.missing_sl_body')}</p>"
                "</div>",
                show_mpv_btn=(not mpv_exe),
            )
            self.status_changed.emit(tr("player.missing_mpv_title") if not mpv_exe else tr("player.missing_sl_title"))
            return False

        hwnd = int(self.video_surface.winId())
        vol = int(self.config.get("volume", 85))
        muted = "yes" if self.config.get("muted", False) else "no"

        shader_cache = DATA_DIR / "shader_cache"
        shader_cache.mkdir(parents=True, exist_ok=True)

        args = [
            f"--wid={hwnd}",
            f"--input-ipc-server={self._pipe_full}",
            "--idle=yes",
            "--force-window=yes",
            "--keep-open=no",
            "--no-border",
            "--keepaspect=yes",
            "--vo=gpu",
            "--gpu-api=d3d11",
            f"--gpu-shader-cache-dir={shader_cache.as_posix()}",
            "--hwdec=auto-safe",
            "--osc=no",
            "--input-default-bindings=no",
            "--input-vo-keyboard=no",
            "--cache=yes",
            "--demuxer-max-bytes=48MiB",
            "--demuxer-max-back-bytes=16MiB",
            "--vd-lavc-threads=0",
            "--osd-font-size=20",
            "--osd-border-size=1.5",
            f"--volume={vol}",
            f"--mute={muted}",
        ]

        self.mpv_proc.start(mpv_exe, args)
        if not self.mpv_proc.waitForStarted(3000):
            self._show_placeholder(f"<h3 style='color:#ff6b6b;'>{tr('player.mpv_start_err')}</h3>")
            return False

        self._ipc_attempts = 0
        self._ipc_timer.start()
        return True

    def _try_connect_ipc(self) -> None:
        if self.ipc_socket.state() == QLocalSocket.LocalSocketState.ConnectedState:
            self._ipc_timer.stop()
            return
        if self._ipc_attempts > 30:
            self._ipc_timer.stop()
            return

        self.ipc_socket.abort()
        target = self._pipe_short if (self._ipc_attempts % 2 == 0) else self._pipe_full
        self._ipc_attempts += 1
        self.ipc_socket.connectToServer(target)

    def _on_ipc_connected(self) -> None:
        self._ipc_timer.stop()
        # Subscribe to live stream metrics
        self.send_mpv(["observe_property", 1, "video-params"])
        self.send_mpv(["observe_property", 2, "video-format"])
        self.send_mpv(["observe_property", 3, "estimated-vf-fps"])
        self.send_mpv(["observe_property", 4, "video-bitrate"])
        self.send_mpv(["observe_property", 5, "hwdec-current"])
        self.send_mpv(["observe_property", 6, "pause"])
        self.send_mpv(["observe_property", 7, "osd-dimensions"])
        self.send_mpv(["observe_property", 8, "time-pos"])
        self.send_mpv(["observe_property", 9, "duration"])

        # Apply saved Video Shaders & Audio DSP
        self.apply_video_fx()
        self.apply_audio_fx()

        while self._pending_ipc:
            cmd = self._pending_ipc.pop(0)
            self.send_mpv(cmd)

    def send_mpv(self, command: List[Any]) -> None:
        if self.ipc_socket.state() != QLocalSocket.LocalSocketState.ConnectedState:
            self._pending_ipc.append(command)
            return
        payload = (json.dumps({"command": command}) + "\n").encode("utf-8")
        self.ipc_socket.write(QByteArray(payload))
        self.ipc_socket.flush()

    def _on_ipc_ready_read(self) -> None:
        self._ipc_buffer += bytes(self.ipc_socket.readAll())
        while b"\n" in self._ipc_buffer:
            line, self._ipc_buffer = self._ipc_buffer.split(b"\n", 1)
            if not line.strip():
                continue
            try:
                msg = json.loads(line.decode("utf-8", errors="ignore"))
            except Exception:
                continue

            if msg.get("event") == "property-change":
                self._handle_property_change(msg.get("name"), msg.get("data"))

    def _handle_property_change(self, name: Optional[str], data: Any) -> None:
        if name == "video-params" and isinstance(data, dict):
            self._vid_w = int(data.get("w") or 0)
            self._vid_h = int(data.get("h") or 0)
            if self._vid_w > 0:
                self._hide_placeholder()
        elif name == "video-format":
            self._vid_codec = str(data or "").upper()
        elif name == "estimated-vf-fps":
            try:
                self._vid_fps = float(data or 0.0)
            except Exception:
                pass
        elif name == "video-bitrate":
            try:
                self._vid_bitrate = float(data or 0.0)
            except Exception:
                pass
        elif name == "hwdec-current":
            self._hwdec = str(data or "")
        elif name == "pause":
            self._is_paused = bool(data)
            self.pause_state_changed.emit(self._is_paused)
        elif name == "osd-dimensions" and isinstance(data, dict):
            self._osd_w = int(data.get("w") or 0)
            self._osd_h = int(data.get("h") or 0)
        elif name == "time-pos":
            try:
                self._time_pos = float(data or 0.0)
            except Exception:
                self._time_pos = 0.0
            if self.is_vod:
                self.playback_time_changed.emit(self._time_pos, self._duration)
            return
        elif name == "duration":
            try:
                self._duration = float(data or 0.0)
            except Exception:
                self._duration = 0.0
            if self.is_vod:
                self.playback_time_changed.emit(self._time_pos, self._duration)
            return

        self._emit_telemetry()
        self._update_upscale_watermark()

    def _emit_telemetry(self) -> None:
        if self._vid_w <= 0 or self._vid_h <= 0:
            if self.current_channel and self.current_quality == "audio_only":
                self.stats_changed.emit(tr("quality.audio_only"))
            return

        parts = [f"{self._vid_w}x{self._vid_h}"]
        if self._vid_fps > 1:
            parts[0] += f"@{int(round(self._vid_fps))}"
        if self._vid_codec:
            parts.append(self._vid_codec)
        if self._vid_bitrate > 50_000:
            mbps = self._vid_bitrate / 1_000_000.0
            parts.append(f"{mbps:.1f} Mbps")
        if self._hwdec and self._hwdec not in ("no", ""):
            parts.append(f"GPU ({self._hwdec})")
        self.stats_changed.emit(" • ".join(parts))

    def _on_mpv_finished(self) -> None:
        self.stats_changed.emit("")

    # ------------------------------------------------------------------
    # Streamlink Playback & 1440p Discovery
    # ------------------------------------------------------------------
    def _build_common_twitch_args(self) -> List[str]:
        args: List[str] = []
        if not self._retry_without_codecs:
            codecs = str(self.config.get("supported_codecs", "h264,h265,av1")).strip() or "h264,h265,av1"
            args.extend(["--twitch-supported-codecs", codecs])

        if self.config.get("low_latency", True):
            args.append("--twitch-low-latency")
        if self.config.get("disable_ads", True):
            args.append("--twitch-disable-ads")

        auth_tok = str(self.config.get("streamlink_auth_token", "")).strip()
        if auth_tok:
            for prefix in ("Authorization=OAuth ", "OAuth ", "oauth:"):
                if auth_tok.startswith(prefix):
                    auth_tok = auth_tok[len(prefix) :].strip()
            if auth_tok:
                args.extend(["--twitch-api-header", f"Authorization=OAuth {auth_tok}"])

        extra = _split_windows_args(str(self.config.get("custom_streamlink_args", "")))
        if extra:
            args.extend(extra)
        return args

    def play_channel(self, channel: str, quality: Optional[str] = None) -> None:
        clean_ch = channel.strip().lower()
        for prefix in ("https://www.twitch.tv/", "http://www.twitch.tv/", "twitch.tv/"):
            if clean_ch.startswith(prefix):
                clean_ch = clean_ch[len(prefix) :]
        clean_ch = clean_ch.split("/")[0].split("?")[0].strip()
        if not clean_ch:
            return

        is_new_channel = (clean_ch != self.current_channel) or self.is_vod
        self.is_vod = False
        self.current_vod_id = ""
        self.current_vod_title = ""
        self._vod_req_id += 1
        self._time_pos = 0.0
        self._duration = 0.0
        self.vod_mode_changed.emit(False)
        self.current_channel = clean_ch
        if quality:
            self.current_quality = quality

        if not self.ensure_mpv_started():
            return

        sl_exe = self.get_streamlink_exe()
        if not sl_exe:
            return

        self.stop_stream(keep_channel=True)

        self._vid_w = 0
        self._vid_h = 0
        self.stats_changed.emit("")
        self._show_placeholder(
            f"<div style='text-align:center;'>"
            f"<h2 style='color:#a970ff;'>{tr('player.connecting', channel=clean_ch)}</h2>"
            f"<p style='color:#adadb8;'><b>{self.current_quality}</b> • HEVC / AV1 / H.264</p>"
            f"</div>"
        )
        self.status_changed.emit(tr("player.connecting", channel=clean_ch))

        self._stream_port = _pick_free_port()
        self._stream_loaded_for_port = 0
        self._sl_last_lines = []

        if self.current_quality == "best":
            selector = "1440p60,1440p50,1440p,1080p60,1080p50,1080p,best"
        elif self.current_quality == "audio_only":
            selector = "audio_only"
        else:
            selector = f"{self.current_quality},best"

        sl_args = [
            "--player-external-http",
            "--player-external-http-interface",
            "127.0.0.1",
            "--player-external-http-port",
            str(self._stream_port),
            *self._build_common_twitch_args(),
            f"https://www.twitch.tv/{clean_ch}",
            selector,
        ]

        self.streamlink_proc.start(sl_exe, sl_args)

        if is_new_channel:
            threading.Thread(
                target=self._probe_qualities_worker,
                args=(sl_exe, f"https://www.twitch.tv/{clean_ch}", list(self._build_common_twitch_args())),
                daemon=True,
            ).start()

    def play_vod(
        self,
        vod_id: str,
        quality: Optional[str] = None,
        channel: str = "",
        title: str = "",
    ) -> None:
        clean_vid = str(vod_id).strip()
        if "twitch.tv/videos/" in clean_vid:
            clean_vid = clean_vid.split("twitch.tv/videos/", 1)[1].split("?")[0].split("/")[0].strip()
        clean_vid = "".join(ch for ch in clean_vid if ch.isdigit())
        if not clean_vid:
            return

        is_new_vod = (clean_vid != self.current_vod_id) or (not self.is_vod)
        self.is_vod = True
        self.current_vod_id = clean_vid
        self.current_vod_title = title.strip()
        if channel:
            self.current_channel = channel.strip().lower()
        if quality:
            self.current_quality = quality

        self._time_pos = 0.0
        self._duration = 0.0
        self.vod_mode_changed.emit(True)
        self.playback_time_changed.emit(0.0, 0.0)

        if not self.ensure_mpv_started():
            return

        sl_exe = self.get_streamlink_exe()
        if not sl_exe:
            return

        self.stop_stream(keep_channel=True)

        self._vid_w = 0
        self._vid_h = 0
        self.stats_changed.emit("")
        display_label = self.current_vod_title or f"VOD #{clean_vid}"
        self._show_placeholder(
            f"<div style='text-align:center;'>"
            f"<h2 style='color:#a970ff;'>{tr('vod.loading', title=display_label)}</h2>"
            f"<p style='color:#adadb8;'><b>{self.current_quality}</b> • HLS VOD</p>"
            f"</div>"
        )
        self.status_changed.emit(tr("vod.loading", title=display_label))

        if self.current_quality == "best":
            selector = "1440p60,1440p50,1440p,1080p60,1080p50,1080p,best"
        elif self.current_quality == "audio_only":
            selector = "audio_only"
        else:
            selector = f"{self.current_quality},best"

        vod_url = f"https://www.twitch.tv/videos/{clean_vid}"
        self._vod_req_id += 1
        req_id = self._vod_req_id
        common_args = list(self._build_common_twitch_args())

        threading.Thread(
            target=self._resolve_vod_worker,
            args=(req_id, sl_exe, vod_url, selector, common_args, clean_vid),
            daemon=True,
        ).start()

        if is_new_vod:
            threading.Thread(
                target=self._probe_qualities_worker,
                args=(sl_exe, vod_url, common_args),
                daemon=True,
            ).start()

    def _resolve_vod_worker(
        self,
        req_id: int,
        sl_exe: str,
        vod_url: str,
        selector: str,
        common_args: List[str],
        vod_id: str,
    ) -> None:
        try:
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(
                [sl_exe, "--stream-url", *common_args, vod_url, selector],
                capture_output=True,
                text=True,
                timeout=20,
                creationflags=creation_flags,
            )
            if proc.returncode == 0 and proc.stdout:
                lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
                stream_url = next((ln for ln in reversed(lines) if ln.startswith("http")), "")
                if stream_url:
                    self._vod_url_resolved.emit(req_id, stream_url, "", vod_id)
                    return
            err_msg = (proc.stderr or proc.stdout or "Could not resolve VOD stream URL.").strip()
            last_line = err_msg.splitlines()[-1] if err_msg else "VOD unavailable."
            self._vod_url_resolved.emit(req_id, "", last_line, vod_id)
        except Exception as exc:
            self._vod_url_resolved.emit(req_id, "", str(exc), vod_id)

    def _on_vod_url_resolved(self, req_id: int, stream_url: str, err: str, vod_id: str) -> None:
        if req_id != self._vod_req_id or not self.is_vod:
            return
        if err or not stream_url:
            self._show_placeholder(
                f"<div style='text-align:center;'>"
                f"<h2 style='color:#ff6b6b;'>{tr('vod.err_title')}</h2>"
                f"<p style='color:#efeff1; font-size:13px;'>{err}</p>"
                f"</div>"
            )
            self.status_changed.emit(tr("vod.err_status"))
            return

        display_label = self.current_vod_title or f"VOD #{vod_id}"
        if self.current_quality == "audio_only":
            self._show_placeholder(
                f"<div style='text-align:center;'>"
                f"<h2 style='color:#a970ff;'>🎵 Audio Only — {display_label}</h2>"
                f"<p style='color:#adadb8;'>VOD #{vod_id}</p></div>"
            )
        else:
            self._hide_placeholder()

        self.send_mpv(["loadfile", stream_url, "replace"])
        self.send_mpv(["set_property", "pause", False])
        self.send_mpv(["set_property", "speed", 1.0])
        self.status_changed.emit(tr("vod.playing", title=display_label, quality=self.current_quality))

    def _probe_qualities_worker(self, sl_exe: str, target_url: str, common_args: List[str]) -> None:
        try:
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(
                [sl_exe, "--json", *common_args, target_url],
                capture_output=True,
                text=True,
                timeout=12,
                creationflags=creation_flags,
            )
            if proc.returncode == 0 and proc.stdout:
                info = json.loads(proc.stdout)
                streams: Dict[str, Any] = info.get("streams") or {}
                names = [
                    k
                    for k in streams.keys()
                    if k not in ("best", "worst")
                ]
                # Reverse order so highest resolutions (1440p60, 1080p60...) appear at the top
                names.reverse()
                if names:
                    self.qualities_detected.emit(names)
        except Exception:
            pass

    def _on_streamlink_output(self) -> None:
        raw = bytes(self.streamlink_proc.readAllStandardOutput()).decode("utf-8", errors="ignore")
        for line in raw.splitlines():
            text = line.strip()
            if not text:
                continue
            self._sl_last_lines.append(text)
            if len(self._sl_last_lines) > 12:
                self._sl_last_lines.pop(0)

            if f"127.0.0.1:{self._stream_port}" in text and self._stream_loaded_for_port != self._stream_port:
                self._stream_loaded_for_port = self._stream_port
                url = f"http://127.0.0.1:{self._stream_port}/"
                if self.current_quality == "audio_only":
                    self._show_placeholder(
                        f"<div style='text-align:center;'>"
                        f"<h2 style='color:#a970ff;'>🎵 Audio Only — {self.current_channel}</h2>"
                        f"<p style='color:#adadb8;'>{tr('player.playing', channel=self.current_channel, quality='audio_only')}</p></div>"
                    )
                else:
                    self._hide_placeholder()
                self.send_mpv(["loadfile", url, "replace"])
                self.send_mpv(["set_property", "pause", False])
                self.status_changed.emit(tr("player.playing", channel=self.current_channel, quality=self.current_quality))

            elif "No playable streams found" in text:
                self._show_placeholder(
                    f"<div style='text-align:center;'>"
                    f"<h2 style='color:#efeff1;'>{self.current_channel} — {tr('sidebar.offline')}</h2>"
                    f"<p style='color:#adadb8;'>{tr('player.offline_title')}</p></div>"
                )
                self.status_changed.emit(f"{self.current_channel} — {tr('sidebar.offline')}")
            elif "error:" in text.lower():
                self.status_changed.emit(text)

    def _on_streamlink_finished(self) -> None:
        if not self.current_channel:
            return
        if self._stream_loaded_for_port == self._stream_port and self._stream_port != 0:
            self.status_changed.emit(tr("player.stream_ended", channel=self.current_channel))
            return

        # Streamlink exited before starting HTTP server -> inspect reason
        joined = "\n".join(self._sl_last_lines)
        if "--twitch-supported-codecs" in joined and not self._retry_without_codecs:
            self._retry_without_codecs = True
            self.status_changed.emit(tr("player.retry_no_codecs"))
            self.play_channel(self.current_channel, self.current_quality)
            return

        if "No playable streams found" not in joined and joined:
            err_tail = " | ".join(self._sl_last_lines[-3:])
            self._show_placeholder(
                f"<div style='text-align:center;'>"
                f"<h2 style='color:#ff6b6b;'>{tr('player.sl_err_title')}</h2>"
                f"<p style='color:#efeff1; font-size:13px;'>{err_tail}</p>"
                f"</div>"
            )
            self.status_changed.emit(tr("player.sl_err_status"))

    def stop_stream(self, keep_channel: bool = False) -> None:
        if not keep_channel:
            self.current_channel = ""
            self.current_vod_id = ""
            self.current_vod_title = ""
            self.is_vod = False
            self._vod_req_id += 1
            self.vod_mode_changed.emit(False)
        self._stream_loaded_for_port = 0
        self._time_pos = 0.0
        self._duration = 0.0
        self.send_mpv(["stop"])
        if self.streamlink_proc.state() != QProcess.ProcessState.NotRunning:
            self.streamlink_proc.kill()
            self.streamlink_proc.waitForFinished(800)

    def reload_stream(self) -> None:
        if self.is_vod and self.current_vod_id:
            self.play_vod(self.current_vod_id, self.current_quality, self.current_channel, self.current_vod_title)
        elif self.current_channel:
            self.play_channel(self.current_channel, self.current_quality)

    def _welcome_html(self) -> str:
        return (
            "<div style='text-align:center;'>"
            f"<h2 style='color:#a970ff; margin-bottom:8px;'>{tr('player.welcome_title')}</h2>"
            f"<p style='color:#efeff1; font-size:13.5px; margin-bottom:6px;'>{tr('player.welcome_sub')}</p>"
            f"<p style='color:#adadb8; font-size:13px;'>{tr('player.welcome_hint')}</p>"
            "</div>"
        )

    def retranslate_ui(self) -> None:
        self._btn_install_mpv.setText(tr("player.install_mpv_btn"))
        if not self.current_channel and self._placeholder.isVisible():
            self._placeholder_label.setText(self._welcome_html())
        if self._vid_w > 0 and self._vid_h > 0:
            self.apply_video_fx()

    def _show_placeholder(self, html: str, show_mpv_btn: bool = False) -> None:
        self._placeholder_label.setText(html)
        self._btn_install_mpv.setVisible(show_mpv_btn)
        self._placeholder.setVisible(True)
        self._placeholder.raise_()

    def _hide_placeholder(self) -> None:
        self._placeholder.setVisible(False)
        self.video_surface.raise_()

    def _start_mpv_download(self) -> None:
        self._btn_install_mpv.setEnabled(False)
        self._btn_install_mpv.setText(tr("player.downloading_mpv"))
        self.status_changed.emit(tr("player.install_mpv_wait"))

        def worker() -> None:
            try:
                exe = install_mpv_portable(progress_cb=lambda m: self._mpv_install_progress.emit(m))
                self._mpv_install_done.emit(True, str(exe))
            except Exception as exc:
                self._mpv_install_done.emit(False, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_mpv_install_progress(self, msg: str) -> None:
        self.status_changed.emit(msg)
        self._placeholder_label.setText(
            f"<div style='text-align:center;'>"
            f"<h2 style='color:#a970ff;'>{tr('player.downloading_mpv')}</h2>"
            f"<p style='color:#efeff1; font-size:14px;'>{msg}</p></div>"
        )

    def _on_mpv_install_done(self, ok: bool, info: str) -> None:
        self._btn_install_mpv.setEnabled(True)
        self._btn_install_mpv.setText(tr("player.install_mpv_btn"))
        if ok:
            self._btn_install_mpv.setVisible(False)
            self.status_changed.emit(tr("player.install_mpv_ok"))
            if self.ensure_mpv_started():
                if self.current_channel:
                    self.play_channel(self.current_channel, self.current_quality)
                else:
                    self._show_placeholder(
                        "<div style='text-align:center;'>"
                        f"<h2 style='color:#38e58c;'>{tr('player.install_mpv_ok')}</h2>"
                        f"<p style='color:#adadb8; font-size:14px;'>{tr('player.welcome_hint')}</p></div>"
                    )
        else:
            self.status_changed.emit(tr("player.install_mpv_err"))
            self._show_placeholder(
                "<div style='text-align:center;'>"
                f"<h2 style='color:#ff6b6b;'>{tr('player.install_mpv_err')}</h2>"
                f"<p style='color:#efeff1; font-size:13px;'>{info}</p>"
                f"<p style='color:#adadb8; font-size:12px;'>{tr('player.install_mpv_retry')}</p>"
                "</div>",
                show_mpv_btn=True,
            )

    # ------------------------------------------------------------------
    # Playback Controls, Video Shaders & Real-time Audio DSP
    # ------------------------------------------------------------------
    def toggle_pause(self) -> None:
        self.send_mpv(["cycle", "pause"])

    def seek_to(self, seconds: float) -> None:
        if not self.is_vod:
            return
        pos = max(0.0, float(seconds))
        self.send_mpv(["seek", pos, "absolute"])

    def seek_relative(self, delta: float) -> None:
        if not self.is_vod:
            return
        self.send_mpv(["seek", float(delta), "relative"])

    def set_playback_speed(self, speed: float) -> None:
        spd = max(0.25, min(3.0, float(speed)))
        self.send_mpv(["set_property", "speed", spd])

    def set_volume(self, volume: int) -> None:
        vol = max(0, min(150, int(volume)))
        self.config.set("volume", vol)
        self.send_mpv(["set_property", "volume", vol])

    def set_muted(self, muted: bool) -> None:
        self.config.set("muted", bool(muted))
        self.send_mpv(["set_property", "mute", bool(muted)])

    def toggle_stats_osd(self) -> None:
        self.send_mpv(["script-binding", "stats/display-stats-toggle"])

    def apply_video_fx(self) -> None:
        """Hot-reloads NVIDIA RTX VSR, GPU AI/FSR upscalers, Split-Screen Compare, GLSL shaders & color EQ."""
        upscaler = str(self.config.get("fx_upscaler", "spline36"))
        target_res = str(self.config.get("fx_upscale_target", "auto"))
        split_compare = bool(self.config.get("fx_split_compare", False))
        shaders: List[str] = []

        # NVIDIA RTX Video Super Resolution (D3D11 Tensor Cores)
        if upscaler == "rtx_vsr":
            self.send_mpv(["set_property", "hwdec", "d3d11va"])
            self.send_mpv(["set_property", "vf", "d3d11vpp=scale=2:scaling-mode=nvidia:format=nv12"])
        else:
            self.send_mpv(["set_property", "vf", ""])
            self.send_mpv(["set_property", "hwdec", "auto-safe"])

        # Capture original frame before post-processing shaders if Split-Screen Compare is ON
        if split_compare:
            cap_p = SHADERS_DIR / "split_capture.glsl"
            if cap_p.is_file():
                shaders.append(cap_p.as_posix())

        # 1. Optional pre-denoise before upscaling
        if self.config.get("fx_denoise", False):
            p = SHADERS_DIR / "denoise_soft.glsl"
            if p.is_file():
                shaders.append(p.as_posix())

        # 2. GPU / AI Neural Upscaler Shader (AMD FSR 1.0 or FSRCNNX x2)
        if upscaler in ("fsr", "fsrcnnx_fast", "fsrcnnx_ultra"):
            up_path = get_effective_upscaler_shader(upscaler, target_res)
            if up_path is not None:
                shaders.append(up_path.as_posix())

        # 3. Post-upscale sharpening & color enhancement shaders
        if self.config.get("fx_cas_sharpen", True):
            p = SHADERS_DIR / "cas_sharpen.glsl"
            if p.is_file():
                shaders.append(p.as_posix())
        if self.config.get("fx_clarity_vibrance", False):
            p = SHADERS_DIR / "clarity_vibrance.glsl"
            if p.is_file():
                shaders.append(p.as_posix())

        # Finalize Split-Screen Compare (Left = Original, Right = Enhanced)
        if split_compare:
            cmp_p = SHADERS_DIR / "split_compare.glsl"
            if cmp_p.is_file():
                shaders.append(cmp_p.as_posix())
            self.send_mpv([
                "osd-overlay",
                2,
                "ass-events",
                r"{\an8\fs15\b1\bord1.8\shad0\1c&HFFFFFF&\3c&H101014&}" + tr("osd.split_label"),
                0,
                720,
            ])
        else:
            self.send_mpv(["osd-overlay", 2, "none", ""])

        self.send_mpv(["set_property", "glsl-shaders", shaders])

        deband = bool(self.config.get("fx_deband", True))
        self.send_mpv(["set_property", "deband", deband])
        if deband:
            self.send_mpv(["set_property", "deband-iterations", 2])
            self.send_mpv(["set_property", "deband-threshold", 42])

        # Base GPU scaler underneath shaders
        if upscaler == "off":
            self.send_mpv(["set_property", "scale", "bilinear"])
            self.send_mpv(["set_property", "cscale", "bilinear"])
            self.send_mpv(["set_property", "dscale", "bilinear"])
            self.send_mpv(["set_property", "sigmoid-upscaling", False])
        elif upscaler == "ewa_lanczos":
            self.send_mpv(["set_property", "scale", "ewa_lanczossharp"])
            self.send_mpv(["set_property", "cscale", "ewa_lanczossharp"])
            self.send_mpv(["set_property", "dscale", "mitchell"])
            self.send_mpv(["set_property", "sigmoid-upscaling", True])
        else:
            # spline36 + sigmoid (also serves as crisp base for FSR / FSRCNNX)
            self.send_mpv(["set_property", "scale", "spline36"])
            self.send_mpv(["set_property", "cscale", "spline36"])
            self.send_mpv(["set_property", "dscale", "mitchell"])
            self.send_mpv(["set_property", "sigmoid-upscaling", True])

        self.send_mpv(["set_property", "brightness", int(self.config.get("video_brightness", 0))])
        self.send_mpv(["set_property", "contrast", int(self.config.get("video_contrast", 0))])
        self.send_mpv(["set_property", "saturation", int(self.config.get("video_saturation", 0))])
        self.send_mpv(["set_property", "gamma", int(self.config.get("video_gamma", 0))])
        self._update_upscale_watermark()

    def _update_upscale_watermark(self) -> None:
        """Draws a live top-right GPU OSD watermark showing whether upscaling is active and exact resolutions."""
        if not self.config.get("fx_upscale_watermark", True) or self._vid_w <= 0 or self._vid_h <= 0:
            self.send_mpv(["osd-overlay", 1, "none", ""])
            return

        upscaler = str(self.config.get("fx_upscaler", "spline36"))
        target_res = str(self.config.get("fx_upscale_target", "auto"))

        names = {
            "off": "Bilinear",
            "spline36": "Spline36",
            "ewa_lanczos": "EWA Lanczos",
            "fsr": "AMD FSR 1.0",
            "fsrcnnx_fast": "AI FSRCNNX 2x",
            "fsrcnnx_ultra": "AI FSRCNNX 2x Ultra",
            "rtx_vsr": "NVIDIA RTX VSR",
        }
        up_name = names.get(upscaler, upscaler)
        forced_gpu = (
            upscaler == "rtx_vsr"
            or (target_res in ("1440p", "4k") and upscaler in ("fsr", "fsrcnnx_fast", "fsrcnnx_ultra"))
        )
        window_upscaling = (self._osd_w > self._vid_w + 16) or (self._osd_h > self._vid_h + 16)

        if upscaler != "off" and (forced_gpu or window_upscaling):
            if upscaler == "rtx_vsr":
                dst_label = f"{self._vid_h * 2}p (RTX 2x)"
            elif forced_gpu:
                if upscaler.startswith("fsrcnnx"):
                    dst_label = f"{self._vid_h * 2}p (2x AI)"
                else:
                    dst_label = "4K (2160p)" if target_res == "4k" else "1440p"
            else:
                dst_label = f"{self._osd_h}p" if self._osd_h > 0 else "Monitor"
            text = (
                r"{\an9\fs15\b1\bord1.8\shad0\1c&H8CE538&\3c&H101014&\alpha&H15&}"
                f"{tr('osd.upscale_active')}  {self._vid_h}p -> {dst_label}  [{up_name}]"
            )
        else:
            win_info = f"{self._osd_w}x{self._osd_h}" if self._osd_w > 0 else tr("osd.window")
            hint = tr("osd.hint_upscale") if upscaler != "off" else tr("osd.hint_off")
            text = (
                r"{\an9\fs13\b0\bord1.5\shad0\1c&HB8ADAD&\3c&H101014&\alpha&H40&}"
                f"{tr('osd.native')} {self._vid_h}p ({tr('osd.screen')} {win_info} | {hint})"
            )

        self.send_mpv(["osd-overlay", 1, "ass-events", text, 0, 720])

    def apply_audio_fx(self) -> None:
        """Hot-reloads FFmpeg lavfi audio filter chain on MPV without interrupting audio."""
        chain: List[str] = []

        if self.config.get("af_voice_clarity", False):
            # Cut mic rumble <75Hz and boost vocal intelligibility around 3kHz
            chain.append("highpass=f=75")
            chain.append("equalizer=f=3000:width_type=q:width=1.2:g=4.0")

        if self.config.get("af_bass_boost", False):
            # Warm punchy low-end shelf around 85Hz
            chain.append("equalizer=f=85:width_type=q:width=0.9:g=5.5")

        if self.config.get("af_normalizer", True):
            # Smooth whisper-to-scream volume jumps automatically
            chain.append("dynaudnorm=f=150:g=13:p=0.92")
            chain.append("acompressor=threshold=-16dB:ratio=3.5:attack=8:release=120")

        if chain:
            af_expr = f"lavfi=[{','.join(chain)}]"
            self.send_mpv(["set_property", "af", af_expr])
        else:
            self.send_mpv(["set_property", "af", ""])

    def shutdown(self) -> None:
        self._ipc_timer.stop()
        self.stop_stream()
        if self.mpv_proc.state() != QProcess.ProcessState.NotRunning:
            self.send_mpv(["quit"])
            if not self.mpv_proc.waitForFinished(800):
                self.mpv_proc.kill()
                self.mpv_proc.waitForFinished(500)
