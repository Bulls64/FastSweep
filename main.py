"""FastSweep — point d'entrée (``py main.py``).

FastSweep — entry point (``py main.py``).
"""
from __future__ import annotations

import sys
from pathlib import Path

from fastsweep import __version__, updater
from fastsweep.i18n import APP_NAME, STRINGS
from fastsweep.system import is_windows, migrate_legacy_data


def resource_path(relative: str) -> Path:
    """Chemin d'un fichier embarqué, aussi bien depuis les sources que depuis l'exécutable PyInstaller.

    Path of a bundled file, both from the sources and from the PyInstaller executable.
    """
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / relative


def main() -> int:
    if not is_windows():
        print(STRINGS["fr"]["unavailable"])
        return 1
    # Importés ici : ces modules ont besoin de winreg, qui n'existe que sous Windows.
    # Imported here: these modules need winreg, which only exists on Windows.
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication

    from fastsweep.instance import SingleInstance, hold_app_mutex
    from fastsweep.mini import MINI_ARGUMENT
    from fastsweep.open_apps_page import CLOSE_ALL_ARGUMENT
    from fastsweep.window import MainWindow

    updater.cleanup_leftovers()  # reste d'une mise à jour précédente (ancienne version) / leftover of a previous update (old version)
    migrate_legacy_data()  # historique et sauvegardes de l'ancien nom / history and backups of the former name
    app = QApplication(sys.argv)
    # Fusion : base neutre et prévisible pour les feuilles de style WinUI de FastSweep.
    # Fusion: a neutral, predictable base for FastSweep's WinUI style sheets.
    app.setStyle("Fusion")
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(APP_NAME)
    app.setFont(QFont("Segoe UI Variable", 10))
    # « --mini » : raccourci « Mode mini » du bureau (sans effet si le mode mini est désactivé).
    # "--mini": the "Mini mode" desktop shortcut (no effect when mini mode is off).
    mini_requested = MINI_ARGUMENT in sys.argv[1:]
    # « --close-all » : raccourci « Tout fermer » du bureau. / "--close-all": the desktop "Close all" shortcut.
    close_all = CLOSE_ALL_ARGUMENT in sys.argv[1:]
    # FastSweep tourne déjà : il est réveillé, et ce lancement s'arrête là.
    # FastSweep is already running: it is woken up, and this launch stops there.
    instance = SingleInstance()
    if instance.notify_running(mini_requested, close_all):
        return 0
    instance.listen()
    hold_app_mutex()  # l'installateur attend la fermeture de FastSweep / the installer waits for FastSweep to close
    icon = resource_path("assets/fastsweep.ico")
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))
    window = MainWindow(check_updates=True)
    window.attach_instance(instance)
    window.open_at_start(mini_requested, close_all)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
