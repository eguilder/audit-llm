import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from app import Window
from inventory import ADAPTER, COLUMNS, EDITABLE, Inventory, candidates, export_csv


def row(name="Example", **values):
    data = dict.fromkeys(COLUMNS, "")
    data.update(Name=name, App="ComfyUI", Role="Model", Family="Unknown",
                Format="gguf", Bytes=str(2**30), Path=f"C:\\models\\{name}.gguf")
    data.update(values)
    return data


def edit(entry, **fields):
    return {**{k: entry[k] for k in EDITABLE}, **fields}


class InventoryTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.sqlite3"
        self.db = Inventory(self.path)
        self.addCleanup(lambda: self.db.db.close())
        self.report = self.path.with_name("all-models.csv")

    def scan(self, *rows, scan=True):
        with self.report.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        self.db.ingest(self.report, scan=scan)

    def test_rescan_restart_and_reset(self):
        self.scan(row())
        e, = self.db.entries()
        self.db.save(e, edit(e, Family="SDXL", Variant="Pony"), "Δ notes")
        self.db.db.close()
        self.db = Inventory(self.path)
        self.scan(row(Family="Other", Evidence="New", Path=e["Path"].lower()))
        saved, = self.db.entries()
        self.assertEqual((saved.id, saved["Family"], saved["Evidence"], saved.notes),
                         (e.id, "SDXL", "New", "Δ notes"))
        self.assertFalse(saved.gaps)
        self.scan(row(Family="SDXL"))
        same, = self.db.entries()
        self.db.save(same, edit(same), "update")
        self.scan(row())
        again, = self.db.entries()
        self.assertEqual(again["Family"], "SDXL")
        self.db.save(again, again.detected, again.notes, reset=True)
        reset, = self.db.entries()
        self.assertEqual(reset.notes, "update")
        self.assertEqual(reset.overrides, {})
        self.assertEqual(reset.gaps, ["Family"])

    def test_manual_file_is_adopted_and_pathless_entry_survives(self):
        values = dict(Name="Alias", Role="Model", Family="Custom")
        uid = self.db.save(None, values, "notes", row()["Path"])
        with self.assertRaises(ValueError):
            self.db.save(None, values, "", row()["Path"])
        self.db.save(None, values, "")
        self.scan(row())
        adopted, manual = self.db.entries()
        self.assertEqual(adopted.id, uid)
        self.assertEqual(adopted["Name"], "Alias")
        self.assertEqual(adopted["Format"], "gguf")
        self.assertIsNone(manual.seen)
        self.db.remove_manual(adopted)
        self.db.remove_manual(manual)
        self.assertEqual(len(self.db.entries()), 1)

    def test_atomic_failures_partial_import_and_absence(self):
        self.scan(row())
        with self.assertRaises(ValueError):
            self.scan(row("New"), row("bad", Bytes="x"))
        e, = self.db.entries()
        self.assertFalse(e.missing)
        self.scan(row("New"), scan=False)
        self.assertFalse(any(x.missing for x in self.db.entries()))
        self.scan()
        self.assertTrue(all(x.missing for x in self.db.entries()))
        self.scan(row())
        self.assertEqual([x.missing for x in self.db.entries()], [False, True])

    def test_distinct_shards_and_tags(self):
        rows = [row(n, Path="C:\\weights", Evidence="3 weight shards. Test") for n in ("q4", "q8")]
        rows += [row(n, Path="C:\\blob", Format="Ollama blob") for n in ("tag1", "tag2")]
        self.scan(*rows)
        self.scan(*reversed(rows))
        self.assertEqual(len(self.db.entries()), 4)

    def test_edit_updates_shortlist_and_export(self):
        self.scan(row("Adapter", Role=ADAPTER), row("Base", Family="SDXL", Variant="Pony"))
        adapter, model = self.db.entries()
        self.assertEqual(adapter.gaps, ["Family", "TrainingBase"])
        fields = edit(adapter, Family="SDXL", TrainingBase="Base.gguf", Variant="Pony")
        self.db.save(adapter, fields, "line 1\nline 2")
        output = self.path.with_suffix(".csv")
        export_csv(output, self.db.entries())
        with output.open(encoding="utf-8-sig", newline="") as stream:
            item = next(csv.DictReader(stream))
        self.assertEqual(item["Notes"], "line 1\nline 2")
        self.assertEqual(item["CompatibleLocalModels"],
                         "Training-base name match: Base | Same variant candidates: Base")
        self.db.save(model, edit(model, Family="Other"), "")
        entries = self.db.entries()
        self.assertEqual(candidates(entries[0], entries), "No matching family found locally")

    def test_variant_and_compatible_columns_follow_edits_and_filters(self):
        app = QApplication.instance() or QApplication([])
        self.scan(row("Adapter", Role=ADAPTER, Family="SDXL", Variant="Pony",
                      CompatibleLocalModels="StaleCandidate"),
                  row("Base", Family="SDXL", Variant="Pony"),
                  row("Other", Family="SDXL", Variant="Illustrious"))
        window = Window(self.db)
        self.addCleanup(window.close)
        table = window.table
        variant = table.HEADERS.index("Variant")
        matches = table.HEADERS.index("Compatible local models")
        self.assertEqual(table.item(1, matches).text(), "")
        table.sort_requested.emit(variant)
        self.assertEqual(table.item(0, variant).text(), "Illustrious")
        table.sort_requested.emit(matches)
        self.assertEqual(table.item(0, 0).text(), "Adapter")
        window.filters[1].setCurrentText(ADAPTER)
        self.assertEqual(table.rowCount(), 1)
        self.assertTrue(table.item(0, matches).text().startswith("Same variant candidates: Base"))
        self.assertIn("Other", table.item(0, matches).toolTip())
        window.editor.fields["Variant"].setCurrentText("Illustrious")
        window.editor.save.click()
        self.assertEqual(table.item(0, variant).text(), "Illustrious")
        self.assertTrue(table.item(0, matches).text().startswith("Same variant candidates: Other"))
        window.search.setText("Base")
        self.assertEqual(table.rowCount(), 1)
        window.search.setText("StaleCandidate")
        self.assertEqual(table.rowCount(), 0)

    def test_editor_review_save_cancel_add_and_reset(self):
        app = QApplication.instance() or QApplication([])
        self.scan(row("Alpha"), row("Bravo"))
        window = Window(self.db)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()
        app.processEvents()
        window.tabs[1].click()
        editor = window.editor
        editor.fields["Family"].setCurrentText("New family")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            window.table.selectRow(1)
        self.assertEqual(window.table.currentRow(), 0)
        self.assertTrue(editor.dirty)
        editor.save.click()
        self.assertEqual(window.table.rowCount(), 1)
        window.tabs[2].click()
        self.assertEqual(editor.entry["Family"], "New family")
        editor.restore.click()
        editor.save.click()
        self.assertEqual(window.table.rowCount(), 0)
        window.add_button.click()
        editor.fields["Name"].setText("Manual")
        editor.notes.setPlainText("test text")
        editor.save.click()
        self.assertEqual(editor.entry.notes, "test text")
        self.assertEqual(window.table.rowCount(), 3)
        window.close()


if __name__ == "__main__":
    unittest.main()
