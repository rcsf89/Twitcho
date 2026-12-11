import ctypes
import os
import sys
import traceback
from pathlib import Path


def _report_fatal_error(exc_text: str) -> None:
    log_file = Path(__file__).resolve().parent / "twitcho_error.log"
    try:
        log_file.write_text(exc_text, encoding="utf-8")
    except Exception:
        pass
    try:
        ctypes.windll.user32.MessageBoxW(
            0,
            f"An error occurred while starting Twitcho.\nDetails saved to: {log_file}\n\n{exc_text[:900]}",
            "Twitcho — Startup Error",
            0x10,
        )
    except Exception:
        pass


def main() -> int:
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    # Keep QtWebEngine (chat) off the 3D GPU pipeline so mpv has uncontested GPU/D3D11 access (prevents DWM/TDR crashes)
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")

    from PySide6.QtCore import Qt
    import PySide6.QtWebEngineWidgets  # noqa: F401 - must be imported before QApplication
    from PySide6.QtWidgets import QApplication

    from src.config import AppConfig
    from src.i18n import set_language
    from src.main_window import TwitchoMainWindow
    from src.theme import DARK_STYLESHEET

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("Twitcho")
    app.setStyleSheet(DARK_STYLESHEET)

    config = AppConfig()
    set_language(str(config.get("language", "en")))
    win = TwitchoMainWindow(config)
    win.show()

    if len(sys.argv) > 1 and sys.argv[1].strip():
        win.open_channel(sys.argv[1].strip())

    return app.exec()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        _report_fatal_error(traceback.format_exc())
        raise SystemExit(1)
