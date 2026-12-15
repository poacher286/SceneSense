"""python -m app.ui — standalone settings editor (issue #28)."""

import sys

from PySide6.QtWidgets import QApplication

from app.ui.settings_window import SettingsWindow


def main():
    app = QApplication(sys.argv)
    window = SettingsWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
