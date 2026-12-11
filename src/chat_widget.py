import json
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QColor
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QVBoxLayout, QWidget

from .config import AppConfig
from .i18n import get_chat_strings

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
CHAT_HTML_PATH = ASSETS_DIR / "chat.html"
USER_AGENT = "TwitchoDesktop/1.0"


def _fetch_json(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 10) -> Any:
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    try:
        req = urllib.request.Request(url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return None


def _parse_7tv_emote(item: Dict[str, Any]) -> Optional[Tuple[str, Dict[str, Any]]]:
    data = item.get("data") or item
    host = data.get("host") if isinstance(data, dict) else None
    if not isinstance(host, dict):
        return None
    base_url = str(host.get("url") or "")
    files = host.get("files")
    if not base_url or not isinstance(files, list) or not files:
        return None

    names = [str(f.get("name") or "") for f in files if isinstance(f, dict)]
    pick = None
    for preferred in ("2x.webp", "2x.gif", "2x.avif", "2x.png", "1x.webp", "1x.gif"):
        if preferred in names:
            pick = preferred
            break
    if not pick and names:
        pick = names[0]
    if not pick:
        return None

    if base_url.startswith("//"):
        base_url = "https:" + base_url
    flags = int(item.get("flags") or 0) | int(data.get("flags") or 0)
    code = str(item.get("name") or data.get("name") or "").strip()
    if not code:
        return None
    return code, {
        "url": f"{base_url}/{pick}",
        "zw": (flags & 256) == 256,
        "provider": "7TV",
    }


def _parse_badge_sets(sets: Any) -> Dict[str, Dict[str, str]]:
    out: Dict[str, Dict[str, str]] = {}
    if not isinstance(sets, list):
        return out
    for s in sets:
        if not isinstance(s, dict):
            continue
        set_id = str(s.get("set_id") or "")
        versions = s.get("versions")
        if not set_id or not isinstance(versions, list):
            continue
        for v in versions:
            if not isinstance(v, dict):
                continue
            vid = str(v.get("id") or "")
            url = str(v.get("image_url_2x") or v.get("image_url_1x") or v.get("image_url_4x") or "")
            if vid and url:
                out[f"{set_id}/{vid}"] = {
                    "url": url,
                    "title": str(v.get("title") or f"{set_id} ({vid})"),
                }
    return out


def _twitch_emote_url(emote_id: str) -> str:
    return f"https://static-cdn.jtvnw.net/emoticons/v2/{emote_id}/default/dark/2.0"


class TwitchChatWidget(QWidget):
    """Hosts the high-FPS HTML5/WebSocket Twitch chat with real Twitch badges & emotes + 7TV/BTTV/FFZ.

    Fetches 7TV, BTTV, FFZ, and Twitch badges/emotes in Python background threads to avoid
    Chromium file:// CORS restrictions and ensure 100% reliable rendering.
    """

    _assets_ready = Signal(dict)

    def __init__(self, config: AppConfig, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.config = config
        self._page_ready = False
        self._pending_channel: Optional[str] = None
        self._current_channel = ""
        self._globals_loaded = False
        self._pending_payloads: List[Dict[str, Any]] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.web = QWebEngineView(self)
        self.web.page().setBackgroundColor(QColor("#141419"))

        settings = self.web.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)

        self._assets_ready.connect(self._inject_assets)
        self.web.loadFinished.connect(self._on_load_finished)
        self.web.setUrl(QUrl.fromLocalFile(str(CHAT_HTML_PATH)))

        layout.addWidget(self.web)

        # Pre-fetch global 7TV/BTTV/FFZ/Twitch emotes & badges immediately in background
        self._start_global_assets_fetch()

    def _auth_payload(self) -> Tuple[str, str, str, str]:
        user = str(self.config.get("chat_username", "")).strip()
        oauth = str(self.config.get("chat_oauth", "")).strip()
        client_id = str(self.config.get("twitch_client_id", "")).strip()
        user_id = str(self.config.get("twitch_user_id", "")).strip()
        return user, oauth, client_id, user_id

    def _helix_headers(self) -> Optional[Dict[str, str]]:
        _, oauth, client_id, _ = self._auth_payload()
        tok = oauth[6:].strip() if oauth.lower().startswith("oauth:") else oauth
        if tok and client_id:
            return {"Authorization": f"Bearer {tok}", "Client-Id": client_id}
        return None

    def _on_load_finished(self, ok: bool) -> None:
        self._page_ready = ok
        if not ok:
            return
        self.refresh_language()
        if self._pending_payloads:
            queued = list(self._pending_payloads)
            self._pending_payloads.clear()
            for payload in queued:
                self._inject_assets(payload)
        if self._pending_channel:
            ch = self._pending_channel
            self._pending_channel = None
            self.join_channel(ch)

    def _inject_assets(self, payload: Dict[str, Any]) -> None:
        if not self._page_ready:
            self._pending_payloads.append(payload)
            return
        # Ignore stale channel payloads if user already switched channels
        ch = payload.get("channel")
        if ch and ch != self._current_channel:
            return
        js = f"window.TwitchoChat && window.TwitchoChat.ingestData({json.dumps(payload)});"
        self.web.page().runJavaScript(js)

    def _start_global_assets_fetch(self) -> None:
        helix_hdrs = self._helix_headers()
        _, _, _, user_id = self._auth_payload()

        def worker() -> None:
            global_emotes: Dict[str, Dict[str, Any]] = {}
            twitch_global_emotes: Dict[str, Dict[str, Any]] = {}
            twitch_user_emotes: Dict[str, Dict[str, Any]] = {}
            global_badges: Dict[str, Dict[str, str]] = {}

            # 1. FFZ & BTTV Global first so 7TV takes priority if names collide
            ffz = _fetch_json("https://api.frankerfacez.com/v1/set/global")
            if isinstance(ffz, dict) and isinstance(ffz.get("sets"), dict):
                for s in ffz["sets"].values():
                    for e in (s.get("emoticons") or []):
                        urls = e.get("urls") or {}
                        u = urls.get("2") or urls.get("1")
                        if e.get("name") and u:
                            u = "https:" + u if str(u).startswith("//") else str(u)
                            global_emotes[e["name"]] = {"url": u, "zw": False, "provider": "FFZ"}

            bttv = _fetch_json("https://api.betterttv.net/3/cached/emotes/global")
            if isinstance(bttv, list):
                for e in bttv:
                    if e.get("code") and e.get("id"):
                        global_emotes[e["code"]] = {
                            "url": f"https://cdn.betterttv.net/emote/{e['id']}/2x.webp",
                            "zw": False,
                            "provider": "BTTV",
                        }

            # 2. 7TV Global (highest priority among third-party globals)
            for host in ("https://7tv.io/v3/emote-sets/global", "https://api.7tv.app/v3/emote-sets/global"):
                stv = _fetch_json(host)
                if isinstance(stv, dict) and isinstance(stv.get("emotes"), list):
                    for item in stv["emotes"]:
                        parsed = _parse_7tv_emote(item)
                        if parsed:
                            global_emotes[parsed[0]] = parsed[1]
                    break

            # 3. Official Twitch Global Badges (Helix -> fallback IVR)
            if helix_hdrs:
                hb = _fetch_json("https://api.twitch.tv/helix/chat/badges/global", helix_hdrs)
                if isinstance(hb, dict):
                    global_badges.update(_parse_badge_sets(hb.get("data")))
            if not global_badges:
                ivr_b = _fetch_json("https://api.ivr.fi/v2/twitch/badges/global")
                global_badges.update(_parse_badge_sets(ivr_b))

            # 4. Official Twitch Global & User Emotes (Helix)
            if helix_hdrs:
                he = _fetch_json("https://api.twitch.tv/helix/chat/emotes/global", helix_hdrs)
                if isinstance(he, dict) and isinstance(he.get("data"), list):
                    for e in he["data"]:
                        if e.get("name") and e.get("id"):
                            twitch_global_emotes[e["name"]] = {
                                "url": _twitch_emote_url(str(e["id"])),
                                "zw": False,
                                "provider": "Twitch",
                            }
                if user_id:
                    ue = _fetch_json(
                        f"https://api.twitch.tv/helix/chat/emotes/user?user_id={urllib.parse.quote(user_id)}",
                        helix_hdrs,
                    )
                    if isinstance(ue, dict) and isinstance(ue.get("data"), list):
                        for e in ue["data"]:
                            if e.get("name") and e.get("id"):
                                twitch_user_emotes[e["name"]] = {
                                    "url": _twitch_emote_url(str(e["id"])),
                                    "zw": False,
                                    "provider": "Twitch",
                                }

            self._globals_loaded = True
            self._assets_ready.emit(
                {
                    "globalEmotes": global_emotes,
                    "twitchGlobalEmotes": twitch_global_emotes,
                    "twitchUserEmotes": twitch_user_emotes,
                    "globalBadges": global_badges,
                }
            )

        threading.Thread(target=worker, daemon=True).start()

    def _start_channel_assets_fetch(self, channel: str) -> None:
        helix_hdrs = self._helix_headers()

        def worker() -> None:
            room_id = ""
            # Resolve room_id reliably via Helix -> IVR -> FFZ
            if helix_hdrs:
                hu = _fetch_json(
                    f"https://api.twitch.tv/helix/users?login={urllib.parse.quote(channel)}",
                    helix_hdrs,
                )
                if isinstance(hu, dict) and hu.get("data"):
                    room_id = str(hu["data"][0].get("id") or "")

            if not room_id:
                ivr_u = _fetch_json(
                    f"https://api.ivr.fi/v2/twitch/user?login={urllib.parse.quote(channel)}"
                )
                if isinstance(ivr_u, list) and ivr_u:
                    room_id = str(ivr_u[0].get("id") or "")

            if not room_id:
                ffz_u = _fetch_json(f"https://api.frankerfacez.com/v1/room/{urllib.parse.quote(channel)}")
                if isinstance(ffz_u, dict) and isinstance(ffz_u.get("room"), dict):
                    room_id = str(ffz_u["room"].get("twitch_id") or "")

            channel_emotes: Dict[str, Dict[str, Any]] = {}
            twitch_channel_emotes: Dict[str, Dict[str, Any]] = {}
            channel_badges: Dict[str, Dict[str, str]] = {}

            if room_id:
                # 1. FFZ & BTTV Channel first
                ffz = _fetch_json(f"https://api.frankerfacez.com/v1/room/id/{room_id}")
                if isinstance(ffz, dict) and isinstance(ffz.get("sets"), dict):
                    for s in ffz["sets"].values():
                        for e in (s.get("emoticons") or []):
                            urls = e.get("urls") or {}
                            u = urls.get("2") or urls.get("1")
                            if e.get("name") and u:
                                u = "https:" + u if str(u).startswith("//") else str(u)
                                channel_emotes[e["name"]] = {"url": u, "zw": False, "provider": "FFZ"}

                bttv = _fetch_json(f"https://api.betterttv.net/3/cached/users/twitch/{room_id}")
                if isinstance(bttv, dict):
                    for e in list(bttv.get("channelEmotes") or []) + list(bttv.get("sharedEmotes") or []):
                        if e.get("code") and e.get("id"):
                            channel_emotes[e["code"]] = {
                                "url": f"https://cdn.betterttv.net/emote/{e['id']}/2x.webp",
                                "zw": False,
                                "provider": "BTTV",
                            }

                # 2. 7TV Channel (highest priority — overrides BTTV/FFZ if duplicate code)
                for base in ("https://7tv.io/v3/users/twitch/", "https://api.7tv.app/v3/users/twitch/"):
                    stv = _fetch_json(f"{base}{room_id}")
                    if isinstance(stv, dict):
                        eset = stv.get("emote_set") or {}
                        elist = eset.get("emotes") if isinstance(eset, dict) else None
                        if isinstance(elist, list) and elist:
                            for item in elist:
                                parsed = _parse_7tv_emote(item)
                                if parsed:
                                    channel_emotes[parsed[0]] = parsed[1]
                            break

                # 3. Official Twitch Channel Badges (Helix -> fallback IVR)
                if helix_hdrs:
                    hb = _fetch_json(
                        f"https://api.twitch.tv/helix/chat/badges?broadcaster_id={room_id}",
                        helix_hdrs,
                    )
                    if isinstance(hb, dict):
                        channel_badges.update(_parse_badge_sets(hb.get("data")))
                if not channel_badges:
                    ivr_b = _fetch_json(f"https://api.ivr.fi/v2/twitch/badges/channel?id={room_id}")
                    channel_badges.update(_parse_badge_sets(ivr_b))

                # 4. Official Twitch Channel Emotes (Helix -> fallback IVR)
                if helix_hdrs:
                    he = _fetch_json(
                        f"https://api.twitch.tv/helix/chat/emotes?broadcaster_id={room_id}",
                        helix_hdrs,
                    )
                    if isinstance(he, dict) and isinstance(he.get("data"), list):
                        for e in he["data"]:
                            if e.get("name") and e.get("id"):
                                twitch_channel_emotes[e["name"]] = {
                                    "url": _twitch_emote_url(str(e["id"])),
                                    "zw": False,
                                    "provider": "Twitch",
                                }

            if not twitch_channel_emotes:
                ivr_e = _fetch_json(
                    f"https://api.ivr.fi/v2/twitch/emotes/channel/{urllib.parse.quote(channel)}"
                )
                if isinstance(ivr_e, dict):
                    for prod in ivr_e.get("subProducts") or []:
                        for e in (prod.get("emotes") or []):
                            if e.get("code") and e.get("id"):
                                twitch_channel_emotes[e["code"]] = {
                                    "url": _twitch_emote_url(str(e["id"])),
                                    "zw": False,
                                    "provider": "Twitch",
                                }
                    for key in ("bitEmotes", "followerEmotes"):
                        for e in ivr_e.get(key) or []:
                            if e.get("code") and e.get("id"):
                                twitch_channel_emotes[e["code"]] = {
                                    "url": _twitch_emote_url(str(e["id"])),
                                    "zw": False,
                                    "provider": "Twitch",
                                }

            self._assets_ready.emit(
                {
                    "channel": channel,
                    "channelEmotes": channel_emotes,
                    "twitchChannelEmotes": twitch_channel_emotes,
                    "channelBadges": channel_badges,
                }
            )

        threading.Thread(target=worker, daemon=True).start()

    def refresh_language(self) -> None:
        if not self._page_ready:
            return
        strings = get_chat_strings()
        js = f"window.TwitchoChat && window.TwitchoChat.setLanguage({json.dumps(strings)});"
        self.web.page().runJavaScript(js)

    def join_channel(self, channel: str) -> None:
        clean = channel.strip().lower()
        if not clean:
            return
        self._current_channel = clean
        if not self._page_ready:
            self._pending_channel = clean
            return

        user, oauth, client_id, user_id = self._auth_payload()
        js = (
            f"window.TwitchoChat && window.TwitchoChat.join("
            f"{json.dumps(clean)}, {json.dumps(user)}, {json.dumps(oauth)}, "
            f"{json.dumps(client_id)}, {json.dumps(user_id)});"
        )
        self.web.page().runJavaScript(js)
        self._start_channel_assets_fetch(clean)

    def refresh_credentials(self) -> None:
        if not self._page_ready:
            return
        user, oauth, client_id, user_id = self._auth_payload()
        js = (
            f"window.TwitchoChat && window.TwitchoChat.setCredentials("
            f"{json.dumps(user)}, {json.dumps(oauth)}, "
            f"{json.dumps(client_id)}, {json.dumps(user_id)});"
        )
        self.web.page().runJavaScript(js)
        self._start_global_assets_fetch()
        if self._current_channel:
            self._start_channel_assets_fetch(self._current_channel)
