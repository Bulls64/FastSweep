"""Page « Fichiers temporaires » : place récupérable par emplacement, puis nettoyage des emplacements cochés.

"Temporary files" page: space to free per location, then cleanup of the checked locations.
"""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QHeaderView, QPushButton

from . import temp_files
from .glyphs import glyph_icon
from .inventory import format_size
from .system import is_windows
from .table_page import RIGHT, TablePage, bulleted
from .theme import colors
from .widgets import CheckTable, InfoBar, MessageBox, SortableItem

COL_CHECK, COL_NAME, COL_FILES, COL_SIZE, COL_PATH = range(5)
SETTING_SKIP_RECENT = "temp_skip_recent"
RELOAD_DELAY_MS = 300
REFUSAL_KEYS = {temp_files.MISSING: "tmp_missing", temp_files.LINK: "tmp_link", temp_files.UNEXPECTED: "tmp_unexpected",
                temp_files.DENIED: "tmp_denied"}


def table_item(text: str, right: bool = False) -> SortableItem:
    item = SortableItem(text)
    item.setTextAlignment(RIGHT if right else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    return item


class TempFilesPage(TablePage):
    """Contenu de la page ; socle commun dans ``TablePage``. / Page content; shared base in ``TablePage``."""

    TITLE_KEY, LOADING_KEY, LOAD_ERROR_KEY = "temp_files", "tmp_scanning", "tmp_error"
    ICON_SIZE = 16

    def __init__(self, host):
        self.locations = temp_files.locations()
        self.reports: dict[str, temp_files.Report] = {}
        self._defaults_checked = False  # cases cochées d'office à la première analyse / default boxes on the first scan
        super().__init__(host)

    @property
    def skip_recent(self) -> bool:
        return self.host.settings.value(SETTING_SKIP_RECENT, True, type=bool)

    def build_ui(self) -> None:
        layout = self.new_layout()
        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.skip_recent_check = QCheckBox()
        self.skip_recent_check.setChecked(self.skip_recent)
        self.skip_recent_check.toggled.connect(self.save_skip_recent)
        top_row.addWidget(self.skip_recent_check)
        top_row.addStretch(1)
        self.refresh_btn = QPushButton()
        self.refresh_btn.clicked.connect(self.load)
        top_row.addWidget(self.refresh_btn)
        layout.addLayout(top_row)

        self.hint_bar = InfoBar("", self.host.dark, "info")
        layout.addWidget(self.hint_bar)

        table = CheckTable(5, self.host.dark, key=lambda location: location.key, primary_column=COL_NAME)
        table.setObjectName("tempTable")
        header = table.horizontalHeader()
        header.setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(COL_NAME, 290)
        header.setSectionResizeMode(COL_PATH, QHeaderView.ResizeMode.Stretch)
        self.add_table_card(layout, table)

        footer = QHBoxLayout()
        self.summary_label = self.add_muted_label(footer)
        layout.addLayout(footer)

        self.clean_btn = QPushButton()
        self.clean_btn.setObjectName("dangerButton")
        self.clean_btn.clicked.connect(self.clean_checked)
        self.add_action_row(layout, self.clean_btn)
        self.update_copy()

    # --- Textes et thème / Texts and theme ---------------------------------------------------------

    def update_copy(self) -> None:
        self.skip_recent_check.setText(self.t("tmp_skip_recent"))
        self.skip_recent_check.setToolTip(self.t("tmp_skip_recent_tip"))
        self.refresh_btn.setText(self.t("tmp_scan"))
        self.refresh_btn.setAccessibleName(self.t("tmp_scan"))
        self.clean_btn.setToolTip(self.t("tmp_clean_tip"))
        self.hint_bar.set_text(self.t("tmp_hint"))
        self.set_header_labels(["", self.t("tmp_location"), self.t("tmp_files"), self.t("tmp_size"), self.t("tmp_path")],
                               (COL_FILES, COL_SIZE))
        self.table.setAccessibleName(self.t("temp_files"))
        self.ready_if_idle()
        self.populate_table()

    def set_compact(self, compact: bool) -> None:
        super().set_compact(compact)
        self.hint_bar.setVisible(not compact)

    def set_theme(self, dark: bool) -> None:
        c = colors(dark)
        self.refresh_btn.setIcon(glyph_icon("refresh", c["text"]))
        self.clean_btn.setIcon(glyph_icon("sweep", c["onDanger"]))
        self.hint_bar.set_theme(dark)
        self.table.set_theme(dark)
        self.populate_table()

    def save_skip_recent(self, checked: bool) -> None:
        self.host.settings.setValue(SETTING_SKIP_RECENT, checked)
        self.load()  # la place récupérable change / the space to free changes

    # --- Chargement / Loading ----------------------------------------------------------------------

    def reader(self):
        skip_recent = self.skip_recent
        return lambda: temp_files.scan_all(skip_recent)

    def reset_data(self) -> None:
        self.reports = {}

    def loaded(self, reports: list[temp_files.Report]) -> None:
        self.reports = {report.key: report for report in reports}
        if not self._defaults_checked:
            self._defaults_checked = True
            self.table.checked |= {location.key for location in self.locations if location.default and self.usable(location)}
        self.table.checked &= {location.key for location in self.locations if self.usable(location)}
        self.finish_load()

    def usable(self, location: temp_files.Location) -> bool:
        report = self.reports.get(location.key)
        return temp_files.location_available(location) and report is not None and not report.refused

    def enable_controls(self, busy: bool) -> None:
        super().enable_controls(busy)
        self.skip_recent_check.setEnabled(not busy)

    # --- Tableau / Table ---------------------------------------------------------------------------

    def state_text(self, location: temp_files.Location) -> str:
        """Pourquoi un emplacement ne peut pas être nettoyé, ou chaîne vide. / Why a location cannot be cleaned, or empty."""
        if not temp_files.location_available(location):
            return self.t("tmp_admin")
        report = self.reports.get(location.key)
        if report is None:
            return ""
        return self.t(REFUSAL_KEYS[report.refused]) if report.refused else ""

    def populate_table(self) -> None:
        c = colors(self.host.dark)
        muted = QColor(c["text2"])
        lock = glyph_icon("lock", c["text2"])
        shown = self.locations if self._loaded else []
        with self.table.rebuilding(len(shown)):
            for row, location in enumerate(shown):
                name = self.t(f"tmp_{location.key}")
                report = self.reports.get(location.key)
                state = self.state_text(location)
                usable = self.usable(location)
                check_item = self.table.check_item(location, self.t("check_app").format(name=name), checkable=usable)
                if not temp_files.location_available(location):
                    check_item.setIcon(lock)
                    check_item.setToolTip(self.t("tmp_admin_tip"))
                name_item = table_item(name)
                name_item.setToolTip(self.t(f"tmp_{location.key}_tip"))
                if report is not None and not state:
                    files_item = table_item(str(report.files), right=True)
                    size_item = table_item(format_size(report.size, self.host.lang), right=True)
                    kept = []
                    if report.recent:
                        kept.append(self.t("tmp_kept_recent").format(count=report.recent))
                    if report.in_use:
                        kept.append(self.t("tmp_kept_in_use").format(count=report.in_use))
                    if kept:
                        files_item.setToolTip("\n".join(kept))
                else:
                    files_item = table_item("—", right=True)
                    size_item = table_item(state or "—", right=True)
                    size_item.setToolTip(state)
                roots = (report.roots if report is not None and report.roots else list(location.roots))
                path_text = self.t("tmp_all_drives") if location.key == temp_files.RECYCLE_BIN else "; ".join(roots)
                path_item = table_item(path_text or "—")
                path_item.setToolTip("\n".join(roots) or path_text)
                for column, item in enumerate((check_item, name_item, files_item, size_item, path_item)):
                    if column != COL_CHECK and (not usable or column == COL_PATH):
                        item.setForeground(muted)
                    self.table.setItem(row, column, item)
                self.table.setRowHeight(row, self.row_height)
        self.table.setSortingEnabled(False)  # ordre fixe des emplacements / fixed order of the locations
        self.empty_label.setText(self.error or self.t("tmp_scanning"))
        self.empty_label.setVisible(not shown or bool(self.error))
        self.table.setVisible(bool(shown) and not self.error)
        self.summary_label.setText(self.summary())
        self.update_check_ui()

    def summary(self) -> str:
        if self.error or not self._loaded:
            return self.error
        chosen = self.checked_locations()
        size = sum(self.reports[location.key].size for location in chosen)
        total = sum(self.reports[location.key].size for location in self.locations if self.usable(location))
        return self.t("tmp_summary").format(chosen=format_size(size, self.host.lang), total=format_size(total, self.host.lang))

    def checked_locations(self) -> list[temp_files.Location]:
        return [location for location in self.locations if location.key in self.table.checked and self.usable(location)]

    def update_check_ui(self) -> None:
        chosen = self.checked_locations()
        size = sum(self.reports[location.key].size for location in chosen)
        self.clean_btn.setText(self.t("tmp_clean_size").format(size=format_size(size, self.host.lang)) if chosen
                               else self.t("tmp_clean"))
        if self._loaded and not self.error:
            self.summary_label.setText(self.summary())
        self.update_action_buttons()

    def update_action_buttons(self) -> None:
        self.clean_btn.setEnabled(not self._busy and bool(self.checked_locations()) and is_windows())

    # --- Nettoyage / Cleanup -----------------------------------------------------------------------

    def clean_checked(self) -> None:
        """Supprime le contenu des emplacements cochés, après confirmation (Suppr fait de même).

        Deletes the content of the checked locations, after confirmation (Del does the same).
        """
        if self._busy:
            return
        chosen = self.checked_locations()
        if not chosen:
            MessageBox.information(self, self.t("temp_files"), self.t("tmp_select"))
            return
        lines = [f"{self.t(f'tmp_{location.key}')} — {format_size(self.reports[location.key].size, self.host.lang)}"
                 for location in chosen]
        question = self.t("tmp_confirm").format(items=bulleted(lines))
        if MessageBox.question(self, self.t("temp_files"), question,
                               MessageBox.StandardButton.Yes | MessageBox.StandardButton.No,
                               MessageBox.StandardButton.No) != MessageBox.StandardButton.Yes:
            return
        keys, skip_recent = [location.key for location in chosen], self.skip_recent
        self.status_label.setText(self.t("tmp_cleaning"))
        self.host.run_background(lambda: temp_files.clean(keys, skip_recent), self.cleaned, self.action_failed)

    def cleaned(self, reports: list[temp_files.Report]) -> None:
        freed = sum(report.size for report in reports)
        files = sum(report.files for report in reports)
        kept = sum(report.in_use for report in reports)
        refused = [report for report in reports if report.refused]
        status = "success" if not kept and not refused else ("partial" if files else "failed")
        names = [self.t(f"tmp_{report.key}") for report in reports]
        self.host.record_history(", ".join(names)[:200], "clean_temp", status,
                                 {"freed": freed, "files": files, "kept_in_use": kept,
                                  "refused": [f"{self.t(f'tmp_{r.key}')}: {self.t(REFUSAL_KEYS[r.refused])}" for r in refused]})
        message = self.t("tmp_cleaned").format(size=format_size(freed, self.host.lang), count=files)
        self.status_label.setText(message)
        if kept or refused:
            details = []
            if kept:
                details.append(self.t("tmp_kept_in_use_total").format(count=kept))
            details += [f"{self.t(f'tmp_{r.key}')} : {self.t(REFUSAL_KEYS[r.refused])}" for r in refused]
            MessageBox.information(self, self.t("temp_files"), message + "\n\n" + "\n".join(details))
        QTimer.singleShot(RELOAD_DELAY_MS, self.load)
