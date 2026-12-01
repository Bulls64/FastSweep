"""Page « Arrière-plan » (reprise de CloseAllPython) : les processus sans fenêtre qui utilisent le plus de mémoire,
à terminer ou à redémarrer, et l'accès au Gestionnaire des tâches.

"Background" page (taken from CloseAllPython): the windowless processes using the most memory, to end or restart,
and access to the Task Manager.

Les processus de Windows s'affichent sur demande mais n'ont jamais de case : ils ne peuvent être ni terminés ni
redémarrés. / Windows processes are shown on request but never get a box: they can be neither ended nor restarted.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import processes, winproc
from .glyphs import glyph_icon
from .icons import cached_application_icon
from .inventory import format_size
from .open_apps_page import SETTING_CLOSE_CONFIRM, bulleted, close_setting, error_text
from .system import is_windows
from .theme import colors
from .widgets import CheckTable, InfoBar, SortableItem

COL_CHECK, COL_RANK, COL_NAME, COL_MEMORY, COL_SHARE, COL_PID, COL_PATH = range(7)
SETTING_INCLUDE_SYSTEM = "background_include_system"
SHARE_STEPS = 1000  # précision de la barre de mémoire / memory bar precision
RELOAD_DELAY_MS = 800  # laisse les processus relancés apparaître / lets restarted processes show up


class BackgroundPage(QWidget):
    """Contenu de la page ; s'appuie sur la fenêtre principale (``host``) comme les autres pages.

    Page content; relies on the main window (``host``) like the other pages.
    ``host`` fournit t(), dark, lang, settings, run_background(), confirm_risky() et record_history().
    ``host`` provides t(), dark, lang, settings, run_background(), confirm_risky() and record_history().
    """

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.report: processes.BackgroundReport | None = None
        self.error = ""
        self._loaded = False
        self._pending_load = False
        self._busy = False
        self.row_height = 44  # 32 en mode compact / 32 in compact mode
        self.build_ui()

    def t(self, key: str) -> str:
        return self.host.t(key)

    @property
    def include_system(self) -> bool:
        return self.host.settings.value(SETTING_INCLUDE_SYSTEM, False, type=bool)

    @property
    def processes(self) -> list[processes.BackgroundProcess]:
        return list(self.report.top) if self.report and not self.error else []

    def build_ui(self) -> None:
        layout = self.page_layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.include_system_check = QCheckBox()
        self.include_system_check.setChecked(self.include_system)
        self.include_system_check.toggled.connect(self.save_include_system)
        top_row.addWidget(self.include_system_check)
        top_row.addStretch(1)
        self.task_manager_btn = QPushButton()
        self.task_manager_btn.clicked.connect(self.open_task_manager)
        self.task_manager_btn.setEnabled(is_windows())
        self.refresh_btn = QPushButton()
        self.refresh_btn.clicked.connect(self.load)
        top_row.addWidget(self.task_manager_btn)
        top_row.addWidget(self.refresh_btn)
        layout.addLayout(top_row)

        self.hint_bar = InfoBar("", self.host.dark, "info")
        layout.addWidget(self.hint_bar)

        self.card = QFrame()
        self.card.setObjectName("card")
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(4, 0, 4, 4)
        card_layout.setSpacing(0)
        # Clé mémorisée : PID + heure de création, jamais un PID réutilisé. / Stored key: PID + creation time, never a reused PID.
        self.table = CheckTable(7, self.host.dark, key=lambda process: process.key, primary_column=COL_NAME)
        self.table.setObjectName("backgroundTable")
        self.table.setIconSize(QSize(24, 24))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(COL_NAME, 220)
        header.setSectionResizeMode(COL_SHARE, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(COL_SHARE, 120)
        header.setSectionResizeMode(COL_PATH, QHeaderView.ResizeMode.Stretch)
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

        # Résumé sous le tableau, comme le compteur de la page « Applications ouvertes ».
        # Summary under the table, like the counter of the "Open applications" page.
        self.summary_label = QLabel()
        self.summary_label.setObjectName("muted")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self.status_label = QLabel()
        self.status_label.setObjectName("muted")
        action_row.addWidget(self.status_label, 1)
        self.restart_btn = QPushButton()
        self.restart_btn.clicked.connect(self.restart_checked)
        self.end_btn = QPushButton()
        self.end_btn.setObjectName("dangerButton")
        self.end_btn.clicked.connect(self.end_checked)
        action_row.addWidget(self.restart_btn)
        action_row.addWidget(self.end_btn)
        layout.addLayout(action_row)
        self.update_copy()

    # --- Textes et thème / Texts and theme ---------------------------------------------------------

    def update_copy(self) -> None:
        self.include_system_check.setText(self.t("bg_include_system"))
        self.include_system_check.setToolTip(self.t("bg_include_system_tip"))
        self.task_manager_btn.setText(self.t("bg_task_manager"))
        self.task_manager_btn.setToolTip(self.t("bg_task_manager_tip"))
        self.refresh_btn.setText(self.t("refresh"))
        self.restart_btn.setToolTip(self.t("bg_restart_tip"))
        self.end_btn.setToolTip(self.t("bg_end_tip"))
        for widget, key in ((self.task_manager_btn, "bg_task_manager"), (self.refresh_btn, "refresh"),
                            (self.restart_btn, "bg_restart"), (self.end_btn, "bg_end")):
            widget.setAccessibleName(self.t(key))
        self.hint_bar.set_text(self.t("bg_hint"))
        self.table.setHorizontalHeaderLabels(["", "#", self.t("bg_process"), self.t("oa_memory"), self.t("bg_share"), "PID",
                                              self.t("bg_location")])
        self.table.horizontalHeaderItem(COL_CHECK).setToolTip(self.t("check_all"))
        for column in (COL_RANK, COL_MEMORY, COL_PID):
            self.table.horizontalHeaderItem(column).setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table.setAccessibleName(self.t("background"))
        if not self._busy:
            self.status_label.setText(self.t("status_ready"))
        self.populate_table()

    def set_compact(self, compact: bool) -> None:
        """Lignes et icônes resserrées du mode compact de la fenêtre. / Tighter rows and icons of the window's compact mode."""
        self.row_height = 32 if compact else 44
        self.page_layout.setSpacing(8 if compact else 16)
        self.hint_bar.setVisible(not compact)  # comme la phrase d'aide sous le titre / like the help line under the title
        self.table.setIconSize(QSize(16, 16) if compact else QSize(24, 24))
        self.table.set_compact(compact, self.row_height)

    def set_theme(self, dark: bool) -> None:
        c = colors(dark)
        self.refresh_btn.setIcon(glyph_icon("refresh", c["text"]))
        self.task_manager_btn.setIcon(glyph_icon("memory", c["text"]))
        self.restart_btn.setIcon(glyph_icon("undo", c["text"]))
        self.end_btn.setIcon(glyph_icon("close", c["onDanger"]))
        self.hint_bar.set_theme(dark)
        self.table.set_theme(dark)
        self.populate_table()  # couleur des processus de Windows et cadenas / Windows processes' color and lock

    # --- Chargement / Loading ----------------------------------------------------------------------

    def save_include_system(self, checked: bool) -> None:
        self.host.settings.setValue(SETTING_INCLUDE_SYSTEM, checked)
        self.load()

    def load(self) -> None:
        """Relit les processus ; appelé à chaque ouverture de la page (ils changent sans cesse).

        Reads the processes again; called each time the page is opened (they keep changing).
        Les lignes affichées restent jusqu'à l'arrivée des nouvelles. / The rows shown stay until the new ones arrive.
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
        self.status_label.setText(self.t("bg_loading"))
        include_system = self.include_system
        self.host.run_background(lambda: processes.read_background(include_system), self.loaded, self.load_failed)

    def loaded(self, report: processes.BackgroundReport) -> None:
        self._loaded = True
        self.error = ""
        self.report = report
        self.table.checked &= {process.key for process in report.top if not process.protected}  # encore là / still there
        self.populate_table()
        self.status_label.setText(self.t("status_ready"))

    def load_failed(self, error: str) -> None:
        self._loaded = True
        self.report = None
        self.table.checked.clear()
        self.error = self.t("bg_error").format(error=error.strip()[:400])
        self.populate_table()
        self.status_label.setText(self.t("status_ready"))

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.refresh_btn.setEnabled(not busy)
        self.include_system_check.setEnabled(not busy)
        self.update_action_buttons()
        if busy:
            self.status_label.setText(self.t("busy"))
            return
        if self.status_label.text() == self.t("busy"):
            self.status_label.setText(self.t("status_ready"))
        if self._pending_load:
            QTimer.singleShot(0, self.load)

    # --- Tableau / Table ---------------------------------------------------------------------------

    def summary(self) -> str:
        report = self.report
        if self.error:
            return self.error
        if report is None:
            return ""
        if not report.top:
            return self.t("bg_empty")
        top = self.t("bg_top_one" if len(report.top) == 1 else "bg_top_many").format(count=len(report.top))
        count = self.t("bg_count_one" if report.count == 1 else "bg_count_many").format(
            count=report.count, total=format_size(report.total, self.host.lang))
        return f"{top} · {count}"

    def populate_table(self) -> None:
        top = self.processes
        self.summary_label.setText(self.summary())
        c = colors(self.host.dark)
        muted = QColor(c["text2"])
        lock = glyph_icon("lock", c["text2"])
        largest = max((process.memory for process in top), default=0) or 1
        with self.table.rebuilding(len(top)):
            for row, process in enumerate(top):
                name = process.display_name
                accessible = self.t("bg_protected_tip") if process.protected else self.t("check_app").format(name=name)
                check_item = self.table.check_item(process, accessible, checkable=not process.protected)
                if process.protected:
                    check_item.setIcon(lock)
                    check_item.setToolTip(self.t("bg_protected_tip"))
                # « Windows · » devant : reste lisible quand le nom est élidé. / In front: stays readable when elided.
                name_item = table_item(f"{self.t('bg_windows')} · {name}" if process.protected else name)
                name_item.setIcon(cached_application_icon("classic", process.exe_path or "", ""))
                name_item.setToolTip(f"{process.name}\n{self.t('bg_protected_tip')}" if process.protected else process.name)
                path_item = table_item(process.exe_path or "—")
                path_item.setToolTip(process.exe_path or self.t("bg_no_path"))
                items = (check_item, table_item(str(row + 1), right=True), name_item,
                         table_item(format_size(process.memory, self.host.lang), right=True), None,
                         table_item(str(process.pid), right=True), path_item)
                for column, item in enumerate(items):
                    if item is None:
                        continue
                    if column != COL_CHECK and (process.protected or column in (COL_RANK, COL_PATH)):
                        item.setForeground(muted)
                    self.table.setItem(row, column, item)
                self.table.setCellWidget(row, COL_SHARE, share_bar(process.memory, largest))
                self.table.setRowHeight(row, self.row_height)
        self.table.setSortingEnabled(False)  # un classement : l'ordre est la donnée / a ranking: the order is the data
        self.empty_label.setText(self.error or self.t("bg_empty"))
        self.empty_label.setVisible(self._loaded and not top)
        self.table.setVisible(bool(top) or not self._loaded)
        self.update_check_ui()

    def checked_processes(self) -> list[processes.BackgroundProcess]:
        return [process for process in self.processes if process.key in self.table.checked]

    def chosen(self) -> list[processes.BackgroundProcess]:
        """Cases cochées d'abord, sinon les lignes sélectionnées. / Checked boxes first, else the selected rows."""
        return self.checked_processes() or self.table.selected_objects()

    def update_check_ui(self) -> None:
        checked = len(self.checked_processes())
        self.restart_btn.setText(self.t("bg_restart_count").format(count=checked) if checked else self.t("bg_restart"))
        self.end_btn.setText(self.t("bg_end_count").format(count=checked) if checked else self.t("bg_end"))
        self.update_action_buttons()

    def update_action_buttons(self) -> None:
        enabled = not self._busy and bool(self.chosen())
        self.restart_btn.setEnabled(enabled)
        self.end_btn.setEnabled(enabled)

    # --- Actions -----------------------------------------------------------------------------------

    def open_task_manager(self) -> None:
        try:
            winproc.start_task_manager()
        except (AttributeError, OSError) as exc:
            QMessageBox.warning(self, self.t("bg_task_manager"), self.t("bg_task_manager_error").format(error=exc))

    def confirm(self, chosen: list[processes.BackgroundProcess], restart: bool) -> bool:
        if not close_setting(self.host.settings, SETTING_CLOSE_CONFIRM):
            return True
        key = "bg_confirm_restart" if restart else "bg_confirm_end"
        prompt = self.t(key).format(count=len(chosen)) + "\n\n" + bulleted([p.display_name for p in chosen])
        return self.host.confirm_risky(self.t("bg_restart" if restart else "bg_end"),
                                       prompt + "\n\n" + self.t("bg_confirm_warning"))

    def end_checked(self) -> None:
        self.act(restart=False)

    def restart_checked(self) -> None:
        self.act(restart=True)

    def act(self, restart: bool) -> None:
        """Termine ou redémarre les processus cochés (ou sélectionnés), après confirmation.

        Ends or restarts the checked (or selected) processes, after confirmation.
        """
        if self._busy:
            return
        chosen = self.chosen()
        if not chosen:
            QMessageBox.information(self, self.t("background"), self.t("bg_select"))
            return
        if not self.confirm(chosen, restart):
            return
        targets = [process.target() for process in chosen]
        self.status_label.setText(self.t("bg_restarting" if restart else "bg_ending"))
        task = (lambda: processes.restart_processes(targets)) if restart else (lambda: processes.force_processes(targets))
        self.host.run_background(task, lambda results: self.done(results, restart), self.action_failed)

    def done(self, results: list[processes.Result], restart: bool) -> None:
        ok = (processes.RESTARTED,) if restart else (processes.FORCED, processes.CLOSED)
        succeeded = [r for r in results if r.status in ok]
        failed = [r for r in results if r.status not in ok]
        self.table.checked -= {r.target.key for r in succeeded}
        if results:
            status = "success" if not failed else ("partial" if succeeded else "failed")
            self.host.record_history(", ".join(r.target.display_name for r in results)[:200],
                                     "restart_processes" if restart else "end_processes", status,
                                     {"done": [r.target.display_name for r in succeeded],
                                      "failed": [f"{r.target.display_name}: {self.reason(r)}" for r in failed]})
        message = self.t("bg_restarted" if restart else "bg_ended").format(count=len(succeeded))
        self.status_label.setText(message)
        if failed:
            QMessageBox.warning(self, self.t("background"), message + "\n\n" + self.t("bg_failed") + "\n"
                                + bulleted([f"{r.target.display_name} : {self.reason(r)}" for r in failed]))
        QTimer.singleShot(RELOAD_DELAY_MS, self.load)

    def reason(self, result: processes.Result) -> str:
        if result.status == processes.PROTECTED:
            return self.t("bg_protected_tip")
        return error_text(self.t, result.error_key, result.detail)

    def action_failed(self, error: str) -> None:
        self.status_label.setText(error[:180])
        QMessageBox.critical(self, self.t("background"), error)
        self.load()


def share_bar(memory: int, largest: int) -> QWidget:
    """Barre de mémoire relative au plus gros processus, centrée dans sa cellule. / Memory bar relative to the largest process."""
    holder = QWidget()
    holder.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(8, 0, 16, 0)
    bar = QProgressBar()
    bar.setRange(0, SHARE_STEPS)
    bar.setValue(max(1, int(memory / largest * SHARE_STEPS)))
    bar.setTextVisible(False)
    layout.addWidget(bar)
    return holder


def table_item(text: str, right: bool = False) -> SortableItem:
    item = SortableItem(text)
    horizontal = Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft
    item.setTextAlignment(horizontal | Qt.AlignmentFlag.AlignVCenter)
    return item
