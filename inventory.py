"""SQLite inventory, scanner report ingestion and effective adapter matches."""
import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import ntpath
from pathlib import Path
import re
import sqlite3

ADAPTER = "LoRA/Adapter"
WEIGHTS = (".safetensors", ".gguf", ".ckpt", ".pt", ".pth", ".bin", ".onnx", ".sft", ".ggml", ".npz")
ROLES = ("Model", ADAPTER, "Encoder", "VAE", "ControlNet", "Upscaler", "Auxiliary")
EDITABLE = ("Name", "Role", "Family", "Variant", "TrainingBase", "App", "Format")
COLUMNS = ("App", "Name", "Role", "Family", "Variant", "GiB", "Bytes", "Format",
           "TrainingBase", "Confidence", "Evidence", "CompatibleLocalModels", "Revision", "Path")


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def identity(data, *, multipart=False):
    # The scanner reports a directory for multipart weights, and a shared blob
    # can represent a different attachment on each Ollama tag.
    path = ntpath.normcase(ntpath.normpath(data["Path"])).casefold()
    if multipart or re.match(r"^\d+ weight shards\.", data["Evidence"]) or data["Format"] == "Ollama blob":
        return "|".join((path, data["Name"].casefold(), data["Format"].casefold()))
    return path


@dataclass
class Entry:
    id: int
    detected: dict
    overrides: dict
    notes: str
    seen: str | None
    missing: bool
    members: tuple = ()
    shards: tuple = ()

    def __getitem__(self, key):
        return self.overrides.get(key, self.detected.get(key, ""))

    @property
    def edited(self):
        return bool(self.overrides or self.notes or not self.seen or any(m.edited for m in self.members))

    @property
    def file_count(self):
        if self.members:
            return sum(m.file_count for m in self.members)
        count = re.match(r"^(\d+) weight shards\.", self["Evidence"])
        return int(count[1]) if count else 1

    def files(self):
        """Yield paths and logical sizes, expanding real multipart weights once."""
        for member in self.members or (self,):
            if member.shards:
                for path, size in member.shards:
                    yield path, size, member
            else:
                yield member["Path"], int(member["Bytes"] or 0), member

    def search_text(self):
        terms = []
        for entry in (self, *self.members):
            fields = (entry.detected.keys() | entry.overrides.keys()) - {"CompatibleLocalModels"}
            terms.append(entry.notes)
            terms.extend(entry[k] for k in fields)
            terms.extend(path for path, _ in entry.shards)
        return " ".join(terms).casefold()

    @property
    def gaps(self):
        family = self["Family"].casefold()
        gaps = []
        if family in ("", "unknown") or "version unknown" in family:
            gaps.append("Family")
        if self["Role"] == ADAPTER and self["TrainingBase"].casefold() in ("", "unknown"):
            gaps.append("TrainingBase")
        return gaps


def snapshot_root(entry):
    """Only group scanned models under the same physical Hugging Face revision."""
    if not entry.seen or entry["Role"] != "Model":
        return None
    path = ntpath.normpath(entry["Path"])
    match = re.match(r"^(.*?\\models--[^\\]+)(?:\\snapshots\\([^\\]+))?(?=\\|$)", path, re.I)
    if match and match[2] and match[2].casefold() == entry["Revision"].casefold():
        return match[0]
    if (match and not match[2] and not entry["Revision"]
            and entry.detected["App"] == "Hugging Face (shared)"):
        return match[1]
    return None


def snapshot_entry(root, members, edits):
    members.sort(key=lambda e: (e.missing, e["Path"].casefold(), e["Name"].casefold()))
    active = [e for e in members if not e.missing] or members
    size = sum(int(e["Bytes"]) for e in active)
    repo_dir = ntpath.dirname(ntpath.dirname(root)) if active[0]["Revision"] else root
    repo = ntpath.basename(repo_dir)[8:].replace("--", "/")
    formats = sorted({e["Format"] for e in active if e["Format"]}, key=str.casefold)

    def consensus(key, fallback):
        values = [e for e in active if e[key] and e[key].casefold() != "unknown"]
        preferred = [e for e in values if key in e.overrides] or values
        if len({e[key].casefold() for e in preferred}) == 1:
            return preferred[0][key]
        return fallback

    family = consensus("Family", "Unknown")
    evidence = next((e for e in active if e["Family"] == family), None)
    confidence = evidence["Confidence"] if evidence else "Unknown"
    if evidence and "Family" in evidence.overrides:
        confidence = "Manual file edit"
    data = dict.fromkeys(COLUMNS, "")
    data.update(Name=repo, Role="Model", Family=family, Variant=consensus("Variant", ""),
                Format=", ".join(formats), App=active[0]["App"], Path=root,
                Revision=active[0]["Revision"], Bytes=str(size), GiB=str(round(size / 2**30, 3)),
                Confidence=confidence,
                Evidence=evidence["Evidence"] if evidence else "Files report different model families.")
    return Entry(min(e.id for e in members), data, json.loads(edits["overrides"]) if edits else {},
                 edits["notes"] if edits else "", max(e.seen for e in active),
                 all(e.missing for e in members), members=tuple(members))


def candidates(adapter, entries):
    """Apply the script's shortlist rules to edited metadata, excluding absent files."""
    if adapter["Role"] != ADAPTER:
        return ""
    if adapter["Confidence"] == "Manifest":
        return adapter["TrainingBase"]
    family = adapter["Family"].casefold()
    if "Family" in adapter.gaps or "name/metadata" in family:
        return "Unknown - inspect model card or training metadata"
    models = [e for e in entries if not e.missing and e["Role"] == "Model"
              and e["Family"].casefold() == family]
    if not models:
        return "No matching family found locally"

    def names(items):
        return "; ".join(sorted({e["Name"] for e in items}, key=str.casefold))

    base = re.sub(r"\.(safetensors|ckpt|gguf|bin)$", "",
                  ntpath.basename(adapter["TrainingBase"]), flags=re.I).casefold()
    exact = names(e for e in models if e["Name"].casefold() == base
                  or e["Name"].split(" / ")[-1].casefold() == base)
    same = [e for e in models if adapter["Variant"]
            and e["Variant"].casefold() == adapter["Variant"].casefold()]
    parts = []
    if exact:
        parts.append("Training-base name match: " + exact)
    if same:
        parts.append("Same variant candidates: " + names(same))
        other = names(e for e in models if e not in same)
        if other:
            parts.append("Other same-family (unverified): " + other)
    else:
        parts.append("Family only (unverified): " + names(models))
    return " | ".join(parts)


def read_report(path, *, allow_empty=False):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames and allow_empty:
            return []
        if tuple(reader.fieldnames or []) != COLUMNS:
            raise ValueError("Select the scanner's original all-models.csv report.")
        rows = list(reader)
    if not rows and not allow_empty:
        raise ValueError("The selected report has no entries.")
    keys = set()
    for i, row in enumerate(rows, 2):
        if (None in row or None in row.values() or not row["Path"].strip()
                or not row["Name"].strip() or not row["Role"].strip()
                or not row["Bytes"].isascii() or not row["Bytes"].isdigit()):
            raise ValueError(f"Invalid inventory row {i}.")
        # Older reports can use a comma decimal separator.
        row["GiB"] = str(round(int(row["Bytes"]) / 2**30, 3))
        key = identity(row)
        if key in keys:
            raise ValueError(f"Duplicate inventory item on row {i} of the report.")
        keys.add(key)
    parts = defaultdict(list)
    sidecar = path.with_name("weight-shards.csv")
    if sidecar.is_file():
        with sidecar.open(encoding="utf-8-sig", newline="") as stream:
            for part in csv.DictReader(stream):
                if (not all(part.get(k) for k in ("Path", "Name", "Format", "File", "Bytes"))
                        or not part["Bytes"].isdecimal()
                        or ntpath.normcase(ntpath.dirname(part["File"])) != ntpath.normcase(part["Path"])):
                    raise ValueError("Invalid weight-shards.csv report.")
                key = identity(part, multipart=True)
                parts[key].append((part["File"], int(part["Bytes"])))
    for row in rows:
        files = parts.get(identity(row))
        if files and row["Evidence"].startswith(f"{len(files)} weight shards.") and (
                sum(size for _, size in files) == int(row["Bytes"])):
            row["_shards"] = sorted(files)
    return rows


def export_csv(path, entries):
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, COLUMNS + ("Notes", "ManualFields", "LastSeen", "Status",
                                                   "SnapshotName", "SnapshotNotes", "SnapshotOverrides"))
        writer.writeheader()
        for item in entries:
            for e in item.members or (item,):
                row = {k: e[k] for k in COLUMNS}
                row.update(CompatibleLocalModels=candidates(e, entries), Notes=e.notes,
                           ManualFields=", ".join(e.overrides), LastSeen=e.seen,
                           Status="Not seen" if e.missing else "Scanned" if e.seen else "Manual")
                if item.members:
                    row.update(SnapshotName=item["Name"], SnapshotNotes=item.notes,
                               SnapshotOverrides=json.dumps(item.overrides, ensure_ascii=False))
                writer.writerow(row)


class Inventory:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS entries (
                id INTEGER PRIMARY KEY,
                file_key TEXT UNIQUE,
                detected TEXT NOT NULL,
                overrides TEXT NOT NULL DEFAULT '{}',
                notes TEXT NOT NULL DEFAULT '',
                last_seen TEXT,
                missing INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS snapshot_edits (
                root TEXT PRIMARY KEY, overrides TEXT NOT NULL, notes TEXT NOT NULL
            );
        """)

    def entries(self):
        result = []
        for r in self.db.execute("SELECT * FROM entries"):
            raw = json.loads(r["detected"])
            shards = tuple(raw.pop("_shards", ()))
            result.append(Entry(r["id"], raw, json.loads(r["overrides"]),
                                r["notes"], r["last_seen"], bool(r["missing"]), shards=shards))
        return result

    def library(self):
        """Build display rows without replacing or rewriting any scanner records."""
        edits = {r["root"]: r for r in self.db.execute("SELECT * FROM snapshot_edits")}
        groups = defaultdict(list)
        rows = []
        for entry in self.entries():
            root = snapshot_root(entry)
            if root:
                groups[ntpath.normcase(root)].append(entry)
            else:
                rows.append(entry)
        for key, members in groups.items():
            if len(members) == 1 and key not in edits:
                rows.append(members[0])
            else:
                rows.append(snapshot_entry(snapshot_root(members[0]), members, edits.get(key)))
        return rows

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value)))

    def ingest(self, path: Path, *, scan=False):
        rows = read_report(path, allow_empty=scan)
        when = (timestamp() if scan else
                datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"))
        folders = path.with_name("scanned-folders.csv")
        notes = path.with_name("notes.txt")
        roots = []
        if folders.exists():
            with folders.open(encoding="utf-8-sig", newline="") as stream:
                roots = [r["Path"] for r in csv.DictReader(stream) if r.get("Path")]
        warnings = (notes.read_text(encoding="utf-8-sig").partition("Scan warnings:")[2].strip()
                    if notes.exists() else "")
        with self.db:
            if scan:
                self.db.execute("UPDATE entries SET missing=1 WHERE last_seen IS NOT NULL")
            self.db.executemany("""
                INSERT INTO entries(file_key,detected,last_seen) VALUES(?,?,?)
                ON CONFLICT(file_key) DO UPDATE SET
                    detected=excluded.detected, last_seen=excluded.last_seen, missing=0
            """, [(identity(r), json.dumps(r), when) for r in rows])
            info = dict(time=when, scan=scan, roots=roots, warnings=warnings, count=len(rows))
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('report',?)", (json.dumps(info),))
        return info

    def save(self, entry, fields, notes, path="", *, reset=False):
        values = {k: fields.get(k, "").strip() for k in EDITABLE}
        if not values["Name"] or not values["Role"]:
            raise ValueError("Enter a name and role.")
        raw = entry.detected if entry else {}
        overrides = {k: v for k, v in values.items() if v != raw.get(k, "")}
        # A later scan can temporarily agree with a correction. Saving just
        # notes must not silently unpin that correction for the next scan.
        if entry and entry.seen and not reset:
            overrides.update({k: v for k, v in entry.overrides.items() if values[k] == v})
        with self.db:
            if entry and entry.members:
                self.db.execute("INSERT OR REPLACE INTO snapshot_edits VALUES(?,?,?)",
                                (ntpath.normcase(entry["Path"]), json.dumps(overrides), notes))
                return entry.id
            if entry and entry.seen:
                self.db.execute("UPDATE entries SET overrides=?, notes=? WHERE id=?",
                                (json.dumps(overrides), notes, entry.id))
                return entry.id
            path = path.strip().strip('"')
            if path and not ntpath.isabs(path):
                raise ValueError("Use an absolute file path or leave the path blank.")
            raw = {"Path": path, "Evidence": "", "Confidence": "Manual", "Format": ""}
            if path and Path(path).is_file():
                size = Path(path).stat().st_size
                raw.update(Bytes=str(size), GiB=str(round(size / 2**30, 3)))
            key = identity(raw) if path else None
            args = (key, json.dumps(raw), json.dumps(overrides), notes)
            try:
                if entry:
                    self.db.execute("""UPDATE entries SET file_key=?,detected=?,overrides=?,notes=?
                                       WHERE id=?""", args + (entry.id,))
                    return entry.id
                return self.db.execute("""INSERT INTO entries(file_key,detected,overrides,notes)
                                          VALUES(?,?,?,?)""", args).lastrowid
            except sqlite3.IntegrityError as exc:
                raise ValueError("That file is already in the library. Edit its existing entry.") from exc

    def remove_manual(self, entry):
        with self.db:
            self.db.execute("DELETE FROM entries WHERE id=? AND last_seen IS NULL", (entry.id,))
