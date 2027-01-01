"""Read saved ComfyUI graphs without importing nodes or executing workflows."""
from collections import defaultdict
from dataclasses import dataclass
import json
import ntpath
import os
from pathlib import Path

from inventory import ADAPTER, WEIGHTS, Entry

TEXT_INPUTS = ("text", "prompt", "positive", "negative")
MAX_BYTES = 16 * 1024 * 1024
COMPONENTS = "Other components"
ROLE_GROUPS = {"Model": "Models", ADAPTER: "LoRAs"}
GROUPS = (*ROLE_GROUPS.values(), COMPONENTS)


@dataclass
class Reference:
    filename: str
    inferred_group: str
    disabled: bool
    entry: Entry | None = None
    ambiguous: bool = False
    filename_only: bool = False

    @property
    def group(self):
        if self.entry:
            return ROLE_GROUPS.get(self.entry["Role"], COMPONENTS)
        return self.inferred_group

    @property
    def name(self):
        return self.entry["Name"] if self.entry else ntpath.splitext(ntpath.basename(self.filename))[0]

    @property
    def family(self):
        return (self.entry["Family"].strip() if self.entry else "") or "Unknown"


@dataclass
class Workflow:
    path: Path
    references: list[Reference]

    @property
    def model_families(self):
        families = {}
        for ref in self.references:
            if ref.group == "Models":
                families.setdefault(ref.family.casefold(), ref.family)
        return sorted(families.values(), key=str.casefold)

    def search_text(self):
        terms = [str(self.path)]
        for ref in self.references:
            terms.extend((ref.filename, ref.name))
            if ref.group == "Models" or ref.entry:
                terms.append(ref.family)
            if ref.entry:
                terms.append(ref.entry["Path"])
        return " ".join(terms).casefold()


@dataclass
class WorkflowUse:
    path: Path
    disabled: bool
    filename_only: bool

    @property
    def title(self):
        flags = []
        if self.disabled:
            flags.append("disabled")
        if self.filename_only:
            flags.append("filename match only")
        return self.path.stem + (f" ({', '.join(flags)})" if flags else "")


def group_for(hint):
    hint = hint.casefold()
    if "lora" in hint or "lycoris" in hint:
        return "LoRAs"
    if any(key in hint for key in ("clip", "vae", "encoder", "controlnet", "upscale", "embedding")):
        return COMPONENTS
    return "Models"


def references(data):
    """Return None for unrelated JSON. Prefer instance widget values over graph defaults."""
    if not isinstance(data, dict):
        return None
    graphs = {s["id"]: s for s in data.get("definitions", {}).get("subgraphs", [])}
    found = {}
    remaining = 50000

    def collect(value, hint, disabled):
        if isinstance(value, dict):
            for key, child in value.items():
                if key not in TEXT_INPUTS:
                    collect(child, key if group_for(key) != "Models" else hint,
                            disabled or value.get("on") is False or value.get("enabled") is False)
        elif isinstance(value, list):
            for child in value:
                collect(child, hint, disabled)
        elif isinstance(value, str) and value.lower().endswith(WEIGHTS):
            if "\n" in value or "://" in value:
                return
            key = ntpath.normpath(value).casefold()
            if key not in found or found[key].disabled:
                found[key] = Reference(value, group_for(hint), disabled)

    def visit(graph, overrides, disabled, stack):
        nonlocal remaining
        for node in graph["nodes"]:
            # Repeated instances can expand a small graph exponentially.
            remaining -= 1
            if remaining < 0:
                raise ValueError("Too many nested nodes")
            kind = node.get("type", "")
            if "note" in kind.casefold() or "textencode" in kind.casefold():
                continue
            off = disabled or node.get("mode") in (2, 4)
            values = node.get("widgets_values") or []
            widgets = [i for i in node.get("inputs") or [] if i.get("widget")]
            if kind in graphs:
                if kind in stack:
                    continue
                sub = graphs[kind]
                # Some versions omit hidden widgets from the instance input list.
                slots = [i for i in sub.get("inputs", [])
                         if i.get("type") in ("INT", "FLOAT", "BOOLEAN", "STRING", "COMBO")]
                if len(slots) != len(values):
                    slots = widgets
                by_name = {i["name"]: v for i, v in zip(slots, values)}
                for i in widgets:
                    if i.get("link") in overrides:
                        by_name[i["name"]] = overrides[i["link"]]
                linked = {link: by_name[i["name"]] for i in sub.get("inputs", [])
                          if i["name"] in by_name for link in i.get("linkIds") or []}
                visit(sub, linked, off, stack | {kind})
            elif isinstance(values, list):
                for index, value in enumerate(values):
                    widget = widgets[index] if index < len(widgets) else {}
                    value = overrides.get(widget.get("link"), value)
                    name = widget.get("name", "")
                    if name not in TEXT_INPUTS:
                        collect(value, name if group_for(name) != "Models" else kind, off)
            else:
                collect(values, kind, off)

    if isinstance(data.get("nodes"), list):
        visit(data, {}, False, set())
    else:
        prompt = data.get("prompt", data)
        if not isinstance(prompt, dict):
            return None
        nodes = [n for n in prompt.values() if isinstance(n, dict) and "class_type" in n]
        if not nodes:
            return None
        for node in nodes:
            collect(node.get("inputs", {}), node["class_type"], False)
    return list(found.values())


def workflow_folders(options, roots):
    home = Path.home()
    installs = {home / "ComfyUI", home / "Documents/ComfyUI", Path("D:/ComfyUI"),
                Path("D:/Comfy-Desktop"), *(Path(p) for p in options.get("ComfyRoot", []))}
    for var in ("LOCALAPPDATA", "APPDATA"):
        if var in os.environ:
            installs.add(Path(os.environ[var]) / "ComfyUI")
    for path in map(Path, roots):
        if (path.name.casefold() == "models" and "comfy" in str(path).casefold()
                and path.is_absolute() and not path.drive.startswith("\\")):
            installs.add(path.parent)
    folders = set(map(Path, options.get("WorkflowRoot", [])))
    for base in installs:
        if base.name.casefold() == "models":
            base = base.parent
        if base.name.casefold() == "comfyui-shared":
            base = base.parent
        for app in (base, base / "ComfyUI", *base.glob("ComfyUI-Installs/*/ComfyUI")):
            folders.update(app.glob("user/*/workflows"))
            if (app / "workflows").is_dir():
                folders.add(app / "workflows")
    return folders


def iter_workflows(options, roots, warnings):
    """Yield a workflow or None per JSON file so the UI can process scans in batches."""
    seen = set()
    for folder in workflow_folders(options, roots):
        if not folder.is_dir():
            warnings.append(f"Folder unavailable · {folder}")
            continue
        for directory, dirs, files in os.walk(folder, onerror=lambda exc: warnings.append(str(exc))):
            dirs[:] = [name for name in dirs if not (Path(directory) / name).is_junction()]
            for name in files:
                path = Path(directory) / name
                if path.suffix.casefold() != ".json" or path in seen:
                    continue
                seen.add(path)
                refs = None
                try:
                    with path.open("rb") as stream:
                        raw = stream.read(MAX_BYTES + 1)
                    if len(raw) > MAX_BYTES:
                        raise ValueError("Workflow exceeds 16 MiB")
                    refs = references(json.loads(raw))
                except (OSError, ValueError, AttributeError, TypeError, KeyError, RecursionError) as exc:
                    warnings.append(f"{path} · {exc}")
                yield Workflow(path, refs) if refs is not None else None


def match_workflows(workflows, entries):
    """Resolve filenames and index each model or LoRA once per saved workflow."""
    files = defaultdict(list)
    for entry in entries:
        for path, _, member in entry.files():
            if path and not member.missing:
                key = ntpath.normpath(path).casefold()
                files[ntpath.basename(key)].append((key, entry))
    uses = defaultdict(list)
    for workflow in sorted(workflows, key=lambda w: (w.path.stem.casefold(), w.path)):
        matched = {}
        for ref in workflow.references:
            key = ntpath.normpath(ref.filename).casefold()
            choices = files[ntpath.basename(key)]
            exact = [(path, e) for path, e in choices if path == key or path.endswith("\\" + key)]
            ref.filename_only = False
            if exact or ntpath.isabs(key):
                choices = exact
            elif len(choices) == 1:
                ref.filename_only = True
            ref.ambiguous = len(choices) > 1
            ref.entry = choices[0][1] if len(choices) == 1 else None
            if ref.entry and ref.entry["Role"] in ROLE_GROUPS:
                use = matched.setdefault(ref.entry.id, WorkflowUse(workflow.path, True, True))
                use.disabled &= ref.disabled
                use.filename_only &= ref.filename_only
        for uid, use in matched.items():
            uses[uid].append(use)
    return uses
