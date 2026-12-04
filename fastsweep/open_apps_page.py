"""Page « Applications ouvertes » (reprise de CloseAllPython) : fermer une application, une sélection ou toutes,
et agir sur l'Explorateur.

"Open applications" page (taken from CloseAllPython): close one application, a selection or all of them, and act on
File Explorer.
"""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QPushButton

from . import processes
from .glyphs import glyph_icon
from .icons import cached_application_icon
from .inventory import format_size
from .system import is_windows
from .table_page import RIGHT, TablePage, bulleted
from .theme import colors
from .widgets import CheckTable, InfoBar, MessageBox, SortableItem

# Colonnes du tableau ; la première porte les cases à cocher. / Table columns; the first one holds the checkboxes.
COL_CHECK, COL_NAME, COL_WINDOWS, COL_MEMORY, COL_PID = range(5)

# Réglages (page Réglages) et valeurs par défaut. / Settings (Settings page) and default values.
SETTING_CLOSE_MODE = "close_mode"  # « force » (instantané) ou « graceful » / "force" (instant) or "graceful"
SETTING_CLOSE_TIMEOUT = "close_timeout"  # secondes laissées en fermeture douce / seconds given in graceful mode
SETTING_CLOSE_CONFIRM = "close_confirm"
SETTING_CLOSE_BEFORE_UNINSTALL = "close_before_uninstall"
# Raccourci « Tout fermer » du bureau (Réglages) : FastSweep ferme toutes les applications ouvertes.
# The desktop "Close all" shortcut (Settings): FastSweep closes every open application.
CLOSE_ALL_ARGUMENT = "--close-all"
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


def error_text(t, key: str | None, detail: str = "") -> str:
    """Message lisible pour une clé d'erreur de ``processes``. / Readable message for a ``processes`` error key."""
    if key in ERROR_KEYS:
        return t(ERROR_KEYS[key])
    return detail or key or "—"


class OpenAppsPage(TablePage):
    """Contenu de la page ; socle commun dans ``TablePage``. / Page content; shared base in ``TablePage``."""

    TITLE_KEY, LOADING_KEY, LOAD_ERROR_KEY = "open_apps", "oa_loading", "oa_load_error"
    # Une fermeture lancée par close_targets() est terminée (réussie ou non, survivants traités).
    # A closing started by close_targets() is over (successful or not, survivors handled).
    closing_finished = Signal()

    def __init__(self, host):
        self.apps: list[processes.Target] = []
        self.protected_count = 0
        self.reveal_key: tuple | None = None  # application à sélectionner (palette) / application to select (palette)
        super().__init__(host)

    def build_ui(self) -> None:
        layout = self.new_layout()
        self.explorer_windows_btn = QPushButton()
        self.explorer_windows_btn.clicked.connect(self.close_explorer_windows)
        self.restart_explorer_btn = QPushButton()
        self.restart_explorer_btn.clicked.connect(self.restart_explorer)
        self.refresh_btn = QPushButton()
        self.refresh_btn.clicked.connect(self.load)
        self.add_search_row(layout, self.explorer_windows_btn, self.restart_explorer_btn, self.refresh_btn)

        self.mode_bar = InfoBar("", self.host.dark, "warning")
        layout.addWidget(self.mode_bar)

        # Clé mémorisée : PID + heure de création, jamais un PID réutilisé. / Stored key: PID + creation time, never a reused PID.
        table = CheckTable(5, self.host.dark, key=lambda target: target.key, primary_column=COL_NAME)
        table.setObjectName("openAppsTable")
        header = table.horizontalHeader()
        header.setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(COL_NAME, 260)
        header.setSectionResizeMode(COL_WINDOWS, QHeaderView.ResizeMode.Stretch)
        header.setSortIndicator(COL_NAME, Qt.SortOrder.AscendingOrder)
        table.setSortingEnabled(True)
        self.add_table_card(layout, table)

        footer = QHBoxLayout()
        self.count_label = self.add_muted_label(footer)
        layout.addLayout(footer)

        self.close_all_btn = QPushButton()
        self.close_all_btn.clicked.connect(self.close_all)
        self.close_btn = QPushButton()
        self.close_btn.setObjectName("dangerButton")
        self.close_btn.clicked.connect(self.close_checked)
        self.add_action_row(layout, self.close_all_btn, self.close_btn)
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
        self.set_header_labels(["", self.t("oa_application"), self.t("oa_windows"), self.t("oa_memory"), "PID"],
                               (COL_MEMORY, COL_PID))
        self.table.setAccessibleName(self.t("open_apps"))
        for widget, key in ((self.explorer_windows_btn, "oa_explorer_windows"), (self.restart_explorer_btn, "oa_restart_explorer"),
                            (self.refresh_btn, "refresh"), (self.close_all_btn, "oa_close_all"), (self.close_btn, "oa_close")):
            widget.setAccessibleName(self.t(key))
        self.ready_if_idle()
        if self._loaded:
            self.populate_table()
        else:
            self.update_check_ui()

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

    def reader(self):
        """Relit les fenêtres ouvertes à chaque ouverture de la page (elles changent sans cesse).

        Reads the open windows again each time the page is opened (they keep changing).
        """
        return processes.open_applications

    def reset_data(self) -> None:
        self.apps, self.protected_count = [], 0

    def loaded(self, result: tuple[list[processes.Target], int]) -> None:
        self.apps, self.protected_count = result
        self.table.checked &= {target.key for target in self.apps}  # seules les applications encore ouvertes / still open only
        self.finish_load()
        self.reveal_key = None  # sélectionnée si elle est encore ouverte / selected if still open

    def enable_controls(self, busy: bool) -> None:
        super().enable_controls(busy)
        self.explorer_windows_btn.setEnabled(not busy and is_windows())
        self.restart_explorer_btn.setEnabled(not busy and is_windows())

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
                    item.setTextAlignment(RIGHT)
                for col, item in enumerate((check_item, name_item, windows_item, memory_item, pid_item)):
                    self.table.setItem(row, col, item)
                self.table.setRowHeight(row, self.row_height)
            self.show_empty_state(len(visible), bool(self.apps), "oa_no_match", "oa_empty")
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
            MessageBox.information(self, self.t("open_apps"), self.t("oa_select"))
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
        return MessageBox.question(self, self.t("oa_confirm_title"), prompt) == MessageBox.StandardButton.Yes

    def close_targets(self, targets: list[processes.Target], everything: bool = False) -> bool:
        """Ferme ces applications selon le mode choisi dans les réglages (forcé par défaut : instantané) ; False si
        l'utilisateur a annulé. ``closing_finished`` est émis à la fin.

        Closes these applications according to the mode chosen in the settings (forced by default: instant); False
        when the user cancelled. ``closing_finished`` is emitted at the end.
        """
        if not self.confirm_close(targets, everything):
            return False
        self.status_label.setText(self.t("oa_closing"))
        if self.force_mode:
            self.host.run_background(lambda: processes.force_processes(targets), self.closed, self.action_failed)
        else:
            timeout = close_setting(self.host.settings, SETTING_CLOSE_TIMEOUT)
            self.host.run_background(lambda: processes.close_processes(targets, timeout), self.closed, self.action_failed)
        return True

    def action_failed(self, error: str) -> None:
        super().action_failed(error)
        self.closing_finished.emit()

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
            MessageBox.warning(self, self.t("open_apps"),
                                self.t("oa_closed").format(count=done) + "\n\n" + self.t("oa_failed") + "\n" + details)
        if survivors and self.ask_force(survivors):
            self.host.run_background(lambda: processes.force_processes(survivors), self.closed, self.action_failed)
            return
        self.load()
        self.closing_finished.emit()

    def ask_force(self, survivors: list[processes.Target]) -> bool:
        """Fermeture douce : propose d'arrêter les applications encore ouvertes (elles attendent peut-être une réponse).

        Graceful close: offers to stop the applications still open (they may be waiting for an answer).
        """
        prompt = self.t("oa_still_running").format(count=len(survivors)) + "\n\n" + bulleted([t.display_name for t in survivors])
        return self.host.confirm_risky(self.t("open_apps"), prompt)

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
        if MessageBox.question(self, self.t("oa_restart_explorer"), self.t("oa_restart_confirm")) != MessageBox.StandardButton.Yes:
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
            MessageBox.warning(self, self.t("oa_restart_explorer"), self.t("oa_restart_failed").format(error=error))
        self.load()
