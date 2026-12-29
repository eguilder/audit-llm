"""Shared controls, inventory table and scanner settings."""
from datetime import datetime

from PySide6.QtCore import Qt, QSize, QRect, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout,
    QHeaderView, QLabel, QListWidget, QPushButton, QCheckBox, QStyle,
    QStyledItemDelegate, QTableWidget, QTableWidgetItem, QVBoxLayout, QSizePolicy, QWidget,
)

from inventory import ADAPTER
from theme import icon, BLUE, INK, MUTED, AMBER


def layout(parent=None, *, horizontal=False, margins=(0, 0, 0, 0), gap=8):
    box = (QHBoxLayout if horizontal else QVBoxLayout)(parent)
    box.setContentsMargins(*margins)
    box.setSpacing(gap)
    return box


def line():
    frame = QFrame(objectName="line")
    frame.setFixedHeight(1)
    return frame


def label(text, style="muted", wrap=False):
    widget = QLabel(objectName=style)
    widget.setTextFormat(Qt.PlainText)
    widget.setText(text)
    widget.setWordWrap(wrap)
    if wrap:
        widget.setTextInteractionFlags(Qt.TextSelectableByMouse)
        widget.setMinimumWidth(1)
    return widget


def button(text, action, symbol="", kind="", color=MUTED):
    widget = QPushButton(text, objectName=kind)
    if symbol:
        widget.setIcon(icon(symbol, "white" if kind == "primary" else color))
        widget.setIconSize(QSize(17, 17))
    widget.clicked.connect(action)
    widget.setAutoDefault(False)
    return widget


def local_time(stamp):
    return datetime.fromisoformat(stamp).astimezone().strftime("%d %b %Y, %H:%M")


class LibraryTabs(QWidget):
    requested = Signal(str)
    ITEMS = {
        "All entries": ("grid", "Every role, including encoders, VAEs and other components"),
        "Models": ("cube", "Base models and checkpoints"),
        "LoRAs": ("adapter", "LoRAs and adapters with local model candidates"),
        "Needs review": ("alert", "Unknown family, unknown version, or missing adapter training base"),
        "Manual edits": ("edit", "Entries with overrides, notes, or a manual origin"),
        "Not seen": ("clock", "Previously scanned files absent from the latest scan"),
    }

    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.buttons = {}
        self.counts = {}
        row = layout(self, horizontal=True, margins=(12, 4, 10, 0), gap=4)
        for name, (_, hint) in self.ITEMS.items():
            tab = button("", lambda checked=False, key=name: self.requested.emit(key), kind="tab")
            tab.setCheckable(True)
            tab.setAutoExclusive(True)
            tab.setToolTip(hint)
            tab.setAccessibleName(name)
            self.buttons[name] = tab
            row.addWidget(tab)
        row.addStretch()

    def update_counts(self, active, groups):
        self.counts = {key: len(rows) for key, rows in groups.items()}
        self.buttons[active].setChecked(True)
        self.buttons["Not seen"].setVisible(bool(self.counts["Not seen"]))
        self.update_labels()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_labels()

    def update_labels(self):
        if not self.counts:
            return
        compact = self.width() < (860 if self.counts["Not seen"] else 735)
        short = {"All entries": "All", "Needs review": "Review", "Manual edits": "Edited"}
        for key, tab in self.buttons.items():
            title = short.get(key, key) if compact else key
            tab.setText(f"{title}  {self.counts[key]}")
            color = BLUE if tab.isChecked() else MUTED
            tab.setIcon(QIcon() if compact else icon(self.ITEMS[key][0], color))


class Combo(QComboBox):
    def __init__(self, choices=(), editable=False):
        super().__init__()
        self.setEditable(editable)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.addItems(choices)
        self.setFocusPolicy(Qt.StrongFocus)
        if editable:
            self.completer().setCompletionMode(self.completer().CompletionMode.PopupCompletion)

    def wheelEvent(self, event):
        event.ignore()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        icon("down", MUTED, 15).paint(painter, self.width() - 25, (self.height() - 15)//2, 15, 15)
        painter.end()


def status(e):
    if e.missing:
        return "Not seen", "#56637b", "#ebeef4"
    if e.gaps:
        return "Review", AMBER, "#fff1d9"
    if not e.seen:
        return "Manual", "#7345b5", "#f2ebff"
    if e.edited:
        return "Edited", BLUE, "#e7efff"
    return "Scanned", "#14745d", "#e3f6ee"


def display_role(role):
    return "LoRA" if role == ADAPTER else role


def display_size(e):
    if not e["Bytes"]:
        return "—"
    size = int(e["Bytes"]) / 2**30
    return "<0.01" if 0 < size < 0.01 else f"{size:,.2f}"


ROLE_ICONS = {
    ADAPTER: ("adapter", "#8744c0", "#f4edff"),
    "VAE": ("image", "#117e76", "#e2f6f4"),
    "Encoder": ("encoder", "#b4602c", "#fff1e7"),
    "Model": ("cube", BLUE, "#eaf1ff"),
}


def match_preview(text):
    """Lead with the strongest candidate names and keep the basis visible."""
    if text == "Unknown - inspect model card or training metadata":
        return "Unknown", "Check training metadata"
    if text == "No matching family found locally":
        return "No local match", "No model in this family"
    first = text.split(" | ", 1)[0]
    basis, _, names = first.partition(": ")
    if names:
        return names, basis
    return text, "Ollama manifest"


class RowPainter(QStyledItemDelegate):
    def paint(self, painter, option, index):
        e = index.data(Qt.UserRole)
        col = index.column()
        area = option.rect
        selected = option.state & QStyle.State_Selected
        hovered = option.state & QStyle.State_MouseOver
        painter.save()
        painter.setClipRect(area)
        painter.fillRect(area, QColor("#eaf1ff" if selected else "#f6f9fe" if hovered else "white"))
        painter.fillRect(area.x(), area.bottom(), area.width(), 1, QColor("#edf0f5"))
        painter.setRenderHint(QPainter.Antialiasing)

        def draw(x, y, width, height, text, color, size=13, bold=False, right=False):
            font = QFont("Segoe UI")
            font.setPixelSize(size)
            font.setWeight(QFont.DemiBold if bold else QFont.Normal)
            painter.setFont(font)
            painter.setPen(QPen(QColor(color)))
            align = Qt.AlignVCenter | (Qt.AlignRight if right else Qt.AlignLeft)
            painter.drawText(QRect(x, y, width, height), align,
                             painter.fontMetrics().elidedText(text, Qt.ElideRight, width))

        x, y, w, h = area.getRect()
        if col == 0:
            if selected:
                painter.fillRect(x, y, 3, h, QColor(BLUE))
            name, fg, bg = ROLE_ICONS.get(e["Role"], ("layers", MUTED, "#eff2f7"))
            icon(name, fg, 34, bg).paint(painter, x+18, y+(h-34)//2, 34, 34)
            draw(x+63, y+7, w-69, 22, e["Name"], BLUE if selected else INK, 14, True)
            detail = f"{e.file_count} files" if e.members else e["Format"]
            source = "  ·  ".join(s for s in (e["App"], detail) if s)
            draw(x+63, y+29, w-69, 19, source or "Manual entry", MUTED, 12)
        elif col == 4:
            matches = index.data(Qt.DisplayRole)
            if matches:
                names, basis = match_preview(matches)
                draw(x+10, y+7, w-20, 22, names, INK)
                draw(x+10, y+29, w-20, 19, basis, MUTED, 12)
        elif col == 6:
            title, fg, bg = status(e)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(bg))
            painter.drawRoundedRect(x+8, y+(h-24)//2, 77, 24, 12, 12)
            painter.setBrush(QColor(fg))
            painter.drawEllipse(x+17, y+h//2-3, 6, 6)
            draw(x+29, y, 56, h, title, fg, 12, True)
        else:
            gap = col == 2 and "Family" in e.gaps
            text = index.data(Qt.DisplayRole) or "—"
            draw(x+10, y, w-20, h, text, AMBER if gap else "#36465d", right=col == 5)
        painter.restore()


class Table(QTableWidget):
    picked = Signal(int)
    sort_requested = Signal(int)
    HEADERS = ("Name", "Role", "Family", "Variant", "Compatible local models", "GiB", "Status")

    def __init__(self):
        super().__init__(0, len(self.HEADERS))
        self.setHorizontalHeaderLabels(self.HEADERS)
        self.setShowGrid(False)
        self.setMouseTracking(True)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(57)
        header = self.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setFixedHeight(36)
        header.setSectionResizeMode(QHeaderView.Fixed)
        header.setMinimumSectionSize(58)
        for col, width in enumerate([250, 90, 128, 102, 220, 76, 101]):
            self.setColumnWidth(col, width)
        self.horizontalHeaderItem(4).setToolTip(
            "CompatibleLocalModels · Hover over a LoRA for the full list of unverified candidates.")
        self.horizontalHeaderItem(5).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.horizontalHeaderItem(5).setToolTip("Logical GiB. Shared files may count more than once.")
        header.sectionClicked.connect(self.sort_requested)
        self.setItemDelegate(RowPainter(self))
        self.itemSelectionChanged.connect(self.changed)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_columns()

    def set_role_view(self, role):
        self.setColumnHidden(1, role is not None)
        self.setColumnHidden(4, role == "Model")
        self.fit_columns()

    def fit_columns(self):
        fixed = sum(self.columnWidth(i) for i in (1, 2, 3, 5, 6))
        if self.isColumnHidden(4):
            self.setColumnWidth(0, max(250, self.viewport().width() - fixed))
            return
        extra = max(0, self.viewport().width() - fixed - 470)
        self.setColumnWidth(0, 250 + (extra * 3 // 5))
        self.setColumnWidth(4, 220 + extra - (extra * 3 // 5))

    def changed(self):
        rows = self.selectionModel().selectedRows()
        if rows:
            self.picked.emit(rows[0].data(Qt.UserRole).id)

    def select_entry(self, entry_id):
        self.blockSignals(True)
        self.clearSelection()
        for row in range(self.rowCount()):
            if self.item(row, 0).data(Qt.UserRole).id == entry_id:
                self.setCurrentCell(row, 0)
                self.selectRow(row)
                break
        self.blockSignals(False)

    def fill(self, entries, selected, matches):
        horizontal_offset = self.horizontalScrollBar().value()
        self.blockSignals(True)
        self.setUpdatesEnabled(False)
        self.clearContents()
        self.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            tooltip = "\n".join(filter(None, (entry["Name"], entry["Role"] + " · " + entry["Family"],
                                               entry["App"], entry["Path"])))
            match = matches[entry.id]
            cells = (entry["Name"], display_role(entry["Role"]), entry["Family"] or "Unknown",
                     entry["Variant"], match, display_size(entry), status(entry)[0])
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(Qt.UserRole, entry)
                if col == 4 and match:
                    full = match.replace(" | ", "\n\n").replace("; ", "\n")
                    item.setToolTip("Local candidates · unverified\n" + full)
                elif col == 3 and text:
                    item.setToolTip(text)
                else:
                    item.setToolTip(tooltip)
                self.setItem(row, col, item)
            if entry.id == selected:
                self.setCurrentCell(row, 0)
        self.horizontalScrollBar().setValue(horizontal_offset)
        self.setUpdatesEnabled(True)
        self.blockSignals(False)


ROOTS = {
    "ExtraModelPath": "Extra model folder", "ComfyRoot": "ComfyUI",
    "HuggingFaceRoot": "Hugging Face", "OllamaRoot": "Ollama",
    "UnslothRoot": "Unsloth", "OpenWebUIRoot": "Open WebUI",
}


class ScanSettings(QDialog):
    def __init__(self, parent, settings, report):
        super().__init__(parent)
        self.setWindowTitle("Scan settings")
        self.resize(640, 570)
        box = layout(self, margins=(22, 20, 22, 20), gap=12)
        box.addWidget(label("Scan folders", "heading"))
        box.addWidget(label("Standard locations are discovered automatically. Add extra locations below.", wrap=True))
        controls = layout(horizontal=True)
        self.kind = Combo(ROOTS.values())
        controls.addWidget(self.kind, 1)
        controls.addWidget(button("Add folder", self.add_folder, "folder"))
        controls.addWidget(button("Remove", self.remove_folder))
        box.addLayout(controls)
        self.folders = QListWidget()
        box.addWidget(self.folders, 1)
        self.paths = [(key, path) for key in ROOTS for path in settings.get(key, [])]
        self.show_paths()
        self.ollama = QCheckBox("Include Ollama manifests")
        self.ollama.setChecked(not settings.get("NoOllama"))
        box.addWidget(self.ollama)
        box.addWidget(line())
        box.addWidget(label("Folders in the latest report", "caption"))
        history = QListWidget()
        history.addItems(report.get("roots", []) or ["No folders reported"])
        box.addWidget(history, 1)
        if report.get("warnings"):
            from PySide6.QtWidgets import QPlainTextEdit
            warnings = QPlainTextEdit(report["warnings"])
            warnings.setReadOnly(True)
            box.addWidget(warnings, 1)
        actions = layout(horizontal=True)
        actions.addStretch()
        actions.addWidget(button("Cancel", self.reject))
        actions.addWidget(button("Save settings", self.accept, "check", "primary"))
        box.addLayout(actions)

    def show_paths(self):
        self.folders.clear()
        for key, path in self.paths:
            self.folders.addItem(f"{ROOTS[key]}   ·   {path}")

    def add_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Choose folder")
        if path and not any(p.casefold() == path.casefold() for _, p in self.paths):
            self.paths.append((list(ROOTS)[self.kind.currentIndex()], path))
            self.show_paths()

    def remove_folder(self):
        i = self.folders.currentRow()
        if i >= 0:
            self.paths.pop(i)
            self.show_paths()

    def settings(self):
        settings = {"NoOllama": not self.ollama.isChecked()}
        for key, path in self.paths:
            settings.setdefault(key, []).append(path)
        return settings
