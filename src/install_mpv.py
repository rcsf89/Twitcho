"""Downloads and extracts portable mpv.exe for Windows into twitcho/bin/."""
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Callable, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
BIN_DIR = BASE_DIR / "bin"

GITHUB_REPOS = [
    "https://api.github.com/repos/shinchiro/mpv-winbuild-cmake/releases/latest",
    "https://api.github.com/repos/zhongfly/mpv-winbuild/releases/latest",
]


def _pick_mpv_asset() -> Tuple[str, str]:
    for api_url in GITHUB_REPOS:
        try:
            req = urllib.request.Request(
                api_url,
                headers={"User-Agent": "TwitchoInstaller/1.0", "Accept": "application/vnd.github+json"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                release = json.loads(resp.read().decode("utf-8"))
            assets = release.get("assets") or []
            # Prefer standard mpv-x86_64-*.7z (compatible with all 64-bit CPUs, non-dev, non-v3)
            candidates = []
            for a in assets:
                name = str(a.get("name", ""))
                lower = name.lower()
                url = str(a.get("browser_download_url", ""))
                if not url or not lower.endswith(".7z"):
                    continue
                if "dev" in lower or "debug" in lower or "arm64" in lower or "i686" in lower:
                    continue
                if lower.startswith("mpv-x86_64-"):
                    score = 0 if "-v3-" in lower else 10
                    candidates.append((score, name, url))
            if candidates:
                candidates.sort(key=lambda x: -x[0])
                _, name, url = candidates[0]
                return name, url
        except Exception:
            continue
    raise RuntimeError("Não foi possível obter a ligação de transferência do mpv no GitHub.")


def _extract_7z(archive_path: Path, dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    # Try Windows 11 built-in tar.exe first (fast, native C)
    tar_exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "tar.exe")
    if os.path.isfile(tar_exe):
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            [tar_exe, "-xf", str(archive_path), "-C", str(dest_dir)],
            capture_output=True,
            creationflags=creation_flags,
        )
        if res.returncode == 0 and (dest_dir / "mpv.exe").is_file():
            return

    # Fallback: py7zr (works on Windows 10 and 11)
    try:
        import py7zr
    except ImportError as exc:
        raise RuntimeError(
            "Missing py7zr module to extract .7z archive. Run install_dependencies.bat."
        ) from exc

    with py7zr.SevenZipFile(archive_path, mode="r") as z:
        z.extractall(path=dest_dir)


def install_mpv_portable(progress_cb: Optional[Callable[[str], None]] = None) -> Path:
    def log(msg: str) -> None:
        if progress_cb:
            progress_cb(msg)
        else:
            print(msg, flush=True)

    target_exe = BIN_DIR / "mpv.exe"
    if target_exe.is_file():
        log(f"mpv.exe already exists at: {target_exe}")
        return target_exe

    BIN_DIR.mkdir(parents=True, exist_ok=True)
    log("Searching for the latest mpv build (Windows x64)...")
    name, url = _pick_mpv_asset()
    archive_path = BIN_DIR / name

    log(f"Downloading {name}...")
    req = urllib.request.Request(url, headers={"User-Agent": "TwitchoInstaller/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(archive_path, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        downloaded = 0
        last_pct = -5
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            out.write(chunk)
            downloaded += len(chunk)
            if total > 0:
                pct = int(downloaded * 100 / total)
                if pct >= last_pct + 5 or pct == 100:
                    last_pct = pct
                    mb_done = downloaded / (1024 * 1024)
                    mb_tot = total / (1024 * 1024)
                    log(f"A transferir mpv... {pct}% ({mb_done:.1f} / {mb_tot:.1f} MB)")

    log("A extrair mpv para a pasta bin\\ ...")
    try:
        _extract_7z(archive_path, BIN_DIR)
    finally:
        try:
            archive_path.unlink(missing_ok=True)
        except Exception:
            pass

    if not target_exe.is_file():
        # In case archive had a subfolder, move mpv.exe & dlls up or locate it
        found = list(BIN_DIR.rglob("mpv.exe"))
        if found:
            return found[0]
        raise RuntimeError("A extração terminou mas mpv.exe não foi encontrado em bin\\.")

    log(f"mpv instalado com sucesso em: {target_exe}")
    return target_exe


if __name__ == "__main__":
    try:
        install_mpv_portable()
    except Exception as e:
        print(f"[ERRO] {e}", file=sys.stderr)
        raise SystemExit(1)
