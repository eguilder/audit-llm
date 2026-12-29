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


def hf(file, revision="abc", cache="C", **fields):
    root = f"{cache}:\\hub\\models--org--MiniLM\\snapshots\\{revision}"
    return row("org/MiniLM / " + file.split(".")[0], App="Hugging Face (shared)",
               Revision=revision, Path=root + "\\" + file, Format=file.split(".")[-1], **fields)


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

    def test_snapshot_edits_are_separate_and_survive_partial_rescan(self):
        model = hf("model.safetensors", Family="BERT")
        onnx = hf("onnx\\model_O2.onnx")
        self.scan(model, onnx)
        original = self.db.entries()[1]
        self.db.save(original, edit(original), "File note")
        group, = self.db.library()
        self.assertEqual((group["Name"], group["Family"], group["GiB"]), ("org/MiniLM", "BERT", "2.0"))
        self.assertFalse(group.gaps)
        self.assertTrue(group.edited)
        self.db.save(group, edit(group, Name="My model", Family="Custom"), "Group note")
        self.scan(onnx)
        self.db.db.close()
        self.db = Inventory(self.path)
        group, = self.db.library()
        self.assertEqual((group["Name"], group["Family"], group.notes), ("My model", "Custom", "Group note"))
        self.assertEqual(group["Bytes"], str(2**30))
        self.assertFalse(group.missing)
        self.assertEqual(sum(e.missing for e in group.members), 1)
        self.assertEqual(self.db.entries()[1].notes, "File note")
        output = self.path.with_suffix(".csv")
        export_csv(output, [group])
        with output.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual({r["Path"] for r in rows}, {model["Path"], onnx["Path"]})
        self.assertEqual({r["SnapshotName"] for r in rows}, {"My model"})
        self.scan()
        self.assertTrue(self.db.library()[0].missing)
        self.scan(model, onnx)
        group, = self.db.library()
        self.db.save(group, group.detected, group.notes, reset=True)
        self.assertEqual(self.db.library()[0]["Family"], "BERT")

    def test_snapshot_boundaries(self):
        self.scan(hf("model.safetensors", Family="BERT"), hf("model.onnx", Family="Other"),
                  hf("model.safetensors", revision="xyz"), hf("model.safetensors", cache="D"),
                  hf("adapter.safetensors", Role=ADAPTER), row("Unrelated"))
        rows = self.db.library()
        self.assertEqual(len(rows), 5)
        group, = [e for e in rows if e.members]
        self.assertEqual(group.file_count, 2)
        self.assertEqual(group.gaps, ["Family"])

    def test_snapshot_search_and_shard_panel(self):
        app = QApplication.instance() or QApplication([])
        group = hf("weights", Evidence="2 weight shards.", Bytes="1500")
        sidecar = self.report.with_name("weight-shards.csv")
        with sidecar.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, ["Path", "Name", "Format", "File", "Bytes"])
            writer.writeheader()
            for i in (1, 2):
                writer.writerow(dict(Path=group["Path"], Name=group["Name"], Format=group["Format"],
                                     File=group["Path"] + f"\\model-{i:05d}-of-00002.gguf", Bytes=500*i))
        self.scan(group, hf("onnx\\model_O2.onnx", Bytes="300"), row("Other"))
        window = Window(self.db)
        self.addCleanup(window.close)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()
        app.processEvents()
        self.assertEqual(window.table.rowCount(), 2)
        window.search.setText("model_O2.onnx")
        self.assertEqual(window.table.rowCount(), 1)
        window.search.setText("model-00002-of")
        self.assertEqual(window.editor.entry["Bytes"], "1800")
        panel = window.editor.files
        self.assertTrue(panel.body.isHidden())
        panel.toggle.click()
        self.assertEqual(panel.listing.topLevelItemCount(), 3)
        panel.listing.setCurrentItem(panel.listing.topLevelItem(2))
        self.assertTrue(panel.path.text().endswith("model-00002-of-00002.gguf"))
        self.assertFalse(window.editor.dirty)
        window.search.setText("Other")
        self.assertTrue(panel.isHidden())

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

    def test_model_and_lora_tabs(self):
        app = QApplication.instance() or QApplication([])
        self.scan(row("Base", Family="SDXL"), row("Style", Role=ADAPTER, Family="SDXL"),
                  row("Encoder", Role="Encoder"))
        window = Window(self.db)
        self.addCleanup(window.close)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()
        app.processEvents()
        table = window.table
        matches = table.HEADERS.index("Compatible local models")
        window.filters[1].setCurrentText("Encoder")
        window.tabs["Models"].click()
        self.assertEqual(table.rowCount(), 1)
        self.assertEqual(table.item(0, 0).text(), "Base")
        self.assertTrue(table.isColumnHidden(matches))
        self.assertTrue(window.filters[1].isHidden())
        window.tabs["LoRAs"].click()
        self.assertEqual(table.rowCount(), 1)
        self.assertEqual(table.item(0, 0).text(), "Style")
        self.assertFalse(table.isColumnHidden(matches))
        self.assertIn("Base", table.item(0, matches).text())
        window.search.setText("absent")
        self.assertEqual(table.rowCount(), 0)
        window.clear_button.click()
        self.assertEqual(window.tab, "LoRAs")
        window.add_button.click()
        self.assertEqual(window.editor.values()["Role"], ADAPTER)
        window.editor.fields["Name"].setText("New style")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            window.tabs["Models"].click()
        self.assertTrue(window.tabs["LoRAs"].isChecked())
        self.assertTrue(window.editor.dirty)
        window.editor.save.click()
        self.assertEqual(window.tab, "LoRAs")
        self.assertEqual(table.rowCount(), 2)
        window.editor.fields["Role"].setCurrentText("Model")
        window.editor.save.click()
        self.assertEqual(table.rowCount(), 1)
        window.tabs["Models"].click()
        self.assertEqual(table.rowCount(), 2)
        window.tabs["All entries"].click()
        self.assertEqual(table.rowCount(), 4)
        self.assertFalse(window.filters[1].isHidden())

    def test_editor_review_save_cancel_add_and_reset(self):
        app = QApplication.instance() or QApplication([])
        self.scan(row("Alpha"), row("Bravo"))
        window = Window(self.db)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()
        app.processEvents()
        window.tabs["Needs review"].click()
        editor = window.editor
        editor.fields["Family"].setCurrentText("New family")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            window.table.selectRow(1)
        self.assertEqual(window.table.currentRow(), 0)
        self.assertTrue(editor.dirty)
        editor.save.click()
        self.assertEqual(window.table.rowCount(), 1)
        window.tabs["Manual edits"].click()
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
