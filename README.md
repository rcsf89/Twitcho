# Twitcho — Native Twitch Desktop Player & Chat (1440p60 • HEVC/AV1 • GPU Shaders • Real Twitch + 7TV Chat)

A lightweight, native Windows desktop app combining **Streamlink + GPU-accelerated mpv** and a **real-time HTML5 Twitch Chat** with **official Twitch badges & emotes + 7TV, BetterTTV, and FrankerFaceZ** — no web browser required.

![Twitcho Desktop Player & Chat](docs/screenshot.png)

---

## Requirements

- **Windows 10 / 11 (64-bit)**
- Python 3.10+ *(auto-installed via WinGet if missing)*
- Streamlink & portable `mpv` *(auto-installed by `install_dependencies.bat`)*

---

## Quick Start

1. Clone or download this repository.
2. Double-click **`install_dependencies.bat`** on first run (automatically installs `Python`, `Streamlink`, `mpv`, and the `.venv` with `PySide6`).
3. Double-click **`start_twitcho.bat`** to launch Twitcho.

---

## Features

### 1. Up to 1440p60 (2K Enhanced Broadcasting — HEVC / AV1)
- Automatically passes `--twitch-supported-codecs h264,h265,av1` to Streamlink to unlock **1440p60 HEVC (H.265) and AV1** streams.
- Hardware-accelerated GPU decoding (`--hwdec=auto-safe` in `mpv`) without needing paid Microsoft Store codec extensions.
- Optional authenticated token support in **⚙ Settings -> Streamlink Token** for streams requiring Twitch authentication.

### 2. ✨ Real-Time Video & Audio Enhancement Studio
Click **✨ Video & Audio** in the top bar to adjust GPU shaders and audio DSP live (no stream restart):
- **GPU / AI Upscalers:** Spline36 + Sigmoid, EWA Lanczos Sharp, **AMD FSR 1.0**, **AI Neural FSRCNNX x2**, and **NVIDIA RTX Video Super Resolution**, with optional **Force 1440p / 4K** target and **Before / After Split Compare**.
- **AMD FidelityFX CAS (`shaders/cas_sharpen.glsl`):** Contrast-adaptive sharpening without halo artifacts.
- **Clarity & Vibrance (`shaders/clarity_vibrance.glsl`):** Local micro-contrast and natural color boost.
- **Deblocking & GPU Anti-Banding (`shaders/denoise_soft.glsl`):** Cleans up low-bitrate compression blocks and dark-scene banding.
- **Quick Color Presets + Equalizer:** Includes *Dark Visibility (FPS)*, *Vivid*, plus Brightness, Contrast, Saturation, and Gamma sliders.
- **Real-Time Audio DSP:**
  - **Dynamic Anti-Scream Normalizer:** Lifts quiet speech/footsteps and tames sudden loud peaks (`dynaudnorm` + `acompressor`).
  - **Voice Clarity:** Cuts low-end mic rumble (`<75Hz`) and enhances vocal presence (`3kHz`).
  - **Bass Boost:** `85Hz` low-end boost + Volume up to **150%**.

### 3. 💬 Real-Time Chat with Official Twitch Badges & Emotes + 7TV / BTTV / FFZ
- Works out of the box in **anonymous read-only mode** — no login needed to watch and read chat.
- Displays **real official Twitch badges** (Broadcaster, Mod, VIP, custom channel Subscriber badges, Bits, Prime, Turbo, Partner, etc.) and **official Twitch global & channel emotes**, alongside animated **7TV (including zero-width overlays), BetterTTV, and FrankerFaceZ** emotes.
- Includes a searchable **Emote Picker (`😊`)** with provider tabs (**All / Twitch / 7TV / BTTV / FFZ**).
- Sign in via **🟣 Sign In** (or **⚙ Settings**) to send chat messages, view your followed live channels, and browse the **🏠 Explore** directory.

### 4. 🎬 Built-In VOD Browser & Native VOD Playback (No Login Required)
- **🎬 VODs Browser:** Click **🎬 VODs** in the top bar (or right-click any channel in the sidebar) to browse **Past Broadcasts**, **Highlights**, and **Uploads** for any Twitch channel without needing to log in.
- **Direct URL Support:** Paste any `twitch.tv/videos/...` URL straight into the top bar to start watching immediately.
- **Full VOD Seek Bar:** Scrub smoothly through timestamps with `-10s` / `+10s` skip controls, full GPU shaders/upscaling (RTX VSR, FSR, CAS), audio DSP, and quality selection.

### 5. Multi-Stream, Explore, PiP & System Tray
- **⊞ Multi-Stream:** Watch 2 to 4 channels simultaneously in a GPU-accelerated grid with 1-click audio focus.
- **🏠 Explore:** Browse live Top Streams and Categories directly inside the app.
- **📌 Picture-in-Picture (PiP):** Always-on-top compact floating window (`Alt+P`).
- **💬 Fullscreen Chat Overlay:** Semi-transparent chat overlay in Fullscreen mode (`F11` / `Alt+O`).
- **Live Notifications:** System tray alerts when favorite or followed streamers go live.

### 6. 🌐 Multi-Language Interface
Switch languages live in **⚙ Settings -> Interface & Language**:
- **English** (default)
- **Português**
- **Español**
- **Français**
- **Deutsch**

---

## Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| **`F11`** | Toggle Fullscreen |
| **`Esc`** | Exit Fullscreen / Theater Mode |
| **`Alt + T`** | Toggle Theater Mode (Video + Chat) |
| **`Alt + P`** | Toggle Picture-in-Picture (PiP) |
| **`Alt + O`** | Toggle Fullscreen Chat Overlay |
| **`Alt + C`** | Show / Hide Chat |
| **`Alt + S`** | Show / Hide Favorites Sidebar |
| **`Alt + R`** | Reload and sync live low-latency stream |

---

## License

MIT License — see [LICENSE](LICENSE) for details.
