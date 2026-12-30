import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from inventory import ADAPTER, Inventory
from scanner import HF, OLLAMA, external_paths, scan


class ScannerTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.db = Inventory(":memory:")
        self.addCleanup(self.db.db.close)

    def run_scan(self, roots):
        with patch("scanner.discover", return_value=roots):
            scan(self.root, {}, lambda message: None)
        result = self.db.ingest(self.root / "all-models.csv", scan=True)
        self.assertEqual(result["warnings"], "")
        return self.db.entries()

    def test_safetensors_metadata_and_nested_roots(self):
        folder = self.root / "models"
        folder.mkdir()
        header = json.dumps({"__metadata__": {"ss_sd_model_name": "Pony XL.safetensors"},
                             "block.lora_down.weight": {"shape": [16, 32]}}).encode()
        (folder / "Style.safetensors").write_bytes(struct.pack("<Q", len(header)) + header)
        (folder / "optimizer.pt").touch()
        entry, = self.run_scan({folder: ("ComfyUI", "Files"), self.root: ("Extra", "Files")})
        self.assertEqual((entry["Role"], entry["Family"], entry["Variant"], entry["TrainingBase"]),
                         (ADAPTER, "SDXL", "Pony", "Pony XL.safetensors"))

    def test_gguf_metadata_and_snapshot_shards(self):
        def string(data):
            return struct.pack("<Q", len(data)) + data

        folder = self.root / "models--org--Example/snapshots/abc"
        folder.mkdir(parents=True)
        data = (struct.pack("<4sIQQ", b"GGUF", 3, 0, 2)
                + string(b"tokens") + struct.pack("<IIQ", 9, 8, 1) + string(b"word")
                + string(b"general.architecture") + struct.pack("<I", 8) + string(b"qwen3"))
        for i in (1, 2):
            (folder / f"model-{i:05d}-of-00002.gguf").write_bytes(data)
        entry, = self.run_scan({self.root: (HF, "HF")})
        self.assertEqual((entry["Name"], entry["Family"], entry["Revision"]),
                         ("org/Example / model", "Qwen 3", "abc"))
        self.assertEqual(len(entry.shards), 2)
        self.assertEqual(int(entry["Bytes"]), 2 * len(data))

    def test_ollama_layers_and_missing_blob(self):
        manifest = self.root / "manifests/registry.ollama.ai/library/llama3/latest"
        manifest.parent.mkdir(parents=True)
        blobs = self.root / "blobs"
        blobs.mkdir()
        (blobs / ("sha256-" + "a" * 64)).write_bytes(b"adapter")
        manifest.write_text(json.dumps({"layers": [
            {"digest": "sha256:" + "a" * 64, "mediaType": "application/vnd.ollama.image.adapter"},
            {"digest": "sha256:" + "b" * 64}]}))
        model, adapter = self.run_scan({self.root: (OLLAMA, "Ollama")})
        self.assertEqual(model["Name"], "llama3:latest")
        self.assertIn("1 missing blobs", model["Evidence"])
        self.assertEqual((adapter["Role"], adapter["TrainingBase"]), (ADAPTER, model["Name"]))

    def test_comfyui_external_paths(self):
        (self.root / "extra_model_paths.yaml").write_text(
            "custom:\n  base_path: shared\n  loras: styles\n  checkpoints: |\n    xl\n    flux\n")
        self.assertEqual(list(external_paths(self.root)),
                         [self.root / "shared" / name for name in ("styles", "xl", "flux")])
