import json
import threading
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .i18n import tr


def validate_twitch_token(raw_token: str) -> Tuple[bool, Dict[str, Any]]:
    """Validates an OAuth access token via Twitch's official /oauth2/validate endpoint."""
    tok = raw_token.strip()
    if tok.lower().startswith("oauth:"):
        tok = tok[6:].strip()
    if not tok or len(tok) < 15:
        return False, {"error": tr("login.err_short")}

    req = urllib.request.Request(
        "https://id.twitch.tv/oauth2/validate",
        headers={
            "Authorization": f"OAuth {tok}",
            "User-Agent": "TwitchoDesktop/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, dict) and data.get("login"):
            data["access_token"] = tok
            return True, data
        return False, {"error": tr("login.err_unexpected")}
    except urllib.error.HTTPError as exc:
        return False, {"error": tr("login.err_http", code=exc.code)}
    except Exception as exc:
        return False, {"error": str(exc)}


class QuickLoginDialog(QDialog):
    """Clean native login dialog that opens Twitch Token Generator in the user's supported browser
    and validates + saves the Twitch account automatically in 1 click."""

    login_succeeded = Signal(dict)
    _validation_finished = Signal(bool, dict)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("login.title"))
        self.setMinimumWidth(520)
        self._validating = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        title = QLabel(f"<h3 style='color:#a970ff; margin:0;'>{tr('login.heading')}</h3>")
        layout.addWidget(title)

        steps = QLabel(f"<p style='color:#efeff1; line-height:1.5; margin:0;'>{tr('login.steps')}</p>")
        steps.setWordWrap(True)
        steps.setStyleSheet(
            "background-color:#1a1824; border:1px solid #352b4d; border-radius:8px; padding:12px;"
        )
        layout.addWidget(steps)

        btn_open = QPushButton(tr("login.open_browser"))
        btn_open.setObjectName("PrimaryBtn")
        btn_open.setFixedHeight(38)
        btn_open.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://twitchtokengenerator.com/"))
        )
        layout.addWidget(btn_open)

        tok_row = QHBoxLayout()
        self.ed_token = QLineEdit()
        self.ed_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_token.setPlaceholderText(tr("login.token_placeholder"))
        self.ed_token.returnPressed.connect(self._on_submit)
        tok_row.addWidget(self.ed_token, 1)

        self.btn_paste = QPushButton(tr("login.paste_btn"))
        self.btn_paste.setObjectName("AccentBtn")
        self.btn_paste.setFixedHeight(34)
        self.btn_paste.clicked.connect(self._on_paste_and_login)
        tok_row.addWidget(self.btn_paste)
        layout.addLayout(tok_row)

        self.lbl_status = QLabel(tr("login.waiting"))
        self.lbl_status.setStyleSheet("color:#adadb8; font-size:12px;")
        layout.addWidget(self.lbl_status)

        bottom = QHBoxLayout()
        bottom.addStretch()
        btn_cancel = QPushButton(tr("login.cancel"))
        btn_cancel.clicked.connect(self.reject)
        self.btn_login = QPushButton(tr("login.submit"))
        self.btn_login.setObjectName("PrimaryBtn")
        self.btn_login.clicked.connect(self._on_submit)
        bottom.addWidget(btn_cancel)
        bottom.addWidget(self.btn_login)
        layout.addLayout(bottom)

        self._validation_finished.connect(self._on_validation_finished)

    def _on_paste_and_login(self) -> None:
        clip = QApplication.clipboard().text().strip()
        if clip:
            self.ed_token.setText(clip)
            self._on_submit()
        else:
            self.lbl_status.setText(tr("login.clipboard_empty"))

    def _on_submit(self) -> None:
        if self._validating:
            return
        tok = self.ed_token.text().strip()
        if not tok:
            self.lbl_status.setText(tr("login.token_empty"))
            return

        self._validating = True
        self.btn_login.setEnabled(False)
        self.btn_paste.setEnabled(False)
        self.lbl_status.setText(tr("login.validating"))

        def worker() -> None:
            ok, info = validate_twitch_token(tok)
            self._validation_finished.emit(ok, info)

        threading.Thread(target=worker, daemon=True).start()

    def _on_validation_finished(self, ok: bool, info: Dict[str, Any]) -> None:
        self._validating = False
        self.btn_login.setEnabled(True)
        self.btn_paste.setEnabled(True)
        if ok:
            login = info.get("login", "")
            self.lbl_status.setText(tr("login.success", login=login))
            self.login_succeeded.emit(info)
            self.accept()
        else:
            err = info.get("error", tr("login.invalid"))
            self.lbl_status.setText(f"❌ {err}")
