"""Point d'entrée du convertisseur VP9 -> H.264.

Lancer : ``python main.py``
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from app import APP_NAME, BRAND, WINDOW_TITLE, __version__
from app.main_window import MainWindow
from app.style import apply_theme

ASSETS = Path(__file__).resolve().parent / "assets"


def main() -> int:
    # Icône correcte dans la barre des tâches Windows (regroupement par AppID).
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "dijmedia.vp92h264.1"
            )
        except Exception:  # noqa: BLE001
            pass

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(BRAND)
    app.setApplicationDisplayName(WINDOW_TITLE)

    icon_file = ASSETS / "icon.ico"
    if icon_file.exists():
        app.setWindowIcon(QIcon(str(icon_file)))

    apply_theme(app)

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
