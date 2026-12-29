"""Application entry point."""
import sys


def main():
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print("Manjka PySide6. Namestite ga z:  pip install PySide6")
        sys.exit(1)
    from PySide6.QtGui import QIcon

    from .ui.common import icon
    from .ui.main_window import MainWindow, apply_theme
    from .core import config

    app = QApplication(sys.argv)
    app.setApplicationName("Datakrator")
    app.setOrganizationName("datakrator")
    from .qtmigrate import copy_settings
    copy_settings(("dbworkbench", "DB Workbench"), ("datakrator", "Datakrator"))     # (DB Workbench, up to 1.59)
    apply_theme(app, bool(config.load_settings().get("dark", False)))
    app.setWindowIcon(QIcon(icon("conn_on")))
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
