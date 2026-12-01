"""Palette de recherche : une fenêtre flottante pour trouver un programme, une application du Store ou une application
ouverte en quelques lettres, puis la désinstaller ou la fermer au clavier.

Search palette: a floating window to find a program, a Store app or an open application in a few letters, then
uninstall or close it from the keyboard.

Les actions passent par la fenêtre principale (``host``) : mêmes confirmations, même historique que dans les pages.
Actions go through the main window (``host``): same confirmations, same history as in the pages.
Le raccourci global Win+Maj+U (``PaletteHotkey``) l'ouvre depuis n'importe quelle application.
The global Win+Shift+U shortcut (``PaletteHotkey``) opens it from any application.
"""
from __future__ import annotations

import re
from ctypes import wintypes
from dataclasses import dataclass

from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from . import processes, winproc
from .i18n import APP_NAME
from .icons import application_icon, cached_application_icon
from .inventory import format_size
from .system import is_windows
from .theme import colors, qcolor, theme_stylesheet
from .workers import TaskWorker

SETTING_PALETTE_HOTKEY = "palette_hotkey"
HOTKEY_ID = 0x4653  # « FS » / "FS"
HOTKEY_MODIFIERS = winproc.MOD_WIN | winproc.MOD_SHIFT | winproc.MOD_NOREPEAT
HOTKEY_KEY = ord("U")  # code de touche virtuelle de U / virtual key code of U

PALETTE_SIZE = QSize(640, 440)
ROW_HEIGHT = 54
MAX_RESULTS = 200  # au-delà, mieux vaut affiner la recherche / beyond that, better refine the search
MESSAGE_MS = 4000  # durée d'un message dans le pied de la palette / how long a message stays in the footer

KINDS = ("classic", "store", "open")
FILTERS = ("all",) + KINDS
FILTER_KEYS = {"all": "pal_all", "classic": "pal_classic", "store": "pal_store", "open": "pal_open"}
KIND_KEYS = {"classic": "pal_kind_classic", "store": "pal_kind_store", "open": "pal_kind_open"}
OPEN_BADGE = {False: ("#0F7B0F", "#FFFFFF"), True: ("#6CCB5F", "#000000")}  # vert, contraste ≥ 4,5:1 / green, contrast ≥ 4.5:1

_WORD = re.compile(r"\w+")


@dataclass
class Entry:
    """Un résultat : un programme (« classic »), une application du Store ou une application ouverte.

    A result: a program ("classic"), a Store app or an open application.
    """

    kind: str
    name: str
    subtitle: str
    obj: object  # AppEntry ou processes.Target / AppEntry or processes.Target
    extra: tuple = ()  # autres textes où chercher / other texts searched
    rank: int = 0
    span: tuple[int, int] | None = None  # passage trouvé dans le nom (début, longueur) / match in the name (start, length)


def match(query: str, name: str, extra: tuple = ()) -> tuple[int, tuple[int, int] | None] | None:
    """Rang du résultat (0 = meilleur) et passage à mettre en valeur, ou None s'il ne correspond pas.

    Result rank (0 = best) and the part to highlight, or None if it does not match.
    0 : le nom commence par la recherche ; 1 : un mot du nom commence par elle ; 2 : elle est ailleurs dans le nom ;
    3 : initiales (« mf » → Mozilla Firefox) ; 4 : éditeur, dossier, titre de fenêtre…
    0: the name starts with the query; 1: a word of the name starts with it; 2: it is elsewhere in the name;
    3: initials ("mf" → Mozilla Firefox); 4: publisher, folder, window title…
    """
    query = query.casefold().strip()
    if not query:
        return 0, None
    lowered = name.casefold()
    position = lowered.find(query)
    if position >= 0:
        # Un passage n'est surligné que si la casse ne change pas la longueur du texte (ß → ss).
        # A part is highlighted only if case folding keeps the text length (ß → ss).
        span = (position, len(query)) if len(lowered) == len(name) else None
        if position == 0:
            return 0, span
        return (1 if not lowered[position - 1].isalnum() else 2), span
    initials = "".join(word[0] for word in _WORD.findall(lowered))
    if len(query) >= 2 and initials.startswith(query.replace(" ", "")):
        return 3, None
    if any(query in value.casefold() for value in extra if value):
        return 4, None
    return None


def search(entries: list[Entry], query: str) -> list[Entry]:
    """Résultats qui correspondent, les meilleurs d'abord, puis par ordre alphabétique.

    Matching results, best first, then in alphabetical order.
    """
    found = []
    for entry in entries:
        result = match(query, entry.name, entry.extra)
        if result is None:
            continue
        entry.rank, entry.span = result
        found.append(entry)
    found.sort(key=lambda entry: (entry.rank, entry.name.casefold()))
    return found


class PaletteDelegate(QStyledItemDelegate):
    """Ligne de résultat : icône, nom (passage trouvé en accent), détails, type et action proposée sur la ligne active.

    Result row: icon, name (matched part in accent), details, type and the action offered on the active row.
    """

    def __init__(self, palette: CommandPalette):
        super().__init__(palette.list)
        self.palette = palette

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), ROW_HEIGHT)

    def paint(self, painter: QPainter, option, index) -> None:
        entry: Entry | None = index.data(Qt.ItemDataRole.UserRole)
        if entry is None:
            return
        c, dark = self.palette.c, self.palette.dark
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(0, 1, 0, -1)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected or hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(qcolor(c["sel"] if selected else c["subtleHover"]))
            painter.drawRoundedRect(rect, 6, 6)
        middle = rect.center().y()
        left = rect.left() + 12
        self.palette.icon_for(entry).paint(painter, QRect(left, middle - 16, 32, 32))
        left += 44
        right = rect.right() - 12

        small = QFont(option.font)
        small.setPixelSize(11)
        small_metrics = QFontMetrics(small)
        painter.setFont(small)
        if selected:  # action de la touche Entrée / what Enter does
            hint = self.palette.t("pal_action_close" if entry.kind == "open" else "pal_action_uninstall")
            box = QRect(0, middle - 11, small_metrics.horizontalAdvance(hint) + 16, 22)
            box.moveRight(right)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c["accent"]))
            painter.drawRoundedRect(box, 4, 4)
            painter.setPen(QColor(c["onAccent"]))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, hint)
            right = box.left() - 8
        badge = self.palette.t(KIND_KEYS[entry.kind])
        box = QRect(0, middle - 10, small_metrics.horizontalAdvance(badge) + 16, 20)
        box.moveRight(right)
        background, foreground = OPEN_BADGE[dark] if entry.kind == "open" else (c["track"], c["text"])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(background))
        painter.drawRoundedRect(box, 10, 10)
        painter.setPen(QColor(foreground))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, badge)
        width = max(box.left() - 12 - left, 20)

        title_font = QFont(option.font)
        title_font.setPixelSize(14)
        self.draw_name(painter, entry, title_font, QRect(left, rect.top() + 7, width, 20))
        detail_font = QFont(option.font)
        detail_font.setPixelSize(12)
        painter.setFont(detail_font)
        painter.setPen(QColor(c["text2"]))
        detail = QFontMetrics(detail_font).elidedText(entry.subtitle, Qt.TextElideMode.ElideRight, width)
        painter.drawText(QRect(left, rect.top() + 28, width, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, detail)
        painter.restore()

    def draw_name(self, painter: QPainter, entry: Entry, font: QFont, rect: QRect) -> None:
        """Nom, avec le passage trouvé en gras et en couleur d'accent quand tout tient sur la ligne.

        Name, with the matched part bold and in the accent color when it all fits on the line.
        """
        c = self.palette.c
        bold = QFont(font)
        bold.setWeight(QFont.Weight.DemiBold)
        metrics, bold_metrics = QFontMetrics(font), QFontMetrics(bold)
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        if entry.span:
            start, length = entry.span
            parts = (entry.name[:start], entry.name[start:start + length], entry.name[start + length:])
            widths = (metrics.horizontalAdvance(parts[0]), bold_metrics.horizontalAdvance(parts[1]),
                      metrics.horizontalAdvance(parts[2]))
            if sum(widths) <= rect.width():
                x = rect.left()
                for text, part_width, highlighted in zip(parts, widths, (False, True, False)):
                    painter.setFont(bold if highlighted else font)
                    painter.setPen(QColor(c["accent"] if highlighted else c["text"]))
                    painter.drawText(QRect(x, rect.top(), part_width + 1, rect.height()), flags, text)
                    x += part_width
                return
        painter.setFont(font)
        painter.setPen(QColor(c["text"]))
        painter.drawText(rect, flags, metrics.elidedText(entry.name, Qt.TextElideMode.ElideRight, rect.width()))


class CommandPalette(QWidget):
    """Fenêtre flottante, toujours au premier plan ; se masque avec Échap ou quand elle perd le focus.

    Floating window, always on top; hides with Esc or when it loses focus.
    """

    def __init__(self, host):
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None, flags)
        self.host = host
        self.setWindowTitle(APP_NAME)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)  # coins arrondis / rounded corners
        self.entries: list[Entry] = []
        self.targets: list[processes.Target] = []
        self.filter = "all"
        self._worker: TaskWorker | None = None
        self.message_timer = QTimer(self)
        self.message_timer.setSingleShot(True)
        self.message_timer.setInterval(MESSAGE_MS)
        self.message_timer.timeout.connect(self.update_footer)
        self.build_ui()
        self.resize(PALETTE_SIZE)
        self.set_theme(host.dark)
        self.update_copy()

    def t(self, key: str) -> str:
        return self.host.t(key)

    def build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("paletteFrame")
        outer.addWidget(frame)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        self.input = QLineEdit()
        self.input.setObjectName("paletteInput")
        self.input.textChanged.connect(self.refresh_results)
        self.input.installEventFilter(self)
        layout.addWidget(self.input)

        chips = QHBoxLayout()
        chips.setContentsMargins(14, 8, 14, 6)
        chips.setSpacing(6)
        self.chip_group = QButtonGroup(self)
        self.chips: dict[str, QPushButton] = {}
        for kind in FILTERS:
            chip = QPushButton()
            chip.setObjectName("paletteChip")
            chip.setCheckable(True)
            chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # le clavier reste dans la recherche / keyboard stays in the search
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _checked=False, kind=kind: self.set_filter(kind))
            self.chip_group.addButton(chip)
            self.chips[kind] = chip
            chips.addWidget(chip)
        chips.addStretch(1)
        layout.addLayout(chips)

        self.list = QListWidget()
        self.list.setObjectName("paletteList")
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setMouseTracking(True)
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.setItemDelegate(PaletteDelegate(self))
        self.list.currentRowChanged.connect(lambda _row: self.update_footer())
        self.list.itemDoubleClicked.connect(lambda _item: self.activate())
        layout.addWidget(self.list, 1)
        self.empty_label = QLabel()
        self.empty_label.setObjectName("paletteEmpty")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.hide()
        layout.addWidget(self.empty_label, 1)
        self.footer = QLabel()
        self.footer.setObjectName("paletteFooter")
        layout.addWidget(self.footer)

    # --- Apparence / Appearance --------------------------------------------------------------------

    def set_theme(self, dark: bool) -> None:
        self.dark, self.c = dark, colors(dark)
        c = self.c
        self.setStyleSheet(theme_stylesheet(dark) + f"""
            #paletteFrame {{ background: {c["popup"]}; border: 1px solid {c["cardStroke"]}; border-radius: 8px; }}
            QLineEdit#paletteInput, QLineEdit#paletteInput:focus, QLineEdit#paletteInput:hover {{
                background: transparent; border: none; border-bottom: 1px solid {c["divider"]}; border-radius: 0;
                font-size: 20px; padding: 14px 18px; }}
            QPushButton#paletteChip {{ background: transparent; border: 1px solid {c["ctlStroke"]}; border-radius: 13px;
                                       padding: 3px 12px; min-height: 18px; font-size: 12px; }}
            QPushButton#paletteChip:hover {{ background: {c["subtleHover"]}; }}
            QPushButton#paletteChip:checked {{ background: {c["accent"]}; color: {c["onAccent"]}; border-color: {c["accent"]}; }}
            QListWidget#paletteList {{ background: transparent; border: none; padding: 0 6px; }}
            #paletteEmpty {{ color: {c["text2"]}; font-size: 14px; }}
            #paletteFooter {{ color: {c["text2"]}; font-size: 11px; padding: 9px 18px; border-top: 1px solid {c["divider"]}; }}
        """)
        self.list.viewport().update()

    def update_copy(self) -> None:
        self.input.setPlaceholderText(self.t("pal_placeholder"))
        self.input.setAccessibleName(self.t("palette_open"))
        self.refresh_results()

    # --- Contenu / Content ---------------------------------------------------------------------------

    def popup(self) -> None:
        """Affiche la palette au tiers haut de l'écran où se trouve la souris, recherche sélectionnée.

        Shows the palette in the upper third of the screen under the mouse, search text selected.
        """
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(area.center().x() - self.width() // 2, area.top() + max(0, (area.height() - self.height()) // 4))
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()
        self.input.selectAll()
        self.refresh()
        self.load_targets()

    def load_targets(self) -> None:
        """Relit les applications ouvertes en arrière-plan ; la liste est utilisable entre-temps.

        Reads the open applications again in the background; the list is usable meanwhile.
        """
        if not is_windows() or self._worker is not None:
            return
        worker = self._worker = TaskWorker(processes.open_applications)
        worker.completed.connect(self.targets_loaded)
        worker.finished.connect(self.forget_worker)
        worker.start()

    def targets_loaded(self, result: tuple[list[processes.Target], int]) -> None:
        self.targets = result[0]
        self.refresh()

    def forget_worker(self) -> None:
        self._worker = None

    def refresh(self) -> None:
        """Reconstruit les résultats depuis les listes de la fenêtre principale et les applications ouvertes.

        Rebuilds the results from the main window's lists and the open applications.
        """
        if not self.isVisible():
            return
        self.entries = self.build_entries()
        self.refresh_results()

    def build_entries(self) -> list[Entry]:
        host = self.host
        entries = []
        for app in host.classic_apps + host.store_apps:
            details = [app.publisher or self.t("publisher_unknown")]
            if app.size_bytes is not None:
                details.append(host.size_text(app))
            if app.version:
                details.append(app.version)
            entries.append(Entry(app.source, app.name, " · ".join(details), app,
                                 (app.publisher, app.package_name, app.location, app.install_location)))
        for target in self.targets:
            memory = format_size(target.memory, host.lang) if target.memory else "—"
            subtitle = self.t("pal_open_sub").format(windows=max(len(target.titles), 1), memory=memory, pid=target.pid)
            entries.append(Entry("open", target.display_name, subtitle, target,
                                 (target.app_name, str(target.pid), *target.titles)))
        return entries

    def refresh_results(self) -> None:
        matches = search(self.entries, self.input.text())
        counts = {kind: 0 for kind in FILTERS}
        for entry in matches:
            counts[entry.kind] += 1
        counts["all"] = len(matches)
        for kind, chip in self.chips.items():
            chip.setText(self.t(FILTER_KEYS[kind]).format(count=counts[kind]))
            chip.setChecked(kind == self.filter)
        shown = [entry for entry in matches if self.filter in ("all", entry.kind)][:MAX_RESULTS]
        self.list.clear()
        for entry in shown:
            item = QListWidgetItem(entry.name)  # texte pour les lecteurs d'écran ; le délégué dessine / text for screen readers
            item.setData(Qt.ItemDataRole.UserRole, entry)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{entry.name}, {self.t(KIND_KEYS[entry.kind])}, {entry.subtitle}")
            item.setSizeHint(QSize(0, ROW_HEIGHT))
            self.list.addItem(item)
        if shown:
            self.list.setCurrentRow(0)
        loading = not self.host.classic_apps and not self.host.store_apps and self.host._busy
        self.empty_label.setText(self.t("pal_loading" if loading else "pal_empty"))
        self.list.setVisible(bool(shown))
        self.empty_label.setVisible(not shown)
        self.update_footer()

    def current_entry(self) -> Entry | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def update_footer(self) -> None:
        if self.message_timer.isActive():
            return
        entry = self.current_entry()
        self.footer.setText(self.t("pal_hints_open" if entry is not None and entry.kind == "open" else "pal_hints_app"))

    def show_message(self, text: str) -> None:
        self.message_timer.stop()
        self.footer.setText(text)
        self.message_timer.start()

    def set_filter(self, kind: str) -> None:
        self.filter = kind
        self.refresh_results()

    # --- Clavier / Keyboard --------------------------------------------------------------------------

    def eventFilter(self, obj, event) -> bool:
        if obj is self.input and event.type() == QEvent.Type.KeyPress:
            key, modifiers = event.key(), event.modifiers()
            steps = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1, Qt.Key.Key_PageDown: 5, Qt.Key.Key_PageUp: -5}
            if key in steps:
                self.move_selection(steps[key])
            elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.activate(queue=bool(modifiers & Qt.KeyboardModifier.ControlModifier))
            elif key == Qt.Key.Key_Escape:
                self.hide()
            elif key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                backwards = key == Qt.Key.Key_Backtab or bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
                self.cycle_filter(-1 if backwards else 1)
            elif key == Qt.Key.Key_Right and self.input.cursorPosition() == len(self.input.text()) \
                    and not self.input.hasSelectedText():
                self.details()
            else:
                return False
            return True
        return super().eventFilter(obj, event)

    def move_selection(self, step: int) -> None:
        if self.list.count():
            self.list.setCurrentRow(max(0, min(self.list.currentRow() + step, self.list.count() - 1)))

    def cycle_filter(self, step: int) -> None:
        self.set_filter(FILTERS[(FILTERS.index(self.filter) + step) % len(FILTERS)])

    def app_exists(self, app) -> bool:
        return any(entry.key == app.key for entry in self.host.classic_apps + self.host.store_apps)

    def activate(self, queue: bool = False) -> None:
        """Entrée : désinstaller le programme ou fermer l'application ; Ctrl+Entrée : file d'attente.

        Enter: uninstall the program or close the application; Ctrl+Enter: queue.
        """
        entry = self.current_entry()
        if entry is None:
            return
        if self.host._busy:
            self.show_message(self.t("pal_busy"))
            return
        if entry.kind == "open":
            if not queue:
                self.hide()
                self.host.palette_close(entry.obj)
            return
        if not self.app_exists(entry.obj):
            self.show_message(self.t("pal_gone"))
            return
        if queue:
            checked, count = self.host.palette_toggle_queue(entry.obj)
            self.show_message(self.t("pal_queued" if checked else "pal_unqueued").format(name=entry.name, count=count))
            return
        self.hide()  # les confirmations s'ouvrent sur la fenêtre principale / confirmations open on the main window
        self.host.palette_uninstall(entry.obj)

    def details(self) -> None:
        """→ : détails du programme, ou l'application ouverte sélectionnée dans sa page.

        →: the program's details, or the open application selected in its page.
        """
        entry = self.current_entry()
        if entry is None:
            return
        if self.host._busy:
            self.show_message(self.t("pal_busy"))
            return
        if entry.kind == "open":
            self.hide()
            self.host.palette_show_target(entry.obj)
            return
        if not self.app_exists(entry.obj):
            self.show_message(self.t("pal_gone"))
            return
        self.hide()
        self.host.palette_details(entry.obj)

    # --- Fenêtre / Window ----------------------------------------------------------------------------

    def icon_for(self, entry: Entry):
        if entry.kind == "open":
            return cached_application_icon("classic", entry.obj.exe_path or "", "")
        return application_icon(entry.obj)

    def event(self, event) -> bool:
        # Comme une palette de commandes : cliquer ailleurs la masque (pas pendant une boîte de dialogue).
        # Like a command palette: clicking elsewhere hides it (not while a dialog box is open).
        if event.type() == QEvent.Type.WindowDeactivate and QApplication.activeModalWidget() is None:
            QTimer.singleShot(0, self.hide)
        return super().event(event)

    def closeEvent(self, event) -> None:
        if self._worker is not None:
            self._worker.wait()
        super().closeEvent(event)


class _HotkeyFilter(QAbstractNativeEventFilter):
    """Repère le message WM_HOTKEY du raccourci de la palette parmi les messages Windows de l'application.

    Spots the palette shortcut's WM_HOTKEY message among the application's Windows messages.
    """

    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) == b"windows_generic_MSG" and message:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == winproc.WM_HOTKEY and msg.wParam == HOTKEY_ID:
                QTimer.singleShot(0, self.callback)  # hors du traitement du message / outside message handling
                return True, 0
        return False, 0


class PaletteHotkey:
    """Raccourci global Win+Maj+U : actif tant que FastSweep tourne, désactivable dans les Réglages.

    Global Win+Shift+U shortcut: active while FastSweep runs, can be turned off in the Settings.
    ``failed`` : Windows l'a refusé (une autre application le possède déjà).
    ``failed``: Windows refused it (another application already owns it).
    """

    def __init__(self, host):
        self.host = host
        self.registered = False
        self.failed = False
        self._filter: _HotkeyFilter | None = None
        self._hwnd = 0

    @property
    def enabled(self) -> bool:
        return self.host.settings.value(SETTING_PALETTE_HOTKEY, True, type=bool)

    def register(self) -> bool:
        if self.registered or not is_windows() or not self.enabled:
            return self.registered
        self._hwnd = int(self.host.winId())
        try:
            ok = winproc.register_hotkey(self._hwnd, HOTKEY_ID, HOTKEY_MODIFIERS, HOTKEY_KEY)
        except (AttributeError, OSError):  # user32 indisponible / user32 unavailable
            ok = False
        self.failed = not ok
        if ok:
            self._filter = _HotkeyFilter(self.host.show_palette)
            QApplication.instance().installNativeEventFilter(self._filter)
        self.registered = ok
        return ok

    def unregister(self) -> None:
        if not self.registered:
            return
        try:
            winproc.unregister_hotkey(self._hwnd, HOTKEY_ID)
        except (AttributeError, OSError):
            pass
        QApplication.instance().removeNativeEventFilter(self._filter)
        self._filter = None
        self.registered = False

    def set_enabled(self, enabled: bool) -> None:
        self.host.settings.setValue(SETTING_PALETTE_HOTKEY, enabled)
        if enabled:
            self.register()
        else:
            self.unregister()
            self.failed = False
