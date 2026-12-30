from html import escape
import ntpath
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QLineEdit, QPlainTextEdit, QScrollArea,
    QWidget, QFileDialog, QSizePolicy, QTreeWidget, QTreeWidgetItem, QHeaderView,
)

from inventory import ADAPTER, EDITABLE, ROLES, candidates
from theme import AMBER, BLUE, TEXT, icon
from workflows import ROLE_GROUPS
from widgets import Combo, button, label, layout, line, local_time, status


class FilePanel(QWidget):
    """Show individual outputs and weight shards without changing the edit target."""

    def __init__(self):
        super().__init__()
        box = layout(self, gap=5)
        self.toggle = button("", self.expand, "right", "link", BLUE)
        self.toggle.setCheckable(True)
        self.toggle.setStyleSheet(f"text-align: left; color: {BLUE};")
        box.addWidget(self.toggle)
        self.body = QWidget()
        body = layout(self.body, gap=6)
        self.listing = QTreeWidget()
        self.listing.setAccessibleName("Model files and shards")
        self.listing.setHeaderLabels(["File", "Size"])
        self.listing.setRootIsDecorated(False)
        self.listing.setUniformRowHeights(True)
        self.listing.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        header = self.listing.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.resizeSection(1, 92)
        self.listing.currentItemChanged.connect(self.show_file)
        body.addWidget(self.listing)
        self.description = label("", "muted", True)
        body.addWidget(self.description)
        copy = layout(horizontal=True)
        self.path = QLineEdit()
        self.path.setReadOnly(True)
        self.path.setAccessibleName("Selected file path")
        copy.addWidget(self.path, 1)
        copy.addWidget(button("Copy path", lambda: QGuiApplication.clipboard().setText(self.path.text()),
                              kind="link"))
        body.addLayout(copy)
        self.scope = label("Edits below apply to the whole snapshot.", wrap=True)
        body.addWidget(self.scope)
        box.addWidget(self.body)
        box.addWidget(line())
        self.entry = None

    def load(self, entry):
        self.entry = entry
        self.toggle.setChecked(False)
        self.expand(False)
        self.listing.clear()
        self.setVisible(bool(entry and (entry.members or entry.file_count > 1)))
        if not self.isHidden():
            self.toggle.setText(f"Files and shards  ·  {entry.file_count} files  ·  "
                                f"{int(entry['Bytes']) / 2**30:.3f} GiB")
            self.scope.setVisible(bool(entry.members))
            absent = sum(m.file_count for m in entry.members if m.missing)
            scope = "Edits below apply to the whole snapshot."
            if absent and not entry.missing:
                scope += f"\n{absent} not seen in the last scan and excluded from the total size."
            self.scope.setText(scope)

    def expand(self, expanded):
        self.body.setVisible(expanded)
        self.toggle.setIcon(icon("down" if expanded else "right", BLUE))
        if not expanded or self.listing.topLevelItemCount():
            return
        for path, size, member in self.entry.files():
            name = ntpath.relpath(path, self.entry["Path"]).replace("\\", "/")
            if member.file_count > 1 and not member.shards:
                name = f"{member['Name']} ({member.file_count} shards)"
            if member.missing:
                name = "Not seen · " + name
            size_text = f"{size / 2**20:,.1f} MiB" if size < 2**30 else f"{size / 2**30:.2f} GiB"
            item = QTreeWidgetItem([name, size_text])
            item.setToolTip(0, path)
            item.setToolTip(1, f"{size:,} bytes")
            item.setData(0, Qt.UserRole, (member, path))
            self.listing.addTopLevelItem(item)
        self.listing.setFixedHeight(32 + min(6, self.listing.topLevelItemCount()) * 28)
        self.listing.setCurrentItem(self.listing.topLevelItem(0))

    def show_file(self, item, previous):
        if not item:
            return
        member, path = item.data(0, Qt.UserRole)
        self.path.setText(path)
        self.path.setCursorPosition(0)
        self.path.setToolTip(path)
        info = [member["Format"], member["Family"], member["Variant"], member["Confidence"]]
        if member.missing:
            info.append("Not seen in the last scan")
        text = "  ·  ".join(filter(None, info))
        if member.file_count > 1 and not member.shards:
            text += "\nScan again to capture individual shard names."
        if self.entry.members and member.edited:
            text += "\n" + "  ·  ".join(f"{k}  {v}" for k, v in member.overrides.items())
            if member.notes:
                text += "\n" + member.notes
        self.description.setText(text.strip())


class Editor(QFrame):
    workflow_requested = Signal(object)
    save_requested = Signal()
    cancel_requested = Signal()
    remove_requested = Signal()
    dirty_changed = Signal(bool)

    def __init__(self):
        super().__init__(objectName="card")
        self.setMinimumWidth(368)
        self.entry = None
        self.loading = True
        self.creating = False
        self.dirty = False
        outer = layout(self, gap=0)
        header = layout(horizontal=True, margins=(20, 15, 18, 15))
        self.heading = label("Metadata", "heading")
        header.addWidget(self.heading)
        header.addStretch()
        self.badge = label("")
        header.addWidget(self.badge)
        outer.addLayout(header)
        outer.addWidget(line())
        self.empty = label("Select an entry to view its metadata.")
        self.empty.setAlignment(Qt.AlignCenter)
        outer.addWidget(self.empty, 1)
        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        paper = QWidget(objectName="paper")
        scroll.setWidget(paper)
        outer.addWidget(scroll, 1)
        body = layout(paper, margins=(19, 15, 19, 16), gap=13)
        self.workflow_links = label("", "info", True)
        self.workflow_links.setTextFormat(Qt.RichText)
        self.workflow_links.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.workflow_links.linkActivated.connect(self.open_workflow)
        body.addWidget(self.workflow_links)
        self.files = FilePanel()
        body.addWidget(self.files)
        self.path_row = QWidget()
        path_box = layout(self.path_row, gap=5)
        path_box.addWidget(label("Model file (optional)", "caption"))
        file_row = layout(horizontal=True)
        self.file = QLineEdit(placeholderText="Choose a file or leave blank")
        self.file.textChanged.connect(self.changed)
        file_row.addWidget(self.file)
        file_row.addWidget(button("Browse", self.browse, "folder"))
        path_box.addLayout(file_row)
        body.addWidget(self.path_row)
        self.fields = {}
        self.labels = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        for key, title, row, col, span, hint in [
            ("Name", "Name", 0, 0, 2, "Model or adapter name"),
            ("Role", "Role", 1, 0, 1, "Choose a role"),
            ("Family", "Family", 1, 1, 1, "Type or choose"),
            ("Variant", "Variant", 2, 0, 1, "Optional"),
            ("TrainingBase", "Training base", 2, 1, 1, "Optional"),
            ("App", "Source", 3, 0, 1, "Application"),
            ("Format", "Format", 3, 1, 1, "File format"),
        ]:
            title_widget = self.labels[key] = label(title, "caption")
            if key == "Name":
                edit = QLineEdit(placeholderText=hint)
                edit.textChanged.connect(self.changed)
            else:
                edit = Combo(ROLES if key == "Role" else [], editable=key != "Role")
                if edit.isEditable():
                    edit.lineEdit().setPlaceholderText(hint)
                edit.currentTextChanged.connect(self.changed)
            self.fields[key] = edit
            edit.setMinimumWidth(40)
            edit.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            edit.setAccessibleName(title)
            grid.addWidget(title_widget, row*3, col, 1, span)
            grid.addWidget(edit, row*3+1, col, 1, span)
            grid.setRowMinimumHeight(row*3+2, 2)
        body.addLayout(grid)
        notes = layout(gap=5)
        notes.addWidget(label("Notes", "caption"))
        self.notes = QPlainTextEdit(placeholderText="Add a source link, trigger words, or other details…")
        self.notes.setFixedHeight(83)
        self.notes.setAccessibleName("Notes")
        self.notes.textChanged.connect(self.changed)
        notes.addWidget(self.notes)
        body.addLayout(notes)
        self.matches = label("", "info", True)
        self.matches.setToolTip("Candidate models only. Check tensor shapes, target modules and loader support.")
        body.addWidget(self.matches)
        self.details = QWidget()
        details = layout(self.details, gap=8)
        details.addWidget(line())
        scan = layout(horizontal=True)
        scan.addWidget(label("Scan details", "caption"))
        scan.addStretch()
        self.confidence = label("")
        scan.addWidget(self.confidence)
        details.addLayout(scan)
        self.detected = label("", "muted", True)
        details.addWidget(self.detected)
        self.evidence = label("", "muted", True)
        details.addWidget(self.evidence)
        self.path = QLineEdit()
        self.path.setReadOnly(True)
        self.path.setAccessibleName("File path")
        path = layout(horizontal=True)
        path.addWidget(self.path, 1)
        path.addWidget(button("Copy path", self.copy_path, kind="link"))
        details.addLayout(path)
        self.last_seen = label("", "muted", True)
        details.addWidget(self.last_seen)
        body.addWidget(self.details)
        self.remove = button("Remove manual entry", self.remove_requested.emit, kind="link")
        body.addWidget(self.remove)
        body.addStretch()

        self.actions = QWidget()
        actions = layout(self.actions, gap=0)
        actions.addWidget(line())
        footer = layout(horizontal=True, margins=(17, 13, 17, 14))
        self.restore = button("Use scan values", self.reset, "reset", "link")
        self.restore.setToolTip("Restore all detected fields. Keeps your notes until you change them.")
        footer.addWidget(self.restore)
        footer.addStretch()
        self.cancel = button("Cancel", self.cancel_requested.emit)
        footer.addWidget(self.cancel)
        self.save = button("Save changes", self.save_requested.emit, "check", "primary")
        self.save.setToolTip("Save changes  (Ctrl+S)")
        footer.addWidget(self.save)
        actions.addLayout(footer)
        outer.addWidget(self.actions)
        outer.setContentsMargins(1, 1, 1, 1)
        self.load(None, [])

    def copy_path(self):
        QGuiApplication.clipboard().setText(self.path.text())

    def show_workflows(self, uses):
        self.workflow_uses = uses
        self.workflow_links.setVisible(bool(self.entry and self.entry["Role"] in ROLE_GROUPS))
        lines = [f"<b>Workflows &nbsp;·&nbsp; {len(uses)}</b>"]
        for index, use in enumerate(uses):
            lines.append(f'<a href="{index}" title="{escape(str(use.path))}" '
                         f'style="color:{BLUE}">{escape(use.title)}</a>')
        if not uses:
            lines.append("No matching workflows")
        self.workflow_links.setText("<br>".join(lines))

    def open_workflow(self, index):
        self.workflow_requested.emit(self.workflow_uses[int(index)].path)

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select model file")
        if path:
            file = Path(path)
            self.file.setText(str(file))
            if not self.fields["Name"].text():
                self.fields["Name"].setText(file.stem)
            self.fields["Format"].setCurrentText(file.suffix.lstrip("."))

    def values(self):
        return {k: (w.text() if k == "Name" else w.currentText()).strip()
                for k, w in self.fields.items()}

    def snapshot(self):
        return self.values(), self.notes.toPlainText(), self.file.text().strip()

    def populate(self, values):
        for key, widget in self.fields.items():
            value = values[key]
            if key == "Name":
                widget.setText(value)
                widget.setCursorPosition(0)
            else:
                if key == "Role" and widget.findText(value) < 0:
                    widget.addItem(value)
                widget.setCurrentText(value)
                if widget.isEditable():
                    widget.lineEdit().setCursorPosition(0)

    def load(self, entry, entries, creating=False, default_role="Model", workflows=()):
        self.loading = True
        self.entry = entry
        self.creating = creating
        self.reset_requested = False
        active = bool(creating or entry)
        self.empty.setVisible(not active)
        self.scroll.setVisible(active)
        self.actions.setVisible(active)
        self.heading.setText("Add entry" if creating else "Metadata")
        self.badge.setVisible(bool(entry))
        self.dirty = False
        self.show_workflows(workflows)
        self.files.load(entry)
        if not active:
            self.loading = False
            return
        self.path_row.setVisible(creating or not entry.seen)
        self.details.setVisible(bool(entry and entry.seen))
        self.remove.setVisible(bool(entry and not entry.seen))
        self.save.setText("Add entry" if creating else "Save changes")
        for key in set(EDITABLE) - {"Name", "Role"}:
            choices = {e[key] for e in entries if e[key] and e[key] != "Unknown"}
            if key == "TrainingBase":
                choices.update(e["Name"] for e in entries if e["Role"] == "Model" and not e.missing)
            widget = self.fields[key]
            widget.clear()
            widget.addItems(sorted(choices, key=str.casefold))
        values = {k: entry[k] if entry else "" for k in EDITABLE}
        if creating:
            values["Role"] = default_role
        self.populate(values)
        self.notes.setPlainText(entry.notes if entry else "")
        self.file.setText(entry["Path"] if entry else "")
        self.matches.hide()
        if entry:
            title, color, bg = status(entry)
            self.badge.setText("Needs review" if title == "Review" else title)
            self.badge.setStyleSheet(f"color:{color};background:{bg};border-radius:10px;"
                                     "font-size:12px;font-weight:600;padding:4px 10px;")
            match = candidates(entry, entries)
            if match:
                self.matches.setText("Adapter candidates · unverified\n" + match.replace(" | ", "\n"))
                self.matches.show()
            if entry.seen:
                self.confidence.setText(entry["Confidence"] or "Unknown")
                raw = entry.detected
                original = "   ·   ".join(f"{self.labels[k].text()}  {raw[k] or '—'}"
                                           for k in entry.overrides)
                self.detected.setVisible(bool(original))
                self.detected.setText("Original values\n" + original)
                self.evidence.setText(entry["Evidence"] or "No additional metadata detected.")
                self.path.setText(entry["Path"])
                self.path.setToolTip(entry["Path"])
                self.path.setCursorPosition(0)
                seen = f"Last seen {local_time(entry.seen)}   ·   {int(entry['Bytes']):,} bytes"
                if entry["Revision"]:
                    seen += "\nRevision  " + entry["Revision"]
                self.last_seen.setText(seen)
        self.initial = self.snapshot()
        self.loading = False
        self.changed()
        self.scroll.verticalScrollBar().setValue(0)
        if creating:
            self.fields["Name"].setFocus()

    def changed(self, *_):
        if self.loading:
            return
        current = self.snapshot()
        self.dirty = current != self.initial or self.reset_requested
        self.save.setEnabled(self.dirty or self.creating)
        self.cancel.setVisible(self.creating or self.dirty)
        self.restore.setVisible(bool(self.entry and self.entry.seen and
                                     (self.entry.overrides or self.dirty)))
        values = current[0]
        for key in ("Family", "TrainingBase"):
            field = self.fields[key]
            text = values[key].casefold()
            gap = (text in ("", "unknown") or "version unknown" in text)
            if key == "TrainingBase":
                gap = gap and values["Role"] == ADAPTER
                field.lineEdit().setPlaceholderText("Type or choose" if gap else "Optional")
            if field.property("gap") != gap:
                field.setProperty("gap", gap)
                field.style().unpolish(field)
                field.style().polish(field)
            self.labels[key].setStyleSheet(f"color: {AMBER if gap else TEXT};")
        if self.entry and (self.entry["Role"] == ADAPTER or values["Role"] == ADAPTER):
            if current[0] != self.initial[0]:
                self.matches.setText("Save changes to refresh adapter candidates.")
                self.matches.show()
            else:
                self.matches.setVisible(self.entry["Role"] == ADAPTER)
        self.dirty_changed.emit(self.dirty)

    def reset(self):
        self.reset_requested = bool(self.entry.overrides)
        self.populate(self.entry.detected)
        self.changed()
