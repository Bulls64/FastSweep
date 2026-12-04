"""Fenêtre principale.

Main window.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, QSize, QTimer, Qt
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QSpacerItem,
    QStackedWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __version__, updater
from .backdrop import ACRYLIC, apply_backdrop, prepare_translucency, set_dark_title_bar
from .cleanup import (
    NOT_RECYCLABLE_ERROR,
    UNTRUSTED_BACKUP_ERROR,
    backup_registry_keys,
    delete_registry_tree,
    file_candidates_for,
    leftover_unchanged,
    recycle_path,
    registry_backup_root,
    registry_candidates_for,
    registry_key_exists,
    restore_registry_backup,
)
from .dialogs import FileResidueDialog, HistoryDialog, ResidueDialog, UninstallQueueDialog
from .glyphs import bolt_pixmap, glyph_icon
from .history import record_operation
from .i18n import APP_NAME, STRINGS
from .icons import application_icon
from .inventory import display_icon_path, format_date, format_size, read_classic_apps, read_store_apps
from .models import AppEntry, FileCandidate, RegistryCandidate
from . import processes, table_page
from .open_apps_page import (
    CLOSE_ALL_ARGUMENT,
    SETTING_CLOSE_BEFORE_UNINSTALL,
    SETTING_CLOSE_MODE,
    SETTING_CLOSE_TIMEOUT,
    OpenAppsPage,
    bulleted,
    close_setting,
    error_text,
)
from .background_page import BackgroundPage
from .temp_page import TempFilesPage
from .mini import SETTING_BETA, SETTING_MINI, SETTING_MINI_AT_START, MiniMode, create_desktop_shortcut, mini_enabled
from .palette import CommandPalette, PaletteHotkey
from .restore_page import RestorePointsPage
from .system import is_admin, is_windows, relaunch_as_admin
from .settings_page import SETTING_OPACITY, SettingsPage
from .theme import DEFAULT_OPACITY, background_opacity, colors, set_background_opacity, theme_stylesheet
from .update_ui import (
    SETTING_AUTO_CHECK,
    SETTING_AUTO_INSTALL,
    SETTING_DISMISSED,
    SETTING_WHATS_NEW,
    SETTING_WHATS_NEW_SEEN,
    UpdateDialog,
    UpdateTask,
    WhatsNewDialog,
    describe_error,
)
from .uninstall import (
    REBOOT_EXIT_CODES,
    RESTORE_POINT_ERROR_PREFIX,
    describe_uninstall_error,
    perform_uninstall,
    silent_uninstall_command,
    uninstall_status,
)
from .widgets import CheckTable, MessageBox, NavButton, SortableItem
from .workers import SizeWorker, TaskWorker


# Colonnes du tableau ; la première porte les cases à cocher.
# Table columns; the first one holds the checkboxes.
COL_CHECK, COL_NAME, COL_PUBLISHER, COL_VERSION, COL_DATE, COL_SIZE = range(6)

# Fenêtre agrandie ou plein écran : Windows la déborde de l'épaisseur de son cadre et le haut du contenu
# passe sous l'en-tête. Ce retrait (en pixels logiques, donc mis à l'échelle avec le DPI) le redescend.
# Maximized or full-screen window: Windows pushes it out by its frame thickness and the top of the content
# slips under the title bar. This inset (in logical pixels, so scaled with the DPI) brings it back down.
MAXIMIZED_TOP_INSET = 8

# Mode compact : fenêtre plus petite, volet réduit aux icônes, lignes resserrées.
# Compact mode: smaller window, icon-only sidebar, tighter rows.
SETTING_COMPACT = "compact"
NORMAL_SIZE, NORMAL_MINIMUM = QSize(1160, 760), QSize(950, 690)  # 690 : le volet tient sans écraser son en-tête / the sidebar fits without squeezing its header
COMPACT_SIZE, COMPACT_MINIMUM = QSize(820, 560), QSize(640, 440)
MINI_BUTTON_HEIGHT = 40  # le bouton « Mode mini » du volet agrandit la hauteur minimale / the sidebar's "Mini mode" button adds to the minimum height
SIDEBAR_WIDTH, SIDEBAR_COMPACT_WIDTH = 248, 56
ROW_HEIGHT, COMPACT_ROW_HEIGHT = 48, 32


SETTINGS_ORG, SETTINGS_APP = "FastSweep", "FastSweep"
LEGACY_SETTINGS = ("Clair", "ClairUninstaller")  # ancien nom / former name


def open_settings() -> QSettings:
    """Réglages de FastSweep (registre HKCU sous Windows) ; les tests la remplacent par un fichier jetable.

    FastSweep's settings (HKCU registry on Windows); the tests replace it with a throwaway file.
    """
    return QSettings(SETTINGS_ORG, SETTINGS_APP)


def migrate_legacy_settings(settings: QSettings) -> None:
    """Reprend la langue et le thème enregistrés sous l'ancien nom, tant que rien n'est enregistré sous le nouveau.

    Brings over the language and theme saved under the former name, as long as nothing is saved under the new one.
    """
    if settings.contains("language") or settings.contains("dark"):
        return
    legacy = QSettings(settings.format(), settings.scope(), *LEGACY_SETTINGS)  # même stockage / same storage
    for key in ("language", "dark"):
        if legacy.contains(key):
            settings.setValue(key, legacy.value(key))


# Options de désinstallation mémorisées : clé de réglage → valeur par défaut.
# Remembered uninstall options: settings key → default value.
OPTION_DEFAULTS = {"restore_point": False, "silent": False, "auto_scan": False}


@dataclass
class LeftoverScan:
    """Une analyse de résidus en cours : les applications visées, le mode automatique et ce qui a été trouvé.

    A leftover scan in progress: the target apps, automatic mode and what was found.
    """

    apps: list[AppEntry]
    auto: bool = False
    found: bool = False  # des clés de registre ont été proposées / registry keys were offered
    label: str = field(init=False)

    def __post_init__(self) -> None:
        self.label = ", ".join(app.name for app in self.apps)


STARTUP_UPDATE_DELAY_MS = 2500  # laisse la liste s'afficher avant de joindre GitHub / lets the list appear before reaching GitHub
AUTO_INSTALL_RETRY_MS = 3000  # installation automatique repoussée tant qu'une fenêtre ou une tâche occupe FastSweep / auto install postponed while a window or task keeps FastSweep busy


class MainWindow(QMainWindow):
    def __init__(self, check_updates: bool = False):
        """``check_updates`` : chercher une mise à jour au démarrage (selon le réglage) ; désactivé par défaut pour les tests.

        ``check_updates``: look for an update at startup (according to the setting); off by default for the tests.
        """
        super().__init__()
        self.check_updates = check_updates
        self.update_info: updater.UpdateInfo | None = None  # dernière version plus récente connue / latest newer version known
        self._update_task: UpdateTask | None = None
        self._auto_downloading = False  # téléchargement automatique en cours / automatic download running
        self.settings = open_settings()
        migrate_legacy_settings(self.settings)
        self.lang = self.settings.value("language", "fr")
        if self.lang not in STRINGS:
            self.lang = "fr"
        self.dark = self.settings.value("dark", True, type=bool)
        set_background_opacity(self.settings.value(SETTING_OPACITY, DEFAULT_OPACITY, type=int))
        self.mode = "classic"  # liste d'applications affichée / application list shown
        self.active_page = "apps"  # « apps », « open », « restore » ou « settings » / "apps", "open", "restore" or "settings"
        self.sidebar_collapsed = False
        self.compact = self.settings.value(SETTING_COMPACT, False, type=bool)
        self._normal_size: QSize | None = None  # taille d'avant le mode compact / size before compact mode
        self.palette: CommandPalette | None = None  # créée à la première ouverture / created on first opening
        self.selected: AppEntry | None = None
        self.classic_apps: list[AppEntry] = []
        self.store_apps: list[AppEntry] = []
        self._workers: list[TaskWorker] = []
        self._size_workers: list[SizeWorker] = []
        self._size_items: dict[int, QTableWidgetItem] = {}
        self._busy = False
        self.setObjectName("mainWindow")
        # À décider avant la création de la fenêtre native (fond transparent pour l'Acrylic).
        # Decided before the native window exists (transparent background for Acrylic).
        self._translucent = prepare_translucency(self)
        self._backdrop_checked = False
        self.update_minimum_size()
        self.resize(COMPACT_SIZE if self.compact else NORMAL_SIZE)
        self.palette_hotkey = PaletteHotkey(self)  # Win+Maj+U, enregistré au premier affichage / registered on first show
        self._startup_done = False
        self.single_instance = None  # canal de l'instance unique, branché par main.py / single-instance channel, set by main.py
        self._quitting = False  # « Quitter » du mode mini : fermer pour de bon / mini mode's "Quit": close for good
        # Raccourci « Tout fermer » : None (rien en cours), False (FastSweep reste ouvert après), True (lancé pour ça :
        # il quitte après). / "Close all" shortcut: None (nothing running), False (FastSweep stays open after), True
        # (started for it: it quits after).
        self._close_all_then_quit: bool | None = None
        self.build_ui()
        if self.compact:
            self.apply_compact()
        # Mode mini (bêta) : icône dans la zone de notification. / Mini mode (beta): notification-area icon.
        self.mini = MiniMode(self)
        self.apply_mini_mode()
        self.apply_theme()
        self.load_apps()

    def t(self, key: str) -> str:
        return STRINGS[self.lang][key]

    def build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        root_layout = self.root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)  # retrait du haut : update_top_inset() / top inset: update_top_inset()
        root_layout.setSpacing(0)

        # Volet de navigation, posé directement sur le fond Acrylic.
        # Navigation pane, laid directly on the Acrylic backdrop.
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(SIDEBAR_WIDTH)
        side = self.side_layout = QVBoxLayout(self.sidebar)
        side.setContentsMargins(8, 16, 8, 12)
        side.setSpacing(2)
        self.side_spacers: list[tuple[QSpacerItem, int]] = []  # (espace, hauteur normale) / (spacer, normal height)

        def spacing(height: int) -> None:
            spacer = QSpacerItem(0, height, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            self.side_spacers.append((spacer, height))
            side.addSpacerItem(spacer)

        brand = self.brand_layout = QHBoxLayout()
        brand.setContentsMargins(12, 4, 12, 0)
        brand.setSpacing(12)
        self.brand_mark = mark = QLabel()  # éclair posé par refresh_icons() / bolt set by refresh_icons()
        mark.setObjectName("brandMark")
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setFixedSize(36, 36)
        brand.addWidget(mark)
        name_box = QVBoxLayout()
        name_box.setSpacing(0)
        self.brand_title = QLabel()
        self.brand_title.setObjectName("brandTitle")
        self.brand_subtitle = QLabel()
        self.brand_subtitle.setObjectName("caption")
        self.brand_subtitle.setWordWrap(True)  # selon la police disponible / depending on the available font
        name_box.addWidget(self.brand_title)
        name_box.addWidget(self.brand_subtitle)
        brand.addLayout(name_box)
        brand.addStretch(1)
        side.addLayout(brand)
        spacing(24)
        self.nav_label = QLabel()
        self.nav_label.setObjectName("sectionLabel")
        side.addWidget(self.nav_label)
        self.classic_nav = NavButton()
        self.store_nav = NavButton()
        self.classic_nav.setChecked(True)
        self.classic_nav.clicked.connect(lambda: self.switch_mode("classic"))
        self.store_nav.clicked.connect(lambda: self.switch_mode("store"))
        side.addWidget(self.classic_nav)
        side.addWidget(self.store_nav)
        spacing(16)
        self.system_label = QLabel()
        self.system_label.setObjectName("sectionLabel")
        side.addWidget(self.system_label)
        self.open_nav = NavButton()  # repris de CloseAllPython / taken from CloseAllPython
        self.open_nav.clicked.connect(lambda: self.switch_mode("open"))
        side.addWidget(self.open_nav)
        self.background_nav = NavButton()  # repris de CloseAllPython / taken from CloseAllPython
        self.background_nav.clicked.connect(lambda: self.switch_mode("background"))
        side.addWidget(self.background_nav)
        self.temp_nav = NavButton()
        self.temp_nav.clicked.connect(lambda: self.switch_mode("temp"))
        side.addWidget(self.temp_nav)
        self.restore_nav = NavButton()
        self.restore_nav.clicked.connect(lambda: self.switch_mode("restore"))
        side.addWidget(self.restore_nav)
        side.addStretch(1)
        self.admin_label = QLabel()
        self.admin_label.setObjectName("caption")
        self.admin_label.setWordWrap(True)
        self.admin_label.setContentsMargins(12, 0, 12, 8)
        side.addWidget(self.admin_label)
        divider = QFrame()
        divider.setObjectName("navDivider")
        divider.setFixedHeight(1)
        side.addWidget(divider)
        side.addSpacing(6)
        self.settings_nav = NavButton()  # une page, comme les entrées du haut / a page, like the top entries
        self.settings_nav.clicked.connect(lambda: self.switch_mode("settings"))
        side.addWidget(self.settings_nav)
        self.restore_backup_btn = NavButton()
        self.history_btn = NavButton()
        # « Mises à jour » et « À propos » sont des sections de la page Réglages. / "Updates" and "About" are Settings sections.
        # Palette de recherche (Ctrl+K) et mode compact (Ctrl+Maj+M) : en bas du volet, la barre du haut ne change pas.
        # Search palette (Ctrl+K) and compact mode (Ctrl+Shift+M): at the bottom of the sidebar, the top bar is unchanged.
        self.palette_btn = NavButton()
        self.compact_btn = NavButton()
        self.mini_btn = NavButton()  # mode mini (bêta), visible s'il est actif / mini mode (beta), shown when active
        self.mini_btn.hide()
        for button, slot in ((self.restore_backup_btn, self.restore_backup), (self.history_btn, self.show_history),
                             (self.palette_btn, self.show_palette), (self.compact_btn, self.toggle_compact),
                             (self.mini_btn, self.enter_mini_mode)):
            button.setCheckable(False)  # actions, pas des pages / actions, not pages
            button.clicked.connect(slot)
            side.addWidget(button)
        root_layout.addWidget(self.sidebar)

        # Panneau de contenu : calque arrondi en haut à gauche, comme une NavigationView WinUI.
        # Content panel: layer rounded at the top left, like a WinUI NavigationView.
        main = QWidget()
        main.setObjectName("panel")
        main_layout = self.main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(32, 24, 32, 20)
        main_layout.setSpacing(16)
        top = QHBoxLayout()
        top.setSpacing(12)
        self.sidebar_toggle = QPushButton()
        self.sidebar_toggle.setObjectName("subtleButton")
        self.sidebar_toggle.setFixedSize(36, 36)
        self.sidebar_toggle.setIconSize(QSize(18, 18))
        self.sidebar_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_toggle.clicked.connect(self.toggle_sidebar)
        top.addWidget(self.sidebar_toggle, 0, Qt.AlignmentFlag.AlignTop)
        title_col = QVBoxLayout()
        title_col.setSpacing(0)
        self.page_title = QLabel()
        self.page_title.setObjectName("pageTitle")
        self.page_hint = QLabel()
        self.page_hint.setObjectName("muted")
        title_col.addWidget(self.page_title)
        title_col.addWidget(self.page_hint)
        top.addLayout(title_col)
        top.addStretch(1)
        self.theme_btn = QPushButton()
        self.theme_btn.setFixedSize(32, 32)  # bouton carré, symbole seul / square button, symbol only
        self.theme_btn.setIconSize(QSize(16, 16))
        self.theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_btn.clicked.connect(self.toggle_theme)
        self.language_btn = QPushButton()
        self.language_btn.clicked.connect(self.toggle_language)
        self.elevate_btn = QPushButton()
        self.elevate_btn.clicked.connect(self.elevate_application)
        for button in (self.theme_btn, self.language_btn, self.elevate_btn):
            top.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        main_layout.addLayout(top)

        # Pages sous la barre du haut : liste d'applications, applications ouvertes, points de restauration, réglages.
        # Pages under the top bar: application list, open applications, restore points, settings.
        self.pages = QStackedWidget()
        self.apps_page = QWidget()
        apps_layout = self.apps_layout = QVBoxLayout(self.apps_page)
        apps_layout.setContentsMargins(0, 0, 0, 0)
        apps_layout.setSpacing(16)
        self.pages.addWidget(self.apps_page)
        self.open_page = OpenAppsPage(self)
        self.open_page.closing_finished.connect(self.close_all_finished)
        self.pages.addWidget(self.open_page)
        self.background_page = BackgroundPage(self)
        self.pages.addWidget(self.background_page)
        self.temp_page = TempFilesPage(self)
        self.pages.addWidget(self.temp_page)
        self.restore_page = RestorePointsPage(self)
        self.pages.addWidget(self.restore_page)
        self.settings_page = SettingsPage(self)
        self.pages.addWidget(self.settings_page)
        main_layout.addWidget(self.pages, 1)

        search_row, self.search = table_page.search_row(self.populate_table)
        self.search_row = search_row
        self.publisher_filter = QComboBox()
        self.publisher_filter.addItem("", "")  # « Tous les éditeurs », texte posé par update_copy() / "All publishers", text set by update_copy()
        self.publisher_filter.setMinimumWidth(190)
        self.publisher_filter.currentIndexChanged.connect(self.filter_table)
        search_row.addWidget(self.publisher_filter)
        self.refresh_btn = QPushButton()
        self.refresh_btn.clicked.connect(self.load_apps)
        search_row.addWidget(self.refresh_btn)
        apps_layout.addLayout(search_row)

        self.table = CheckTable(6, self.dark, key=lambda app: app.key, primary_column=COL_NAME)
        self.table.setObjectName("appTable")
        self.table.setIconSize(QSize(24, 24))
        header = self.table.horizontalHeader()
        for column in (COL_NAME, COL_PUBLISHER):  # le nom et l'éditeur se partagent la largeur libre / name and publisher take the free width
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        header.setSortIndicator(COL_NAME, Qt.SortOrder.AscendingOrder)  # A → Z au démarrage / A → Z at startup
        self.table.setSortingEnabled(True)
        self.table.itemSelectionChanged.connect(self.on_selection_changed)
        self.table.checks_changed.connect(self.update_check_ui)
        self.table.cellDoubleClicked.connect(self.show_details)
        self.card, self.empty_label = table_page.table_card(self.table)
        apps_layout.addWidget(self.card, 1)

        footer = self.footer_layout = QHBoxLayout()
        self.count_label = QLabel()
        self.count_label.setObjectName("muted")
        self.count_label.setWordWrap(True)  # passe à la ligne plutôt que d'élargir la fenêtre / wraps rather than widening the window
        footer.addWidget(self.count_label, 1)  # occupe la place libre, les options restent à droite / takes the free space, options stay right
        footer.setSpacing(20)
        self.restore_check, self.silent_check, self.auto_scan_check = QCheckBox(), QCheckBox(), QCheckBox()
        for check, key in ((self.restore_check, "restore_point"), (self.silent_check, "silent"), (self.auto_scan_check, "auto_scan")):
            check.setChecked(self.settings.value(key, OPTION_DEFAULTS[key], type=bool))
            check.toggled.connect(lambda checked, key=key: self.settings.setValue(key, checked))  # mémorisé / remembered
            footer.addWidget(check)
        apps_layout.addLayout(footer)

        action_row = self.action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self.status_label = QLabel(self.t("status_ready"))
        self.status_label.setObjectName("muted")
        action_row.addWidget(self.status_label)
        action_row.addStretch(1)
        self.scan_btn = QPushButton()
        self.scan_btn.clicked.connect(lambda: self.scan_leftovers())
        self.uninstall_btn = QPushButton()
        self.uninstall_btn.setObjectName("primaryButton")
        self.uninstall_btn.clicked.connect(self.uninstall_selection)
        action_row.addWidget(self.scan_btn)
        action_row.addWidget(self.uninstall_btn)
        apps_layout.addLayout(action_row)
        root_layout.addWidget(main, 1)
        self.setCentralWidget(root)
        self.search_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        self.search_shortcut.activated.connect(self.focus_search)
        self.refresh_shortcut = QShortcut(QKeySequence("F5"), self)
        self.refresh_shortcut.activated.connect(self.refresh_current)
        self.delete_shortcut = QShortcut(QKeySequence("Delete"), self)
        self.delete_shortcut.activated.connect(self.delete_current)
        self.compact_shortcut = QShortcut(QKeySequence("Ctrl+Shift+M"), self)
        self.compact_shortcut.activated.connect(self.toggle_compact)
        self.palette_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        self.palette_shortcut.activated.connect(self.show_palette)
        self.update_copy()

    def update_copy(self) -> None:
        self.setWindowTitle(f"{APP_NAME} — {self.t('subtitle')}")
        self.brand_title.setText(self.t("title"))
        self.brand_subtitle.setText(self.t("subtitle"))
        self.nav_label.setText(self.t("all"))
        self.system_label.setText(self.t("system_section"))
        for button, key in ((self.classic_nav, "classic"), (self.store_nav, "store"), (self.open_nav, "open_apps"),
                            (self.background_nav, "background"), (self.temp_nav, "temp_files"),
                            (self.restore_nav, "restore_points"), (self.settings_nav, "settings"),
                            (self.restore_backup_btn, "restore_backup"), (self.history_btn, "history")):
            self.label_button(button, self.t(key))
        self.refresh_update_button()
        if self.restore_active:
            self.page_title.setText(self.t("restore_points"))
            self.page_hint.setText(self.t("restore_points_hint"))
        elif self.active_page == "open":
            self.page_title.setText(self.t("open_apps"))
            self.page_hint.setText(self.t("open_apps_hint"))
        elif self.active_page == "background":
            self.page_title.setText(self.t("background"))
            self.page_hint.setText(self.t("background_hint"))
        elif self.active_page == "temp":
            self.page_title.setText(self.t("temp_files"))
            self.page_hint.setText(self.t("temp_files_hint"))
        elif self.active_page == "settings":
            self.page_title.setText(self.t("settings"))
            self.page_hint.setText(self.t("settings_hint"))
        else:
            self.page_title.setText(self.t("classic" if self.mode == "classic" else "store"))
            self.page_hint.setText(self.t("classic_hint" if self.mode == "classic" else "store_hint"))
        self.search.setPlaceholderText(self.t("search"))
        self.publisher_filter.setItemText(0, self.t("filter_publisher"))
        self.label_button(self.refresh_btn, self.t("refresh"))
        self.table.setHorizontalHeaderLabels(["", self.t("name"), self.t("publisher"), self.t("version"), self.t("date"), self.t("size")])
        self.table.horizontalHeaderItem(COL_CHECK).setToolTip(self.t("check_all"))
        self.table.horizontalHeaderItem(COL_SIZE).setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        for check, key in ((self.restore_check, "restore"), (self.silent_check, "silent"), (self.auto_scan_check, "auto_scan")):
            short = key + "_short"  # libellé court du mode compact / compact mode short label
            check.setText(self.t(short if self.compact and short in STRINGS[self.lang] else key))
            check.setToolTip(self.t(key + "_tip"))
        self.label_button(self.scan_btn, self.t("scan"))
        self.uninstall_btn.setText(self.t("uninstall_short" if self.compact else "queue_uninstall"))
        theme_label = self.t("theme_light" if self.dark else "theme_dark")
        self.theme_btn.setToolTip(theme_label)  # le texte reste dispo en infobulle et pour les lecteurs d'écran
        self.theme_btn.setAccessibleName(theme_label)  # the text stays available as tooltip and for screen readers
        self.language_btn.setText("EN" if self.lang == "fr" else "FR")
        self.update_sidebar_toggle()
        admin = is_admin()
        self.admin_label.setText(self.t("admin_ok") if admin else self.t("admin"))
        self.label_button(self.elevate_btn, self.t("elevate"))
        self.label_button(self.palette_btn, self.t("settings_palette"))
        self.label_button(self.compact_btn, self.t("settings_compact"))
        self.label_button(self.mini_btn, self.t("mini_mode"))
        # Infobulle avec le raccourci, dans les deux modes. / Tooltip with the shortcut, in both modes.
        self.palette_btn.setToolTip(self.t("palette_open"))
        self.compact_btn.setToolTip(self.t("compact_off" if self.compact else "compact_on"))
        self.mini_btn.setToolTip(self.t("mini_enter"))
        self.elevate_btn.setVisible(not admin)
        self.table.setAccessibleName(self.t("all"))
        self.table.setAccessibleDescription(self.t("multi_select_hint"))
        self.uninstall_btn.setToolTip(self.t("multi_select_hint"))
        for widget, key in ((self.search, "search"), (self.refresh_btn, "refresh"), (self.uninstall_btn, "queue_uninstall"),
                            (self.scan_btn, "scan"), (self.restore_backup_btn, "restore_backup"),
                            (self.history_btn, "history"), (self.publisher_filter, "filter_publisher")):
            widget.setAccessibleName(self.t(key))
        self.update_check_ui()  # compteur et libellé du bouton / counter and button label
        self.open_page.update_copy()
        self.background_page.update_copy()
        self.temp_page.update_copy()
        self.restore_page.update_copy()
        self.settings_page.update_copy()
        if self.palette is not None:
            self.palette.update_copy()
        if hasattr(self, "mini"):
            self.mini.update_copy()

    def label_button(self, button: QPushButton, text: str) -> None:
        """Libellé d'un bouton ; en mode compact, icône seule avec le texte en infobulle.

        A button's label; in compact mode, icon only with the text as tooltip.
        """
        button.setText("" if self.compact else text)
        button.setToolTip(text if self.compact else "")
        button.setAccessibleName(text)

    def update_sidebar_toggle(self) -> None:
        label = self.t("show_sidebar" if self.sidebar_collapsed else "hide_sidebar")
        self.sidebar_toggle.setToolTip(label)
        self.sidebar_toggle.setAccessibleName(label)

    def refresh_icons(self) -> None:
        """Icônes au trait dans les couleurs du thème courant.

        Stroke icons in the current theme's colors.
        """
        c = colors(self.dark)
        for button, name in ((self.classic_nav, "apps"), (self.store_nav, "store"), (self.open_nav, "window"),
                             (self.background_nav, "memory"), (self.temp_nav, "sweep"), (self.restore_nav, "timeline"),
                             (self.settings_nav, "settings")):
            button.setIcon(glyph_icon(name, c["text"], c["accent"]))  # accent quand la page est active / accent when active
            button.set_accent(QColor(c["accent"]))
        for button, name in ((self.restore_backup_btn, "undo"), (self.history_btn, "history"),
                             (self.refresh_btn, "refresh"), (self.scan_btn, "search"), (self.elevate_btn, "shield"),
                             (self.theme_btn, "sun" if self.dark else "moon")):
            button.setIcon(glyph_icon(name, c["text"]))
        self.sidebar_toggle.setIcon(glyph_icon("menu", c["text"], size=18))
        self.compact_btn.setIcon(glyph_icon("expand" if self.compact else "compact", c["text"]))
        self.palette_btn.setIcon(glyph_icon("palette", c["text"]))
        self.mini_btn.setIcon(glyph_icon("mini", c["text"]))
        if self.palette is not None:
            self.palette.set_theme(self.dark)
        if hasattr(self, "mini"):
            self.mini.set_theme(self.dark)
        self.brand_mark.setPixmap(bolt_pixmap(c["onAccent"], 30))
        self.uninstall_btn.setIcon(glyph_icon("trash", c["onAccent"]))
        self.search.set_theme(self.dark)
        self.table.set_theme(self.dark)
        self.settings_page.set_theme(self.dark)
        self.restore_page.set_theme(self.dark)
        self.open_page.set_theme(self.dark)
        self.background_page.set_theme(self.dark)
        self.temp_page.set_theme(self.dark)

    def apply_theme(self) -> None:
        self.setStyleSheet(theme_stylesheet(self.dark, self._translucent))
        if self.windowHandle() is not None:  # fenêtre native déjà créée / native window already created
            set_dark_title_bar(self, self.dark)
        self.refresh_icons()
        self.update_copy()

    def update_top_inset(self) -> None:
        """Retrait du haut selon l'état de la fenêtre (aucun en taille normale).

        Top inset according to the window state (none at normal size).
        """
        full = bool(self.windowState() & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen))
        self.root_layout.setContentsMargins(0, MAXIMIZED_TOP_INSET if full else 0, 0, 0)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.update_top_inset()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.update_top_inset()  # fenêtre ouverte directement agrandie / window opened already maximized
        if self._backdrop_checked:
            return
        self._backdrop_checked = True
        self.run_startup_tasks()
        # Acrylic au premier affichage (on voit, flouté, ce qui est derrière la fenêtre) ; si Windows le refuse, thème opaque.
        # Acrylic on first show (what lies behind the window shows through, blurred); if Windows refuses it, opaque theme.
        if self._translucent and not apply_backdrop(self, ACRYLIC, self.dark):
            self._translucent = False
            self.setStyleSheet(theme_stylesheet(self.dark, False))
            self.settings_page.refresh_opacity_state()  # le curseur n'a alors plus d'effet / the slider then has no effect
        set_dark_title_bar(self, self.dark)

    def run_startup_tasks(self) -> None:
        """Une fois par lancement, fenêtre affichée ou non (démarrage en mode mini) : raccourci global de la palette
        et recherche de mise à jour.

        Once per launch, window shown or not (start in mini mode): the palette's global shortcut and the update check.
        """
        if self._startup_done:
            return
        self._startup_done = True
        self.palette_hotkey.register()  # winId() crée la fenêtre native au besoin / winId() creates the native window if needed
        if self.check_updates:
            QTimer.singleShot(STARTUP_UPDATE_DELAY_MS, self.startup_update_check)

    def attach_instance(self, instance) -> None:
        """Un second lancement de FastSweep réveille cette fenêtre au lieu d'ouvrir une autre instance.

        A second launch of FastSweep wakes this window instead of opening another instance.
        """
        self.single_instance = instance
        instance.activated.connect(self.activate_from_launch)
        instance.close_all_requested.connect(self.close_all_applications)

    def activate_from_launch(self, mini_requested: bool) -> None:
        """Second lancement : le panneau du mode mini (raccourci « Mode mini ») s'il est actif, sinon la fenêtre.

        Second launch: the mini mode panel ("Mini mode" shortcut) when it is on, otherwise the window.
        """
        if mini_requested and self.mini.active:
            self.mini.show_panel()
        else:
            self.bring_to_front()

    def relaunch(self, launch) -> bool:
        """Relance FastSweep (administrateur, mise à jour) : le canal est libéré avant, sinon la nouvelle instance
        réveillerait celle-ci et s'arrêterait ; puis cette instance quitte vraiment, même en mode mini.

        Relaunches FastSweep (administrator, update): the channel is freed first, otherwise the new instance would
        wake this one and stop; then this instance really quits, even in mini mode.
        """
        instance = self.single_instance
        if instance is not None:
            instance.release()
        try:
            started = launch()
        except OSError:
            started = False
            raise
        finally:
            if not started and instance is not None:
                instance.listen()  # relance refusée ou impossible : on reste l'instance principale / refused or failed: still the main one
        if started:
            self.quit_app()
        return bool(started)

    def open_at_start(self, mini_requested: bool = False, close_all: bool = False) -> None:
        """Premier affichage : le panneau du mode mini (raccourci « Mode mini » ou réglage « Démarrer en mode mini »)
        s'il est actif, sinon la fenêtre. Raccourci « Tout fermer » : ni l'un ni l'autre, FastSweep ferme les
        applications puis quitte.

        First display: the mini mode panel (the "Mini mode" shortcut or the "Start in mini mode" setting) when it is
        on, otherwise the window. "Close all" shortcut: neither, FastSweep closes the applications then quits.
        """
        if close_all:
            self.close_all_applications(quit_after=True)
            return
        wanted = mini_requested or self.settings.value(SETTING_MINI_AT_START, False, type=bool)
        if wanted and self.mini.active:
            self.run_startup_tasks()
            self.mini.show_panel()
        else:
            self.show()

    def toggle_theme(self) -> None:
        self.dark = not self.dark
        self.settings.setValue("dark", self.dark)
        self.apply_theme()

    def set_dark(self, dark: bool) -> None:
        if dark != self.dark:
            self.toggle_theme()

    def set_language(self, lang: str) -> None:
        if lang in STRINGS and lang != self.lang:
            self.toggle_language()

    def set_background_opacity(self, level: int) -> None:
        """Opacité des fonds Acrylic (0 à 100 %), mémorisée et appliquée tout de suite.

        Acrylic background opacity (0 to 100%), remembered and applied right away.
        """
        self.settings.setValue(SETTING_OPACITY, set_background_opacity(level))
        if self._translucent:
            self.setStyleSheet(theme_stylesheet(self.dark, True))

    def toggle_sidebar(self) -> None:
        self.sidebar_collapsed = not self.sidebar_collapsed
        self.sidebar.setVisible(not self.sidebar_collapsed)
        self.update_sidebar_toggle()

    # --- Mode compact / Compact mode ----------------------------------------------------------------

    def toggle_compact(self) -> None:
        self.set_compact(not self.compact)

    def set_compact(self, compact: bool) -> None:
        """Passe en mode compact ou en revient ; mémorisé pour le prochain lancement.

        Switches to compact mode or back; remembered for the next launch.
        Fenêtre en taille normale : elle prend la taille compacte, puis retrouve sa taille d'avant en sortant.
        Normal-size window: it takes the compact size, then gets its previous size back when leaving.
        """
        if compact == self.compact:
            return
        normal_state = not (self.windowState() & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen))
        if compact and normal_state:
            self._normal_size = self.size()
        self.compact = compact
        self.settings.setValue(SETTING_COMPACT, compact)
        self.apply_compact()
        if normal_state:
            self.resize(COMPACT_SIZE if compact else (self._normal_size or NORMAL_SIZE))
        self.refresh_icons()
        self.update_copy()

    def apply_compact(self) -> None:
        """Dispose la fenêtre selon ``self.compact`` : volet, marges, lignes, emplacement des boutons d'action.

        Lays the window out according to ``self.compact``: sidebar, margins, rows, place of the action buttons.
        """
        compact = self.compact
        self.update_minimum_size()
        # Volet réduit aux icônes ; les textes restent en infobulle (label_button). / Icon-only sidebar; texts stay as tooltips.
        self.sidebar.setFixedWidth(SIDEBAR_COMPACT_WIDTH if compact else SIDEBAR_WIDTH)
        self.side_layout.setContentsMargins(8, 12 if compact else 16, 8, 8 if compact else 12)
        for spacer, height in self.side_spacers:
            spacer.changeSize(0, 8 if compact else height, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.side_layout.invalidate()
        self.brand_layout.setContentsMargins(*((2, 0, 2, 0) if compact else (12, 4, 12, 0)))  # logo centré / centered logo
        for widget in (self.brand_title, self.brand_subtitle, self.nav_label, self.system_label, self.admin_label):
            widget.setVisible(not compact)
        # Contenu : marges et espaces resserrés, titre plus petit, sans la phrase d'aide.
        # Content: tighter margins and gaps, smaller title, without the help line.
        self.main_layout.setContentsMargins(*((16, 12, 16, 10) if compact else (32, 24, 32, 20)))
        self.main_layout.setSpacing(10 if compact else 16)
        self.apps_layout.setSpacing(8 if compact else 16)
        self.page_hint.setVisible(not compact)
        self.page_title.setProperty("compact", compact)
        self.page_title.style().unpolish(self.page_title)
        self.page_title.style().polish(self.page_title)
        self.publisher_filter.setMinimumWidth(150 if compact else 190)
        self.footer_layout.setSpacing(12 if compact else 20)
        self.count_label.setWordWrap(not compact)  # une seule ligne en bas / a single line at the bottom
        # « Analyser » et « Désinstaller » montent à côté de la recherche ; l'état rejoint le compteur en bas.
        # "Scan" and "Uninstall" move up next to the search box; the status joins the counter at the bottom.
        for widget in (self.scan_btn, self.uninstall_btn, self.status_label):
            for layout in (self.search_row, self.action_row, self.footer_layout):
                layout.removeWidget(widget)
        if compact:
            self.search_row.addWidget(self.scan_btn)
            self.search_row.addWidget(self.uninstall_btn)
            self.footer_layout.insertWidget(1, self.status_label)
        else:
            self.action_row.insertWidget(0, self.status_label)
            self.action_row.addWidget(self.scan_btn)
            self.action_row.addWidget(self.uninstall_btn)
        self.table.setIconSize(QSize(16, 16) if compact else QSize(24, 24))
        self.table.set_compact(compact, COMPACT_ROW_HEIGHT if compact else ROW_HEIGHT)
        self.open_page.set_compact(compact)
        self.background_page.set_compact(compact)
        self.temp_page.set_compact(compact)
        self.restore_page.set_compact(compact)

    # --- Palette de recherche / Search palette ---------------------------------------------------------

    def show_palette(self) -> None:
        """Ouvre la palette de recherche (Ctrl+K, bouton de la barre du haut ou Win+Maj+U depuis n'importe où).

        Opens the search palette (Ctrl+K, top bar button or Win+Shift+U from anywhere).
        """
        if self.palette is None:
            self.palette = CommandPalette(self)
        self.palette.popup()

    def bring_to_front(self) -> None:
        """Ramène la fenêtre au premier plan, même réduite. / Brings the window to the front, even minimized."""
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def row_of_key(self, key: str) -> int | None:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, COL_NAME)
            if item is not None and item.data(Qt.ItemDataRole.UserRole).key == key:
                return row
        return None

    def reveal_app(self, app: AppEntry) -> AppEntry | None:
        """Affiche la liste de l'application et sélectionne sa ligne (recherche et filtre effacés au besoin).

        Shows the application's list and selects its row (search and filter cleared if needed).
        Rend l'application de la liste actuelle (la palette peut tenir une copie d'avant une actualisation),
        ou None si elle n'y est plus.
        Returns the application from the current list (the palette may hold a copy from before a refresh),
        or None if it is no longer there.
        """
        self.switch_mode(app.source)
        row = self.row_of_key(app.key)
        if row is None and (self.search.text() or self.publisher_filter.currentIndex() > 0):
            blocked = self.publisher_filter.blockSignals(True)
            self.publisher_filter.setCurrentIndex(0)
            self.publisher_filter.blockSignals(blocked)
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            self.filter_table()
            row = self.row_of_key(app.key)
        if row is None:
            return None
        item = self.table.item(row, COL_NAME)
        self.table.clearSelection()
        self.table.setCurrentItem(item)
        self.table.selectRow(row)
        self.table.scrollToItem(item)
        return item.data(Qt.ItemDataRole.UserRole)

    def palette_uninstall(self, app: AppEntry) -> bool:
        """Entrée sur un programme : fenêtre au premier plan, ligne sélectionnée, désinstallation habituelle (confirmée).

        Enter on a program: window to the front, row selected, the usual (confirmed) uninstall.
        """
        current = self.reveal_app(app)
        if current is None:
            return False
        self.bring_to_front()
        self.uninstall_selected(current)
        return True

    def palette_details(self, app: AppEntry) -> bool:
        current = self.reveal_app(app)
        if current is None:
            return False
        self.bring_to_front()
        self.show_details(self.row_of_key(current.key), COL_NAME)
        return True

    def palette_toggle_queue(self, app: AppEntry) -> tuple[bool, int] | None:
        """Ctrl+Entrée : coche ou décoche l'application (file d'attente) sans quitter la palette.

        Ctrl+Enter: checks or unchecks the application (queue) without leaving the palette.
        Rend (cochée ?, nombre d'applications cochées dans sa liste), ou None si elle n'y est plus.
        Returns (checked?, number of checked apps in its list), or None if it is no longer there.
        """
        apps = self.classic_apps if app.source == "classic" else self.store_apps
        if not any(entry.key == app.key for entry in apps):
            return None
        checked = app.key not in self.table.checked
        row = self.row_of_key(app.key) if self.mode == app.source else None
        if row is not None:
            self.table.set_rows_checked([row], checked)  # case de la ligne et compteur / row box and counter
        else:  # autre liste, ou ligne masquée par la recherche / other list, or row hidden by the search
            if checked:
                self.table.checked.add(app.key)
            else:
                self.table.checked.discard(app.key)
            self.table.sync_checks()
        return checked, sum(1 for entry in apps if entry.key in self.table.checked)

    def palette_close(self, target: processes.Target) -> None:
        """Entrée sur une application ouverte : fermeture selon les réglages, puis la page « Applications ouvertes ».

        Enter on an open application: closing according to the settings, then the "Open applications" page.
        """
        self.bring_to_front()
        self.open_page.close_targets([target])  # confirmation et historique comme dans la page / like in the page
        self.switch_mode("open")  # la liste se relit une fois la fermeture finie / the list is read again afterwards

    def palette_show_target(self, target: processes.Target) -> None:
        self.bring_to_front()
        self.open_page.reveal_key = target.key
        self.open_page.search.clear()
        self.switch_mode("open")

    def toggle_language(self) -> None:
        self.lang = "en" if self.lang == "fr" else "fr"
        self.settings.setValue("language", self.lang)
        self.update_copy()
        self.populate_table()

    @property
    def restore_active(self) -> bool:
        return self.active_page == "restore"

    @property
    def translucent(self) -> bool:
        """Fonds Acrylic actifs (Windows 11 22H2 ou plus récent). / Acrylic backgrounds on (Windows 11 22H2 or later)."""
        return self._translucent

    @property
    def background_opacity(self) -> int:
        return background_opacity()

    def switch_mode(self, mode: str) -> None:
        """Ouvre une page : « classic » ou « store » (liste d'applications), « open », « background », « temp »,
        « restore » ou « settings ».

        Opens a page: "classic" or "store" (application list), "open", "background", "temp", "restore" or "settings".
        """
        page = mode if mode in ("open", "background", "temp", "restore", "settings") else "apps"
        for button, name in ((self.classic_nav, "classic"), (self.store_nav, "store"), (self.open_nav, "open"),
                             (self.background_nav, "background"), (self.temp_nav, "temp"), (self.restore_nav, "restore"),
                             (self.settings_nav, "settings")):
            button.setChecked(mode == name)
        list_changed = page == "apps" and self.mode != mode
        if page == self.active_page and not list_changed:
            return
        self.active_page = page
        self.pages.setCurrentWidget({"apps": self.apps_page, "open": self.open_page, "background": self.background_page,
                                     "temp": self.temp_page, "restore": self.restore_page,
                                     "settings": self.settings_page}[page])
        if list_changed:
            self.mode = mode
            self.selected = None
            self.refresh_publisher_filter()
            self.populate_table()
        self.update_copy()
        if page == "restore":
            self.restore_page.ensure_loaded()
        elif page == "open":
            self.open_page.load()  # les fenêtres changent sans cesse : relues à chaque ouverture / windows keep changing
        elif page == "background":
            self.background_page.load()  # les processus aussi / processes too
        elif page == "temp" and not self.temp_page._loaded:
            self.temp_page.load()  # analysé à la première ouverture, puis sur demande / scanned on first opening, then on request

    def focus_search(self) -> None:
        if self.active_page in ("settings", "background", "temp"):  # pas de recherche sur ces pages / no search on these pages
            return
        search = {"restore": self.restore_page.search, "open": self.open_page.search}.get(self.active_page, self.search)
        search.setFocus()
        search.selectAll()

    def refresh_current(self) -> None:
        """F5 : actualise la page affichée. / F5: refreshes the page on screen."""
        if self.restore_active:
            self.restore_page.load()
        elif self.active_page == "open":
            self.open_page.load()
        elif self.active_page == "background":
            self.background_page.load()
        elif self.active_page == "temp":
            self.temp_page.load()
        elif self.active_page == "settings":
            return
        else:
            self.load_apps()

    def delete_current(self) -> None:
        """Suppr : désinstalle les applications, ferme les applications ouvertes, termine les processus en arrière-plan
        ou supprime les points cochés.

        Del: uninstalls apps, closes open applications, ends background processes or deletes checked points.
        """
        if self.restore_active:
            self.restore_page.delete_checked()
        elif self.active_page == "open":
            self.open_page.close_checked()
        elif self.active_page == "background":
            self.background_page.end_checked()
        elif self.active_page == "temp":
            self.temp_page.clean_checked()
        elif self.active_page == "settings":
            return
        else:
            self.uninstall_selection()

    def current_apps(self) -> list[AppEntry]:
        return self.classic_apps if self.mode == "classic" else self.store_apps

    def run_background(self, task, on_success, on_error=None) -> None:
        if self._busy:
            return
        self._busy = True
        self.set_busy(True)
        worker = TaskWorker(task)
        self._workers.append(worker)

        def completed(result):
            self._busy = False
            self.set_busy(False)
            on_success(result)

        def failed(message):
            self._busy = False
            self.set_busy(False)
            if on_error:
                on_error(message)
            else:
                self.status_label.setText(message[:180])
                MessageBox.critical(self, APP_NAME, message)

        worker.completed.connect(completed)
        worker.failed.connect(failed)
        worker.finished.connect(self.forget_worker)
        worker.start()

    def forget_worker(self) -> None:
        """Retire un thread terminé (l'émetteur du signal) des listes qui le gardent en vie.

        Drop a finished thread (the signal's sender) from the lists that keep it alive.
        """
        worker = self.sender()
        for workers in (self._workers, self._size_workers):
            if worker in workers:
                workers.remove(worker)

    def set_busy(self, busy: bool) -> None:
        self.refresh_btn.setEnabled(not busy)
        self.publisher_filter.setEnabled(not busy)
        self.update_action_buttons()
        self.restore_page.set_busy(busy)
        self.open_page.set_busy(busy)
        self.background_page.set_busy(busy)
        self.temp_page.set_busy(busy)
        if busy:
            self.status_label.setText(self.t("busy"))

    def update_action_buttons(self) -> None:
        self.uninstall_btn.setEnabled(not self._busy and bool(self.checked_apps() or self.selected_apps()))
        self.scan_btn.setEnabled(not self._busy and self.selected is not None and self.selected.source == "classic")

    # --- Mode mini (bêta) / Mini mode (beta) ---------------------------------------------------------

    def apply_mini_mode(self) -> None:
        """Active ou coupe le mode mini selon les réglages (fonctionnalités bêta + mode mini).

        Turns mini mode on or off according to the settings (beta features + mini mode).
        """
        self.mini.set_enabled(mini_enabled(self.settings))
        self.mini_btn.setVisible(self.mini.active)
        self.update_minimum_size()

    def update_minimum_size(self) -> None:
        """Taille minimale du mode courant, plus la place du bouton « Mode mini » s'il est affiché (sinon le volet
        écraserait son en-tête).

        Minimum size of the current mode, plus room for the "Mini mode" button when shown (otherwise the sidebar
        would squeeze its header).
        """
        minimum = QSize(COMPACT_MINIMUM if self.compact else NORMAL_MINIMUM)
        if hasattr(self, "mini_btn") and not self.mini_btn.isHidden():
            minimum.setHeight(minimum.height() + MINI_BUTTON_HEIGHT)
        self.setMinimumSize(minimum)

    def set_beta_features(self, enabled: bool) -> None:
        self.settings.setValue(SETTING_BETA, enabled)
        self.apply_mini_mode()

    def set_mini_mode(self, enabled: bool) -> None:
        self.settings.setValue(SETTING_MINI, enabled)
        self.apply_mini_mode()

    def set_mini_at_start(self, enabled: bool) -> None:
        self.settings.setValue(SETTING_MINI_AT_START, enabled)

    def create_mini_shortcut(self) -> None:
        """Raccourci « FastSweep (mode mini) » sur le bureau : il ouvre FastSweep directement en mode mini.

        "FastSweep (mini mode)" desktop shortcut: it opens FastSweep straight in mini mode.
        """
        name, description = self.t("mini_shortcut_name"), self.t("mini_shortcut_description")
        self.run_background(lambda: create_desktop_shortcut(name, description),
                            lambda path: MessageBox.information(self, self.t("mini_mode"),
                                                                self.t("mini_shortcut_done").format(path=path)),
                            lambda error: MessageBox.warning(self, self.t("mini_mode"),
                                                             self.t("mini_shortcut_failed").format(error=error.strip()[:400])))

    def create_close_all_shortcut(self) -> None:
        """Raccourci « Tout fermer (FastSweep) » sur le bureau : il ferme toutes les applications ouvertes.

        "Close all (FastSweep)" desktop shortcut: it closes every open application.
        """
        name, description = self.t("close_all_shortcut_name"), self.t("close_all_shortcut_description")
        self.run_background(lambda: create_desktop_shortcut(name, description, argument=CLOSE_ALL_ARGUMENT),
                            lambda path: MessageBox.information(self, self.t("open_apps"),
                                                                self.t("mini_shortcut_done").format(path=path)),
                            lambda error: MessageBox.warning(self, self.t("open_apps"),
                                                             self.t("mini_shortcut_failed").format(error=error.strip()[:400])))

    # --- Raccourci « Tout fermer » / "Close all" shortcut ----------------------------------------------

    def close_all_applications(self, quit_after: bool = False) -> None:
        """Ferme toutes les applications ouvertes comme « Tout fermer » de la page (mode et confirmation des réglages,
        historique), sans ouvrir la fenêtre. ``quit_after`` : FastSweep a été lancé pour ça et quitte ensuite.

        Closes every open application like the page's "Close all" (mode and confirmation from the settings,
        history), without opening the window. ``quit_after``: FastSweep was started for this and quits afterwards.
        """
        if self._close_all_then_quit is not None:  # déjà en cours (double-clic) / already running (double-click)
            return
        if self._busy:
            MessageBox.information(self, self.t("open_apps"), self.t("close_all_busy"))
            if quit_after:
                self.quit_when_idle()
            return
        self._close_all_then_quit = quit_after
        self.run_background(processes.open_applications, self.close_all_listed, self.close_all_list_failed)

    def close_all_listed(self, result) -> None:
        targets = list(result[0])
        if not targets:
            MessageBox.information(self, self.t("open_apps"), self.t("oa_close_all_none"))
            self.close_all_finished()
        elif not self.open_page.close_targets(targets, everything=True):  # confirmation annulée / confirmation cancelled
            self.close_all_finished()

    def close_all_list_failed(self, error: str) -> None:
        MessageBox.critical(self, self.t("open_apps"), self.t("oa_load_error").format(error=error.strip()[:400]))
        self.close_all_finished()

    def close_all_finished(self) -> None:
        quit_after, self._close_all_then_quit = self._close_all_then_quit, None
        if quit_after:
            self.quit_when_idle()

    def quit_when_idle(self) -> None:
        """Quitte dès que les tâches de fond (relecture de la liste…) sont finies : la fenêtre refuse de se fermer
        avant. / Quits as soon as the background tasks (list read again…) are over: the window refuses to close before.
        """
        if any(worker.isRunning() for worker in self._workers):
            QTimer.singleShot(100, self.quit_when_idle)
            return
        self.quit_app()

    def enter_mini_mode(self) -> None:
        """Range la fenêtre et ouvre le panneau du mode mini. / Puts the window away and opens the mini mode panel."""
        if not self.mini.active:
            return
        self.hide()
        if self.palette is not None:
            self.palette.hide()
        self.mini.show_panel()

    def quit_app(self) -> None:
        """« Quitter » du menu de l'icône : ferme vraiment FastSweep. / The icon menu's "Quit": really closes FastSweep."""
        self._quitting = True
        if self.close():
            QApplication.quit()
        else:  # une opération est en cours : la fenêtre l'a dit / a task is running: the window said so
            self._quitting = False
            self.bring_to_front()

    def closeEvent(self, event) -> None:
        if self.mini.active and not self._quitting:
            # Mode mini : la fenêtre se range dans la zone de notification, FastSweep continue.
            # Mini mode: the window goes to the notification area, FastSweep keeps running.
            event.ignore()
            self.hide()
            if self.palette is not None:
                self.palette.hide()
            self.mini.window_hidden()
            return
        if any(worker.isRunning() for worker in self._workers):
            MessageBox.information(self, APP_NAME, self.t("wait_to_close"))
            event.ignore()
            return
        # Les estimations de taille ne sont qu'un confort : les arrêter plutôt que de faire attendre l'utilisateur.
        # Size estimates are only a convenience: stop them instead of making the user wait.
        self.stop_size_workers()
        for worker in list(self._size_workers):
            worker.wait()
        self.drop_update_task()  # une réponse réseau tardive n'ouvre rien après la fermeture / a late reply opens nothing after closing
        self.palette_hotkey.unregister()
        if self.palette is not None:
            self.palette.close()
        self.mini.close()
        event.accept()

    def drop_update_task(self) -> None:
        """Ignore le résultat de la requête GitHub en cours (le thread réseau, démon, finit seul).

        Ignores the result of the running GitHub request (the daemon network thread ends by itself).
        """
        task, self._update_task, self._auto_downloading = self._update_task, None, False
        if task is not None:
            task.cancel()

    def load_apps(self, on_complete=None) -> None:
        if not is_windows():
            MessageBox.warning(self, APP_NAME, self.t("unavailable"))
            return
        if self._busy:  # F5 pendant une tâche : ne rien annoncer qui n'aura pas lieu / F5 during a task: announce nothing
            return
        self.status_label.setText(self.t("loading"))
        self.selected = None
        def load():
            classic = read_classic_apps()
            store, error = read_store_apps()
            for app in classic:
                size_path = app.location
                if not size_path and app.icon_path:
                    icon_path = Path(display_icon_path(app.icon_path))
                    if icon_path.is_file():
                        size_path = str(icon_path.parent)
                if app.size_bytes is None:
                    app.size_path, app.size_source = (size_path, "pending") if size_path else ("", "unavailable")
            for app in store:
                app.size_path = app.install_location
                app.size_source = "pending" if app.install_location else "unavailable"
            return classic, store, error
        def loaded(result):
            self.classic_apps, self.store_apps, error = result
            # Garder cochées les applications encore installées (une désinstallée disparaît d'elle-même).
            # Keep still-installed apps checked (an uninstalled one drops out by itself).
            self.table.checked &= {app.key for app in self.classic_apps + self.store_apps}
            self.refresh_publisher_filter()
            self.populate_table()
            self.start_size_worker()
            self.status_label.setText(self.t("status_ready") if not error else error[:160])
            if self.palette is not None:
                self.palette.refresh()  # nouvelle liste, si la palette est ouverte / new list, if the palette is open
            if on_complete:
                on_complete()
        self.run_background(load, loaded)

    def stop_size_workers(self) -> None:
        for worker in self._size_workers:
            worker.stop_requested = True

    def start_size_worker(self) -> None:
        """Mesure les dossiers d'installation en arrière-plan ; la liste est déjà utilisable entre-temps.

        Measure install folders in the background; the list is already usable meanwhile.
        """
        self.stop_size_workers()
        pending = [app for app in self.classic_apps + self.store_apps if app.size_source == "pending"]
        if not pending:
            return
        worker = SizeWorker(pending)
        self._size_workers.append(worker)
        worker.size_ready.connect(self.size_computed)
        worker.finished.connect(self.forget_worker)
        worker.start()

    def size_computed(self, app: AppEntry, size: int | None, complete: bool) -> None:
        # Une application d'une liste remplacée par une actualisation n'est simplement plus dans _size_items.
        # An app from a list replaced by a refresh is simply not in _size_items any more.
        app.size_bytes = size
        app.size_source = ("folder" if complete else "partial") if size is not None else "unavailable"
        item = self._size_items.get(id(app))
        if item is None:
            return
        try:
            self.apply_size_item(item, app)
        except RuntimeError:
            self._size_items.pop(id(app), None)  # la table a été reconstruite entre-temps / the table was rebuilt in the meantime

    def size_text(self, app: AppEntry) -> str:
        if app.size_source == "pending":
            return self.t("size_pending")
        return format_size(app.size_bytes, self.lang, app.size_source == "partial")

    def apply_size_item(self, item: QTableWidgetItem, app: AppEntry) -> None:
        item.setText(self.size_text(app))
        item.setData(Qt.ItemDataRole.UserRole + 1, app.size_bytes)  # tri numérique ; None tant que le calcul est en attente / numeric sort; None while pending
        if app.size_bytes is None:
            item.setToolTip("")
        else:
            item.setToolTip(self.t("size_partial_tip" if app.size_source == "partial" else "size_tip"))

    def refresh_publisher_filter(self) -> None:
        selected = self.publisher_filter.currentData()
        was_blocked = self.publisher_filter.blockSignals(True)
        self.publisher_filter.clear()
        self.publisher_filter.addItem(self.t("filter_publisher"), "")
        publishers = sorted({app.publisher for app in self.current_apps() if app.publisher}, key=str.casefold)
        for publisher in publishers:
            self.publisher_filter.addItem(publisher, publisher)
        index = self.publisher_filter.findData(selected)
        self.publisher_filter.setCurrentIndex(max(index, 0))
        self.publisher_filter.blockSignals(was_blocked)

    def populate_table(self) -> None:
        apps = self.current_apps()
        query = self.search.text().casefold().strip()
        publisher = self.publisher_filter.currentData()
        visible = []
        for app in apps:
            if publisher and app.publisher != publisher:
                continue
            searchable = (app.name, app.publisher, app.version, app.location, app.install_location, app.package_full_name, app.package_name)
            if query and not any(query in value.casefold() for value in searchable):
                continue
            visible.append(app)

        self._size_items = {}
        with self.table.rebuilding(len(visible)):
            unknown_publisher, unknown_version = self.t("publisher_unknown"), self.t("version_unknown")
            for row, app in enumerate(visible):
                check_item = self.table.check_item(app, self.t("check_app").format(name=app.name))
                name_item = SortableItem(app.name)
                name_item.setData(Qt.ItemDataRole.UserRole, app)
                name_item.setIcon(application_icon(app))
                name_item.setToolTip(app.package_full_name if app.source == "store" else app.subkey)
                date_item = SortableItem(format_date(app.date))
                date_item.setData(Qt.ItemDataRole.UserRole + 1, app.date)  # tri sur AAAAMMJJ / sort on YYYYMMDD
                size_item = SortableItem()
                size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.apply_size_item(size_item, app)
                self._size_items[id(app)] = size_item
                row_items = (check_item, name_item, SortableItem(app.publisher or unknown_publisher),
                             SortableItem(app.version or unknown_version), date_item, size_item)
                for col, item in enumerate(row_items):
                    self.table.setItem(row, col, item)
                self.table.setRowHeight(row, COMPACT_ROW_HEIGHT if self.compact else ROW_HEIGHT)
            self.selected = None
            self.empty_label.setText(self.t("empty"))
            self.empty_label.setVisible(not visible)

    def filter_table(self) -> None:
        self.search.timer.stop()
        self.populate_table()

    def on_selection_changed(self) -> None:
        row = self.table.currentRow()
        # Ctrl+clic peut désélectionner la ligne courante : elle ne compte alors plus. / Ctrl+click can deselect the current row.
        selected = row >= 0 and self.table.selectionModel().isRowSelected(row)
        item = self.table.item(row, COL_NAME) if selected else None
        self.selected = item.data(Qt.ItemDataRole.UserRole) if item else None
        self.update_action_buttons()

    def selected_apps(self) -> list[AppEntry]:
        return self.table.selected_objects()

    def checked_apps(self) -> list[AppEntry]:
        """Applications cochées de la page courante, y compris celles masquées par la recherche ou le filtre.

        Checked apps of the current page, including those hidden by the search or the filter.
        """
        return [app for app in self.current_apps() if app.key in self.table.checked]

    def update_check_ui(self) -> None:
        """Compteur et libellé du bouton selon les cases cochées. / Counter and button label according to the checked boxes."""
        visible, checked = self.table.rowCount(), len(self.checked_apps())
        self.count_label.setText(self.t("count_checked").format(count=visible, checked=checked) if checked
                                 else self.t("count").format(count=visible))
        self.uninstall_btn.setText(self.t("uninstall_short_count" if self.compact else "queue_uninstall_count").format(count=checked)
                                   if checked else self.t("uninstall_short" if self.compact else "queue_uninstall"))
        self.update_action_buttons()

    def uninstall_selection(self) -> None:
        if self._busy:
            return
        apps = self.checked_apps() or self.selected_apps()  # les cases cochées d'abord / checked boxes first
        if not apps:
            MessageBox.information(self, APP_NAME, self.t("select"))
            return
        if len(apps) == 1:
            self.uninstall_selected(apps[0])
            return
        prompt = self.t("queue_confirm").format(count=len(apps)) + "\n\n" + "\n".join(f"• {app.name}" for app in apps[:12])
        if len(apps) > 12:
            prompt += f"\n… (+{len(apps) - 12})"
        if not self.confirm_uninstall(apps, prompt):
            return
        self.close_running_then(apps, lambda: self.run_queue(apps))

    def run_queue(self, apps: list[AppEntry]) -> None:
        dialog = UninstallQueueDialog(self, apps, self.restore_check.isChecked(), self.dark, self.lang,
                                      self.silent_check.isChecked())
        dialog.start_queue()
        dialog.exec()
        dialog.worker.wait()
        successes = failed = canceled = 0
        finished: list[AppEntry] = []  # désinstalleurs allés au bout / uninstallers that ran to the end
        for app, outcome in zip(apps, dialog.results):
            if outcome is None or outcome.get("canceled"):
                canceled += 1
            elif "error" in outcome:
                failed += 1
                self.record_history(app.name, "uninstall", "failed", {"error": outcome["error"], "queued": True})
            else:
                result = outcome["result"]
                status = uninstall_status(result["exit_code"])
                if status == "success":
                    successes += 1
                else:
                    failed += 1
                finished.append(app)
                self.record_history(app.name, "uninstall", status, {
                    "source": app.source, "exit_code": result["exit_code"], "restore_point": result["restored"],
                    "silent": result.get("silent", False), "queued": True,
                })
        summary = self.t("queue_summary").format(success=successes, failed=failed, canceled=canceled)
        self.status_label.setText(summary)
        MessageBox.information(self, self.t("queue_title"), summary)
        self.load_apps(lambda: self.offer_leftover_scan(finished))

    def uninstall_selected(self, app: AppEntry | None = None) -> None:
        if self._busy:
            return
        app = app or self.selected
        if app is None:
            MessageBox.information(self, APP_NAME, self.t("select"))
            return
        if app.source == "classic" and not app.uninstall:  # le dire avant de demander confirmation / say it before asking for confirmation
            MessageBox.warning(self, APP_NAME, self.t("no_uninstaller"))
            return
        prompt = self.t("store_confirm" if app.source == "store" else "confirm").format(name=app.name)
        if not self.confirm_uninstall([app], prompt):
            return
        self.close_running_then([app], lambda: self.start_uninstall(app))

    def start_uninstall(self, app: AppEntry) -> None:
        make_restore, silent = self.restore_check.isChecked(), self.silent_check.isChecked()
        self.status_label.setText(self.t("uninstall_started"))
        self.run_background(
            lambda: perform_uninstall(app, make_restore, silent),
            lambda result: self.uninstall_finished(app, result),
            lambda error: self.uninstall_failed(app, error),
        )

    @staticmethod
    def install_folders(apps: list[AppEntry]) -> list[str]:
        """Dossiers d'installation connus des applications (``processes_in_folder`` écarte ceux trop larges).

        Known install folders of the applications (``processes_in_folder`` drops those that are too broad).
        """
        return [folder for app in apps for folder in (app.location, app.install_location) if folder]

    def close_running_then(self, apps: list[AppEntry], proceed) -> None:
        """Avant de désinstaller : propose de fermer les programmes qui tournent depuis le dossier des applications.

        Before uninstalling: offers to close the programs running from the applications' folder.
        Un programme encore ouvert fait souvent échouer le désinstalleur ou laisse des fichiers verrouillés. La
        fermeture suit le mode des réglages (douce : les survivants sont forcés après le délai), puis ``proceed()``.
        A program still open often makes the uninstaller fail or leaves locked files. Closing follows the mode set in
        the settings (graceful: survivors are forced after the delay), then ``proceed()``.
        """
        targets = []
        if is_windows() and close_setting(self.settings, SETTING_CLOSE_BEFORE_UNINSTALL):
            try:
                targets = processes.processes_in_folder(self.install_folders(apps))
            except (AttributeError, OSError):  # lecture impossible : on désinstalle comme avant / unreadable: uninstall as before
                targets = []
        if not targets:
            proceed()
            return
        box = MessageBox(MessageBox.Icon.Warning, self.t("running_title"),
                          self.t("running_prompt").format(list=bulleted([target.app_name for target in targets])),
                          MessageBox.StandardButton.NoButton, self)
        close_button = box.addButton(self.t("running_close"), MessageBox.ButtonRole.AcceptRole)
        continue_button = box.addButton(self.t("running_continue"), MessageBox.ButtonRole.DestructiveRole)
        box.addButton(MessageBox.StandardButton.Cancel)
        box.setDefaultButton(close_button)
        box.exec()
        if box.clickedButton() is continue_button:
            proceed()
            return
        if box.clickedButton() is not close_button:
            return
        if close_setting(self.settings, SETTING_CLOSE_MODE) == "force":
            task = lambda: processes.force_processes(targets)  # noqa: E731
        else:
            timeout = close_setting(self.settings, SETTING_CLOSE_TIMEOUT)
            task = lambda: processes.close_processes(targets, timeout, force=True)  # noqa: E731

        def closed(results: list[processes.Result]) -> None:
            failed = [r for r in results if r.status == processes.FAILED]
            if failed:
                MessageBox.warning(self, self.t("running_title"), self.t("running_failed").format(list=bulleted(
                    [f"{r.target.app_name} : {error_text(self.t, r.error_key, r.detail)}" for r in failed])))
            proceed()

        self.status_label.setText(self.t("oa_closing"))
        self.run_background(task, closed)

    def uninstall_finished(self, app: AppEntry, result: dict) -> None:
        status = uninstall_status(result["exit_code"])
        self.record_history(app.name, "uninstall", status, {
            "source": app.source, "exit_code": result["exit_code"], "restore_point": result["restored"],
            "silent": result.get("silent", False),
        })
        if result["restored"]:
            MessageBox.information(self, self.t("restore_title"), self.t("restore_ok"))
        self.status_label.setText(self.t("uninstall_exit").format(code=result["exit_code"]))
        self.load_apps(lambda: self.after_inventory_refresh(app, result))

    def uninstall_failed(self, app: AppEntry, error: str) -> None:
        self.record_history(app.name, "uninstall", "failed", {"error": error})
        message = describe_uninstall_error(error, self.lang)
        if message == error:  # pas un des marqueurs d'erreur propres à FastSweep / not one of FastSweep's own error markers
            message = self.t("uninstall_error").format(error=error)
        title = self.t("restore_title") if error.startswith(RESTORE_POINT_ERROR_PREFIX) else APP_NAME
        MessageBox.critical(self, title, message)

    def after_inventory_refresh(self, app: AppEntry, result: dict) -> None:
        if app.source == "store":
            if result["exit_code"] == 0:
                MessageBox.information(self, APP_NAME, self.t("store_ok"))
            return
        if app.hive is None or registry_key_exists(app.hive, app.subkey):
            MessageBox.information(self, self.t("confirm_title"), self.t("still_installed"))
            return
        if result["exit_code"] in REBOOT_EXIT_CODES:
            MessageBox.information(self, self.t("confirm_title"), self.t("reboot_required").format(code=result["exit_code"]))
        if self.auto_scan_check.isChecked():
            self.scan_leftovers([app], auto=True)
        elif MessageBox.question(self, self.t("scan_title"), self.t("scan_ready")) == MessageBox.StandardButton.Yes:
            self.scan_leftovers([app])

    def offer_leftover_scan(self, apps: list[AppEntry]) -> None:
        """Après une file : une seule analyse pour toutes les applications classiques réellement désinstallées.

        After a queue: a single scan for every desktop app that was really uninstalled.
        """
        gone = [app for app in apps if app.source == "classic" and app.hive is not None
                and not registry_key_exists(app.hive, app.subkey)]
        if not gone:
            return
        if self.auto_scan_check.isChecked():
            self.scan_leftovers(gone, auto=True)
        elif MessageBox.question(self, self.t("scan_title"),
                                  self.t("scan_ready_many").format(count=len(gone))) == MessageBox.StandardButton.Yes:
            self.scan_leftovers(gone)

    def scan_leftovers(self, apps: list[AppEntry] | None = None, auto: bool = False) -> None:
        """Analyse les résidus d'une ou plusieurs applications (par défaut : la ligne sélectionnée).

        Scan the leftovers of one or several apps (by default: the selected row).
        En mode automatique, aucune question n'est posée entre les étapes ; chaque suppression reste à confirmer.
        In automatic mode, no question is asked between steps; every deletion still needs confirming.
        """
        if apps is None:
            apps = [self.selected] if self.selected else []
        apps = [app for app in apps if app.source == "classic"]
        if not apps:
            MessageBox.information(self, APP_NAME, self.t("select"))
            return
        apps = [app for app in apps if app.hive is None or not registry_key_exists(app.hive, app.subkey)]
        if not apps:
            MessageBox.information(self, self.t("scan_title"), self.t("scan_first"))
            return
        scan = LeftoverScan(apps, auto)
        self.status_label.setText(self.t("busy"))
        self.run_background(
            lambda: registry_candidates_for(scan.apps),
            lambda matches: self.show_registry_candidates(scan, matches),
        )

    def show_registry_candidates(self, scan: LeftoverScan, matches: list[RegistryCandidate]) -> None:
        if not matches:
            if not scan.auto:  # en automatique, le bilan vient à la fin / in automatic mode, the summary comes at the end
                MessageBox.information(self, self.t("scan_title"), self.t("scan_none"))
            self.next_file_scan(scan)
            return
        scan.found = True
        dialog = ResidueDialog(self, matches, self.dark, self.lang)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.selected:
            self.next_file_scan(scan)
            return
        prompt = f"{self.t('registry_warning')}\n\n{self.t('delete_selected')} ({len(dialog.selected)})?"
        if not self.confirm_risky(self.t("scan_title"), prompt):
            return
        candidates = list(dialog.selected)
        def clean():
            backup_folder = backup_registry_keys(candidates)
            errors = []
            for candidate in candidates:
                try:
                    delete_registry_tree(candidate.hive, candidate.path)
                except OSError as exc:
                    errors.append(f"{candidate.path}: {exc}")
            return backup_folder, errors, [candidate.path for candidate in candidates]
        self.run_background(
            clean,
            lambda result: self.registry_cleanup_finished(scan, result),
            lambda error: self.registry_cleanup_failed(scan, error),
        )

    def registry_cleanup_finished(self, scan: LeftoverScan, result: tuple[Path, list[str], list[str]]) -> None:
        backup_folder, errors, paths = result
        self.record_history(scan.label, "registry", "partial" if errors else "success", {
            "backup_folder": str(backup_folder), "keys": paths, "errors": errors,
        })
        if errors:
            MessageBox.warning(self, self.t("scan_title"), self.t("delete_error").format(error="\n".join(errors)) + f"\n\n{backup_folder}")
        else:
            MessageBox.information(self, self.t("backup_registry"), self.t("backup_done").format(path=backup_folder))
        self.next_file_scan(scan)

    def registry_cleanup_failed(self, scan: LeftoverScan, error: str) -> None:
        self.record_history(scan.label, "registry", "failed", {"error": error})
        MessageBox.critical(self, self.t("backup_registry"), self.t("backup_failed") + "\n\n" + error)

    def next_file_scan(self, scan: LeftoverScan) -> None:
        if scan.auto or MessageBox.question(self, self.t("file_scan_title"), self.t("file_ask")) == MessageBox.StandardButton.Yes:
            self.run_background(
                lambda: file_candidates_for(scan.apps),
                lambda candidates: self.show_file_candidates(scan, candidates),
            )
        else:
            self.status_label.setText(self.t("status_ready"))

    def show_file_candidates(self, scan: LeftoverScan, candidates: list[FileCandidate]) -> None:
        if not candidates:
            self.record_history(scan.label, "files", "success", {"items": [], "message": "no-candidates"})
            nothing = scan.auto and not scan.found
            MessageBox.information(self, self.t("scan_title" if nothing else "file_scan_title"),
                                    self.t("scan_nothing" if nothing else "file_scan_none"))
            self.status_label.setText(self.t("status_ready"))
            return
        dialog = FileResidueDialog(self, candidates, self.dark, self.lang)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.selected:
            return
        prompt = f"{self.t('file_scan_warning')}\n\n{self.t('file_recycle')} ({len(dialog.selected)})?"
        if not self.confirm_risky(self.t("file_scan_title"), prompt):
            return
        selected = list(dialog.selected)
        def recycle_selected():
            moved, errors = [], []
            for candidate in selected:
                if not leftover_unchanged(candidate.path):
                    errors.append(f"{candidate.path}: {self.t('file_changed')}")
                    continue
                try:
                    recycle_path(candidate.path)
                    moved.append(candidate.path)
                except OSError as exc:
                    reason = self.t("file_not_recyclable") if str(exc) == NOT_RECYCLABLE_ERROR else exc
                    errors.append(f"{candidate.path}: {reason}")
            return moved, errors
        self.run_background(recycle_selected, lambda result: self.file_cleanup_finished(scan, result))

    def file_cleanup_finished(self, scan: LeftoverScan, result: tuple[list[str], list[str]]) -> None:
        moved, errors = result
        self.record_history(scan.label, "files", "partial" if errors else "success", {"moved_to_recycle_bin": moved, "errors": errors})
        if errors:
            MessageBox.warning(self, self.t("file_scan_title"), self.t("file_error").format(error="\n".join(errors)))
        else:
            MessageBox.information(self, self.t("file_scan_title"), self.t("file_done"))

    def user_entry_warning(self, apps: list[AppEntry]) -> str:
        """Avertissement quand FastSweep, en administrateur, va lancer des désinstalleurs déclarés dans HKCU.

        Warning when FastSweep, as administrator, is about to run uninstallers declared in HKCU.
        HKCU s'écrit sans droits : un programme malveillant y déclarerait une fausse « désinstallation » pour
        obtenir les droits administrateur. La commande exacte est montrée pour être reconnue.
        HKCU is writable without rights: a malicious program could declare a fake "uninstall" there to gain
        administrator rights. The exact command is shown so it can be recognized.
        """
        user_apps = [app for app in apps if app.source == "classic" and app.hive_label == "HKCU"]
        if not user_apps or not is_admin():
            return ""
        silent = self.silent_check.isChecked()
        commands = [f"• {app.name} : {(silent and silent_uninstall_command(app)) or app.uninstall or '—'}"
                    for app in user_apps[:12]]
        if len(user_apps) > 12:
            commands.append(f"… (+{len(user_apps) - 12})")
        return self.t("user_entry_warning") + "\n" + "\n".join(commands)

    def confirm_uninstall(self, apps: list[AppEntry], prompt: str) -> bool:
        """Question de confirmation ; avec un désinstalleur HKCU en administrateur, avertissement et « Annuler » par défaut.

        Confirmation question; with an HKCU uninstaller as administrator, a warning and "Cancel" by default.
        """
        warning = self.user_entry_warning(apps)
        if warning:
            return self.confirm_risky(self.t("confirm_title"), f"{warning}\n\n{prompt}")
        return MessageBox.question(self, self.t("confirm_title"), prompt) == MessageBox.StandardButton.Yes

    def confirm_risky(self, title: str, text: str) -> bool:
        """Avertissement Oui / Annuler, Annuler étant le bouton par défaut.

        Warning with Yes / Cancel, Cancel being the default button.
        """
        buttons = MessageBox.StandardButton.Yes | MessageBox.StandardButton.Cancel
        answer = MessageBox.warning(self, title, text, buttons, MessageBox.StandardButton.Cancel)
        return answer == MessageBox.StandardButton.Yes

    def record_history(self, app: str, operation: str, status: str, details: dict) -> None:
        try:
            record_operation(app, operation, status, details)
        except OSError as exc:
            self.status_label.setText(str(exc)[:180])

    def show_history(self) -> None:
        HistoryDialog(self, self.dark, self.lang).exec()

    def restore_backup(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self.t("restore_backup"), str(registry_backup_root()), "Registry backup (*.reg)")
        if not path:
            return
        if not self.confirm_risky(self.t("backup_registry"), self.t("backup_confirm")):
            return
        def restored(result: tuple[bool, str]) -> None:
            ok, detail = result
            if ok:
                MessageBox.information(self, self.t("backup_registry"), self.t("backup_restored"))
            else:
                error = self.t("backup_untrusted") if detail == UNTRUSTED_BACKUP_ERROR else detail
                MessageBox.critical(self, self.t("backup_registry"), self.t("backup_restore_failed").format(error=error))
        self.run_background(lambda: restore_registry_backup(path), restored)

    def elevate_application(self) -> None:
        if self._busy:  # la fenêtre refuserait de se fermer : pas de seconde instance / the window would refuse to close
            MessageBox.information(self, APP_NAME, self.t("wait_to_close"))
            return
        if not self.relaunch(relaunch_as_admin):
            MessageBox.information(self, APP_NAME, self.t("admin"))

    def show_details(self, row: int, column: int) -> None:
        if column == COL_CHECK:  # un double clic sur la case ne fait que cocher / a double click on the box only checks
            return
        item = self.table.item(row, COL_NAME)
        if item:
            app = item.data(Qt.ItemDataRole.UserRole)
            location = app.location or app.install_location or (app.hive_label + "\\" + app.subkey if app.source == "classic" else "—")
            details = [
                app.name,
                f"{self.t('publisher')}: {app.publisher or self.t('publisher_unknown')}",
                f"{self.t('version')}: {app.version or self.t('version_unknown')}",
                f"{self.t('size')}: {self.size_text(app)}",
                f"{self.t('installed_location')}: {location or '—'}",
                f"{self.t('package_id')}: {app.package_full_name or '—'}",
                f"{self.t('uninstall_command')}: {app.uninstall or '—'}",
                f"{self.t('silent_command')}: {silent_uninstall_command(app) or '—'}",
            ]
            box = MessageBox(self)
            box.setWindowTitle(self.t("detail"))
            box.setText("\n\n".join(details))
            box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.setStyleSheet(theme_stylesheet(self.dark))
            box.exec()

    # --- Mises à jour / Updates ---------------------------------------------------------------------

    def refresh_update_button(self) -> None:
        """Une mise à jour disponible allume l'entrée « Réglages » du volet et s'affiche dans sa section.

        An available update lights up the "Settings" sidebar entry and shows in its section.
        """
        info = self.update_info
        compact_tip = self.t("settings") if self.compact else ""
        self.settings_nav.setToolTip(self.t("settings_update_badge").format(version=info.version) if info else compact_tip)
        self.settings_nav.setProperty("highlight", bool(info))
        self.settings_nav.style().unpolish(self.settings_nav)
        self.settings_nav.style().polish(self.settings_nav)
        self.settings_page.refresh_update_status()

    def set_update_info(self, info: updater.UpdateInfo | None) -> None:
        self.update_info = info if info is not None and info.newer else None
        self.refresh_update_button()

    def whats_new_pending(self) -> bool:
        """Premier démarrage de cette version, et l'option « Afficher les nouveautés » active.

        First start of this version, and the "Show what's new" option on.
        """
        return (self.settings.value(SETTING_WHATS_NEW, True, type=bool)
                and self.settings.value(SETTING_WHATS_NEW_SEEN, "") != __version__)

    def startup_update_check(self) -> None:
        """Recherche silencieuse au démarrage : une erreur réseau (hors ligne…) ne dérange jamais l'utilisateur.

        Silent startup lookup: a network error (offline…) never bothers the user.
        Une seule requête sert à la recherche de mise à jour et aux nouveautés : jamais deux fenêtres à la fois.
        A single request serves both the update check and what's new: never two windows at once.
        """
        wanted = self.settings.value(SETTING_AUTO_CHECK, True, type=bool) or self.whats_new_pending()
        if not wanted or self._update_task is not None:
            return
        task = self._update_task = UpdateTask(self)
        task.done.connect(self.startup_update_found)
        task.failed.connect(self.startup_update_failed)
        task.start(lambda progress, stop: updater.check_latest())

    def startup_update_failed(self, _key: str, _detail: str) -> None:
        self._update_task = None

    @staticmethod
    def modal_open() -> bool:
        """Une fenêtre modale (confirmation, file, réglage…) est ouverte : ne rien ouvrir par-dessus.

        A modal window (confirmation, queue, setting…) is open: open nothing on top of it.
        """
        return QApplication.activeModalWidget() is not None

    def startup_update_found(self, info: updater.UpdateInfo) -> None:
        self._update_task = None
        self.set_update_info(info)
        if self.modal_open():
            # L'utilisateur est occupé : l'entrée « Réglages » allumée suffit ; nouveautés et proposition restent dues.
            # The user is busy: the lit "Settings" entry is enough; what's new and the offer stay due.
            return
        if not info.newer:
            # À jour : au premier démarrage de cette version, ses nouveautés (une seule fois).
            # Up to date: on the first start of this version, what's new in it (once).
            same_version = not updater.is_newer(__version__, info.version)
            if self.whats_new_pending() and same_version:
                self.settings.setValue(SETTING_WHATS_NEW_SEEN, __version__)
                self.show_whats_new(info)
            return
        if not self.settings.value(SETTING_AUTO_CHECK, True, type=bool):
            return  # nouveautés seules demandées : pas de proposition de mise à jour / only what's new wanted: no update offer
        if (self.settings.value(SETTING_AUTO_INSTALL, False, type=bool) and info.installable
                and not updater.self_update_problem() and not self._busy):
            self.start_auto_install(info)
        elif self.settings.value(SETTING_DISMISSED, "") != info.version:
            # Proposée une seule fois par version : « Fermer » vaut « plus tard », le bouton du volet reste là.
            # Offered once per version: "Close" means "later", the sidebar button stays.
            self.settings.setValue(SETTING_DISMISSED, info.version)
            self.show_updates()

    def start_auto_install(self, info: updater.UpdateInfo) -> None:
        exe = updater.current_executable()
        if exe is None:
            return
        target = updater.staged_path(exe)
        self.status_label.setText(self.t("update_installing").format(version=info.version))
        self._auto_downloading = True
        task = self._update_task = UpdateTask(self)
        task.done.connect(self.auto_update_downloaded)
        task.failed.connect(self.auto_update_failed)
        task.start(lambda progress, stop: updater.download(info, target, progress, stop))

    def auto_update_downloaded(self, staged) -> None:
        self._update_task, self._auto_downloading = None, False
        self.install_when_idle(staged)

    def install_when_idle(self, staged) -> None:
        """Installe la version téléchargée dès que FastSweep n'a ni tâche en cours ni fenêtre ouverte.

        Installs the downloaded version as soon as FastSweep has no running task and no open window.
        Installer pendant une désinstallation ou sous une fenêtre modale fermerait FastSweep en plein travail.
        Installing during an uninstall or under a modal window would close FastSweep in the middle of work.
        """
        if self._busy or self.modal_open():
            QTimer.singleShot(AUTO_INSTALL_RETRY_MS, lambda: self.install_when_idle(staged))
            return
        self.apply_update(staged)

    def auto_update_failed(self, key: str, detail: str) -> None:
        self._update_task, self._auto_downloading = None, False
        self.status_label.setText(describe_error(STRINGS[self.lang], key, detail)[:180])

    def show_whats_new(self, info: updater.UpdateInfo | None = None) -> None:
        """Fenêtre « Nouveautés » ; ``info`` connu au démarrage, sinon cherché à l'ouverture.

        "What's new" window; ``info`` known at startup, otherwise looked up on opening.
        """
        dialog = WhatsNewDialog(self, self.dark, self.lang, self.settings, info)
        dialog.exec()
        self.settings_page.load()  # option « Afficher les nouveautés » peut-être changée / option maybe changed
        if dialog.info is not None:
            self.set_update_info(dialog.info)
        if dialog.wants_update:
            self.show_updates()

    def show_updates(self) -> None:
        if self._auto_downloading:
            # Un second téléchargement écrirait dans le même fichier temporaire. / A second download would write to the same temporary file.
            version = self.update_info.version if self.update_info else ""
            MessageBox.information(self, APP_NAME, self.t("update_installing").format(version=version))
            return
        dialog = UpdateDialog(self, self.dark, self.lang, self.settings, self.update_info)
        dialog.exec()
        self.settings_page.load()  # options de mise à jour peut-être changées / update options maybe changed
        if dialog.info is not None:
            self.set_update_info(dialog.info)
        if dialog.staged is not None:
            self.apply_update(dialog.staged)

    def apply_update_with_installer(self, staged, info, scope: str) -> None:
        """Copie installée : l'installateur téléchargé fait la mise à jour en silence, dans le même mode (tous les
        utilisateurs ou utilisateur courant), attend que FastSweep se ferme, puis le relance.

        Installed copy: the downloaded installer does the update silently, in the same mode (all users or current
        user), waits for FastSweep to close, then relaunches it.
        """
        version = info.version if info else ""
        try:
            if info is None:
                raise updater.UpdateError("update_err_changed")
            self.relaunch(lambda: updater.run_installer(staged, info, scope))
        except updater.UpdateError as exc:
            self.record_history("FastSweep", "update", "failed", {"from": __version__, "to": version, "error": str(exc)})
            MessageBox.critical(self, APP_NAME, self.t("update_install_error").format(
                error=describe_error(STRINGS[self.lang], exc.key, exc.detail)))
            return
        self.record_history("FastSweep", "update", "success", {"from": __version__, "to": version, "via": "installer"})

    def apply_update(self, staged) -> None:
        """Remplace l'exécutable par la version téléchargée et vérifiée, puis relance FastSweep.

        Replaces the executable with the downloaded, verified version, then restarts FastSweep.
        """
        exe = updater.current_executable()
        if exe is None:
            return
        if self._busy:  # le fichier téléchargé reste, il sera repris à la prochaine mise à jour / the file stays, it is reused at the next update
            MessageBox.information(self, APP_NAME, self.t("update_wait_busy"))
            return
        info = self.update_info
        version = info.version if info else ""
        self.status_label.setText(self.t("update_installing").format(version=version))
        scope = updater.installation(exe)
        if scope:
            self.apply_update_with_installer(staged, info, scope)
            return
        try:
            if info is None:  # rien contre quoi revérifier le fichier / nothing to check the file against
                raise updater.UpdateError("update_err_changed")
            updater.install(staged, exe, info)
        except updater.UpdateError as exc:
            self.record_history("FastSweep", "update", "failed", {"from": __version__, "to": version, "error": str(exc)})
            MessageBox.critical(self, APP_NAME, self.t("update_install_error").format(
                error=describe_error(STRINGS[self.lang], exc.key, exc.detail)))
            return
        self.record_history("FastSweep", "update", "success", {"from": __version__, "to": version})
        try:
            self.relaunch(lambda: updater.restart(exe) or True)
        except OSError as exc:
            MessageBox.warning(self, APP_NAME, self.t("update_restart_error").format(error=exc))
