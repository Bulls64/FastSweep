"""Page « Applications ouvertes » (reprise de CloseAllPython) : fermer une application, une sélection ou toutes,
et agir sur l'Explorateur.

"Open applications" page (taken from CloseAllPython): close one application, a selection or all of them, and act on
File Explorer.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, QTimer, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from . import processes
from .glyphs import glyph_icon
from .icons import cached_application_icon
from .inventory import format_size
from .system import is_windows
from .theme import colors
from .widgets import CheckTable, InfoBar, SearchBox, SortableItem

# Colonnes du tableau ; la première porte les cases à cocher. / Table columns; the first one holds the checkboxes.
COL_CHECK, COL_NAME, COL_WINDOWS, COL_MEMORY, COL_PID = range(5)
MAX_LISTED = 12  # applications énumérées dans un message / applications listed in a message

# Réglages (page Réglages) et valeurs par défaut. / Settings (Settings page) and default values.
SETTING_CLOSE_MODE = "close_mode"  # « force » (instantané) ou « graceful » / "force" (instant) or "graceful"
SETTING_CLOSE_TIMEOUT = "close_timeout"  # secondes laissées en fermeture douce / seconds given in graceful mode
SETTING_CLOSE_CONFIRM = "close_confirm"
SETTING_CLOSE_BEFORE_UNINSTALL = "close_before_uninstall"
CLOSE_DEFAULTS = {SETTING_CLOSE_MODE: "force", SETTING_CLOSE_TIMEOUT: processes.DEFAULT_GRACEFUL_TIMEOUT,
                  SETTING_CLOSE_CONFIRM: True, SETTING_CLOSE_BEFORE_UNINSTALL: True}
ERROR_KEYS = {"access_denied": "oa_err_access_denied", "process_changed": "oa_err_process_changed",
              "explorer_not_restarted": "oa_err_explorer_not_restarted",
              "restart_no_path": "bg_err_no_path", "restart_needs_normal_rights": "bg_err_needs_normal_rights"}


def close_setting(settings, key: str):
    default = CLOSE_DEFAULTS[key]
    value = settings.value(key, default, type=type(default))
    if key == SETTING_CLOSE_MODE and value not in ("force", "graceful"):
        return default
    if key == SETTING_CLOSE_TIMEOUT:
        return max(1, min(int(value), 120))
    return value


def bulleted(names: list[str]) -> str:
    lines = [f"• {name}" for name in names[:MAX_LISTED]]
    if len(names) > MAX_LISTED:
        lines.append(f"… (+{len(names) - MAX_LISTED})")
    return "\n".join(lines)


def error_text(t, key: str | None, detail: str = "") -> str:
    """Message lisible pour une clé d'erreur de ``processes``. / Readable message for a ``processes`` error key."""
    if key in ERROR_KEYS:
        return t(ERROR_KEYS[key])
    return detail or key or "—"


class OpenAppsPage(QWidget):
    """Contenu de la page ; s'appuie sur la fenêtre principale (``host``), comme la page des points de restauration.

    Page content; relies on the main window (``host``), like the restore points page.
    ``host`` fournit t(), dark, lang, settings, run_background(), confirm_risky() et record_history().
    ``host`` provides t(), dark, lang, settings, run_background(), confirm_risky() and record_history().
    """

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.apps: list[processes.Target] = []
        self.protected_count = 0
        self._loaded = False
        self._pending_load = False
        self._busy = False
        self.error = ""
        self.row_height = 44  # 32 en mode compact / 32 in compact mode
        self.reveal_key: tuple | None = None  # application à sélectionner (palette) / application to select (palette)
        self.build_ui()

    def t(self, key: str) -> str:
        return self.host.t(key)

    def build_ui(self) -> None:
        layout = self.page_layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self.search = SearchBox()
        self.search.search_changed.connect(self.populate_table)
        search_row.addWidget(self.search, 1)
        self.explorer_windows_btn = QPushButton()
        self.explorer_windows_btn.clicked.connect(self.close_explorer_windows)
        self.restart_explorer_btn = QPushButton()
        self.restart_explorer_btn.clicked.connect(self.restart_explorer)
        self.refresh_btn = QPushButton()
        self.refresh_btn.clicked.connect(self.load)
        for button in (self.explorer_windows_btn, self.restart_explorer_btn, self.refresh_btn):
            search_row.addWidget(button)
        layout.addLayout(search_row)

        self.mode_bar = InfoBar("", self.host.dark, "warning")
        layout.addWidget(self.mode_bar)

        self.card = QFrame()
        self.card.setObjectName("card")
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(4, 0, 4, 4)
        card_layout.setSpacing(0)
        # Clé mémorisée : PID + heure de création, jamais un PID réutilisé. / Stored key: PID + creation time, never a reused PID.
        self.table = CheckTable(5, self.host.dark, key=lambda target: target.key, primary_column=COL_NAME)
        self.table.setObjectName("openAppsTable")
        self.table.setIconSize(QSize(24, 24))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(COL_NAME, 260)
        header.setSectionResizeMode(COL_WINDOWS, QHeaderView.ResizeMode.Stretch)
        header.setSortIndicator(COL_NAME, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        self.table.checks_changed.connect(self.update_check_ui)
        self.table.itemSelectionChanged.connect(self.update_action_buttons)
        card_layout.addWidget(self.table, 1)
        self.empty_label = QLabel()
        self.empty_label.setObjectName("emptyState")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.empty_label.hide()
        card_layout.addWidget(self.empty_label, 1)
        layout.addWidget(self.card, 1)

        footer = QHBoxLayout()
        self.count_label = QLabel()
        self.count_label.setObjectName("muted")
        self.count_label.setWordWrap(True)
        footer.addWidget(self.count_label, 1)
        layout.addLayout(footer)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self.status_label = QLabel()
        self.status_label.setObjectName("muted")
        action_row.addWidget(self.status_label)
        action_row.addStretch(1)
        self.close_all_btn = QPushButton()
        self.close_all_btn.clicked.connect(self.close_all)
        self.close_btn = QPushButton()
        self.close_btn.setObjectName("dangerButton")
        self.close_btn.clicked.connect(self.close_checked)
        action_row.addWidget(self.close_all_btn)
        action_row.addWidget(self.close_btn)
        layout.addLayout(action_row)
        self.update_copy()

    # --- Textes et thème / Texts and theme ---------------------------------------------------------

    @property
    def force_mode(self) -> bool:
        return close_setting(self.host.settings, SETTING_CLOSE_MODE) == "force"

    def update_copy(self) -> None:
        self.search.setPlaceholderText(self.t("oa_search"))
        self.search.setAccessibleName(self.t("oa_search"))
        self.explorer_windows_btn.setText(self.t("oa_explorer_windows"))
        self.explorer_windows_btn.setToolTip(self.t("oa_explorer_windows_tip"))
        self.restart_explorer_btn.setText(self.t("oa_restart_explorer"))
        self.restart_explorer_btn.setToolTip(self.t("oa_restart_explorer_tip"))
        self.refresh_btn.setText(self.t("refresh"))
        self.close_all_btn.setText(self.t("oa_close_all"))
        self.close_all_btn.setToolTip(self.t("oa_close_all_tip"))
        self.mode_bar.set_text(self.t("oa_force_warning" if self.force_mode else "oa_graceful_info"))
        self.table.setHorizontalHeaderLabels(["", self.t("oa_application"), self.t("oa_windows"), self.t("oa_memory"), "PID"])
        self.table.horizontalHeaderItem(COL_CHECK).setToolTip(self.t("check_all"))
        for column in (COL_MEMORY, COL_PID):
            self.table.horizontalHeaderItem(column).setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table.setAccessibleName(self.t("open_apps"))
        for widget, key in ((self.explorer_windows_btn, "oa_explorer_windows"), (self.restart_explorer_btn, "oa_restart_explorer"),
                            (self.refresh_btn, "refresh"), (self.close_all_btn, "oa_close_all"), (self.close_btn, "oa_close")):
            widget.setAccessibleName(self.t(key))
        if not self._busy:
            self.status_label.setText(self.t("status_ready"))
        if self._loaded:
            self.populate_table()
        else:
            self.update_check_ui()

    def set_compact(self, compact: bool) -> None:
        """Lignes et icônes resserrées du mode compact de la fenêtre. / Tighter rows and icons of the window's compact mode."""
        self.row_height = 32 if compact else 44
        self.page_layout.setSpacing(8 if compact else 16)
        self.table.setIconSize(QSize(16, 16) if compact else QSize(24, 24))
        self.table.set_compact(compact, self.row_height)

    def set_theme(self, dark: bool) -> None:
        c = colors(dark)
        self.refresh_btn.setIcon(glyph_icon("refresh", c["text"]))
        self.explorer_windows_btn.setIcon(glyph_icon("folder", c["text"]))
        self.restart_explorer_btn.setIcon(glyph_icon("undo", c["text"]))
        self.close_all_btn.setIcon(glyph_icon("window", c["text"]))
        self.close_btn.setIcon(glyph_icon("close", c["onDanger"]))
        self.search.set_theme(dark)
        self.mode_bar.set_theme(dark)
        self.table.set_theme(dark)

    # --- Chargement / Loading ----------------------------------------------------------------------

    def load(self) -> None:
        """Relit les fenêtres ouvertes ; appelé à chaque ouverture de la page (elles changent sans cesse).

        Reads the open windows again; called each time the page is opened (they keep changing).
        """
        if not is_windows():
            self._loaded = True
            self.error = self.t("unavailable")
            self.populate_table()
            return
        if self._busy:
            self._pending_load = True
            return
        self._pending_load = False
        self.status_label.setText(self.t("oa_loading"))
        self.host.run_background(processes.open_applications, self.loaded, self.load_failed)

    def loaded(self, result: tuple[list[processes.Target], int]) -> None:
        self._loaded = True
        self.error = ""
        self.apps, self.protected_count = result
        self.table.checked &= {target.key for target in self.apps}  # seules les applications encore ouvertes / still open only
        self.populate_table()
        self.reveal_key = None  # sélectionnée si elle est encore ouverte / selected if still open
        self.status_label.setText(self.t("status_ready"))

    def load_failed(self, error: str) -> None:
        self._loaded = True
        self.apps, self.protected_count = [], 0
        self.table.checked.clear()
        self.error = self.t("oa_load_error").format(error=error.strip()[:400])
        self.populate_table()
        self.status_label.setText(self.t("status_ready"))

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.refresh_btn.setEnabled(not busy)
        self.explorer_windows_btn.setEnabled(not busy and is_windows())
        self.restart_explorer_btn.setEnabled(not busy and is_windows())
        self.update_action_buttons()
        if busy:
            self.status_label.setText(self.t("busy"))
            return
        if self.status_label.text() == self.t("busy"):
            self.status_label.setText(self.t("status_ready"))
        if self._pending_load:
            QTimer.singleShot(0, self.load)

    # --- Tableau / Table ---------------------------------------------------------------------------

    def visible_apps(self) -> list[processes.Target]:
        query = self.search.text().casefold().strip()
        if not query:
            return list(self.apps)
        return [target for target in self.apps
                if any(query in value.casefold() for value in
                       (target.display_name, target.app_name, str(target.pid), *target.titles))]

    def populate_table(self) -> None:
        visible = self.visible_apps()
        with self.table.rebuilding(len(visible)):
            for row, target in enumerate(visible):
                check_item = self.table.check_item(target, self.t("check_app").format(name=target.display_name))
                name_item = SortableItem(target.display_name)
                name_item.setData(Qt.ItemDataRole.UserRole, target)
                name_item.setIcon(cached_application_icon("classic", target.exe_path or "", ""))
                name_item.setToolTip(target.exe_path or target.display_name)
                windows_item = SortableItem(" · ".join(target.titles))
                windows_item.setToolTip("\n".join(target.titles))
                windows_item.setData(Qt.ItemDataRole.UserRole + 1, (target.titles[0] if target.titles else "").casefold())
                memory_item = SortableItem(format_size(target.memory) if target.memory else "—")
                memory_item.setData(Qt.ItemDataRole.UserRole + 1, target.memory or 0)
                pid_item = SortableItem(str(target.pid))
                pid_item.setData(Qt.ItemDataRole.UserRole + 1, target.pid)
                for item in (memory_item, pid_item):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                for col, item in enumerate((check_item, name_item, windows_item, memory_item, pid_item)):
                    self.table.setItem(row, col, item)
                self.table.setRowHeight(row, self.row_height)
            if self.error:
                self.empty_label.setText(self.error)
            else:
                self.empty_label.setText(self.t("oa_no_match") if self.apps else self.t("oa_empty"))
            self.empty_label.setVisible(not visible and self._loaded)
        if self.reveal_key is not None:
            row = next((row for row, target in enumerate(visible) if target.key == self.reveal_key), None)
            if row is not None:
                self.reveal_key = None
                self.table.selectRow(row)
                self.table.scrollToItem(self.table.item(row, COL_NAME))

    def checked_apps(self) -> list[processes.Target]:
        """Applications cochées, y compris celles masquées par la recherche. / Checked apps, including those hidden by the search."""
        return [target for target in self.apps if target.key in self.table.checked]

    def update_check_ui(self) -> None:
        visible, checked = self.table.rowCount(), len(self.checked_apps())
        text = self.t("oa_count_checked").format(count=visible, checked=checked) if checked \
            else self.t("oa_count").format(count=visible)
        if self.protected_count:
            text += " · " + self.t("oa_protected_count").format(count=self.protected_count)
        self.count_label.setText(text)
        self.close_btn.setText(self.t("oa_close_count").format(count=checked) if checked else self.t("oa_close"))
        self.update_action_buttons()

    def update_action_buttons(self) -> None:
        targets = self.checked_apps() or self.table.selected_objects()
        self.close_btn.setEnabled(not self._busy and bool(targets))
        self.close_all_btn.setEnabled(not self._busy and bool(self.apps))

    # --- Fermeture / Closing -----------------------------------------------------------------------

    def close_checked(self) -> None:
        if self._busy:
            return
        targets = self.checked_apps() or self.table.selected_objects()  # les cases cochées d'abord / checked boxes first
        if not targets:
            QMessageBox.information(self, self.t("open_apps"), self.t("oa_select"))
            return
        self.close_targets(targets)

    def close_all(self) -> None:
        if self._busy or not self.apps:
            return
        self.close_targets(list(self.apps), everything=True)

    def confirm_close(self, targets: list[processes.Target], everything: bool = False) -> bool:
        if not close_setting(self.host.settings, SETTING_CLOSE_CONFIRM):
            return True
        key = "oa_confirm_all" if everything else "oa_confirm"
        prompt = self.t(key).format(count=len(targets)) + "\n\n" + bulleted([t.display_name for t in targets])
        if self.force_mode:
            return self.host.confirm_risky(self.t("oa_confirm_title"), prompt + "\n\n" + self.t("oa_confirm_force"))
        return QMessageBox.question(self, self.t("oa_confirm_title"), prompt) == QMessageBox.StandardButton.Yes

    def close_targets(self, targets: list[processes.Target], everything: bool = False) -> None:
        """Ferme ces applications selon le mode choisi dans les réglages (forcé par défaut : instantané).

        Closes these applications according to the mode chosen in the settings (forced by default: instant).
        """
        if not self.confirm_close(targets, everything):
            return
        self.status_label.setText(self.t("oa_closing"))
        if self.force_mode:
            self.host.run_background(lambda: processes.force_processes(targets), self.closed, self.action_failed)
        else:
            timeout = close_setting(self.host.settings, SETTING_CLOSE_TIMEOUT)
            self.host.run_background(lambda: processes.close_processes(targets, timeout), self.closed, self.action_failed)

    def closed(self, results: list[processes.Result]) -> None:
        counts = processes.summarize(results)
        done = counts[processes.CLOSED] + counts[processes.FORCED]
        failed = [r for r in results if r.status == processes.FAILED]
        survivors = [r.target for r in results if r.status == processes.STILL_RUNNING]
        self.table.checked -= {r.target.key for r in results if r.status in (processes.CLOSED, processes.FORCED)}
        names = [r.target.display_name for r in results if r.status in (processes.CLOSED, processes.FORCED)]
        if results:
            status = "success" if not failed and not survivors else ("partial" if done else "failed")
            self.host.record_history(", ".join(r.target.display_name for r in results)[:200], "close_apps", status,
                                     {"closed": names, "failed": [f"{r.target.display_name}: {error_text(self.t, r.error_key, r.detail)}"
                                                                  for r in failed],
                                      "still_running": [t.display_name for t in survivors],
                                      "mode": "force" if self.force_mode else "graceful"})
        self.status_label.setText(self.t("oa_closed").format(count=done))
        if failed:
            details = bulleted([f"{r.target.display_name} : {error_text(self.t, r.error_key, r.detail)}" for r in failed])
            QMessageBox.warning(self, self.t("open_apps"),
                                self.t("oa_closed").format(count=done) + "\n\n" + self.t("oa_failed") + "\n" + details)
        if survivors and self.ask_force(survivors):
            self.host.run_background(lambda: processes.force_processes(survivors), self.closed, self.action_failed)
            return
        self.load()

    def ask_force(self, survivors: list[processes.Target]) -> bool:
        """Fermeture douce : propose d'arrêter les applications encore ouvertes (elles attendent peut-être une réponse).

        Graceful close: offers to stop the applications still open (they may be waiting for an answer).
        """
        prompt = self.t("oa_still_running").format(count=len(survivors)) + "\n\n" + bulleted([t.display_name for t in survivors])
        return self.host.confirm_risky(self.t("open_apps"), prompt)

    def action_failed(self, error: str) -> None:
        self.status_label.setText(error[:180])
        QMessageBox.critical(self, self.t("open_apps"), error)
        self.load()

    # --- Explorateur / File Explorer -----------------------------------------------------------------

    def close_explorer_windows(self) -> None:
        if self._busy or not is_windows():
            return
        self.host.run_background(processes.close_explorer_windows, self.explorer_windows_closed, self.action_failed)

    def explorer_windows_closed(self, count: int) -> None:
        self.status_label.setText(self.t("oa_explorer_closed").format(count=count) if count else self.t("oa_explorer_none"))
        QTimer.singleShot(500, self.load)  # laisse les fenêtres se fermer / lets the windows close

    def restart_explorer(self) -> None:
        if self._busy or not is_windows():
            return
        if QMessageBox.question(self, self.t("oa_restart_explorer"), self.t("oa_restart_confirm")) != QMessageBox.StandardButton.Yes:
            return
        self.status_label.setText(self.t("oa_restarting"))

        def restart():
            try:
                return processes.restart_explorer(), ""
            except processes.ProcessError as error:
                return "", error_text(self.t, error.key, error.detail)

        self.host.run_background(restart, self.explorer_restarted, self.action_failed)

    def explorer_restarted(self, result: tuple[str, str]) -> None:
        outcome, error = result
        if outcome:
            self.status_label.setText(self.t("oa_restarted"))
        else:
            self.status_label.setText(self.t("status_ready"))
            QMessageBox.warning(self, self.t("oa_restart_explorer"), self.t("oa_restart_failed").format(error=error))
        self.load()
