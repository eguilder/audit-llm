# Model Inventory for Windows

Find local AI models and LoRAs, fill in missing metadata, and keep your corrections across rescans. The PySide6 desktop app stores the library in SQLite and uses [Inventory-AIModels.ps1](Inventory-AIModels.ps1) to scan ComfyUI, Hugging Face, Ollama, Open WebUI, Unsloth, and custom folders.

The scanner reads file names, configuration files, manifests, and bounded GGUF and safetensors metadata. It never loads model weights or executes pickle checkpoints.

![Model Inventory showing LoRA candidates, variants, and the metadata editor with sample data](docs/inventory.png)

## Quick start

Use Windows PowerShell 5.1 with Git and 64-bit Python 3.12 installed. Run these commands in PowerShell from the folder where you want to clone the project.

```powershell
git clone https://github.com/eguilder/audit-llm.git
Set-Location audit-llm
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Select **Scan now** to discover local models. To include a custom directory, open **Scan settings**, select the folder type, choose **Add folder**, and save before scanning.

## Using the library

On first launch the app looks for `AI-Model-Inventory\all-models.csv` beside the executable or up to two folders above it. If there's no report, select **Scan now**, **Import CSV**, or **Add entry**.

- **Models** lists entries with the Model role. **LoRAs** lists LoRAs and adapters alongside their local compatibility suggestions. **Add entry** defaults to the role of the current tab. Search and source filters carry across tabs.
- **All entries** includes every role, including encoders, VAEs, ControlNets and upscalers. Use its role dropdown to focus on a specific component.
- **Files and shards** appears in the metadata panel for grouped models. Expand it to inspect relative filenames, sizes and individual file metadata, or copy a file path. Search includes filenames within groups.
- **Needs review** includes entries with an unknown family or family version, plus LoRAs and adapters missing a training base. The affected controls are amber. Select an entry, type a value or pick a suggestion, then select **Save changes** (Ctrl+S). A completed entry drops out of this view automatically. Variant is optional.
- **Manual edits** includes new entries, notes and overrides. **Use scan values** restores the latest detected fields when saved and keeps notes. **Cancel** discards the current draft.
- **Add entry** (Ctrl+N) works with or without a local file. Pick a file to fill in its name, format and size. A matching future scan of a single-file model will attach to that entry. Only manual entries that have never been scanned can be removed. Removing one leaves its file on disk.
- Use **Ctrl+F** to search, select a role or source to narrow results, or click column headings to sort. Drag the divider to resize the editor. Scroll the editor for scanner evidence, path, last seen time, revision and adapter suggestions.
- **Variant** shows each entry's saved variant. **Compatible local models** shows the strongest candidates for LoRAs and adapters. Hover over a match to see the full list. Filtering to LoRAs still checks the entire library. Saving a metadata change refreshes the list and search results.
- **Scan settings** lists the last report's folders and warnings. Select the type of folder, add any extra paths, then save. **Scan now** (F5) combines these settings with the script's normal discovery. Scans write temporary reports. Cancelled and failed scans leave SQLite unchanged.
- **Import CSV** merges an original scanner `all-models.csv` report, retaining manual edits. **Export CSV** writes the entire library with effective values, notes, manual field names and last-seen status. This expanded export is for analysis. Use the database file for a restorable backup.

## Data and matching

Hugging Face model files in one cache snapshot share a table row. For example, a safetensors model and its ONNX and OpenVINO exports appear under the repository name. Separate cache locations, revisions and roles stay distinct. The size is the sum of the files present in the latest scan. A completely absent snapshot keeps its last recorded sizes.

Editing a grouped row saves corrections and notes for that snapshot. Existing per-file edits remain available in the file list. CSV exports retain the original scanner rows and include snapshot names, notes and overrides separately. For multipart weights imported from older reports, run **Scan now** to collect individual shard names and sizes.

SQLite stores the inventory in `%LOCALAPPDATA%\AI-Model-Inventory\inventory.sqlite3` for the current Windows account. Close the app before copying or restoring this file. Rebuilding the program leaves this file in place.

Scans update detected fields separately from manual corrections. Files are matched by case-insensitive Windows path. Multipart sets and shared Ollama adapter blobs also use the scanner's name and format. A moved or renamed file can appear as a new entry. Replacing a file at the same path can carry previous edits forward. Review the original values if you replace weights.

**Not seen** retains previously scanned entries absent from the most recent completed scan, including folders skipped or unavailable at scan time. Check the scan warnings before drawing conclusions about absent files. Importing an individual CSV never marks other entries as absent.

Adapter matches use the edited family, variant and training base. They are candidates only. Verify loader support, tensor shapes and target modules. Sizes are logical GiB. Shared snapshots, Ollama tags and adapter layers can overlap.

## Run the scanner separately

The PowerShell scanner also works without Python. From the project folder, run

```powershell
.\Inventory-AIModels.ps1
```

For custom folders, replace the example paths with your own.

```powershell
.\Inventory-AIModels.ps1 -ComfyRoot 'D:\ComfyUI' -ExtraModelPath 'E:\Models' -ReportDir '.\AI-Model-Inventory'
```

The default report directory is `AI-Model-Inventory\`. It contains `all-models.csv`, `models.csv`, `loras.csv`, `weight-shards.csv`, `scanned-folders.csv`, and `notes.txt`. Keep `weight-shards.csv` next to `all-models.csv` when importing a multipart inventory. A new standalone scan replaces the reports in the selected directory. Remote APIs and files inside Docker or WSL require separate inspection.

## Build and test

Close any running copy of the packaged app before rebuilding. The build script creates the virtual environment if needed, installs dependencies, and packages the app with PyInstaller.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
.\.venv\Scripts\python.exe -m unittest -v
```

Double-click the generated **Model Inventory.lnk** shortcut or run `dist\Model Inventory\Model Inventory.exe`. Keep the executable and its `_internal` folder together. Rebuild to include changes to the scanner. Tests use temporary databases and synthetic reports.

## Additional PowerShell utilities

| Script | Purpose |
| --- | --- |
| [audit-llm.ps1](audit-llm.ps1) | Report AI storage locations, folder sizes, and free disk space. |
| [audit-models.ps1](audit-models.ps1) | Summarize local Hugging Face and Unsloth cache sizes. |
| [llama-ps.ps1](llama-ps.ps1) | Monitor running llama-server processes every two seconds. Stop with Ctrl+C. |
| [llama-versions.ps1](llama-versions.ps1) | Run discovered llama-server executables and Ollama with `--version`. Use only with trusted installations. |
