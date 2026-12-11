"""On-demand downloader for official GPU/AI upscaling GLSL shaders (AMD FSR & FSRCNNX Neural Network)."""
import json
import urllib.request
from pathlib import Path
from typing import Dict, Optional

from .config import SHADERS_DIR

SHADER_TARGETS: Dict[str, str] = {
    "fsr": "FSR.glsl",
    "fsrcnnx_fast": "FSRCNNX_x2_8-0-4-1.glsl",
    "fsrcnnx_ultra": "FSRCNNX_x2_16-0-4-1.glsl",
}

DIRECT_URLS: Dict[str, str] = {
    "fsr": "https://gist.githubusercontent.com/agyild/82219c545228d70c5604f865ce0b0ce5/raw/FSR.glsl",
}


def get_upscaler_shader_path(mode: str) -> Optional[Path]:
    filename = SHADER_TARGETS.get(mode)
    if not filename:
        return None
    p = SHADERS_DIR / filename
    return p if p.is_file() else None


def get_effective_upscaler_shader(mode: str, target_res: str = "auto") -> Optional[Path]:
    """Returns the shader path, generating a forced-resolution / always-on variant when target_res != 'auto'."""
    base_path = get_upscaler_shader_path(mode)
    if base_path is None:
        return None
    # Never strip //!WHEN guard from the heavy 16-channel Ultra neural network (can trigger GPU TDR at 60fps)
    if target_res == "auto" or mode == "fsrcnnx_ultra":
        return base_path

    # Build a cached variant that removes //!WHEN guards and (for FSR) sets explicit target width/height
    variant_name = f"{base_path.stem}_{target_res}.glsl"
    variant_path = SHADERS_DIR / variant_name
    if variant_path.is_file() and variant_path.stat().st_size > 200:
        return variant_path

    target_w, target_h = (3840, 2160) if target_res == "4k" else (2560, 1440)
    raw_text = base_path.read_text(encoding="utf-8", errors="ignore")
    out_lines = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        # Strip //!WHEN conditions so GPU upscaling runs even in windowed mode (Supersampling)
        if stripped.startswith("//!WHEN"):
            continue
        if mode == "fsr":
            if stripped.startswith("//!WIDTH") and "OUTPUT.w" in stripped:
                out_lines.append(f"//!WIDTH {target_w}")
                continue
            if stripped.startswith("//!HEIGHT") and "OUTPUT.h" in stripped:
                out_lines.append(f"//!HEIGHT {target_h}")
                continue
        out_lines.append(line)

    variant_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return variant_path


def _resolve_fsrcnnx_url(filename: str) -> str:
    req = urllib.request.Request(
        "https://api.github.com/repos/igv/FSRCNN-TensorFlow/releases/latest",
        headers={"User-Agent": "TwitchoDesktop/1.0", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        rel = json.loads(resp.read().decode("utf-8"))
    for asset in rel.get("assets") or []:
        if str(asset.get("name", "")).lower() == filename.lower():
            url = str(asset.get("browser_download_url", ""))
            if url:
                return url
    raise RuntimeError(f"Shader {filename} não encontrado nas releases do GitHub.")


def ensure_upscaler_shader(mode: str) -> Path:
    filename = SHADER_TARGETS.get(mode)
    if not filename:
        raise ValueError(f"Modo de upscaler sem shader externo: {mode}")

    SHADERS_DIR.mkdir(parents=True, exist_ok=True)
    target = SHADERS_DIR / filename
    if target.is_file() and target.stat().st_size > 200:
        return target

    if mode in DIRECT_URLS:
        url = DIRECT_URLS[mode]
    else:
        url = _resolve_fsrcnnx_url(filename)

    req = urllib.request.Request(url, headers={"User-Agent": "TwitchoDesktop/1.0"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        content = resp.read()

    if len(content) < 200 or b"//!HOOK" not in content:
        raise RuntimeError(f"O ficheiro transferido para {filename} não parece um shader MPV válido.")

    target.write_bytes(content)
    return target
