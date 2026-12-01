"""Socle des pages à tableau (« Applications ouvertes », « Arrière-plan », « Points de restauration ») : carte du
tableau, état vide, ligne d'état, chargement en arrière-plan, occupation et mode compact.

Base of the table pages ("Open applications", "Background", "Restore points"): table card, empty state, status
row, background loading, busy state and compact mode.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, QTimer, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from .system import is_windows
from .widgets import SearchBox

MAX_LISTED = 12  # éléments énumérés dans un message / items listed in a message
ROW_HEIGHT, COMPACT_ROW_HEIGHT = 44, 32
RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


def bulleted(names: list[str]) -> str:
    """Liste à puces bornée à ``MAX_LISTED`` lignes. / Bulleted list capped at ``MAX_LISTED`` lines."""
    lines = [f"• {name}" for name in names[:MAX_LISTED]]
    if len(names) > MAX_LISTED:
        lines.append(f"… (+{len(names) - MAX_LISTED})")
    return "\n".join(lines)


def table_card(table) -> tuple[QFrame, QLabel]:
    """Le tableau dans sa carte, avec le texte affiché quand il est vide. / The table in its card, with the empty-state text."""
    card = QFrame()
    card.setObjectName("card")
    card_layout = QVBoxLayout(card)
    card_layout.setContentsMargins(4, 0, 4, 4)
    card_layout.setSpacing(0)
    card_layout.addWidget(table, 1)
    empty_label = QLabel()
    empty_label.setObjectName("emptyState")
    empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    empty_label.setWordWrap(True)
    empty_label.hide()
    card_layout.addWidget(empty_label, 1)
    return card, empty_label


def search_row(on_search, *buttons: QWidget) -> tuple[QHBoxLayout, SearchBox]:
    """Champ de recherche suivi des boutons de la page. / Search box followed by the page's buttons."""
    row = QHBoxLayout()
    row.setSpacing(8)
    search = SearchBox()
    search.search_changed.connect(on_search)
    row.addWidget(search, 1)
    for button in buttons:
        row.addWidget(button)
    return row, search


class TablePage(QWidget):
    """Page s'appuyant sur la fenêtre principale (``host``) ; les sous-classes construisent leurs contrôles dans
    ``build_ui`` et fournissent ``reader``, ``reset_data``, ``populate_table`` et ``update_action_buttons``.

    Page relying on the main window (``host``); subclasses build their controls in ``build_ui`` and provide
    ``reader``, ``reset_data``, ``populate_table`` and ``update_action_buttons``.
    ``host`` fournit t(), dark, lang, settings, run_background(), confirm_risky() et record_history().
    ``host`` provides t(), dark, lang, settings, run_background(), confirm_risky() and record_history().
    """

    TITLE_KEY = ""  # titre des messages / title of the message boxes
    LOADING_KEY = ""
    LOAD_ERROR_KEY = ""  # texte avec {error} / text with {error}
    ICON_SIZE = 24  # 16 en mode compact / 16 in compact mode

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.error = ""
        self._loaded = False
        self._pending_load = False
        self._busy = False
        self.row_height = ROW_HEIGHT
        self.build_ui()

    def t(self, key: str) -> str:
        return self.host.t(key)

    # --- Construction / Building -------------------------------------------------------------------

    def build_ui(self) -> None:
        raise NotImplementedError

    def new_layout(self) -> QVBoxLayout:
        layout = self.page_layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        return layout

    def add_search_row(self, layout: QVBoxLayout, *buttons: QPushButton) -> None:
        row, self.search = search_row(self.populate_table, *buttons)
        layout.addLayout(row)

    def add_table_card(self, layout: QVBoxLayout, table) -> None:
        self.table = table
        table.setIconSize(QSize(self.ICON_SIZE, self.ICON_SIZE))
        table.checks_changed.connect(self.update_check_ui)
        table.itemSelectionChanged.connect(self.update_action_buttons)
        self.card, self.empty_label = table_card(table)
        layout.addWidget(self.card, 1)

    def add_muted_label(self, layout, word_wrap: bool = True) -> QLabel:
        label = QLabel()
        label.setObjectName("muted")
        label.setWordWrap(word_wrap)
        layout.addWidget(label, 1)
        return label

    def add_action_row(self, layout: QVBoxLayout, *buttons: QPushButton) -> None:
        """Ligne d'état à gauche, boutons d'action à droite. / Status line on the left, action buttons on the right."""
        row = QHBoxLayout()
        row.setSpacing(8)
        self.status_label = self.add_muted_label(row, word_wrap=False)
        for button in buttons:
            row.addWidget(button)
        layout.addLayout(row)

    def set_header_labels(self, labels: list[str], right_columns: tuple[int, ...]) -> None:
        self.table.setHorizontalHeaderLabels(labels)
        self.table.horizontalHeaderItem(0).setToolTip(self.t("check_all"))
        for column in right_columns:
            self.table.horizontalHeaderItem(column).setTextAlignment(RIGHT)

    # --- Textes et apparence / Texts and appearance ------------------------------------------------

    def ready_if_idle(self) -> None:
        if not self._busy:
            self.status_label.setText(self.t("status_ready"))

    def set_compact(self, compact: bool) -> None:
        """Lignes et icônes resserrées du mode compact de la fenêtre. / Tighter rows and icons of the window's compact mode."""
        self.row_height = COMPACT_ROW_HEIGHT if compact else ROW_HEIGHT
        self.page_layout.setSpacing(8 if compact else 16)
        size = 16 if compact else self.ICON_SIZE
        self.table.setIconSize(QSize(size, size))
        self.table.set_compact(compact, self.row_height)

    # --- Chargement / Loading ----------------------------------------------------------------------

    def reader(self):
        """La fonction lancée en arrière-plan pour relire les données. / The function run in the background to read the data."""
        raise NotImplementedError

    def reset_data(self) -> None:
        raise NotImplementedError

    def load(self) -> None:
        if not is_windows():
            self._loaded = True
            self.error = self.t("unavailable")
            self.populate_table()
            return
        if self._busy:  # une autre opération est en cours : charger dès qu'elle se termine / another task runs: load when it ends
            self._pending_load = True
            return
        self._pending_load = False
        self.status_label.setText(self.t(self.LOADING_KEY))
        self.host.run_background(self.reader(), self.loaded, self.load_failed)

    def loaded(self, result) -> None:
        raise NotImplementedError

    def finish_load(self, error: str = "") -> None:
        self._loaded = True
        self.error = error
        self.populate_table()
        self.status_label.setText(self.t("status_ready"))

    def load_failed(self, error: str) -> None:
        self.reset_data()
        self.table.checked.clear()
        self.finish_load(self.t(self.LOAD_ERROR_KEY).format(error=error.strip()[:400]))

    def enable_controls(self, busy: bool) -> None:
        """Contrôles désactivés pendant une opération ; les sous-classes y ajoutent les leurs.

        Controls disabled during a task; subclasses add their own.
        """
        self.refresh_btn.setEnabled(not busy)

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.enable_controls(busy)
        self.update_action_buttons()
        if busy:
            self.status_label.setText(self.t("busy"))
            return
        if self.status_label.text() == self.t("busy"):  # le rappel de la tâche peut le remplacer / the task's callback may replace it
            self.status_label.setText(self.t("status_ready"))
        if self._pending_load:
            QTimer.singleShot(0, self.load)  # après le rappel de la tâche finie / after the finished task's callback

    def action_failed(self, error: str) -> None:
        self.status_label.setText(error[:180])
        QMessageBox.critical(self, self.t(self.TITLE_KEY), error)
        self.load()

    # --- Tableau / Table ---------------------------------------------------------------------------

    def show_empty_state(self, visible: int, has_data: bool, no_match_key: str, empty_key: str) -> None:
        """Texte du tableau vide : l'erreur, aucun résultat de recherche ou rien du tout.

        Empty-table text: the error, no search result or nothing at all.
        """
        self.empty_label.setText(self.error or self.t(no_match_key if has_data else empty_key))
        self.empty_label.setVisible(not visible and self._loaded)

    def populate_table(self) -> None:
        raise NotImplementedError

    def update_check_ui(self) -> None:
        raise NotImplementedError

    def update_action_buttons(self) -> None:
        raise NotImplementedError
