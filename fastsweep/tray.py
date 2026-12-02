"""Mode mini (prototype) : FastSweep reste dans la zone de notification ; un clic sur son icône ouvre un menu avec les
applications ouvertes, « Tout fermer », trois raccourcis et une recherche pour désinstaller rapidement.

Mini mode (prototype): FastSweep stays in the notification area; a click on its icon opens a menu with the open
applications, "Close all", three shortcuts and a search to uninstall quickly.

Toutes les actions passent par la fenêtre principale (confirmation, mode de fermeture, historique) : le menu n'est
qu'une autre porte d'entrée.
Every action goes through the main window (confirmation, closing mode, history): the menu is only another way in.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QCursor, QFontMetrics, QGuiApplication
from PySide6.QtWidgets import (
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

from . import processes
from .glyphs import bolt_pixmap, glyph_icon
from .i18n import APP_NAME
from .icons import cached_application_icon
from .inventory import format_size
from .system import is_windows
from .theme import colors, theme_stylesheet
from .workers import TaskWorker

SETTING_TRAY = "tray_mode"  # icône dans la zone de notification / icon in the notification area
SETTING_TRAY_HINT = "tray_hint_shown"  # bulle « FastSweep continue ici » déjà montrée / "still running" balloon already shown
FLYOUT_WIDTH = 360
LISTED = 5  # applications affichées dans le menu / applications shown in the menu
MARGIN = 12  # écart avec la barre des tâches et le bord de l'écran / gap with the taskbar and the screen edge
REOPEN_GUARD = 0.3  # s : le clic sur l'icône qui vient de masquer le menu ne le rouvre pas / the click that just hid it does not reopen it
NAME_WIDTH = 190


def tray_available() -> bool:
    return QSystemTrayIcon.isSystemTrayAvailable()


class TrayFlyout(QWidget):
    """Le menu de la maquette D, au-dessus de l'icône. / Mockup D's menu, above the icon."""

    def __init__(self, host):
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None, flags)
        self.host = host
        self.setWindowTitle(APP_NAME)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)  # coins arrondis / rounded corners
        self.setFixedWidth(FLYOUT_WIDTH)
        self.targets: list[processes.Target] = []
        self.loaded = False
        self.hidden_at = 0.0
        self._worker: TaskWorker | None = None
        self.rows: list[QFrame] = []
        self.build_ui()
        self.set_theme(host.dark)
        self.update_copy()

    def t(self, key: str) -> str:
        return self.host.t(key)

    # --- Construction / Building -------------------------------------------------------------------

    def build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("trayFrame")
        outer.addWidget(frame)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.brand = QLabel()
        header.addWidget(self.brand)
        title = QLabel(APP_NAME)
        title.setObjectName("trayBrand")
        header.addWidget(title)
        header.addStretch(1)
        self.settings_btn = QToolButton()
        self.settings_btn.setObjectName("trayIconButton")
        self.settings_btn.clicked.connect(self.open_settings)
        header.addWidget(self.settings_btn)
        self.open_btn = QPushButton()
        self.open_btn.clicked.connect(self.open_window)
        header.addWidget(self.open_btn)
        layout.addLayout(header)

        section = QHBoxLayout()
        section.setSpacing(8)
        self.section_label = QLabel()
        self.section_label.setObjectName("traySection")
        section.addWidget(self.section_label)
        self.summary_label = QLabel()
        self.summary_label.setObjectName("trayMuted")
        section.addWidget(self.summary_label, 1)
        layout.addLayout(section)

        self.list_layout = QVBoxLayout()
        self.list_layout.setSpacing(2)
        layout.addLayout(self.list_layout)
        self.more_label = QLabel()
        self.more_label.setObjectName("trayMore")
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
            tile.setObjectName("trayTile")
            tile.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            tile.setIconSize(QSize(18, 18))
            tile.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            tile.clicked.connect(action)
            tiles.addWidget(tile, 0, column)
            self.tiles[name] = tile
        layout.addLayout(tiles)

        self.search = QLineEdit()
        self.search.setObjectName("traySearch")
        self.search.textEdited.connect(self.search_edited)
        self.search_action = self.search.addAction(glyph_icon("search", "#888888"), QLineEdit.ActionPosition.LeadingPosition)
        layout.addWidget(self.search)

    # --- Apparence / Appearance --------------------------------------------------------------------

    def set_theme(self, dark: bool) -> None:
        self.dark, self.c = dark, colors(dark)
        c = self.c
        self.setStyleSheet(theme_stylesheet(dark) + f"""
            #trayFrame {{ background: {c["popup"]}; border: 1px solid {c["cardStroke"]}; border-radius: 8px; }}
            #trayBrand, #traySection {{ font-weight: 600; }}
            #traySection {{ font-size: 12px; }}
            #trayMuted, #trayMore, #trayMemory {{ color: {c["text2"]}; font-size: 11px; }}
            #trayMore {{ padding: 0 8px; }}
            #trayRow {{ border-radius: 4px; }}
            #trayRow:hover {{ background: {c["subtleHover"]}; }}
            QToolButton#trayIconButton, QToolButton#trayRowClose {{ background: transparent; border: none; border-radius: 4px; }}
            QToolButton#trayIconButton {{ min-width: 30px; min-height: 30px; }}
            QToolButton#trayRowClose {{ min-width: 26px; min-height: 26px; }}
            QToolButton#trayIconButton:hover, QToolButton#trayRowClose:hover {{ background: {c["subtleHover"]}; }}
            QToolButton#trayTile {{ background: {c["ctl"]}; border: 1px solid {c["ctlStroke"]}; border-radius: 6px;
                                    min-height: 56px; padding: 6px 4px; font-size: 11px; }}
            QToolButton#trayTile:hover {{ background: {c["ctlHover"]}; }}
            QToolButton#trayTile:pressed {{ background: {c["ctlPressed"]}; }}
        """)
        icon = QApplication.windowIcon()
        self.brand.setPixmap(bolt_pixmap(c["accent"], 16) if icon.isNull() else icon.pixmap(16, 16))
        self.settings_btn.setIcon(glyph_icon("settings", c["text"]))
        for name, glyph in (("explorer", "undo"), ("restore", "shield"), ("history", "history")):
            self.tiles[name].setIcon(glyph_icon(glyph, c["accent"], size=18))
        self.search_action.setIcon(glyph_icon("search", c["text2"]))
        self.populate()

    def update_copy(self) -> None:
        self.settings_btn.setToolTip(self.t("settings"))
        self.settings_btn.setAccessibleName(self.t("settings"))
        self.open_btn.setText(self.t("tray_open").format(app=APP_NAME))
        self.section_label.setText(self.t("open_apps"))
        for name, key in (("explorer", "tray_explorer"), ("restore", "tray_restore_point"), ("history", "history")):
            self.tiles[name].setText(self.t(key))
            self.tiles[name].setAccessibleName(self.t(key))
        self.search.setPlaceholderText(self.t("tray_search"))
        self.search.setAccessibleName(self.t("tray_search"))
        self.populate()

    # --- Affichage / Showing -----------------------------------------------------------------------

    def popup(self, anchor: QRect | None = None) -> None:
        """Ouvre le menu au-dessus de l'icône (ou dans le coin de l'écran si Windows ne donne pas sa place).

        Opens the menu above the icon (or in the screen corner when Windows does not give its place).
        """
        self.search.clear()
        self.populate()
        self.adjustSize()
        point = anchor.center() if anchor is not None and anchor.isValid() else QCursor.pos()
        screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()  # sans la barre des tâches / without the taskbar
            x = min(max(point.x() - self.width() // 2, area.left() + MARGIN), area.right() - MARGIN - self.width())
            if point.y() < area.center().y():  # barre des tâches en haut / taskbar at the top
                y = area.top() + MARGIN
            else:
                y = area.bottom() - MARGIN - self.height()
            self.move(QPoint(x, y))
        self.show()
        self.raise_()
        self.activateWindow()
        self.load()

    def toggle(self, anchor: QRect | None = None) -> None:
        if self.isVisible():
            self.hide()
        elif time.monotonic() - self.hidden_at > REOPEN_GUARD:
            self.popup(anchor)

    def hideEvent(self, event) -> None:
        self.hidden_at = time.monotonic()
        super().hideEvent(event)

    def event(self, event) -> bool:
        # Comme le menu de l'horloge : cliquer ailleurs le masque (pas pendant une boîte de dialogue).
        # Like the clock's menu: clicking elsewhere hides it (not while a dialog box is open).
        if event.type() == QEvent.Type.WindowDeactivate and QApplication.activeModalWidget() is None:
            QTimer.singleShot(0, self.hide)
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    # --- Applications ouvertes / Open applications -------------------------------------------------

    def load(self) -> None:
        """Relit les applications ouvertes en arrière-plan à chaque ouverture. / Reads the open applications on each opening."""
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
        if self.isVisible():
            self.adjustSize()

    def populate(self) -> None:
        for row in self.rows:
            self.list_layout.removeWidget(row)
            row.deleteLater()
        self.rows = [self.make_row(target) for target in self.targets[:LISTED]]
        for row in self.rows:
            self.list_layout.addWidget(row)
        count = len(self.targets)
        if not self.loaded:
            self.summary_label.setText(self.t("oa_loading") if is_windows() else self.t("unavailable"))
        elif count:
            memory = sum(target.memory or 0 for target in self.targets)
            self.summary_label.setText(self.t("tray_summary").format(count=count, memory=format_size(memory, self.host.lang)))
        else:
            self.summary_label.setText(self.t("tray_none"))
        hidden = count - LISTED
        self.more_label.setText(self.t("tray_more_one" if hidden == 1 else "tray_more_many").format(count=hidden))
        self.more_label.setVisible(hidden > 0)
        self.close_all_btn.setText(self.t("tray_close_all").format(count=count))
        self.close_all_btn.setEnabled(count > 0)

    def make_row(self, target: processes.Target) -> QFrame:
        row = QFrame()
        row.setObjectName("trayRow")
        row.setAttribute(Qt.WidgetAttribute.WA_Hover)
        row.setFixedHeight(36)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 0, 4, 0)
        layout.setSpacing(10)
        icon = QLabel()
        icon.setPixmap(cached_application_icon("classic", target.exe_path or "", "").pixmap(20, 20))
        icon.setFixedSize(20, 20)
        layout.addWidget(icon)
        name = QLabel(QFontMetrics(self.font()).elidedText(target.display_name, Qt.TextElideMode.ElideRight, NAME_WIDTH))
        name.setToolTip(target.display_name)
        layout.addWidget(name, 1)
        memory = QLabel(format_size(target.memory, self.host.lang) if target.memory else "—")
        memory.setObjectName("trayMemory")
        layout.addWidget(memory)
        close = QToolButton()
        close.setObjectName("trayRowClose")
        close.setIcon(glyph_icon("close", self.c["text"], size=12))
        label = self.t("tray_close_one").format(name=target.display_name)
        close.setToolTip(label)
        close.setAccessibleName(label)
        close.clicked.connect(lambda _checked=False, target=target: self.close_targets([target]))
        layout.addWidget(close)
        return row

    # --- Actions (par la fenêtre principale) / Actions (through the main window) -------------------

    def close_targets(self, targets: list[processes.Target], everything: bool = False) -> None:
        """Fermeture comme dans la page : confirmation, mode forcé ou doux, historique. / Closing like in the page."""
        if not targets or self.host._busy:
            return
        self.host.open_page.close_targets(targets, everything)
        if self.host._busy:  # fermeture lancée (pas annulée) : relire ensuite / closing started (not cancelled): read again
            self.targets = [target for target in self.targets if target not in targets]
            self.populate()
            QTimer.singleShot(1000, self.load)

    def close_all(self) -> None:
        self.close_targets(list(self.targets), everything=True)

    def open_window(self) -> None:
        self.hide()
        self.host.bring_to_front()

    def open_settings(self) -> None:
        self.hide()
        self.host.bring_to_front()
        self.host.switch_mode("settings")

    def restart_explorer(self) -> None:
        self.hide()
        self.host.open_page.restart_explorer()  # demande confirmation / asks for confirmation

    def create_point(self) -> None:
        self.hide()
        self.host.bring_to_front()
        self.host.switch_mode("restore")
        self.host.restore_page.create_point()

    def show_history(self) -> None:
        self.hide()
        self.host.show_history()

    def search_edited(self, text: str) -> None:
        """Dès la première lettre, la palette prend le relais avec le texte tapé. / From the first letter, the palette takes over."""
        if text:
            self.hide()
            self.host.show_palette(text)

    def closeEvent(self, event) -> None:
        if self._worker is not None:
            self._worker.wait()
        super().closeEvent(event)


class TrayMode(QObject):
    """Icône de la zone de notification : clic → menu, double-clic → fenêtre, clic droit → Ouvrir / Rechercher / Quitter.

    Notification-area icon: click → menu, double-click → window, right-click → Open / Search / Quit.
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
        self.flyout: TrayFlyout | None = None  # créé au premier clic / created on the first click
        self.active = False
        self.update_copy()

    def set_enabled(self, enabled: bool) -> None:
        """Sans zone de notification, FastSweep se comporte comme avant. / Without a notification area, FastSweep behaves as before."""
        self.active = enabled and tray_available()
        self.icon.setVisible(self.active)
        QApplication.setQuitOnLastWindowClosed(not self.active)  # fenêtre masquée ≠ fin du programme / hidden window ≠ end
        if not self.active and self.flyout is not None:
            self.flyout.hide()

    def activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.show_flyout()
        elif reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.host.bring_to_front()

    def show_flyout(self) -> None:
        if self.flyout is None:
            self.flyout = TrayFlyout(self.host)
        self.flyout.toggle(self.icon.geometry())

    def window_hidden(self) -> None:
        """La fenêtre vient d'être rangée : le dire une seule fois. / The window was just put away: say so only once."""
        settings = self.host.settings
        if not settings.value(SETTING_TRAY_HINT, False, type=bool):
            settings.setValue(SETTING_TRAY_HINT, True)
            self.icon.showMessage(APP_NAME, self.host.t("tray_hint"), QSystemTrayIcon.MessageIcon.Information, 5000)

    def update_copy(self) -> None:
        self.icon.setToolTip(APP_NAME)
        self.open_action.setText(self.host.t("tray_open").format(app=APP_NAME))
        self.search_action.setText(self.host.t("tray_menu_search"))
        self.quit_action.setText(self.host.t("tray_quit"))
        if self.flyout is not None:
            self.flyout.update_copy()

    def set_theme(self, dark: bool) -> None:
        if self.flyout is not None:
            self.flyout.set_theme(dark)

    def close(self) -> None:
        self.icon.hide()
        if self.flyout is not None:
            self.flyout.close()
