"""Windows desktop inventory for local models and ComfyUI workflows."""
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from PySide6.QtCore import Qt, QProcess, QTimer, QLockFile, QSignalBlocker
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import (
    QApplication, QFrame, QLineEdit, QMainWindow, QMessageBox,
    QSplitter, QStackedWidget, QWidget, QFileDialog, QProgressBar,
)

from editor import Editor
from inventory import Inventory, candidates, export_csv
from theme import GREEN, apply_theme, icon, logo
from workflows import ROLE_GROUPS, iter_workflows, match_workflows
from workflow_view import WorkflowDetails, WorkflowTable
from widgets import (Combo, ScanSettings, Table, LibraryTabs, button, label, layout, local_time,
                     status)

RESOURCE = Path(__file__).resolve().parent
HOME = Path(sys.executable).parent if getattr(sys, "frozen", False) else RESOURCE
DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "AI-Model-Inventory"
ERRORS = (OSError, sqlite3.Error, ValueError, OverflowError)
ROLE_TABS = {tab: role for role, tab in ROLE_GROUPS.items()}
ALL = "All entries"
WORKFLOWS = "Workflows"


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
        self.tab = ALL
        self.selected = None
        self.workflows = []
        self.workflow_timer = QTimer(self)
        self.workflow_timer.timeout.connect(self.read_workflows)
        self.workflow_warnings = []
        self.other_search = ""
        self.process: QProcess | None = None
        self.temp: TemporaryDirectory[str] | None = None
        canvas = QWidget()
        canvas.setObjectName("canvas")
        self.setCentralWidget(canvas)
        base = layout(canvas, gap=0)
        bar = QFrame()
        bar.setObjectName("bar")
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
        self.add_button = button("Add entry", self.create_entry, "add")
        header.addWidget(self.add_button)
        self.scan_button = button("Scan now", self.scan, "scan", "primary")
        header.addWidget(self.scan_button)
        base.addWidget(bar)

        body = layout(margins=(22, 20, 22, 0), gap=0)
        base.addLayout(body, 1)
        panes = QSplitter(Qt.Orientation.Horizontal)
        panes.setHandleWidth(17)
        panes.setChildrenCollapsible(False)
        body.addWidget(panes)
        card = QFrame()
        card.setObjectName("card")
        card.setMinimumWidth(595)
        library = layout(card, margins=(1, 1, 1, 1), gap=0)
        panes.addWidget(card)
        self.tab_bar = LibraryTabs()
        self.tab_bar.requested.connect(self.set_tab)
        self.tabs = self.tab_bar.buttons
        library.addWidget(self.tab_bar)
        filters = layout(horizontal=True, margins=(18, 13, 18, 16), gap=10)
        self.search = QLineEdit(placeholderText="Search names, families, paths, notes…")
        self.entry_prompt = self.search.placeholderText()
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self.filter_changed)
        self.filters = (self.search, Combo(["All roles"]), Combo(["All sources"]))
        filters.addWidget(self.search, 1)
        for combo, width in zip(self.filters[1:], (152, 180)):
            combo.setAccessibleName(combo.itemText(0))
            combo.setFixedWidth(width)
            combo.currentIndexChanged.connect(self.filter_changed)
            filters.addWidget(combo)
        self.reload_button = button("Reload workflows", self.load_workflows, "scan")
        filters.addWidget(self.reload_button)
        library.addLayout(filters)
        self.previous_filters = ("", 0, 0)
        self.table = Table()
        self.table.picked.connect(self.pick)
        self.table.sort_requested.connect(self.sort)
        library.addWidget(self.table, 1)
        self.workflow_table = WorkflowTable()
        library.addWidget(self.workflow_table, 1)
        self.no_rows = label("No entries match these filters.")
        self.no_rows.setAlignment(Qt.AlignmentFlag.AlignCenter)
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
        self.warning_note = label("")
        foot.addWidget(self.warning_note)
        library.addLayout(foot)
        self.editor = Editor()
        self.editor.workflow_requested.connect(self.view_workflow)
        self.editor.save_requested.connect(self.save)
        self.editor.cancel_requested.connect(self.refresh)
        self.editor.remove_requested.connect(self.remove)
        self.editor.dirty_changed.connect(self.dirty)
        self.details = QStackedWidget()
        self.details.addWidget(self.editor)
        self.workflow_details = WorkflowDetails()
        self.workflow_table.picked.connect(self.workflow_details.load)
        self.workflow_details.open_entry.connect(self.view_entry)
        self.details.addWidget(self.workflow_details)
        panes.addWidget(self.details)
        panes.setSizes([900, 430])
        panes.setStretchFactor(0, 1)
        panes.setStretchFactor(1, 0)

        bottom = layout(horizontal=True, margins=(3, 8, 3, 10))
        self.db_icon = label("")
        self.db_icon.setPixmap(icon("db", GREEN).pixmap(16, 16))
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
            QShortcut(keys, self, action)
        self.refresh()
        self.load_workflows()
        self.summary()

    def load_workflows(self):
        self.reload_button.setEnabled(False)
        self.reload_button.setText("Loading…")
        self.pending_workflows = []
        self.pending_warnings = []
        roots = self.db.get("report", {}).get("roots", [])
        self.workflow_scan = iter_workflows(self.db.get("options", {}), roots, self.pending_warnings)
        self.workflow_timer.start(0)

    def read_workflows(self):
        deadline = monotonic() + 0.012
        try:
            for workflow in self.workflow_scan:
                if workflow:
                    self.pending_workflows.append(workflow)
                if monotonic() >= deadline:
                    return
        except OSError as exc:
            self.pending_warnings.append(str(exc))
        self.workflow_timer.stop()
        self.workflows = self.pending_workflows
        self.workflow_warnings = self.pending_warnings
        self.reload_button.setEnabled(True)
        self.reload_button.setText("Reload workflows")
        self.workflow_uses = match_workflows(self.workflows, self.entries)
        # A background refresh must never replace an open metadata draft.
        self.tab_bar.counts[WORKFLOWS] = len(self.workflows)
        self.tab_bar.update_labels()
        if self.tab == WORKFLOWS or (self.tab in ROLE_TABS and not self.editor.dirty and not self.editor.creating):
            self.render_library()
        else:
            self.table.show_workflows(self.workflow_uses)
            if self.editor.entry:
                self.editor.show_workflows(self.workflow_uses.get(self.editor.entry.id, ()))

    def view_workflow(self, path):
        if self.confirm():
            self.workflow_table.selected_path = path
            self.other_search = ""
            self.set_tab(WORKFLOWS)

    def view_entry(self, entry_id):
        self.selected = entry_id
        self.other_search = ""
        self.restore_filters((self.search.text(), 0, 0))
        self.set_tab(ALL)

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
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(self, "Unsaved changes", "Save changes to this entry?",
                                      buttons.Save | buttons.Discard | buttons.Cancel, buttons.Save)
        if answer == buttons.Save:
            return self.save()
        if answer == buttons.Discard:
            self.refresh()
            return True
        return False

    def refresh(self):
        self.entries = self.db.library()
        self.by_id = {e.id: e for e in self.entries}
        self.workflow_uses = match_workflows(self.workflows, self.entries)
        # Match against the entire library, even when only adapters are visible.
        self.matches = {e.id: candidates(e, self.entries) for e in self.entries}
        for combo, key in zip(self.filters[1:], ("Role", "App")):
            with QSignalBlocker(combo):
                previous, prompt = combo.currentText(), combo.itemText(0)
                combo.clear()
                combo.addItem(prompt)
                combo.addItems(sorted({e[key] for e in self.entries if e[key]}, key=str.casefold))
                combo.setCurrentIndex(max(0, combo.findText(previous)))
        self.render_library()

    def filter_state(self) -> tuple[str, int, int]:
        search, role, source = self.filters
        return search.text(), role.currentIndex(), source.currentIndex()

    def restore_filters(self, state: tuple[str, int, int]):
        search, role, source = self.filters
        with QSignalBlocker(search), QSignalBlocker(role), QSignalBlocker(source):
            search.setText(state[0])
            role.setCurrentIndex(state[1])
            source.setCurrentIndex(state[2])

    def filter_changed(self, *_):
        requested = self.filter_state()
        if self.editor.dirty:
            self.restore_filters(self.previous_filters)
            if not self.confirm():
                return
            self.restore_filters(requested)
        self.render_library()

    def set_tab(self, name):
        if name == self.tab:
            return
        if self.confirm():
            if WORKFLOWS in (self.tab, name):
                with QSignalBlocker(self.search):
                    saved = self.search.text()
                    self.search.setText(self.other_search)
                    self.other_search = saved
            self.tab = name
            self.render_library()
        else:
            self.tabs[self.tab].setChecked(True)

    def clear_filters(self):
        if self.tab == WORKFLOWS:
            self.search.clear()
            return
        if self.confirm():
            if self.tab not in ROLE_TABS:
                self.tab = ALL
            self.restore_filters(("", 0, 0))
            self.render_library()

    def sort(self, col):
        if self.confirm():
            self.reverse = not self.reverse if self.order == col else False
            self.order = col
            self.render_library()

    def render_library(self):
        groups = {
            ALL: self.entries,
            WORKFLOWS: self.workflows,
            **{name: [e for e in self.entries if e["Role"] == role]
               for name, role in ROLE_TABS.items()},
            "Needs review": [e for e in self.entries if e.gaps and not e.missing],
            "Manual edits": [e for e in self.entries if e.edited],
            "Not seen": [e for e in self.entries if e.missing],
        }
        if self.tab == "Not seen" and not groups[self.tab]:
            self.tab = ALL
        self.tab_bar.update_counts(self.tab, groups)
        workflows = self.tab == WORKFLOWS
        self.filters[1].setVisible(not workflows and self.tab not in ROLE_TABS)
        self.filters[2].setVisible(not workflows)
        prompt = {WORKFLOWS: "Search workflows, models, LoRAs, paths…",
                  "Models": "Search models, workflows, families, paths…",
                  "LoRAs": "Search LoRAs, workflows, models, paths…"}.get(self.tab, self.entry_prompt)
        self.search.setPlaceholderText(prompt)
        self.reload_button.setVisible(workflows)
        self.add_button.setVisible(not workflows)
        self.details.setCurrentWidget(self.workflow_details if workflows else self.editor)
        self.size_note.setVisible(not workflows)
        self.warning_note.setVisible(workflows and bool(self.workflow_warnings))
        if workflows:
            self.render_workflows()
            return
        self.workflow_table.hide()
        self.table.set_role_view(ROLE_TABS.get(self.tab))
        if self.table.isColumnHidden(self.order):
            self.order, self.reverse = 0, False
        self.previous_filters = self.filter_state()
        text, role, app = self.previous_filters
        if self.tab in ROLE_TABS:
            role = 0
        words = text.casefold().split()
        rows = []
        for e in groups[self.tab]:
            if role and e["Role"] != self.filters[1].currentText():
                continue
            if app and e["App"] != self.filters[2].currentText():
                continue
            if words:
                haystack = e.search_text() + " " + self.matches[e.id].casefold()
                if self.tab in ROLE_TABS:
                    haystack += " " + " ".join(use.path.name.casefold() for use in self.workflow_uses.get(e.id, ()))
                if not all(word in haystack for word in words):
                    continue
            rows.append(e)
        key = (lambda e: e["Name"].casefold(), lambda e: e["Role"], lambda e: e["Family"].casefold(),
               lambda e: e["Variant"].casefold(), lambda e: self.matches[e.id].casefold(),
               lambda e: int(e["Bytes"] or -1), lambda e: status(e)[0],
               lambda e: len(self.workflow_uses.get(e.id, ())))[self.order]
        rows.sort(key=lambda e: (key(e), e["Name"].casefold()), reverse=self.reverse)
        if self.order in (3, 4):
            rows.sort(key=lambda e: not key(e))
        header = self.table.horizontalHeader()
        direction = Qt.SortOrder.DescendingOrder if self.reverse else Qt.SortOrder.AscendingOrder
        header.setSortIndicator(self.order, direction)
        header.setSortIndicatorShown(True)
        if not any(e.id == self.selected for e in rows):
            self.selected = rows[0].id if rows else None
        self.table.fill(rows, self.selected, self.matches)
        self.table.show_workflows(self.workflow_uses)
        self.no_rows.setVisible(not rows)
        self.table.setVisible(bool(rows))
        self.no_rows.setText("No entries match these filters." if self.entries else
                             "Scan your folders, import a report, or add an entry.")
        noun = {"Models": "models", "LoRAs": "LoRAs"}.get(self.tab, "entries")
        self.count.setText(f"Showing {len(rows)} of {len(groups[self.tab])} {noun}")
        self.clear_button.setVisible(bool(text or role or app or self.tab not in (ALL, *ROLE_TABS)))
        self.editor.load(self.by_id.get(self.selected), self.entries,
                         workflows=self.workflow_uses.get(self.selected, ()))
        self.dirty(False)

    def render_workflows(self):
        words = self.search.text().casefold().split()
        rows = []
        for workflow in self.workflows:
            text = workflow.search_text()
            if all(word in text for word in words):
                rows.append(workflow)
        self.table.hide()
        self.workflow_table.fill(rows)
        self.workflow_table.setVisible(bool(rows))
        self.no_rows.setVisible(not rows)
        if self.workflows:
            self.no_rows.setText("No workflows match your search.")
        elif self.workflow_timer.isActive():
            self.no_rows.setText("Looking for ComfyUI workflows…")
        else:
            self.no_rows.setText("No workflows found.\nAdd a ComfyUI workflows folder in Scan settings.")
        self.count.setText(f"Showing {len(rows)} of {len(self.workflows)} workflows")
        self.clear_button.setVisible(bool(self.search.text()))
        self.warning_note.setText(f"{len(self.workflow_warnings)} scan warnings")
        self.warning_note.setToolTip("\n".join(self.workflow_warnings[:10]))

    def pick(self, entry_id):
        if entry_id == self.selected and not self.editor.creating:
            return
        was_dirty = self.editor.dirty
        if not self.confirm():
            self.table.select_entry(None if self.editor.creating else self.selected)
            return
        self.selected = entry_id
        if was_dirty:
            self.render_library()
        else:
            self.editor.load(self.by_id[entry_id], self.entries,
                             workflows=self.workflow_uses.get(entry_id, ()))

    def create_entry(self):
        if self.tab == WORKFLOWS:
            return
        if self.confirm():
            self.table.clearSelection()
            self.editor.load(None, self.entries, creating=True, default_role=ROLE_TABS.get(self.tab, "Model"))

    def save(self):
        ed = self.editor
        if self.tab == WORKFLOWS or self.process or not (ed.dirty or ed.creating):
            return True
        try:
            self.selected = self.db.save(ed.entry, *ed.snapshot(), reset=ed.reset_requested)
        except ERRORS as exc:
            self.error(exc)
            return False
        if ed.creating:
            if ROLE_TABS.get(self.tab) != ed.values()["Role"]:
                self.tab = ALL
            self.restore_filters(("", 0, 0))
        self.refresh()
        self.notify("Entry saved locally")
        return True

    def remove(self):
        buttons = QMessageBox.StandardButton
        if QMessageBox.question(self, "Remove entry", "Remove this manual entry and its notes? "
                                "The file on disk will be kept.", buttons.Yes | buttons.No,
                                buttons.No) == buttons.Yes:
            self.db.remove_manual(self.editor.entry)
            self.refresh()

    def settings(self):
        dialog = ScanSettings(self, self.db.get("options", {}), self.db.get("report", {}))
        if dialog.exec():
            self.db.set("options", dialog.settings())
            self.load_workflows()
            self.notify("Settings saved. Workflow folders refreshed automatically.")

    def import_report(self):
        if not self.confirm():
            return
        name, _ = QFileDialog.getOpenFileName(self, "Merge all-models.csv", "", "CSV reports (*.csv)")
        if name:
            try:
                result = self.db.ingest(Path(name))
                self.refresh()
                self.load_workflows()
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
            if self.temp is not None:
                self.temp.cleanup()
                self.temp = None
            self.error(exc)
            return
        self.busy(True)
        self.cancelled = False
        self.message.setText("Discovering model folders…")
        p = self.process = QProcess(self)
        p.readyReadStandardOutput.connect(self.progress)
        p.finished.connect(self.finished)
        p.errorOccurred.connect(self.process_error)
        args = [] if getattr(sys, "frozen", False) else [str(Path(__file__).resolve())]
        p.start(sys.executable, [*args, "--scan", self.temp.name])

    def progress(self):
        if self.process is None:
            return
        output = bytes(self.process.readAllStandardOutput().data())
        for text in output.decode("utf-8", "replace").splitlines():
            if text.startswith("Scanning "):
                self.message.setText(text)

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.finished(-1)

    def finished(self, code, *_):
        process, temp = self.process, self.temp
        if process is None or temp is None:
            return
        self.process = self.temp = None
        process.deleteLater()
        self.busy(False)
        try:
            if self.cancelled:
                self.notify("Scan cancelled. Library unchanged.")
                return
            if code:
                error = bytes(process.readAllStandardError().data()).decode("utf-8", "replace")
                error_file = Path(temp.name) / "error.txt"
                if error_file.is_file():
                    error = error_file.read_text(encoding="utf-8")
                raise ValueError(error[:1600] or process.errorString())
            result = self.db.ingest(Path(temp.name) / "all-models.csv", scan=True)
            self.refresh()
            self.load_workflows()
            self.summary()
            if result["warnings"] or not result["count"]:
                self.error("Scan completed. " + (result["warnings"][:1200] or
                           "No entries found. Check your scan settings. Previous entries were retained."))
        except ERRORS as exc:
            self.summary()
            self.error(f"Could not complete scan.\n\n{exc}")
        finally:
            temp.cleanup()

    def closeEvent(self, event):
        if self.process:
            answer = QMessageBox.question(self, "Scan running", "Cancel this scan and close?")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            # The scan can finish while the confirmation dialog is open.
            process = self.process
            if process is not None:
                self.cancelled = True
                process.kill()
                process.waitForFinished()
        if not self.confirm():
            event.ignore()
            return
        self.workflow_timer.stop()


def scan_worker(report):
    from scanner import scan

    def progress(message):
        if sys.stdout:
            sys.stdout.buffer.write((message + "\n").encode("utf-8"))
            sys.stdout.buffer.flush()

    options = json.loads((report / "options.json").read_text(encoding="utf-8"))
    try:
        scan(report, options, progress)
    except Exception as exc:
        # Windowed builds can run without a standard error stream.
        (report / "error.txt").write_text(str(exc), encoding="utf-8")
        return 1
    return 0


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--scan":
        return scan_worker(Path(sys.argv[2]))
    app = QApplication(sys.argv)
    apply_theme(app)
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
