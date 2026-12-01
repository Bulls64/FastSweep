"""Page « Arrière-plan » (reprise de CloseAllPython) : les processus sans fenêtre qui utilisent le plus de mémoire.

"Background" page (taken from CloseAllPython): the windowless processes using the most memory.

Page de consultation, comme dans CloseAllPython : rien n'est fermé depuis elle.
A page to look at, as in CloseAllPython: nothing is closed from it.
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
    QProgressBar,
    QPushButton,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import processes
from .glyphs import glyph_icon
from .icons import cached_application_icon
from .inventory import format_size
from .system import is_windows
from .theme import colors
from .widgets import FluentTable, InfoBar

COL_RANK, COL_NAME, COL_MEMORY, COL_SHARE, COL_PID, COL_PATH = range(6)
SETTING_INCLUDE_SYSTEM = "background_include_system"
SHARE_STEPS = 1000  # précision de la barre de mémoire / memory bar precision


class BackgroundPage(QWidget):
    """Contenu de la page ; s'appuie sur la fenêtre principale (``host``) comme les autres pages.

    Page content; relies on the main window (``host``) like the other pages.
    ``host`` fournit t(), dark, lang, settings et run_background(). / ``host`` provides t(), dark, lang, settings and run_background().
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

    def build_ui(self) -> None:
        layout = self.page_layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        top_row = QHBoxLayout()
        top_row.setSpacing(12)
        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        top_row.addWidget(self.summary_label, 1)
        self.include_system_check = QCheckBox()
        self.include_system_check.setChecked(self.include_system)
        self.include_system_check.toggled.connect(self.save_include_system)
        top_row.addWidget(self.include_system_check)
        self.refresh_btn = QPushButton()
        self.refresh_btn.clicked.connect(self.load)
        top_row.addWidget(self.refresh_btn)
        layout.addLayout(top_row)

        self.hint_bar = InfoBar("", self.host.dark, "info")
        layout.addWidget(self.hint_bar)

        self.card = QFrame()
        self.card.setObjectName("card")
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(4, 0, 4, 4)
        card_layout.setSpacing(0)
        self.table = FluentTable(6, self.host.dark, primary_column=COL_NAME)
        self.table.setObjectName("backgroundTable")
        self.table.setIconSize(QSize(24, 24))
        self.table.setSelectionMode(FluentTable.SelectionMode.SingleSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(COL_NAME, 220)
        header.setSectionResizeMode(COL_SHARE, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(COL_SHARE, 120)
        header.setSectionResizeMode(COL_PATH, QHeaderView.ResizeMode.Stretch)
        card_layout.addWidget(self.table, 1)
        self.empty_label = QLabel()
        self.empty_label.setObjectName("emptyState")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.empty_label.hide()
        card_layout.addWidget(self.empty_label, 1)
        layout.addWidget(self.card, 1)

        self.status_label = QLabel()
        self.status_label.setObjectName("muted")
        layout.addWidget(self.status_label)
        self.update_copy()

    # --- Textes et thème / Texts and theme ---------------------------------------------------------

    def update_copy(self) -> None:
        self.include_system_check.setText(self.t("bg_include_system"))
        self.include_system_check.setToolTip(self.t("bg_include_system_tip"))
        self.refresh_btn.setText(self.t("refresh"))
        self.refresh_btn.setAccessibleName(self.t("refresh"))
        self.hint_bar.set_text(self.t("bg_hint"))
        self.table.setHorizontalHeaderLabels(["#", self.t("bg_process"), self.t("oa_memory"), self.t("bg_share"), "PID",
                                              self.t("bg_location")])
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
        self.refresh_btn.setIcon(glyph_icon("refresh", colors(dark)["text"]))
        self.hint_bar.set_theme(dark)
        self.table.set_theme(dark)
        self.populate_table()  # couleur des processus de Windows / color of the Windows processes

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
        self.populate_table()
        self.status_label.setText(self.t("status_ready"))

    def load_failed(self, error: str) -> None:
        self._loaded = True
        self.report = None
        self.error = self.t("bg_error").format(error=error.strip()[:400])
        self.populate_table()
        self.status_label.setText(self.t("status_ready"))

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.refresh_btn.setEnabled(not busy)
        self.include_system_check.setEnabled(not busy)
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
        top = self.report.top if self.report and not self.error else []
        self.summary_label.setText(self.summary())
        muted = colors(self.host.dark)["text2"]
        largest = max((process.memory for process in top), default=0) or 1
        self.table.setRowCount(0)
        self.table.setRowCount(len(top))
        for row, process in enumerate(top):
            rank_item = table_item(str(row + 1), right=True)
            # « Windows · » devant : reste lisible quand le nom est élidé. / In front: stays readable when the name is elided.
            name = f"{self.t('bg_windows')} · {process.display_name}" if process.protected else process.display_name
            name_item = table_item(name)
            name_item.setData(Qt.ItemDataRole.UserRole, process)
            name_item.setIcon(cached_application_icon("classic", process.exe_path or "", ""))
            name_item.setToolTip(f"{process.name}\n{self.t('bg_protected_tip')}" if process.protected else process.name)
            memory_item = table_item(format_size(process.memory, self.host.lang), right=True)
            pid_item = table_item(str(process.pid), right=True)
            path_item = table_item(process.exe_path or "—")
            path_item.setToolTip(process.exe_path or self.t("bg_no_path"))
            items = (rank_item, name_item, memory_item, None, pid_item, path_item)
            for column, item in enumerate(items):
                if item is None:
                    continue
                if process.protected or column in (COL_RANK, COL_PATH):
                    item.setForeground(QColor(muted))
                self.table.setItem(row, column, item)
            self.table.setCellWidget(row, COL_SHARE, share_bar(process.memory, largest))
            self.table.setRowHeight(row, self.row_height)
        self.empty_label.setText(self.error or self.t("bg_empty"))
        self.empty_label.setVisible(self._loaded and not top)
        self.table.setVisible(bool(top) or not self._loaded)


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



def table_item(text: str, right: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    horizontal = Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft
    item.setTextAlignment(horizontal | Qt.AlignmentFlag.AlignVCenter)
    return item
