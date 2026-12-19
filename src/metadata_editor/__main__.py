import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from .window import Window


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Metadata")
    app.setStyle("Fusion")
    window = Window()
    window.show()
    if len(sys.argv) > 1:
        QTimer.singleShot(0, lambda: window.add(sys.argv[1:]))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
