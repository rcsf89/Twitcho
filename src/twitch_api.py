import json
import threading
import urllib.parse
import urllib.request
from typing import Any, Dict, List

from PySide6.QtCore import QObject, Signal


class ChannelStatusFetcher(QObject):
    """Fetches online/offline status, viewer count, game, and title for favorite channels."""

    status_updated = Signal(list)

    def __init__(self, parent: QObject = None) -> None:
        super().__init__(parent)
        self._busy = False

    def refresh(self, channels: List[str]) -> None:
        clean = [c.strip().lower() for c in channels if c and c.strip()]
        if not clean:
            self.status_updated.emit([])
            return
        if self._busy:
            return
        self._busy = True
        thread = threading.Thread(target=self._worker, args=(clean,), daemon=True)
        thread.start()

    def _worker(self, channels: List[str]) -> None:
        results_map: Dict[str, Dict[str, Any]] = {
            ch: {
                "login": ch,
                "display_name": ch,
                "online": False,
                "viewers": 0,
                "title": "",
                "game": "",
            }
            for ch in channels
        }
        try:
            # Query in batches of up to 25 channels via public IVR Twitch metadata endpoint
            for idx in range(0, len(channels), 25):
                batch = channels[idx : idx + 25]
                joined = ",".join(urllib.parse.quote(c) for c in batch)
                url = f"https://api.ivr.fi/v2/twitch/user?login={joined}"
                req = urllib.request.Request(
                    url,
                    headers={
                        "User-Agent": "TwitchoDesktop/1.0",
                        "Accept": "application/json",
                    },
                )
                with urllib.request.urlopen(req, timeout=8) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))

                if isinstance(payload, list):
                    for item in payload:
                        if not isinstance(item, dict):
                            continue
                        login = str(item.get("login", "")).lower()
                        if not login or login not in results_map:
                            continue
                        stream = item.get("stream")
                        is_live = isinstance(stream, dict) and bool(stream)
                        viewers = int(stream.get("viewersCount") or stream.get("viewers") or 0) if is_live else 0
                        game_obj = stream.get("game") if is_live else None
                        game_name = (
                            str(game_obj.get("displayName") or game_obj.get("name") or "")
                            if isinstance(game_obj, dict)
                            else ""
                        )
                        results_map[login] = {
                            "login": login,
                            "display_name": str(item.get("displayName") or login),
                            "online": is_live,
                            "viewers": viewers,
                            "title": str(stream.get("title") or "") if is_live else "",
                            "game": game_name,
                        }
        except Exception:
            # Fail silently and still emit known channel list so sidebar always works
            pass
        finally:
            self._busy = False

        ordered = sorted(
            results_map.values(),
            key=lambda x: (not x["online"], -x["viewers"], x["login"]),
        )
        self.status_updated.emit(ordered)


class FollowedStreamsFetcher(QObject):
    """Fetches live followed channels via official Twitch Helix API when user:read:follows scope is present."""

    followed_updated = Signal(list)

    def __init__(self, parent: QObject = None) -> None:
        super().__init__(parent)
        self._busy = False

    def refresh(self, user_id: str, client_id: str, oauth_token: str) -> None:
        tok = oauth_token.strip()
        if tok.lower().startswith("oauth:"):
            tok = tok[6:].strip()
        if not (user_id and client_id and tok):
            self.followed_updated.emit([])
            return
        if self._busy:
            return
        self._busy = True
        threading.Thread(
            target=self._worker,
            args=(user_id.strip(), client_id.strip(), tok),
            daemon=True,
        ).start()

    def _worker(self, user_id: str, client_id: str, tok: str) -> None:
        streams: List[Dict[str, Any]] = []
        try:
            url = f"https://api.twitch.tv/helix/streams/followed?user_id={urllib.parse.quote(user_id)}&first=50"
            req = urllib.request.Request(
                url,
                headers={
                    "Authorization": f"Bearer {tok}",
                    "Client-Id": client_id,
                    "User-Agent": "TwitchoDesktop/1.0",
                },
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            for item in payload.get("data") or []:
                login = str(item.get("user_login") or "").lower()
                if not login:
                    continue
                streams.append(
                    {
                        "login": login,
                        "display_name": str(item.get("user_name") or login),
                        "online": True,
                        "viewers": int(item.get("viewer_count") or 0),
                        "title": str(item.get("title") or ""),
                        "game": str(item.get("game_name") or ""),
                    }
                )
        except Exception:
            pass
        finally:
            self._busy = False

        streams.sort(key=lambda x: (-x["viewers"], x["login"]))
        self.followed_updated.emit(streams)


class ChannelVodsFetcher(QObject):
    """Fetches recent VODs for a Twitch channel using Twitch's public GQL endpoint (no login required)."""

    vods_loaded = Signal(str, list, str)  # (channel, vods_list, error_msg)

    _GQL_URL = "https://gql.twitch.tv/gql"
    _PUBLIC_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"

    def __init__(self, parent: QObject = None) -> None:
        super().__init__(parent)
        self._req_id = 0

    def fetch(self, channel: str, broadcast_type: str = "ARCHIVE", limit: int = 30) -> None:
        clean = channel.strip().lower()
        for prefix in ("https://www.twitch.tv/", "http://www.twitch.tv/", "twitch.tv/"):
            if clean.startswith(prefix):
                clean = clean[len(prefix) :]
        clean = clean.split("/")[0].split("?")[0].strip()
        if not clean:
            self.vods_loaded.emit("", [], "Invalid channel name")
            return

        self._req_id += 1
        req_id = self._req_id
        threading.Thread(
            target=self._worker,
            args=(req_id, clean, broadcast_type, limit),
            daemon=True,
        ).start()

    def _worker(self, req_id: int, channel: str, broadcast_type: str, limit: int) -> None:
        vods: List[Dict[str, Any]] = []
        err = ""
        try:
            type_filter = f", type: {broadcast_type}" if broadcast_type in ("ARCHIVE", "HIGHLIGHT", "UPLOAD") else ""
            query = (
                "query($login: String!, $first: Int!) {"
                "  user(login: $login) {"
                "    login"
                "    displayName"
                f"    videos(first: $first, sort: TIME{type_filter}) {{"
                "      edges {"
                "        node {"
                "          id"
                "          title"
                "          lengthSeconds"
                "          viewCount"
                "          publishedAt"
                "          broadcastType"
                "          previewThumbnailURL(width: 320, height: 180)"
                "          game { displayName }"
                "        }"
                "      }"
                "    }"
                "  }"
                "}"
            )
            body = json.dumps(
                {"query": query, "variables": {"login": channel, "first": limit}}
            ).encode("utf-8")
            req = urllib.request.Request(
                self._GQL_URL,
                data=body,
                headers={
                    "Client-ID": self._PUBLIC_CLIENT_ID,
                    "Content-Type": "application/json",
                    "User-Agent": "TwitchoDesktop/1.0",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                payload = json.loads(resp.read().decode("utf-8"))

            user = (payload.get("data") or {}).get("user")
            if not user:
                err = f"Channel '{channel}' not found."
            else:
                display_name = str(user.get("displayName") or channel)
                login = str(user.get("login") or channel).lower()
                edges = ((user.get("videos") or {}).get("edges")) or []
                for edge in edges:
                    node = (edge or {}).get("node") or {}
                    vid = str(node.get("id") or "").strip()
                    if not vid:
                        continue
                    game_obj = node.get("game") or {}
                    vods.append(
                        {
                            "id": vid,
                            "channel": login,
                            "display_name": display_name,
                            "title": str(node.get("title") or f"VOD {vid}"),
                            "duration": int(node.get("lengthSeconds") or 0),
                            "views": int(node.get("viewCount") or 0),
                            "published_at": str(node.get("publishedAt") or ""),
                            "broadcast_type": str(node.get("broadcastType") or ""),
                            "thumbnail": str(node.get("previewThumbnailURL") or ""),
                            "game": str(game_obj.get("displayName") or ""),
                            "url": f"https://www.twitch.tv/videos/{vid}",
                        }
                    )
        except Exception as exc:
            err = str(exc)

        if req_id == self._req_id:
            self.vods_loaded.emit(channel, vods, err)
