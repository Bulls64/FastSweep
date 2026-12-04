"""Mode mini (bêta) : FastSweep dans la zone de notification. Un clic sur son icône (ou le bouton « Mode mini » de la
fenêtre) ouvre un panneau au-dessus de l'horloge : les applications ouvertes les plus gourmandes, « Tout fermer »,
trois raccourcis et une recherche qui désinstalle directement.

Mini mode (beta): FastSweep in the notification area. A click on its icon (or the window's "Mini mode" button)
opens a panel above the clock: the heaviest open applications, "Close all", three shortcuts and a search that
uninstalls directly.

Toutes les actions passent par la fenêtre principale (confirmation, mode de fermeture, point de restauration,
historique) : le panneau n'est qu'une autre porte d'entrée. Actif seulement avec les fonctionnalités bêta.
Every action goes through the main window (confirmation, closing mode, restore point, history): the panel is only
another way in. Active only with the beta features.
"""
from __future__ import annotations

import ntpath
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QCursor, QFontMetrics, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSystemTrayIcon,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import processes
from .backdrop import set_dark_title_bar
from .glyphs import bolt_pixmap, glyph_icon
from .i18n import APP_NAME
from .icons import application_icon, cached_application_icon
from .inventory import format_size
from .models import AppEntry
from .palette import match
from .system import is_windows, ps_literal, run_powershell
from .theme import colors, theme_stylesheet
from .workers import TaskWorker

SETTING_BETA = "beta_features"  # interrupteur général des fonctionnalités bêta / master switch of the beta features
SETTING_MINI = "mini_mode"  # mode mini, si les fonctionnalités bêta sont actives / mini mode, when beta features are on
SETTING_MINI_AT_START = "mini_at_start"  # FastSweep s'ouvre en mode mini / FastSweep opens in mini mode
MINI_ARGUMENT = "--mini"  # argument du raccourci « Mode mini » / argument of the "Mini mode" shortcut
SETTING_MINI_HINT = "mini_hint_shown"  # bulle « FastSweep continue ici » déjà montrée / "still running" balloon already shown
WIDTH = 360
LISTED = 5  # lignes du panneau / panel rows
MARGIN = 12  # écart avec la barre des tâches et le bord de l'écran / gap with the taskbar and the screen edge
REFRESH_MS = 5000  # relecture des applications pendant que le panneau est visible / re-read while the panel is shown
SETTING_MINI_POSITION = "mini_position"  # où l'on a laissé la fenêtre du mode mini / where the mini mode window was left
NAME_WIDTH = 190


def tray_available() -> bool:
    return QSystemTrayIcon.isSystemTrayAvailable()


def mini_enabled(settings) -> bool:
    """Le mode mini est voulu : fonctionnalités bêta actives et mode mini coché (par défaut, oui).

    Mini mode is wanted: beta features on and mini mode checked (on by default).
    """
    return settings.value(SETTING_BETA, False, type=bool) and settings.value(SETTING_MINI, True, type=bool)


def launch_target(argument: str = MINI_ARGUMENT) -> tuple[str, str, str, str]:
    """(programme, arguments, dossier de travail, icône) pour lancer FastSweep avec cet argument (mode mini par défaut).

    (program, arguments, working folder, icon) to start FastSweep with this argument (mini mode by default).
    Exécutable PyInstaller : lui-même ; depuis les sources : pythonw (sans console) avec main.py.
    PyInstaller executable: itself; from the sources: pythonw (no console) with main.py.
    """
    if getattr(sys, "frozen", False):
        return sys.executable, argument, ntpath.dirname(sys.executable), f"{sys.executable},0"
    executable = Path(sys.executable)
    root = Path(__file__).resolve().parents[1]
    pythonw = executable.with_name("pythonw.exe")
    program = pythonw if pythonw.is_file() else executable
    icon = root / "assets" / "fastsweep.ico"
    return str(program), f'"{root / "main.py"}" {argument}', str(root), str(icon) if icon.is_file() else ""


def shortcut_script(name: str, description: str, folder: str | None = None, argument: str = MINI_ARGUMENT) -> str:
    """Script PowerShell qui crée (ou remplace) le raccourci sur le bureau de l'utilisateur et affiche son chemin.

    PowerShell script that creates (or replaces) the shortcut on the user's desktop and prints its path.
    Le dossier Bureau vient de Windows (il peut être redirigé vers OneDrive). / The Desktop folder comes from
    Windows (it may be redirected to OneDrive). ``folder`` le remplace (tests). / ``folder`` replaces it (tests).
    """
    program, arguments, working, icon = launch_target(argument)
    desktop = ps_literal(folder) if folder else "[Environment]::GetFolderPath('Desktop')"
    lines = [
        "$ErrorActionPreference = 'Stop'",
        f"$desktop = {desktop}",
        f"$path = Join-Path $desktop {ps_literal(name + '.lnk')}",
        "$link = (New-Object -ComObject WScript.Shell).CreateShortcut($path)",
        f"$link.TargetPath = {ps_literal(program)}",
        f"$link.Arguments = {ps_literal(arguments)}",
        f"$link.WorkingDirectory = {ps_literal(working)}",
        f"$link.Description = {ps_literal(description)}",
    ]
    if icon:
        lines.append(f"$link.IconLocation = {ps_literal(icon)}")
    lines += ["$link.Save()", "Write-Output $path"]
    return "\n".join(lines)


def create_desktop_shortcut(name: str, description: str, folder: str | None = None, argument: str = MINI_ARGUMENT) -> str:
    """Crée sur le bureau un raccourci qui lance FastSweep avec cet argument (« Mode mini », « Tout fermer ») ; rend
    son chemin.

    Creates a desktop shortcut that starts FastSweep with this argument ("Mini mode", "Close all"); returns its path.
    """
    result = run_powershell(shortcut_script(name, description, folder, argument), timeout=30)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"exit code {result.returncode}")
    return result.stdout.strip().splitlines()[-1] if result.stdout.strip() else name


def search_apps(apps: list[AppEntry], text: str, limit: int = LISTED) -> list[AppEntry]:
    """Applications installées qui correspondent, rangées comme dans la palette. / Matching installed apps, ranked like the palette."""
    query = text.strip()
    if not query:
        return []
    found = []
    for app in apps:
        result = match(query, app.name, (app.publisher,))
        if result is not None:
            found.append((result[0], app.name.casefold(), app))
    found.sort(key=lambda item: item[:2])
    return [app for _rank, _name, app in found[:limit]]


class MiniPanel(QWidget):
    """La fenêtre du mode mini (maquette D) : barre de titre avec Réduire et Fermer, bouton dans la barre des
    tâches, taille qui suit le contenu. Fermer la range : FastSweep continue dans la zone de notification.

    The mini mode window (mockup D): title bar with Minimize and Close, a taskbar button, a size that follows the
    content. Closing puts it away: FastSweep keeps running in the notification area.
    """

    def __init__(self, host):
        flags = (Qt.WindowType.Window | Qt.WindowType.CustomizeWindowHint | Qt.WindowType.WindowTitleHint
                 | Qt.WindowType.WindowSystemMenuHint | Qt.WindowType.WindowMinimizeButtonHint
                 | Qt.WindowType.WindowCloseButtonHint)  # pas d'agrandissement / no maximize
        super().__init__(None, flags)
        self.host = host
        self.targets: list[processes.Target] = []
        self.loaded = False
        self.placed = False  # position choisie à la première ouverture / position chosen on first opening
        self._worker: TaskWorker | None = None
        self.rows: list[QFrame] = []
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(REFRESH_MS)
        self.refresh_timer.timeout.connect(self.load)
        self.status_timer = QTimer(self)
        self.status_timer.setSingleShot(True)
        self.status_timer.timeout.connect(lambda: self.set_status(""))
        self.build_ui()
        self.set_theme(host.dark)
        self.update_copy()

    def t(self, key: str) -> str:
        return self.host.t(key)

    # --- Construction / Building -------------------------------------------------------------------

    def build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)  # la fenêtre suit le contenu / the window follows the content
        frame = QFrame()
        frame.setObjectName("miniFrame")
        frame.setFixedWidth(WIDTH)
        outer.addWidget(frame)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.brand = QLabel()
        header.addWidget(self.brand)
        title = QLabel(APP_NAME)
        title.setObjectName("miniBrand")
        header.addWidget(title)
        self.beta_badge = QLabel()
        self.beta_badge.setObjectName("betaBadge")
        self.beta_badge.setFixedHeight(16)
        header.addWidget(self.beta_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch(1)
        self.settings_btn = QToolButton()
        self.settings_btn.setObjectName("miniIconButton")
        self.settings_btn.clicked.connect(self.open_settings)
        header.addWidget(self.settings_btn)
        self.open_btn = QPushButton()
        self.open_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)  # jamais rogné / never clipped
        self.open_btn.clicked.connect(self.open_window)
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
        self.search_icon = self.search.addAction(glyph_icon("search", "#888888"), QLineEdit.ActionPosition.LeadingPosition)
        layout.addWidget(self.search)

        self.status_label = QLabel()
        self.status_label.setObjectName("miniMuted")
        self.status_label.setWordWrap(True)
        self.status_label.hide()
        layout.addWidget(self.status_label)

    # --- Apparence / Appearance --------------------------------------------------------------------

    def set_theme(self, dark: bool) -> None:
        self.dark, self.c = dark, colors(dark)
        c = self.c
        self.setStyleSheet(theme_stylesheet(dark) + f"""
            #miniFrame {{ background: {c["popup"]}; }}
            #miniBrand, #miniSection {{ font-weight: 600; }}
            #miniSection {{ font-size: 12px; }}
            #miniMuted, #miniMore, #miniDetail {{ color: {c["text2"]}; font-size: 11px; }}
            #miniMore {{ padding: 0 8px; }}
            #betaBadge {{ color: {c["onAccent"]}; background: {c["accent"]}; border-radius: 4px; padding: 0 5px;
                          font-size: 9px; font-weight: 700; }}
            #miniRow {{ border-radius: 4px; }}
            #miniRow:hover {{ background: {c["subtleHover"]}; }}
            QToolButton#miniIconButton, QToolButton#miniRowButton {{ background: transparent; border: none; border-radius: 4px; }}
            QToolButton#miniIconButton {{ min-width: 30px; min-height: 30px; }}
            QToolButton#miniRowButton {{ min-width: 26px; min-height: 26px; }}
            QToolButton#miniIconButton:hover, QToolButton#miniRowButton:hover {{ background: {c["subtleHover"]}; }}
            QToolButton#miniTile {{ background: {c["ctl"]}; border: 1px solid {c["ctlStroke"]}; border-radius: 6px;
                                    min-height: 56px; padding: 6px 4px; font-size: 11px; }}
            QToolButton#miniTile:hover {{ background: {c["ctlHover"]}; }}
            QToolButton#miniTile:pressed {{ background: {c["ctlPressed"]}; }}
        """)
        icon = QApplication.windowIcon()
        self.brand.setPixmap(bolt_pixmap(c["accent"], 16) if icon.isNull() else icon.pixmap(16, 16))
        self.settings_btn.setIcon(glyph_icon("settings", c["text"]))
        for name, glyph in (("explorer", "undo"), ("restore", "shield"), ("history", "history")):
            self.tiles[name].setIcon(glyph_icon(glyph, c["accent"], size=18))
        self.search_icon.setIcon(glyph_icon("search", c["text2"]))
        set_dark_title_bar(self, dark)
        self.populate()

    def update_copy(self) -> None:
        self.setWindowTitle(f"{APP_NAME} — {self.t('mini_mode')}")
        self.beta_badge.setText(self.t("beta_badge"))
        self.settings_btn.setToolTip(self.t("settings"))
        self.settings_btn.setAccessibleName(self.t("settings"))
        self.open_btn.setText(self.t("mini_open_short"))  # le nom est juste à côté / the name is right next to it
        self.open_btn.setToolTip(self.t("mini_open").format(app=APP_NAME))
        self.open_btn.setAccessibleName(self.t("mini_open").format(app=APP_NAME))
        for name, key in (("explorer", "mini_explorer"), ("restore", "mini_restore_point"), ("history", "history")):
            self.tiles[name].setText(self.t(key))
            self.tiles[name].setAccessibleName(self.t(key).replace("\n", " "))
        self.search.setPlaceholderText(self.t("mini_search"))
        self.search.setAccessibleName(self.t("mini_search"))
        self.populate()

    # --- Affichage / Showing -----------------------------------------------------------------------

    def popup(self, anchor: QRect | None = None) -> None:
        """Affiche la fenêtre (restaurée si elle était réduite) et la met au premier plan.

        Shows the window (restored if it was minimized) and brings it to the front.
        """
        if not self.isVisible():
            self.search.clear()
        self.populate()
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        if not self.placed:
            self.place(anchor)
        self.raise_()
        self.activateWindow()
        self.load()
        self.refresh_timer.start()

    def place(self, anchor: QRect | None = None) -> None:
        """Là où on l'a laissée la dernière fois, sinon au-dessus de l'icône (ou en bas à droite de l'écran).

        Where it was left last time, otherwise above the icon (or at the bottom right of the screen).
        """
        self.placed = True
        saved = self.host.settings.value(SETTING_MINI_POSITION)
        frame = self.frameGeometry()  # barre de titre comprise / title bar included
        if isinstance(saved, QPoint) and QGuiApplication.screenAt(saved + QPoint(frame.width() // 2, 16)) is not None:
            self.move(saved)
            return
        screen, point = None, None
        if anchor is not None and anchor.isValid():
            point = anchor.center()
            screen = QGuiApplication.screenAt(point)
        if screen is None:
            screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            point = screen.availableGeometry().bottomRight() if screen is not None else QCursor.pos()
        if screen is None:
            return
        area = screen.availableGeometry()  # sans la barre des tâches / without the taskbar
        x = min(max(point.x() - frame.width() // 2, area.left() + MARGIN), area.right() - MARGIN - frame.width())
        if point.y() < area.center().y():  # barre des tâches en haut / taskbar at the top
            y = area.top() + MARGIN
        else:
            y = area.bottom() - MARGIN - frame.height()
        self.move(QPoint(x, max(y, area.top())))

    def remember_position(self) -> None:
        if self.placed and not self.isMinimized():
            self.host.settings.setValue(SETTING_MINI_POSITION, self.pos())

    def hideEvent(self, event) -> None:
        self.remember_position()
        self.refresh_timer.stop()
        super().hideEvent(event)

    def changeEvent(self, event) -> None:
        # Réduite : plus de relecture des applications. / Minimized: no more reading of the applications.
        if event.type() == QEvent.Type.WindowStateChange:
            if self.isMinimized():
                self.refresh_timer.stop()
            elif self.isVisible():
                self.refresh_timer.start()
                self.load()
        super().changeEvent(event)

    def closeEvent(self, event) -> None:
        """Le bouton Fermer range la fenêtre ; FastSweep continue dans la zone de notification.

        The Close button puts the window away; FastSweep keeps running in the notification area.
        """
        self.remember_position()
        self.refresh_timer.stop()
        super().closeEvent(event)
        if self.host.mini.active and not self.host.isVisible() and not self.host._quitting:
            self.host.mini.window_hidden()  # la bulle « FastSweep continue ici », une fois / the "still running" balloon, once

    def shutdown(self) -> None:
        """Arrêt de FastSweep : attendre la lecture en cours. / FastSweep stopping: wait for the read in progress."""
        self.refresh_timer.stop()
        self.close()
        if self._worker is not None:
            self._worker.wait()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape and self.search.text():
            self.search.clear()
            return
        super().keyPressEvent(event)

    def set_status(self, text: str, seconds: int = 6) -> None:
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))
        if text:
            self.status_timer.start(seconds * 1000)

    # --- Applications ouvertes / Open applications -------------------------------------------------

    def load(self) -> None:
        """Relit les applications ouvertes en arrière-plan. / Reads the open applications in the background."""
        if not is_windows() or self._worker is not None:
            return
        worker = self._worker = TaskWorker(processes.open_applications)
        worker.completed.connect(self.targets_loaded)
        worker.finished.connect(self.forget_worker)
        worker.start()

    def forget_worker(self) -> None:
        self._worker = None

    def targets_loaded(self, result: tuple[list[processes.Target], int]) -> None:
        self.targets = sorted(result[0], key=lambda target: target.memory or 0, reverse=True)  # les plus gourmandes / heaviest first
        self.loaded = True
        self.populate()

    @property
    def installed_apps(self) -> list[AppEntry]:
        return self.host.classic_apps + self.host.store_apps

    def populate(self) -> None:
        """Les applications ouvertes, ou les applications installées dès qu'on tape une recherche.

        The open applications, or the installed applications as soon as a search is typed.
        """
        for row in self.rows:
            self.list_layout.removeWidget(row)
            row.deleteLater()
        searching = bool(self.search.text().strip())
        count = len(self.targets)
        if searching:
            results = search_apps(self.installed_apps, self.search.text())
            self.rows = [self.app_row(app) for app in results]
            self.section_label.setText(self.t("mini_installed"))
            self.summary_label.setText("" if results else self.t("mini_no_result"))
        else:
            self.rows = [self.target_row(target) for target in self.targets[:LISTED]]
            self.section_label.setText(self.t("open_apps"))
            if not self.loaded:
                self.summary_label.setText(self.t("oa_loading") if is_windows() else self.t("unavailable"))
            elif count:
                memory = sum(target.memory or 0 for target in self.targets)
                self.summary_label.setText(self.t("mini_summary").format(count=count, memory=format_size(memory, self.host.lang)))
            else:
                self.summary_label.setText(self.t("mini_none"))
        for row in self.rows:
            self.list_layout.addWidget(row)
        hidden = 0 if searching else count - LISTED
        self.more_label.setText(self.t("mini_more_one" if hidden == 1 else "mini_more_many").format(count=hidden))
        self.more_label.setVisible(hidden > 0)
        self.close_all_btn.setText(self.t("mini_close_all").format(count=count))
        self.close_all_btn.setVisible(not searching)
        self.close_all_btn.setEnabled(count > 0)

    def make_row(self, icon, name: str, detail: str, glyph: str, label: str, action) -> QFrame:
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
        text = QLabel(QFontMetrics(self.font()).elidedText(name, Qt.TextElideMode.ElideRight, NAME_WIDTH))
        text.setToolTip(name)
        layout.addWidget(text, 1)
        info = QLabel(detail)
        info.setObjectName("miniDetail")
        layout.addWidget(info)
        button = QToolButton()
        button.setObjectName("miniRowButton")
        button.setIcon(glyph_icon(glyph, self.c["text"], size=12 if glyph == "close" else 14))
        button.setToolTip(label)
        button.setAccessibleName(label)
        button.clicked.connect(action)
        layout.addWidget(button)
        return row

    def target_row(self, target: processes.Target) -> QFrame:
        return self.make_row(cached_application_icon("classic", target.exe_path or "", ""), target.display_name,
                             format_size(target.memory, self.host.lang) if target.memory else "—", "close",
                             self.t("mini_close_one").format(name=target.display_name),
                             lambda _checked=False, target=target: self.close_targets([target]))

    def app_row(self, app: AppEntry) -> QFrame:
        return self.make_row(application_icon(app), app.name, app.version, "trash",
                             self.t("mini_uninstall_one").format(name=app.name),
                             lambda _checked=False, app=app: self.uninstall(app))

    # --- Actions (par la fenêtre principale) / Actions (through the main window) -------------------

    def host_busy(self) -> bool:
        if self.host._busy:
            self.set_status(self.t("mini_busy"))
            return True
        return False

    def close_targets(self, targets: list[processes.Target], everything: bool = False) -> None:
        """Fermeture comme dans la page : confirmation, mode forcé ou doux, historique. / Closing like in the page."""
        if not targets or self.host_busy():
            return
        self.host.open_page.close_targets(targets, everything)
        if self.host._busy:  # fermeture lancée (pas annulée) / closing started (not cancelled)
            self.targets = [target for target in self.targets if target not in targets]  # retour immédiat / instant feedback
            self.populate()
            QTimer.singleShot(1000, self.load)

    def close_all(self) -> None:
        self.close_targets(list(self.targets), everything=True)

    def uninstall(self, app: AppEntry) -> None:
        """Désinstallation habituelle de la fenêtre (confirmation, programmes ouverts, point de restauration).

        The window's usual uninstall (confirmation, running programs, restore point).
        """
        if self.host_busy():
            return
        current = self.host.reveal_app(app)
        if current is None:
            self.set_status(self.t("mini_no_result"))
            return
        self.host.uninstall_selected(current)
        if self.host._busy:  # lancée (pas annulée) / started (not cancelled)
            self.search.clear()
            self.set_status(self.t("mini_uninstall_started").format(name=current.name), 10)

    def uninstall_first(self) -> None:
        results = search_apps(self.installed_apps, self.search.text())
        if results:
            self.uninstall(results[0])

    def open_window(self) -> None:
        self.hide()
        self.host.bring_to_front()

    def open_settings(self) -> None:
        self.hide()
        self.host.bring_to_front()
        self.host.switch_mode("settings")

    def restart_explorer(self) -> None:
        if self.host_busy():
            return
        self.host.open_page.restart_explorer()  # demande confirmation / asks for confirmation

    def create_point(self) -> None:
        if self.host_busy():
            return
        self.host.bring_to_front()
        self.host.switch_mode("restore")
        self.host.restore_page.create_point()

    def show_history(self) -> None:
        self.host.show_history()


class MiniMode(QObject):
    """Icône de la zone de notification : clic → fenêtre du mode mini, double-clic → fenêtre principale,
    clic droit → Ouvrir / Rechercher / Quitter.

    Notification-area icon: click → mini mode window, double-click → main window, right-click → Open / Search / Quit.
    """

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.icon = QSystemTrayIcon(QApplication.windowIcon(), self)
        self.icon.activated.connect(self.activated)
        self.menu = QMenu()
        self.open_action = self.menu.addAction("", host.bring_to_front)
        self.search_action = self.menu.addAction("", host.show_palette)
        self.menu.addSeparator()
        self.quit_action = self.menu.addAction("", host.quit_app)
        self.icon.setContextMenu(self.menu)
        self.panel: MiniPanel | None = None  # créé à la première ouverture / created on first opening
        self.active = False
        self.update_copy()

    def set_enabled(self, enabled: bool) -> None:
        """Sans zone de notification, FastSweep se comporte comme avant. / Without a notification area, FastSweep behaves as before."""
        self.active = enabled and tray_available()
        self.icon.setVisible(self.active)
        QApplication.setQuitOnLastWindowClosed(not self.active)  # fenêtre masquée ≠ fin du programme / hidden window ≠ end
        if not self.active and self.panel is not None:
            self.panel.hide()

    def activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.show_panel()
        elif reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.host.bring_to_front()

    def show_panel(self) -> None:
        if self.panel is None:
            self.panel = MiniPanel(self.host)
        self.panel.popup(self.icon.geometry() if self.active else None)

    def window_hidden(self) -> None:
        """La fenêtre vient d'être rangée : le dire une seule fois. / The window was just put away: say so only once."""
        settings = self.host.settings
        if not settings.value(SETTING_MINI_HINT, False, type=bool):
            settings.setValue(SETTING_MINI_HINT, True)
            self.icon.showMessage(APP_NAME, self.host.t("mini_hint"), QSystemTrayIcon.MessageIcon.Information, 5000)

    def update_copy(self) -> None:
        self.icon.setToolTip(APP_NAME)
        self.open_action.setText(self.host.t("mini_open").format(app=APP_NAME))
        self.search_action.setText(self.host.t("mini_menu_search"))
        self.quit_action.setText(self.host.t("mini_quit"))
        if self.panel is not None:
            self.panel.update_copy()

    def set_theme(self, dark: bool) -> None:
        if self.panel is not None:
            self.panel.set_theme(dark)

    def close(self) -> None:
        self.icon.hide()
        if self.panel is not None:
            self.panel.shutdown()
