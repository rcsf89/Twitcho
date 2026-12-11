import glob
import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
SHADERS_DIR = BASE_DIR / "shaders"
BIN_DIR = BASE_DIR / "bin"
SETTINGS_FILE = DATA_DIR / "settings.json"

DEFAULT_SETTINGS: Dict[str, Any] = {
    "language": "en",
    "favorites": [],
    "last_channel": "",
    "preferred_quality": "best",
    # Streamlink high-res & ad-handling options
    "supported_codecs": "h264,h265,av1",
    "low_latency": True,
    "disable_ads": True,
    "streamlink_auth_token": "",
    "custom_streamlink_args": "",
    "streamlink_path": "",
    "mpv_path": "",
    # Twitch Chat & Account credentials (optional; anonymous read-only works out of the box)
    "chat_username": "",
    "chat_oauth": "",
    "twitch_user_id": "",
    "twitch_client_id": "",
    "twitch_scopes": [],
    # Audio & Video Enhancement State
    "volume": 85,
    "muted": False,
    "fx_cas_sharpen": True,
    "fx_clarity_vibrance": False,
    "fx_denoise": False,
    "fx_deband": True,
    "fx_hq_upscale": True,
    "fx_upscaler": "spline36",
    "fx_upscale_target": "auto",
    "fx_upscale_watermark": True,
    "fx_split_compare": False,
    "fullscreen_chat_overlay": True,
    "notify_live": True,
    "video_brightness": 0,
    "video_contrast": 0,
    "video_saturation": 0,
    "video_gamma": 0,
    "af_normalizer": True,
    "af_voice_clarity": False,
    "af_bass_boost": False,
}


def find_executable(exe_name: str, custom_path: str = "") -> Optional[str]:
    """Locate streamlink.exe or mpv.exe across PATH and common Windows install folders."""
    if custom_path and os.path.isfile(custom_path):
        return custom_path

    exe_with_ext = exe_name if exe_name.lower().endswith(".exe") else f"{exe_name}.exe"

    # 1. Local portable bin folder inside project (direct or subfolder)
    local_bin = BIN_DIR / exe_with_ext
    if local_bin.is_file():
        return str(local_bin)
    if BIN_DIR.is_dir():
        nested = list(BIN_DIR.rglob(exe_with_ext))
        if nested:
            return str(nested[0])

    # 2. System PATH
    found_in_path = shutil.which(exe_name) or shutil.which(exe_with_ext)
    if found_in_path:
        return found_in_path

    # 3. Common Windows installation locations (WinGet, Official Installers, Scoop, Chocolatey)
    local_app = os.environ.get("LOCALAPPDATA", "")
    prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    prog_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    user_profile = os.environ.get("USERPROFILE", "")

    candidates: List[str] = [
        os.path.join(local_app, "Microsoft", "WinGet", "Links", exe_with_ext),
        os.path.join(local_app, "Programs", "Streamlink", "bin", exe_with_ext),
        os.path.join(prog_files, "Streamlink", "bin", exe_with_ext),
        os.path.join(prog_x86, "Streamlink", "bin", exe_with_ext),
        os.path.join(prog_files, "mpv", exe_with_ext),
        os.path.join(local_app, "Programs", "mpv", exe_with_ext),
        os.path.join(user_profile, "scoop", "apps", exe_name, "current", exe_with_ext),
        os.path.join(r"C:\ProgramData\chocolatey\bin", exe_with_ext),
        os.path.join(r"C:\mpv", exe_with_ext),
    ]

    for path in candidates:
        if path and os.path.isfile(path):
            return path

    # 4. Scan WinGet Packages folder if Links wasn't populated yet
    if local_app:
        winget_pkgs = os.path.join(local_app, "Microsoft", "WinGet", "Packages")
        if os.path.isdir(winget_pkgs):
            pattern = os.path.join(winget_pkgs, f"*{exe_name}*", "**", exe_with_ext)
            matches = glob.glob(pattern, recursive=True)
            if matches:
                return matches[0]

    return None


class AppConfig:
    """Manages persistent JSON settings for Twitcho."""

    def __init__(self) -> None:
        self.data: Dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if SETTINGS_FILE.is_file():
            try:
                with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    self.data.update(loaded)
            except Exception:
                pass

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, DEFAULT_SETTINGS.get(key, default))

    def set(self, key: str, value: Any, save_now: bool = True) -> None:
        self.data[key] = value
        if save_now:
            self.save()
