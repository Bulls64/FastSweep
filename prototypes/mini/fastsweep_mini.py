"""FastSweep Mini — prototype autonome du mode mini (maquette D), lancé à part de l'application de base.

FastSweep Mini — standalone prototype of the mini mode (mockup D), run apart from the main application.

Un petit panneau au-dessus de l'horloge : les 5 applications ouvertes qui utilisent le plus de mémoire (✕ pour
fermer), « Tout fermer », trois tuiles (Explorateur, Point de restauration, Historique) et une recherche qui
désinstalle directement. Une icône dans la zone de notification le rouvre ; clic droit → Quitter.
A small panel above the clock: the 5 open applications using the most memory (✕ to close), "Close all", three tiles
(Explorer, Restore point, History) and a search that uninstalls directly. A notification-area icon reopens it;
right-click → Quit.

Rien dans l'application de base n'est modifié : le prototype réutilise seulement ses briques (lecture des
applications, fermeture, désinstallation, historique, thème) et lit sa langue et son thème.
Nothing in the main application is changed: the prototype only reuses its building blocks (reading applications,
closing, uninstalling, history, theme) and reads its language and theme.

Lancer depuis la racine du dépôt / Run from the repository root:  python prototypes\\mini\\fastsweep_mini.py
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # racine du dépôt / repository root
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEvent, QPoint, QSettings, QSize, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QCursor, QFont, QFontMetrics, QGuiApplication, QIcon  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSystemTrayIcon,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from fastsweep import history, processes  # noqa: E402
from fastsweep.glyphs import bolt_pixmap, glyph_icon  # noqa: E402
from fastsweep.icons import application_icon, cached_application_icon  # noqa: E402
from fastsweep.inventory import format_size  # noqa: E402
from fastsweep.models import AppEntry  # noqa: E402
from fastsweep.system import is_windows  # noqa: E402
from fastsweep.theme import colors, theme_stylesheet  # noqa: E402
from fastsweep.widgets import MessageBox  # noqa: E402
from fastsweep.workers import TaskWorker  # noqa: E402

APP_TITLE = "FastSweep Mini"
WIDTH = 360
LISTED = 5  # lignes affichées / rows shown
MARGIN = 12  # écart avec la barre des tâches et le bord de l'écran / gap with the taskbar and screen edge
REFRESH_MS = 5000  # relecture des applications pendant que le panneau est visible / re-read while the panel is shown
REOPEN_GUARD = 0.3  # s : le clic sur l'icône qui vient de masquer le panneau ne le rouvre pas / the click that hid it does not reopen it
NAME_WIDTH = 190
RESTORE_DESCRIPTION = "FastSweep manual restore point"

STRINGS = {
    "fr": {
        "open_main": "Ouvrir FastSweep", "options": "Options", "open_apps": "Applications ouvertes",
        "loading": "Lecture…", "summary": "{count} · {memory} de mémoire", "none": "Aucune application ouverte",
        "more_one": "+ {count} autre", "more_many": "+ {count} autres", "close_all": "Tout fermer ({count})",
        "close_one": "Fermer {name}", "explorer": "Explorateur", "restore": "Point de\nrestauration",
        "history": "Historique", "search": "Désinstaller rapidement…", "results": "Applications installées",
        "no_result": "Aucune application ne correspond", "apps_loading": "Lecture des applications installées…",
        "uninstall": "Désinstaller", "confirm_uninstall": "Désinstaller « {name} » ?",
        "confirm_all": "Fermer ces {count} applications tout de suite ? Les documents non enregistrés seront perdus.",
        "confirm_explorer": "Redémarrer l’Explorateur ? La barre des tâches et les fenêtres de dossiers disparaissent "
                            "quelques secondes.",
        "closed": "{count} fermée(s)", "close_failed": "Échec pour : {names}", "explorer_done": "Explorateur redémarré",
        "explorer_failed": "Redémarrage impossible : {error}", "restore_running": "Création du point de restauration…",
        "restore_done": "Point de restauration créé", "restore_failed": "Point non créé : {error}",
        "uninstall_running": "Désinstallation de {name}…", "uninstall_done": "{name} : désinstalleur terminé",
        "uninstall_failed": "{name} : {error}", "busy": "Une action est déjà en cours",
        "pin": "Rester affiché", "dark": "Thème sombre", "language": "English", "quit": "Quitter",
        "show": "Afficher le panneau",
        "unavailable": "Ce prototype fonctionne uniquement sous Windows.",
        "tray_hint": "FastSweep Mini reste dans la zone de notification. Clic droit sur l’icône → Quitter.",
    },
    "en": {
        "open_main": "Open FastSweep", "options": "Options", "open_apps": "Open applications",
        "loading": "Reading…", "summary": "{count} · {memory} of memory", "none": "No open applications",
        "more_one": "+ {count} more", "more_many": "+ {count} more", "close_all": "Close all ({count})",
        "close_one": "Close {name}", "explorer": "Explorer", "restore": "Restore\npoint",
        "history": "History", "search": "Quick uninstall…", "results": "Installed applications",
        "no_result": "No application matches", "apps_loading": "Reading the installed applications…",
        "uninstall": "Uninstall", "confirm_uninstall": "Uninstall “{name}”?",
        "confirm_all": "Close these {count} applications right away? Unsaved documents will be lost.",
        "confirm_explorer": "Restart File Explorer? The taskbar and folder windows disappear for a few seconds.",
        "closed": "{count} closed", "close_failed": "Failed for: {names}", "explorer_done": "File Explorer restarted",
        "explorer_failed": "Could not restart: {error}", "restore_running": "Creating the restore point…",
        "restore_done": "Restore point created", "restore_failed": "Point not created: {error}",
        "uninstall_running": "Uninstalling {name}…", "uninstall_done": "{name}: uninstaller finished",
        "uninstall_failed": "{name}: {error}", "busy": "An action is already running",
        "pin": "Stay visible", "dark": "Dark theme", "language": "Français", "quit": "Quit",
        "show": "Show the panel",
        "unavailable": "This prototype only runs on Windows.",
        "tray_hint": "FastSweep Mini stays in the notification area. Right-click the icon → Quit.",
    },
}


def rank(app: AppEntry, query: str) -> int | None:
    """Ordre d'une application pour la recherche (début du nom, début d'un mot, ailleurs), None si absente.

    An application's order for the search (name start, word start, elsewhere), None when it does not match.
    """
    name = app.name.casefold()
    if name.startswith(query):
        return 0
    if any(word.startswith(query) for word in name.split()):
        return 1
    if query in name or query in (app.publisher or "").casefold():
        return 2
    return None


def search_apps(apps: list[AppEntry], text: str, limit: int = LISTED) -> list[AppEntry]:
    query = text.strip().casefold()
    if not query:
        return []
    ranked = [(order, app.name.casefold(), app) for app in apps if (order := rank(app, query)) is not None]
    return [app for _order, _name, app in sorted(ranked, key=lambda item: item[:2])][:limit]


class MiniPanel(QWidget):
    """Le panneau de la maquette D. / Mockup D's panel."""

    def __init__(self, settings: QSettings, tray_available: bool):
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None, flags)
        self.settings = settings  # ceux de FastSweep, pour la langue et le thème / FastSweep's, for language and theme
        self.lang = settings.value("language", "fr")
        self.lang = self.lang if self.lang in STRINGS else "fr"
        self.dark = settings.value("dark", True, type=bool)
        self.auto_hide = tray_available  # sans zone de notification, le panneau reste affiché / without a tray it stays
        self.pinned = False
        self.hidden_at = 0.0
        self.targets: list[processes.Target] = []
        self.apps: list[AppEntry] = []
        self.loaded = False
        self.apps_loaded = False
        self._list_worker: TaskWorker | None = None
        self._apps_worker: TaskWorker | None = None
        self._action: TaskWorker | None = None
        self.rows: list[QFrame] = []
        self.setWindowTitle(APP_TITLE)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)  # coins arrondis / rounded corners
        self.setFixedWidth(WIDTH)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(REFRESH_MS)
        self.refresh_timer.timeout.connect(self.load_targets)
        self.status_timer = QTimer(self)
        self.status_timer.setSingleShot(True)
        self.status_timer.timeout.connect(lambda: self.set_status(""))
        self.build_ui()
        self.apply_theme()
        self.update_copy()
        self.load_installed_apps()

    def t(self, key: str) -> str:
        return STRINGS[self.lang][key]

    # --- Construction / Building -------------------------------------------------------------------

    def build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("miniFrame")
        outer.addWidget(frame)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.brand = QLabel()
        header.addWidget(self.brand)
        title = QLabel("FastSweep")
        title.setObjectName("miniBrand")
        header.addWidget(title)
        header.addStretch(1)
        self.options_btn = QToolButton()
        self.options_btn.setObjectName("miniIconButton")
        self.options_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.options_menu = QMenu(self)
        self.pin_action = self.options_menu.addAction("", self.toggle_pin)
        self.pin_action.setCheckable(True)
        self.dark_action = self.options_menu.addAction("", self.toggle_theme)
        self.dark_action.setCheckable(True)
        self.language_action = self.options_menu.addAction("", self.toggle_language)
        self.options_menu.addSeparator()
        self.quit_action = self.options_menu.addAction("", QApplication.quit)
        self.options_btn.setMenu(self.options_menu)
        header.addWidget(self.options_btn)
        self.open_btn = QPushButton()
        self.open_btn.clicked.connect(self.open_main_app)
        header.addWidget(self.open_btn)
        layout.addLayout(header)

        section = QHBoxLayout()
        section.setSpacing(8)
        self.section_label = QLabel()
        self.section_label.setObjectName("miniSection")
        section.addWidget(self.section_label)
        self.summary_label = QLabel()
        self.summary_label.setObjectName("miniMuted")
        section.addWidget(self.summary_label, 1)
        layout.addLayout(section)

        self.list_layout = QVBoxLayout()
        self.list_layout.setSpacing(2)
        layout.addLayout(self.list_layout)
        self.more_label = QLabel()
        self.more_label.setObjectName("miniMore")
        layout.addWidget(self.more_label)

        self.close_all_btn = QPushButton()
        self.close_all_btn.setObjectName("dangerButton")
        self.close_all_btn.setMinimumHeight(36)
        self.close_all_btn.clicked.connect(self.close_all)
        layout.addWidget(self.close_all_btn)

        tiles = QGridLayout()
        tiles.setSpacing(8)
        self.tiles: dict[str, QToolButton] = {}
        for column, (name, action) in enumerate((("explorer", self.restart_explorer), ("restore", self.create_point),
                                                 ("history", self.show_history))):
            tile = QToolButton()
            tile.setObjectName("miniTile")
            tile.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            tile.setIconSize(QSize(18, 18))
            tile.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            tile.clicked.connect(action)
            tiles.addWidget(tile, 0, column)
            self.tiles[name] = tile
        layout.addLayout(tiles)

        self.search = QLineEdit()
        self.search.setObjectName("miniSearch")
        self.search.textChanged.connect(self.populate)
        self.search.returnPressed.connect(self.uninstall_first)
        self.search_icon = self.search.addAction(QIcon(), QLineEdit.ActionPosition.LeadingPosition)
        layout.addWidget(self.search)

        self.status_label = QLabel()
        self.status_label.setObjectName("miniStatus")
        self.status_label.setWordWrap(True)
        self.status_label.hide()
        layout.addWidget(self.status_label)

    # --- Apparence et textes / Appearance and texts ------------------------------------------------

    def apply_theme(self) -> None:
        c = self.c = colors(self.dark)
        self.setStyleSheet(theme_stylesheet(self.dark) + f"""
            #miniFrame {{ background: {c["popup"]}; border: 1px solid {c["cardStroke"]}; border-radius: 8px; }}
            #miniBrand, #miniSection {{ font-weight: 600; }}
            #miniSection {{ font-size: 12px; }}
            #miniMuted, #miniMore, #miniMemory, #miniStatus {{ color: {c["text2"]}; font-size: 11px; }}
            #miniMore {{ padding: 0 8px; }}
            #miniRow {{ border-radius: 4px; }}
            #miniRow:hover {{ background: {c["subtleHover"]}; }}
            QToolButton#miniIconButton, QToolButton#miniRowButton {{ background: transparent; border: none; border-radius: 4px; }}
            QToolButton#miniIconButton {{ min-width: 30px; min-height: 30px; }}
            QToolButton#miniIconButton::menu-indicator {{ image: none; }}
            QToolButton#miniRowButton {{ min-width: 26px; min-height: 26px; }}
            QToolButton#miniIconButton:hover, QToolButton#miniRowButton:hover {{ background: {c["subtleHover"]}; }}
            QToolButton#miniTile {{ background: {c["ctl"]}; border: 1px solid {c["ctlStroke"]}; border-radius: 6px;
                                    min-height: 56px; padding: 6px 4px; font-size: 11px; }}
            QToolButton#miniTile:hover {{ background: {c["ctlHover"]}; }}
            QToolButton#miniTile:pressed {{ background: {c["ctlPressed"]}; }}
        """)
        self.brand.setPixmap(bolt_pixmap(c["accent"], 16))
        self.options_btn.setIcon(glyph_icon("settings", c["text"]))
        for name, glyph in (("explorer", "undo"), ("restore", "shield"), ("history", "history")):
            self.tiles[name].setIcon(glyph_icon(glyph, c["accent"], size=18))
        self.search_icon.setIcon(glyph_icon("search", c["text2"]))
        self.dark_action.setChecked(self.dark)
        self.populate()

    def update_copy(self) -> None:
        self.options_btn.setToolTip(self.t("options"))
        self.options_btn.setAccessibleName(self.t("options"))
        self.pin_action.setText(self.t("pin"))
        self.dark_action.setText(self.t("dark"))
        self.language_action.setText(self.t("language"))
        self.quit_action.setText(self.t("quit"))
        self.open_btn.setText(self.t("open_main"))
        for name in self.tiles:
            self.tiles[name].setText(self.t(name))
            self.tiles[name].setAccessibleName(self.t(name).replace("\n", " "))
        self.search.setPlaceholderText(self.t("search"))
        self.search.setAccessibleName(self.t("search"))
        self.populate()

    def toggle_theme(self) -> None:
        self.dark = not self.dark
        self.apply_theme()

    def toggle_language(self) -> None:
        self.lang = "en" if self.lang == "fr" else "fr"
        self.update_copy()

    def toggle_pin(self) -> None:
        self.pinned = self.pin_action.isChecked()

    # --- Affichage / Showing -----------------------------------------------------------------------

    def popup(self, anchor=None) -> None:
        """Ouvre le panneau au-dessus de l'icône, ou en bas à droite de l'écran. / Opens it above the icon, or bottom right."""
        self.search.clear()
        self.populate()
        self.adjustSize()
        screen = None
        if anchor is not None and anchor.isValid():
            point = anchor.center()
            screen = QGuiApplication.screenAt(point)
        if screen is None:
            screen = QGuiApplication.primaryScreen()
            point = screen.availableGeometry().bottomRight() if screen is not None else QCursor.pos()
        if screen is not None:
            area = screen.availableGeometry()  # sans la barre des tâches / without the taskbar
            x = min(max(point.x() - self.width() // 2, area.left() + MARGIN), area.right() - MARGIN - self.width())
            y = area.top() + MARGIN if point.y() < area.center().y() else area.bottom() - MARGIN - self.height()
            self.move(QPoint(x, y))
        self.show()
        self.raise_()
        self.activateWindow()
        self.load_targets()
        self.refresh_timer.start()

    def toggle(self, anchor=None) -> None:
        if self.isVisible():
            self.hide()
        elif time.monotonic() - self.hidden_at > REOPEN_GUARD:
            self.popup(anchor)

    def hideEvent(self, event) -> None:
        self.hidden_at = time.monotonic()
        self.refresh_timer.stop()
        super().hideEvent(event)

    def event(self, event) -> bool:
        # Comme le menu de l'horloge : cliquer ailleurs le masque (sauf épinglé ou pendant une boîte de dialogue).
        # Like the clock's menu: clicking elsewhere hides it (unless pinned or while a dialog box is open).
        if (event.type() == QEvent.Type.WindowDeactivate and self.auto_hide and not self.pinned
                and QApplication.activeModalWidget() is None and not self.options_menu.isVisible()):
            QTimer.singleShot(0, self.hide)
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            if self.search.text():
                self.search.clear()
            elif self.auto_hide:
                self.hide()
            return
        super().keyPressEvent(event)

    def set_status(self, text: str, seconds: int = 6) -> None:
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))
        self.adjustSize()
        if text:
            self.status_timer.start(seconds * 1000)

    # --- Données / Data ----------------------------------------------------------------------------

    def load_targets(self) -> None:
        if not is_windows() or self._list_worker is not None:
            return
        worker = self._list_worker = TaskWorker(processes.open_applications)
        worker.completed.connect(self.targets_loaded)
        worker.finished.connect(lambda: setattr(self, "_list_worker", None))
        worker.start()

    def targets_loaded(self, result: tuple[list[processes.Target], int]) -> None:
        self.targets = sorted(result[0], key=lambda target: target.memory or 0, reverse=True)  # les plus gourmandes / heaviest first
        self.loaded = True
        self.populate()

    def load_installed_apps(self) -> None:
        """Programmes et applications du Store, lus une fois au démarrage pour la recherche.

        Programs and Store apps, read once at start for the search.
        """
        if not is_windows():
            return
        from fastsweep.inventory import read_classic_apps, read_store_apps  # winreg : Windows seulement / Windows only

        worker = self._apps_worker = TaskWorker(lambda: read_classic_apps() + read_store_apps()[0])
        worker.completed.connect(self.apps_ready)
        worker.finished.connect(lambda: setattr(self, "_apps_worker", None))
        worker.start()

    def apps_ready(self, apps: list[AppEntry]) -> None:
        self.apps = apps
        self.apps_loaded = True
        if self.search.text():
            self.populate()

    # --- Contenu / Content -------------------------------------------------------------------------

    def populate(self) -> None:
        """Les applications ouvertes, ou les résultats de la recherche dès qu'on tape.

        The open applications, or the search results as soon as one types.
        """
        for row in self.rows:
            self.list_layout.removeWidget(row)
            row.deleteLater()
        query = self.search.text().strip()
        searching = bool(query)
        if searching:
            results = search_apps(self.apps, query)
            self.rows = [self.app_row(app) for app in results]
            self.section_label.setText(self.t("results"))
            if not self.apps_loaded:
                self.summary_label.setText(self.t("apps_loading") if is_windows() else self.t("unavailable"))
            else:
                self.summary_label.setText("" if results else self.t("no_result"))
        else:
            self.rows = [self.target_row(target) for target in self.targets[:LISTED]]
            self.section_label.setText(self.t("open_apps"))
            count = len(self.targets)
            if not self.loaded:
                self.summary_label.setText(self.t("loading") if is_windows() else self.t("unavailable"))
            elif count:
                memory = sum(target.memory or 0 for target in self.targets)
                self.summary_label.setText(self.t("summary").format(count=count, memory=format_size(memory, self.lang)))
            else:
                self.summary_label.setText(self.t("none"))
        for row in self.rows:
            self.list_layout.addWidget(row)
        hidden = 0 if searching else len(self.targets) - LISTED
        self.more_label.setText(self.t("more_one" if hidden == 1 else "more_many").format(count=hidden))
        self.more_label.setVisible(hidden > 0)
        self.close_all_btn.setText(self.t("close_all").format(count=len(self.targets)))
        self.close_all_btn.setVisible(not searching)
        self.close_all_btn.setEnabled(bool(self.targets))
        if self.isVisible():
            self.adjustSize()

    def make_row(self, icon, name: str, detail: str, button_glyph: str, button_label: str, action) -> QFrame:
        row = QFrame()
        row.setObjectName("miniRow")
        row.setAttribute(Qt.WidgetAttribute.WA_Hover)
        row.setFixedHeight(36)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 0, 4, 0)
        layout.setSpacing(10)
        picture = QLabel()
        picture.setPixmap(icon.pixmap(20, 20))
        picture.setFixedSize(20, 20)
        layout.addWidget(picture)
        label = QLabel(QFontMetrics(self.font()).elidedText(name, Qt.TextElideMode.ElideRight, NAME_WIDTH))
        label.setToolTip(name)
        layout.addWidget(label, 1)
        info = QLabel(detail)
        info.setObjectName("miniMemory")
        layout.addWidget(info)
        button = QToolButton()
        button.setObjectName("miniRowButton")
        button.setIcon(glyph_icon(button_glyph, self.c["text"], size=12 if button_glyph == "close" else 14))
        button.setToolTip(button_label)
        button.setAccessibleName(button_label)
        button.clicked.connect(action)
        layout.addWidget(button)
        return row

    def target_row(self, target: processes.Target) -> QFrame:
        return self.make_row(cached_application_icon("classic", target.exe_path or "", ""), target.display_name,
                             format_size(target.memory, self.lang) if target.memory else "—", "close",
                             self.t("close_one").format(name=target.display_name),
                             lambda _checked=False, target=target: self.close_targets([target]))

    def app_row(self, app: AppEntry) -> QFrame:
        return self.make_row(application_icon(app), app.name, app.version or "", "trash",
                             f"{self.t('uninstall')} — {app.name}",
                             lambda _checked=False, app=app: self.uninstall(app))

    # --- Actions -----------------------------------------------------------------------------------

    def run_action(self, task, on_done, on_error) -> bool:
        """Une seule action à la fois, en arrière-plan. / One action at a time, in the background."""
        if self._action is not None:
            self.set_status(self.t("busy"))
            return False
        worker = self._action = TaskWorker(task)
        worker.completed.connect(on_done)
        worker.failed.connect(on_error)
        worker.finished.connect(lambda: setattr(self, "_action", None))
        worker.start()
        return True

    def close_targets(self, targets: list[processes.Target], confirm: bool = False) -> None:
        """Fermeture forcée et instantanée, comme FastSweep par défaut. / Forced, instant closing, like FastSweep's default."""
        if not targets:
            return
        if confirm and MessageBox.question(self, APP_TITLE, self.t("confirm_all").format(count=len(targets))) \
                != MessageBox.StandardButton.Yes:
            return
        if self.run_action(lambda: processes.force_processes(targets), self.closed, self.action_failed):
            self.targets = [target for target in self.targets if target not in targets]  # retour immédiat / instant feedback
            self.populate()

    def close_all(self) -> None:
        self.close_targets(list(self.targets), confirm=True)

    def closed(self, results: list[processes.Result]) -> None:
        done = [r.target.display_name for r in results if r.status in (processes.CLOSED, processes.FORCED)]
        failed = [r.target.display_name for r in results if r.status == processes.FAILED]
        history.record_operation(", ".join(r.target.display_name for r in results)[:200], "close_apps",
                                 "success" if not failed else ("partial" if done else "failed"),
                                 {"closed": done, "failed": failed, "mode": "force", "from": "mini"})
        text = self.t("closed").format(count=len(done))
        if failed:
            text += " — " + self.t("close_failed").format(names=", ".join(failed))
        self.set_status(text)
        QTimer.singleShot(800, self.load_targets)

    def action_failed(self, error: str) -> None:
        self.set_status(error.strip()[:200], 10)
        self.load_targets()

    def restart_explorer(self) -> None:
        if MessageBox.question(self, self.t("explorer").replace("\n", " "), self.t("confirm_explorer")) \
                != MessageBox.StandardButton.Yes:
            return

        def restart() -> str:
            try:
                processes.restart_explorer()
                return ""
            except processes.ProcessError as error:
                return error.detail or str(error.args[0])

        self.run_action(restart, lambda error: self.set_status(
            self.t("explorer_failed").format(error=error) if error else self.t("explorer_done")), self.action_failed)

    def create_point(self) -> None:
        from fastsweep.uninstall import create_restore_point

        def created(result: tuple[bool, str]) -> None:
            ok, detail = result
            history.record_operation(RESTORE_DESCRIPTION, "restore_create", "success" if ok else "failed",
                                     {"error": detail} if not ok else {"from": "mini"})
            self.set_status(self.t("restore_done") if ok else self.t("restore_failed").format(error=detail[:160]), 10)

        if self.run_action(lambda: create_restore_point(RESTORE_DESCRIPTION), created, self.action_failed):
            self.set_status(self.t("restore_running"), 120)

    def show_history(self) -> None:
        from fastsweep.dialogs import HistoryDialog

        HistoryDialog(self, self.dark, self.lang).exec()

    def uninstall_first(self) -> None:
        results = search_apps(self.apps, self.search.text())
        if results:
            self.uninstall(results[0])

    def uninstall(self, app: AppEntry) -> None:
        """Lance le désinstalleur de l'application (son assistant, sans point de restauration).

        Starts the application's uninstaller (its own wizard, without a restore point).
        """
        from fastsweep.uninstall import perform_uninstall, uninstall_status

        if MessageBox.question(self, APP_TITLE, self.t("confirm_uninstall").format(name=app.name)) \
                != MessageBox.StandardButton.Yes:
            return

        def finished(result: dict) -> None:
            history.record_operation(app.name, "uninstall", uninstall_status(result.get("exit_code", 0)),
                                     {"from": "mini", "exit_code": result.get("exit_code")})
            self.set_status(self.t("uninstall_done").format(name=app.name), 10)
            self.apps = [entry for entry in self.apps if entry is not app]
            self.load_installed_apps()

        def failed(error: str) -> None:
            history.record_operation(app.name, "uninstall", "failed", {"from": "mini", "error": error[:300]})
            self.set_status(self.t("uninstall_failed").format(name=app.name, error=error.strip()[:160]), 10)

        if self.run_action(lambda: perform_uninstall(app, create_restore=False), finished, failed):
            self.search.clear()
            self.set_status(self.t("uninstall_running").format(name=app.name), 600)

    def open_main_app(self) -> None:
        """Ouvre l'application de base (depuis les sources du même dépôt). / Opens the main app (from the same repository's sources)."""
        if self.auto_hide:
            self.hide()
        subprocess.Popen([sys.executable, str(ROOT / "main.py")], cwd=str(ROOT), close_fds=True)  # noqa: S603

    def closeEvent(self, event) -> None:
        for worker in (self._list_worker, self._apps_worker, self._action):
            if worker is not None:
                worker.wait(3000)
        super().closeEvent(event)


class MiniApp:
    """L'icône de la zone de notification et le panneau. / The notification-area icon and the panel."""

    def __init__(self, app: QApplication):
        self.app = app
        settings = QSettings("FastSweep", "FastSweep")  # lus seulement / read only
        available = QSystemTrayIcon.isSystemTrayAvailable()
        self.panel = MiniPanel(settings, available)
        self.tray: QSystemTrayIcon | None = None
        if available:
            app.setQuitOnLastWindowClosed(False)  # panneau masqué ≠ fin du programme / hidden panel ≠ end
            self.tray = QSystemTrayIcon(app.windowIcon(), app)
            self.tray.setToolTip(APP_TITLE)
            self.tray.activated.connect(self.activated)
            menu = self.menu = QMenu()
            menu.addAction(self.panel.t("show"), lambda: self.panel.popup(self.tray.geometry()))
            menu.addAction(self.panel.t("open_main"), self.panel.open_main_app)
            menu.addSeparator()
            menu.addAction(self.panel.t("quit"), app.quit)
            self.tray.setContextMenu(menu)
            self.tray.show()
            self.tray.showMessage(APP_TITLE, self.panel.t("tray_hint"), QSystemTrayIcon.MessageIcon.Information, 4000)

    def activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.panel.toggle(self.tray.geometry())

    def start(self) -> None:
        self.panel.popup(self.tray.geometry() if self.tray is not None else None)


def main() -> int:
    if not is_windows():
        print(STRINGS["fr"]["unavailable"])
        return 1
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(APP_TITLE)
    app.setFont(QFont("Segoe UI Variable", 10))
    icon = ROOT / "assets" / "fastsweep.ico"
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))
    mini = MiniApp(app)
    mini.start()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
