import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from app import Window
from inventory import ADAPTER, COLUMNS, EDITABLE, Inventory, candidates, export_csv
from workflows import Workflow, iter_workflows, match_workflows, references, workflow_folders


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
        self.workflow_folders = self.enterContext(patch("workflows.workflow_folders", return_value=set()))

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

    def test_size_sort_preserves_header_spacing_in_both_directions(self):
        app = QApplication.instance() or QApplication([])
        self.scan(row("Small", Bytes="1000"), row("Large", Bytes=str(2**30)))
        window = Window(self.db)
        self.addCleanup(window.close)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.resize(1580, 800)
        window.show()
        app.processEvents()
        table = window.table
        header = table.horizontalHeader()
        col = table.HEADERS.index("GiB")
        width = header.sectionSize(col)
        section = QRect(header.sectionViewportPosition(col), 0, width, header.height())
        for order, first in [(Qt.AscendingOrder, "Small"), (Qt.DescendingOrder, "Large")]:
            QTest.mouseClick(header.viewport(), Qt.LeftButton, pos=section.center())
            self.assertEqual(header.sortIndicatorOrder(), order)
            self.assertEqual(table.item(0, 0).text(), first)
            text, title, arrow = header.section_layout(section, col, header.fontMetrics())
            self.assertEqual(text, "GiB")
            self.assertTrue(section.contains(arrow) and section.contains(title))
            self.assertLess(arrow.right(), title.left())
        QTest.mouseClick(header.viewport(), Qt.LeftButton, pos=QPoint(25, 15))
        _, title, arrow = header.section_layout(QRect(0, 0, 58, 36), 0, header.fontMetrics())
        self.assertGreater(arrow.left(), title.right())

    def test_workflow_tab_search_open_and_reload(self):
        app = QApplication.instance() or QApplication([])
        self.scan(row("Base"), row("Style", Role=ADAPTER), row("Other"))
        self.workflow_folders.return_value = {self.path.parent}
        graph = {"nodes": [
            {"type": "CheckpointLoaderSimple", "widgets_values": ["base.gguf"]},
            {"type": "LoraLoader", "widgets_values": ["Style.gguf", 1, 1]},
            {"type": "LoraLoader", "widgets_values": ["missing.safetensors", 1, 1]},
        ]}
        file = self.path.with_name("Portrait.json")
        file.write_text(json.dumps(graph), encoding="utf-8-sig")
        self.path.with_name("Empty.json").write_text('{"nodes":[]}')
        self.path.with_name("Broken.json").write_text("{")
        self.path.with_name("Unrelated.json").write_text('{"config":true}')
        window = Window(self.db)
        self.addCleanup(window.close)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()
        window.filters[1].setCurrentText("Model")
        window.editor.fields["Name"].setText("Renamed")
        while window.workflow_timer.isActive():
            app.processEvents()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            window.tabs["Workflows"].click()
        self.assertTrue(window.editor.dirty)
        self.assertEqual(window.tab, "All entries")
        window.editor.save.click()
        window.search.setText("Other")
        window.tabs["Workflows"].click()
        table = window.workflow_table
        self.assertEqual(table.rowCount(), 2)
        self.assertEqual(len(window.workflow_warnings), 1)
        self.assertTrue(window.filters[2].isHidden())
        window.search.setText("missing renamed")
        self.assertEqual(table.rowCount(), 1)
        self.assertEqual([table.item(0, i).text() for i in range(3)],
                         ["Portrait", "Renamed", "Style, missing"])
        window.tabs["Models"].click()
        self.assertEqual(window.search.text(), "Other")
        window.tabs["Workflows"].click()
        links = window.workflow_details.findChildren(QPushButton)
        self.assertEqual(len(links), 2)
        next(b for b in links if "Style" in b.accessibleName()).click()
        self.assertEqual(window.editor.entry["Name"], "Style")
        window.tabs["Workflows"].click()
        self.assertEqual(window.search.text(), "missing renamed")
        file.unlink()
        window.reload_button.click()
        while window.workflow_timer.isActive():
            app.processEvents()
        self.assertEqual(table.rowCount(), 0)
        window.clear_button.click()
        self.assertEqual(window.tab, "Workflows")
        self.assertEqual(table.rowCount(), 1)
        self.assertEqual(table.item(0, 0).text(), "Empty")

    def test_workflow_model_families(self):
        app = QApplication.instance() or QApplication([])
        self.scan(row("A", Family="SDXL"), row("B", Family="SDXL"), row("C"),
                  row("Style", Role=ADAPTER, Family="Other"))
        self.workflow_folders.return_value = {self.path.parent}
        graph = {"nodes": [{"type": "Loader", "widgets_values": [f"{name}.gguf"]}
                           for name in ("A", "B", "C", "Style", "Missing")]}
        self.path.with_name("Blend.json").write_text(json.dumps(graph))
        self.path.with_name("Empty.json").write_text('{"nodes":[]}')
        window = Window(self.db)
        self.addCleanup(window.close)
        window.tabs["Workflows"].click()
        while window.workflow_timer.isActive():
            app.processEvents()
        table = window.workflow_table
        self.assertEqual(table.horizontalHeaderItem(3).text(), "Model Family")
        self.assertEqual(table.item(0, 3).text(), "SDXL, Unknown")
        self.assertEqual(table.item(1, 3).text(), "—")
        model = next(e for e in self.db.entries() if e["Name"] == "C")
        self.db.save(model, edit(model, Family="FLUX.1"), "")
        window.refresh()
        window.search.setText("flux.1")
        self.assertEqual(table.rowCount(), 1)
        self.assertEqual(table.item(0, 3).text(), "FLUX.1, SDXL, Unknown")

    def test_workflow_api_and_duplicate_file_matches(self):
        self.scan(row("One", Path=r"C:\models\a\shared.gguf"),
                  row("Two", Path=r"C:\models\b\shared.gguf"), row("Old"))
        self.scan(row("One", Path=r"C:\models\a\shared.gguf"),
                  row("Two", Path=r"C:\models\b\shared.gguf"))
        data = {"1": {"class_type": "UNETLoader", "inputs": {"unet_name": "A/SHARED.gguf"}},
                "2": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "shared.gguf"}},
                "3": {"class_type": "LoraLoader", "inputs": {"lora_name": "Style.safetensors",
                                                            "model": ["1", 0]}},
                "4": {"class_type": "Loader", "inputs": {"model_name": "Old.gguf"}},
                "5": {"class_type": "CLIPTextEncode", "inputs": {"text": "ignore.ckpt"}}}
        refs = references({"prompt": data})
        self.assertEqual(refs, references(data))
        match_workflows([Workflow(self.path, refs)], self.db.library())
        exact, ambiguous, lora, absent = refs
        self.assertEqual(exact.entry["Name"], "One")
        self.assertTrue(ambiguous.ambiguous)
        self.assertIsNone(ambiguous.entry)
        self.assertEqual(lora.group, "LoRAs")
        self.assertIsNone(absent.entry)

    def test_lora_workflows_search_reload_and_navigation(self):
        app = QApplication.instance() or QApplication([])
        self.scan(row("Style", Role=ADAPTER), row("Spare", Role=ADAPTER), row("Base"))
        self.workflow_folders.return_value = {self.path.parent}
        active = {"type": "LoraLoader", "widgets_values": ["style.gguf"]}
        other_path = {"type": "LoraLoader", "widgets_values": ["moved/STYLE.gguf"], "mode": 4}
        first = self.path.with_name("A & B.json")
        first.write_text(json.dumps({"nodes": [other_path, active]}))
        second = self.path.with_name("Portrait.json")
        second.write_text(json.dumps({"nodes": [{**active, "mode": 4}]}))
        window = Window(self.db)
        self.addCleanup(window.close)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()
        window.tabs["LoRAs"].click()
        while window.workflow_timer.isActive():
            app.processEvents()
        table, editor = window.table, window.editor
        col = table.HEADERS.index("Workflows")
        self.assertFalse(table.isColumnHidden(col))
        self.assertEqual(table.item(0, col).text(), "")
        self.assertIn("No matching workflows", editor.workflow_links.text())
        table.sort_requested.emit(col)
        table.sort_requested.emit(col)
        self.assertEqual(table.item(0, col).text(), "A & B\nPortrait (disabled)")
        window.search.setText("portrait")
        self.assertEqual(table.rowCount(), 1)
        self.assertEqual(editor.entry["Name"], "Style")
        self.assertIn("A &amp; B", editor.workflow_links.text())
        editor.notes.setPlainText("Draft")
        window.load_workflows()
        while window.workflow_timer.isActive():
            app.processEvents()
        self.assertEqual(editor.notes.toPlainText(), "Draft")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            editor.workflow_links.linkActivated.emit("1")
        self.assertEqual(window.tab, "LoRAs")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Save):
            editor.workflow_links.linkActivated.emit("1")
        self.assertEqual(window.tab, "Workflows")
        self.assertEqual(window.workflow_table.selected_path, second)
        window.search.setText("Portrait")
        window.tabs["LoRAs"].click()
        editor.workflow_links.linkActivated.emit("0")
        self.assertEqual(window.workflow_table.selected_path, first)
        second.unlink()
        window.reload_button.click()
        while window.workflow_timer.isActive():
            app.processEvents()
        window.tabs["LoRAs"].click()
        self.assertEqual(table.rowCount(), 0)
        window.clear_filters()
        self.assertEqual(table.item(0, col).text(), "A & B")
        window.tabs["Models"].click()
        self.assertFalse(table.isColumnHidden(col))
        self.assertIn("No matching workflows", editor.workflow_links.text())
        window.tabs["All entries"].click()
        self.assertTrue(table.isColumnHidden(col))

    def test_model_workflows_group_files_and_open_matching_graph(self):
        app = QApplication.instance() or QApplication([])
        self.scan(hf("model.safetensors"), hf("model.onnx"), row("Other"))
        self.workflow_folders.return_value = {self.path.parent}
        graph = self.path.with_name("Portrait.json")
        graph.write_text(json.dumps({"nodes": [
            {"type": "CheckpointLoaderSimple", "widgets_values": ["model.safetensors"]},
            {"type": "Loader", "mode": 4, "widgets_values": ["model.onnx"]},
        ]}))
        window = Window(self.db)
        self.addCleanup(window.close)
        window.tabs["Models"].click()
        window.search.setText("portrait")
        while window.workflow_timer.isActive():
            app.processEvents()
        table = window.table
        self.assertEqual(table.rowCount(), 1)
        self.assertEqual(table.item(0, table.WORKFLOWS).text(), "Portrait")
        self.assertEqual(window.editor.entry["Name"], "org/MiniLM")
        self.assertFalse(window.editor.workflow_links.isHidden())
        window.editor.workflow_links.linkActivated.emit("0")
        self.assertEqual(window.tab, "Workflows")
        self.assertEqual(window.workflow_table.selected_path, graph)

    def test_workflow_discovery_and_overlapping_custom_folders(self):
        root = self.path.parent
        folder = root / "ComfyUI-Installs/Local/ComfyUI/user/default/workflows"
        nested = folder / "examples"
        nested.mkdir(parents=True)
        path = nested / "flow.json"
        path.write_text('{"nodes":[]}')
        options = {"ComfyRoot": [str(root)], "WorkflowRoot": [str(nested)]}
        # Use the original discovery function, then restrict reads to the test tree.
        folders = workflow_folders(options, [])
        self.assertTrue({folder, nested} <= folders)
        self.workflow_folders.return_value = {folder, nested}
        warnings = []
        workflow, = iter_workflows(options, [], warnings)
        self.assertEqual(workflow.path, path)
        self.assertEqual(warnings, [])

    def test_workflow_subgraph_overrides_and_disabled_loras(self):
        graph = {"nodes": [
            {"type": "sub", "widgets_values": ["actual.gguf"]},
            {"type": "MarkdownNote", "widgets_values": ["ignore.ckpt"]},
            {"type": "Power Lora Loader (rgthree)", "widgets_values": [
                None, {"on": False, "lora": "a/style.safetensors"},
                {"on": True, "lora": "A\\style.safetensors"}]},
            {"type": "LoraLoaderModelOnly", "mode": 4, "widgets_values": ["off.safetensors"]},
        ], "definitions": {"subgraphs": [
            {"id": "sub", "inputs": [{"name": "unet_name", "linkIds": [22], "type": "COMBO"}],
             "nodes": [{"type": "UNETLoader", "widgets_values": ["default.gguf"],
                        "inputs": [{"name": "unet_name", "widget": {"name": "unet_name"}, "link": 22}]},
                       {"type": "VAELoader", "widgets_values": ["decoder.pt"]}]},
            {"id": "unused", "nodes": [{"type": "UNETLoader", "widgets_values": ["unused.gguf"]}]},
        ]}}
        self.assertEqual([(r.name, r.group, r.disabled) for r in references(graph)],
                         [("actual", "Models", False), ("decoder", "Other components", False),
                          ("style", "LoRAs", False), ("off", "LoRAs", True)])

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
