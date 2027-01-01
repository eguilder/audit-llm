# Model Inventory for Windows

Find local AI models and LoRAs, see which ComfyUI workflows reference them, and keep your metadata corrections across rescans. The PySide6 desktop app stores the library in SQLite and uses its [built-in Python scanner](scanner.py) to scan ComfyUI, Hugging Face, Ollama, Open WebUI, Unsloth, and custom folders.

The scanner reads file names, configuration files, manifests, and bounded GGUF and safetensors metadata. It never loads model weights or executes pickle checkpoints.

![Dark mode with the sample library sorted by GiB and Alpine base selected in the metadata panel](docs/screenshots/inventory.png)

## Quick start

Install Git and 64-bit Python 3.12 on Windows. Run these commands from the folder where you want to clone the project.

```bat
git clone https://github.com/eguilder/audit-llm.git
cd audit-llm
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Select **Scan now** to discover local models. To include a custom directory, open **Scan settings**, select the folder type, choose **Add folder**, and save before scanning.

## Using the library

On first launch the app looks for `AI-Model-Inventory\all-models.csv` beside the executable or up to two folders above it. If there's no report, select **Scan now**, **Import CSV**, or **Add entry**.

- **Models** lists entries with the Model role. **LoRAs** lists LoRAs and adapters alongside their local compatibility suggestions. **Add entry** defaults to the role of the current tab. Search and source filters carry across tabs.
- **Workflows** lists [saved ComfyUI workflows](#comfyui-workflows) with their models and LoRAs. You can also [find workflows from a model or LoRA](#find-workflows-from-a-model-or-lora).
- **All entries** includes every role, including encoders, VAEs, ControlNets and upscalers. Use its role dropdown to focus on a specific component.
- **Files and shards** appears in the metadata panel for grouped models. Expand it to inspect relative filenames, sizes and individual file metadata, or copy a file path. Search includes filenames within groups.
- **Needs review** includes entries with an unknown family or family version, plus LoRAs and adapters missing a training base. The affected controls are amber. Select an entry, type a value or pick a suggestion, then select **Save changes** (Ctrl+S). A completed entry drops out of this view automatically. Variant is optional.
- **Manual edits** includes new entries, notes and overrides. **Use scan values** restores the latest detected fields when saved and keeps notes. **Cancel** discards the current draft.
- **Add entry** (Ctrl+N) works with or without a local file. Pick a file to fill in its name, format and size. A matching future scan of a single-file model will attach to that entry. Only manual entries that have never been scanned can be removed. Removing one leaves its file on disk.
- Use **Ctrl+F** to search, select a role or source to narrow results, or click column headings to sort. Drag the divider to resize the editor. Scroll the editor for scanner evidence, path, last seen time, revision and adapter suggestions.
- **Variant** shows each entry's saved variant. **Compatible local models** shows the strongest candidates for LoRAs and adapters. Hover over a match to see the full list. Filtering to LoRAs still checks the entire library. Saving a metadata change refreshes the list and search results.
- **Scan settings** lists the last report's folders and warnings. Select the type of folder, add any extra paths, then save. **Scan now** (F5) combines these settings with the script's normal discovery. Scans write temporary reports. Cancelled and failed scans leave SQLite unchanged.
- **Import CSV** merges an original scanner `all-models.csv` report, retaining manual edits. Keep any accompanying `weight-shards.csv` beside the report when importing multipart weights. **Export CSV** writes the entire library with effective values, notes, manual field names and last-seen status. This expanded export is for analysis. Use the database file for a restorable backup.

## ComfyUI workflows

The app looks for JSON files in common ComfyUI workflow locations, including `user\<profile>\workflows` and ComfyUI Desktop installs. For other locations, open **Scan settings**, choose **ComfyUI workflows**, add a folder and save. Subfolders are included. Use **Reload workflows** after editing a file in ComfyUI. Workflows are also refreshed at startup and after scans, imports and settings changes.

### Find models and LoRAs in a workflow

In **Workflows**, select a row to see its models, LoRAs and other components, including encoders and VAEs. Choose **View** beside a match to open its inventory entry. This tab has its own search across workflow paths, filenames, inventory names and families.

**Model Family** lists each distinct family referenced by the workflow's models, including disabled models. Click the heading to sort or hover over a cell for the full list. The details panel shows the family for each model. **Unknown** means the model has no match or no recorded family. A dash means the workflow has no model references.

![Mountain sunrise in the Workflows tab, showing Alpine base, the Alpine light and Fog and grain LoRAs, and XL VAE](docs/screenshots/workflows.png)

### Find workflows from a model or LoRA

In **Models** or **LoRAs**, select an entry to see its workflows at the top of the metadata panel. Click a workflow name to open its details. Search by workflow name or click the **Workflows** column to sort by count. Each workflow counts once, even if it references several files in a grouped model. A workflow is marked disabled when all its references to that entry are disabled.

![Alpine base in the Models tab with links to the workflows that use it](docs/screenshots/models.png)

![Alpine light in the LoRAs tab with four workflow links, including a disabled reference in Snowy ridgeline](docs/screenshots/loras.png)

### How workflow matching works

The app reads saved graph and API JSON files up to 16 MiB each. It looks for weight filenames in node widgets and inputs, including nested graphs. Disabled references are labeled. Dynamic selections and custom nodes that store references in other formats may be missed. The app never runs workflows. Workflow data stays in the original files and is separate from the model CSV export.

Matching uses case-insensitive paths and filenames. A unique filename in another folder is labeled **Filename match only**. Ambiguous and unmatched references remain visible. An amber name in the table indicates at least one unresolved reference. Hover over a scan warning count for details about unreadable files.

## Data and matching

Hugging Face model files in one cache snapshot share a table row. For example, a safetensors model and its ONNX and OpenVINO exports appear under the repository name. Separate cache locations, revisions and roles stay distinct. The size is the sum of the files present in the latest scan. A completely absent snapshot keeps its last recorded sizes.

Editing a grouped row saves corrections and notes for that snapshot. Existing per-file edits remain available in the file list. CSV exports retain the original scanner rows and include snapshot names, notes and overrides separately. For multipart weights imported from older reports, run **Scan now** to collect individual shard names and sizes.

SQLite stores the inventory in `%LOCALAPPDATA%\AI-Model-Inventory\inventory.sqlite3` for the current Windows account. Close the app before copying or restoring this file. Rebuilding the program leaves this file in place.

Scans update detected fields separately from manual corrections. Files are matched by case-insensitive Windows path. Multipart sets and shared Ollama adapter blobs also use the scanner's name and format. A moved or renamed file can appear as a new entry. Replacing a file at the same path can carry previous edits forward. Review the original values if you replace weights.

**Not seen** retains previously scanned entries absent from the most recent completed scan, including folders skipped or unavailable at scan time. Check the scan warnings before drawing conclusions about absent files. Importing an individual CSV never marks other entries as absent.

Adapter matches use the edited family, variant and training base. They are candidates only. Verify loader support, tensor shapes and target modules. Sizes are logical GiB. Shared snapshots, Ollama tags and adapter layers can overlap.

## Build and test

Complete the quick start setup and close any running copy of the packaged app before rebuilding. Run these commands from the project folder.

```bat
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --onedir --windowed --name "Model Inventory" --icon docs/app.ico app.py
```

Run `dist\Model Inventory\Model Inventory.exe`. Keep the executable and its `_internal` folder together. The scanner is bundled with the app. Tests use temporary databases and synthetic reports.
