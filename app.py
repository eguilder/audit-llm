"""Windows desktop inventory for Inventory-AIModels.ps1."""
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from PySide6.QtCore import Qt, QProcess, QTimer, QLockFile
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFrame, QLineEdit, QMainWindow, QMessageBox,
    QSplitter, QWidget, QFileDialog, QProgressBar, QStyleFactory,
)

from editor import Editor
from inventory import Inventory, candidates, export_csv
from theme import BLUE, MUTED, STYLE, icon, logo
from widgets import (Combo, ScanSettings, Table, button, label, layout, local_time,
                     status)

RESOURCE = Path(__file__).resolve().parent
HOME = Path(sys.executable).parent if getattr(sys, "frozen", False) else RESOURCE
DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "AI-Model-Inventory"
ERRORS = (OSError, sqlite3.Error, ValueError, OverflowError)


def initial_report():
    for folder in (HOME, HOME.parent, HOME.parent.parent):
        path = folder / "AI-Model-Inventory" / "all-models.csv"
        if path.is_file():
            return path
    return None


class Window(QMainWindow):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.setWindowTitle("Model Inventory[*]")
        self.setWindowIcon(logo(128))
        self.setMinimumSize(1040, 620)
        screen = self.screen().availableGeometry()
        self.resize(min(1580, screen.width()-45), min(910, screen.height()-80))
        self.order = 0
        self.reverse = False
        self.tab = 0
        self.selected = None
        self.process = None
        self.temp = None
        canvas = QWidget(objectName="canvas")
        self.setCentralWidget(canvas)
        base = layout(canvas, gap=0)
        bar = QFrame(objectName="bar")
        header = layout(bar, horizontal=True, margins=(24, 15, 24, 15), gap=10)
        mark = label("")
        mark.setPixmap(logo().pixmap(38, 38))
        header.addWidget(mark)
        header.addWidget(label("Model Inventory", "brand"))
        header.addStretch()
        self.import_button = button("Import CSV", self.import_report, "import", "link")
        self.import_button.setToolTip("Merge the scanner's all-models.csv into your library")
        header.addWidget(self.import_button)
        header.addWidget(button("Export CSV", self.export, "export"))
        self.add_button = button("Add entry", self.create, "add")
        header.addWidget(self.add_button)
        self.scan_button = button("Scan now", self.scan, "scan", "primary")
        header.addWidget(self.scan_button)
        base.addWidget(bar)

        body = layout(margins=(22, 20, 22, 0), gap=0)
        base.addLayout(body, 1)
        panes = QSplitter(Qt.Horizontal)
        panes.setHandleWidth(17)
        panes.setChildrenCollapsible(False)
        body.addWidget(panes)
        card = QFrame(objectName="card")
        card.setMinimumWidth(595)
        library = layout(card, margins=(1, 1, 1, 1), gap=0)
        panes.addWidget(card)
        tabs = layout(horizontal=True, margins=(12, 4, 10, 0), gap=6)
        self.group = QButtonGroup(self)
        self.tabs = []
        for i, symbol in enumerate(("grid", "alert", "edit", "clock")):
            tab = button("", lambda checked=False, index=i: self.set_tab(index), symbol, "tab")
            tab.setCheckable(True)
            self.group.addButton(tab, i)
            self.tabs.append(tab)
            tabs.addWidget(tab)
        self.tabs[1].setToolTip("Unknown family, unknown version, or missing adapter training base")
        self.tabs[2].setToolTip("Entries with overrides, notes, or a manual origin")
        self.tabs[3].setToolTip("Previously scanned files absent from the latest scan")
        tabs.addStretch()
        library.addLayout(tabs)
        filters = layout(horizontal=True, margins=(18, 13, 18, 16), gap=10)
        self.search = QLineEdit(placeholderText="Search names, families, paths, notes…")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search"), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(self.filter_changed)
        self.filters = [self.search]
        filters.addWidget(self.search, 1)
        for prompt, width in [("All roles", 152), ("All sources", 180)]:
            combo = Combo([prompt])
            combo.setAccessibleName(prompt)
            combo.setFixedWidth(width)
            combo.currentIndexChanged.connect(self.filter_changed)
            filters.addWidget(combo)
            self.filters.append(combo)
        library.addLayout(filters)
        self.previous_filters = ("", 0, 0)
        self.table = Table()
        self.table.picked.connect(self.pick)
        self.table.sort_requested.connect(self.sort)
        library.addWidget(self.table, 1)
        self.no_rows = label("No entries match these filters.")
        self.no_rows.setAlignment(Qt.AlignCenter)
        library.addWidget(self.no_rows, 1)
        foot = layout(horizontal=True, margins=(18, 8, 18, 8))
        self.count = label("")
        foot.addWidget(self.count)
        foot.addStretch()
        self.clear_button = button("Clear filters", self.clear_filters, "reset", "link")
        foot.addWidget(self.clear_button)
        self.size_note = label("Sizes in GiB")
        self.size_note.setToolTip("Logical sizes. Shared blobs, adapters and revisions can overlap.")
        foot.addWidget(self.size_note)
        library.addLayout(foot)
        self.editor = Editor()
        self.editor.save_requested.connect(self.save)
        self.editor.cancel_requested.connect(self.refresh)
        self.editor.remove_requested.connect(self.remove)
        self.editor.dirty_changed.connect(self.dirty)
        panes.addWidget(self.editor)
        panes.setSizes([900, 430])
        panes.setStretchFactor(0, 1)
        panes.setStretchFactor(1, 0)

        bottom = layout(horizontal=True, margins=(3, 8, 3, 10))
        self.db_icon = label("")
        self.db_icon.setPixmap(icon("db", "#198263").pixmap(16, 16))
        self.db_icon.setToolTip(str(DATA / "inventory.sqlite3"))
        bottom.addWidget(self.db_icon)
        self.message = label("")
        self.message.setMinimumWidth(0)
        bottom.addWidget(self.message, 1)
        self.activity = QProgressBar()
        self.activity.setRange(0, 0)
        self.activity.setFixedSize(135, 5)
        self.activity.hide()
        bottom.addWidget(self.activity)
        self.settings_button = button("Scan settings", self.settings, "adapter", "link")
        bottom.addWidget(self.settings_button)
        body.addLayout(bottom)
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.summary)
        for keys, action in (("Ctrl+S", self.save), ("Ctrl+F", self.search.setFocus),
                             ("Ctrl+N", self.add_button.click), ("F5", self.scan_button.click)):
            QShortcut(QKeySequence(keys), self, activated=action)
        self.refresh()
        self.summary()

    def summary(self):
        report = self.db.get("report", {})
        if not report:
            self.message.setText("Local library   ·   Scan folders or add a manual entry")
            return
        kind = "Last scan" if report["scan"] else "Imported report"
        warning = "   ·   Warnings in scan settings" if report["warnings"] else ""
        self.message.setText(f"{kind}   {local_time(report['time'])}    ·    "
                             f"{len(report['roots'])} folders{warning}")

    def notify(self, text):
        self.message.setText(text)
        self.timer.start(4500)

    def dirty(self, changed):
        self.setWindowModified(changed)

    def error(self, text):
        QMessageBox.warning(self, "Model Inventory", str(text))

    def confirm(self):
        if not self.editor.dirty:
            return True
        answer = QMessageBox.question(self, "Unsaved changes", "Save changes to this entry?",
                                      QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
                                      QMessageBox.Save)
        if answer == QMessageBox.Save:
            return self.save()
        if answer == QMessageBox.Discard:
            self.refresh()
            return True
        return False

    def refresh(self):
        self.entries = self.db.entries()
        self.by_id = {e.id: e for e in self.entries}
        # Match against the entire library, even when only adapters are visible.
        self.matches = {e.id: candidates(e, self.entries) for e in self.entries}
        for combo, key in zip(self.filters[1:], ("Role", "App")):
            combo.blockSignals(True)
            previous, prompt = combo.currentText(), combo.itemText(0)
            combo.clear()
            combo.addItem(prompt)
            combo.addItems(sorted({e[key] for e in self.entries if e[key]}, key=str.casefold))
            combo.setCurrentIndex(max(0, combo.findText(previous)))
            combo.blockSignals(False)
        self.render()

    def filter_state(self):
        return (self.search.text(), *(combo.currentIndex() for combo in self.filters[1:]))

    def restore_filters(self, state):
        for widget, value in zip(self.filters, state):
            widget.blockSignals(True)
            if widget == self.search:
                widget.setText(value)
            else:
                widget.setCurrentIndex(value)
            widget.blockSignals(False)

    def filter_changed(self, *_):
        requested = self.filter_state()
        if self.editor.dirty:
            self.restore_filters(self.previous_filters)
            if not self.confirm():
                return
            self.restore_filters(requested)
        self.render()

    def set_tab(self, index):
        if self.confirm():
            self.tab = index
            self.render()
        else:
            self.tabs[self.tab].setChecked(True)

    def clear_filters(self):
        if self.confirm():
            self.tab = 0
            self.restore_filters(("", 0, 0))
            self.render()

    def sort(self, col):
        if self.confirm():
            self.reverse = not self.reverse if self.order == col else False
            self.order = col
            self.render()

    def render(self):
        groups = [self.entries, [e for e in self.entries if e.gaps and not e.missing],
                  [e for e in self.entries if e.edited], [e for e in self.entries if e.missing]]
        if self.tab == 3 and not groups[3]:
            self.tab = 0
        for i, name in enumerate(("All entries", "Needs review", "Manual edits", "Not seen")):
            tab = self.tabs[i]
            tab.setText(f" {name}  {len(groups[i])}")
            tab.setChecked(i == self.tab)
            tab.setIcon(icon(("grid", "alert", "edit", "clock")[i], BLUE if i == self.tab else MUTED))
        self.tabs[3].setVisible(bool(groups[3]))
        self.previous_filters = self.filter_state()
        text, role, app = self.previous_filters
        words = text.casefold().split()
        rows = []
        for e in groups[self.tab]:
            if role and e["Role"] != self.filters[1].currentText():
                continue
            if app and e["App"] != self.filters[2].currentText():
                continue
            if words:
                fields = (e.detected.keys() | e.overrides.keys()) - {"CompatibleLocalModels"}
                haystack = " ".join([e.notes, self.matches[e.id]] + [e[k] for k in fields]).casefold()
                if not all(word in haystack for word in words):
                    continue
            rows.append(e)
        key = (lambda e: e["Name"].casefold(), lambda e: e["Role"], lambda e: e["Family"].casefold(),
               lambda e: e["Variant"].casefold(), lambda e: self.matches[e.id].casefold(),
               lambda e: int(e["Bytes"] or -1), lambda e: status(e)[0])[self.order]
        rows.sort(key=lambda e: (key(e), e["Name"].casefold()), reverse=self.reverse)
        if self.order in (3, 4):
            rows.sort(key=lambda e: not key(e))
        header = self.table.horizontalHeader()
        header.setSortIndicator(self.order, Qt.DescendingOrder if self.reverse else Qt.AscendingOrder)
        header.setSortIndicatorShown(True)
        if not any(e.id == self.selected for e in rows):
            self.selected = rows[0].id if rows else None
        self.table.fill(rows, self.selected, self.matches)
        self.no_rows.setVisible(not rows)
        self.table.setVisible(bool(rows))
        self.no_rows.setText("No entries match these filters." if self.entries else
                             "Scan your folders, import a report, or add an entry.")
        self.count.setText(f"Showing {len(rows)} of {len(self.entries)} entries")
        self.clear_button.setVisible(bool(any(self.previous_filters) or self.tab))
        self.editor.load(self.by_id.get(self.selected), self.entries)
        self.dirty(False)

    def pick(self, entry_id):
        if entry_id == self.selected and not self.editor.creating:
            return
        was_dirty = self.editor.dirty
        if not self.confirm():
            self.table.select_entry(None if self.editor.creating else self.selected)
            return
        self.selected = entry_id
        if was_dirty:
            self.render()
        else:
            self.editor.load(self.by_id[entry_id], self.entries)

    def create(self):
        if self.confirm():
            self.table.clearSelection()
            self.editor.load(None, self.entries, creating=True)

    def save(self):
        ed = self.editor
        if self.process or not (ed.dirty or ed.creating):
            return True
        try:
            self.selected = self.db.save(ed.entry, *ed.snapshot(), reset=ed.reset_requested)
        except ERRORS as exc:
            self.error(exc)
            return False
        if ed.creating:
            self.tab = 0
            self.restore_filters(("", 0, 0))
        self.refresh()
        self.notify("Entry saved locally")
        return True

    def remove(self):
        if QMessageBox.question(self, "Remove entry", "Remove this manual entry and its notes? "
                                "The file on disk will be kept.", QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes:
            self.db.remove_manual(self.editor.entry)
            self.refresh()

    def settings(self):
        dialog = ScanSettings(self, self.db.get("options", {}), self.db.get("report", {}))
        if dialog.exec():
            self.db.set("options", dialog.settings())
            self.notify("Settings saved for the next scan")

    def import_report(self):
        if not self.confirm():
            return
        name, _ = QFileDialog.getOpenFileName(self, "Merge all-models.csv", "", "CSV reports (*.csv)")
        if name:
            try:
                result = self.db.ingest(Path(name))
                self.refresh()
                self.notify(f"Merged {result['count']} entries. Manual edits retained.")
            except ERRORS as exc:
                self.error(exc)

    def export(self):
        if not self.confirm():
            return
        name, _ = QFileDialog.getSaveFileName(self, "Export entire library",
                                              "inventory-edited.csv", "CSV (*.csv)")
        if name:
            try:
                export_csv(Path(name), self.entries)
                self.notify(f"Exported {len(self.entries)} entries")
            except ERRORS as exc:
                self.error(exc)

    def busy(self, active):
        self.timer.stop()
        for control in (self.add_button, self.import_button, self.settings_button, self.editor):
            control.setEnabled(not active)
        self.scan_button.setText("Cancel scan" if active else "Scan now")
        self.activity.setVisible(active)

    def scan(self):
        if self.process:
            self.cancelled = True
            self.process.kill()
            return
        if not self.confirm():
            return
        try:
            self.temp = TemporaryDirectory(prefix="model-inventory-")
            options = Path(self.temp.name) / "options.json"
            options.write_text(json.dumps(self.db.get("options", {})), encoding="utf-8")
        except ERRORS as exc:
            self.error(exc)
            return
        self.busy(True)
        self.cancelled = False
        self.message.setText("Discovering model folders…")
        p = self.process = QProcess(self)
        p.readyReadStandardOutput.connect(self.progress)
        p.finished.connect(self.finished)
        p.errorOccurred.connect(self.process_error)
        powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        p.start(str(powershell), ["-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                                  "Bypass", "-File", str(RESOURCE / "scan.ps1"), self.temp.name])

    def progress(self):
        for text in bytes(self.process.readAllStandardOutput()).decode("utf-8", "replace").splitlines():
            if text.startswith("Scanning "):
                self.message.setText(text)

    def process_error(self, error):
        if error == QProcess.FailedToStart:
            self.finished(-1)

    def finished(self, code, *_):
        process, self.process = self.process, None
        process.deleteLater()
        self.busy(False)
        try:
            if self.cancelled:
                self.notify("Scan cancelled. Library unchanged.")
                return
            if code:
                error = bytes(process.readAllStandardError()).decode("utf-8", "replace")
                raise ValueError(error[:1600] or process.errorString())
            result = self.db.ingest(Path(self.temp.name) / "all-models.csv", scan=True)
            self.refresh()
            self.summary()
            if result["warnings"] or not result["count"]:
                self.error("Scan completed. " + (result["warnings"][:1200] or
                           "No entries found. Check your scan settings. Previous entries were retained."))
        except ERRORS as exc:
            self.summary()
            self.error(f"Could not complete scan.\n\n{exc}")
        finally:
            self.temp.cleanup()
            self.temp = None

    def closeEvent(self, event):
        if self.process:
            if QMessageBox.question(self, "Scan running", "Cancel this scan and close?") != QMessageBox.Yes:
                event.ignore()
                return
            self.cancelled = True
            self.process.kill()
            self.process.waitForFinished()
        if not self.confirm():
            event.ignore()


def main():
    app = QApplication(sys.argv)
    app.setStyle(QStyleFactory.create("Fusion"))
    app.setStyleSheet(STYLE)
    app.setWindowIcon(logo(128))
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(DATA / "inventory.lock"))
        if not lock.tryLock(100):
            QMessageBox.information(None, "Model Inventory", "Could not lock the library. Check whether Model Inventory is already running.")
            return 1
        db = Inventory(DATA / "inventory.sqlite3")
        report = initial_report()
        if report and not db.get("report") and not db.entries():
            try:
                db.ingest(report)
            except ERRORS as exc:
                QMessageBox.warning(None, "Report import failed", str(exc))
        window = Window(db)
        window.show()
        result = app.exec()
        db.db.close()
        return result
    except ERRORS as exc:
        QMessageBox.critical(None, "Could not open library", str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
