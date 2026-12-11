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
