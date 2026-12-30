"""Local model discovery and metadata inspection for the desktop scan worker."""
from collections import defaultdict
import csv
import json
import os
from pathlib import Path
import re
import struct

from inventory import ADAPTER, COLUMNS, WEIGHTS

HF = "Hugging Face (shared)"
OLLAMA = "Ollama (Open WebUI backend)"
FAMILIES = (
    (r"flux[ ._-]*2", "FLUX.2"),
    (r"krea[ ._-]*2", "Krea 2 (name/metadata)"),
    (r"flux[ ._-]*1|flux[ ._-]*dev|flux[ ._-]*schnell|flux[ ._-]*krea", "FLUX.1"),
    (r"\bflux\b|fluxtransformer", "FLUX (version unknown)"),
    (r"qwen[ ._-]*image", "Qwen-Image"),
    (r"illustrious|noobai|pony[ ._-]*(diffusion|v[0-9]|xl)|sdxl|stable[ ._-]*diffusion[ ._-]*xl|stable-diffusion-xl|sd_xl", "SDXL"),
    (r"\bsd3\b|sd3[._-]|stable[ ._-]*diffusion[ ._-]*3|sd3transformer", "Stable Diffusion 3"),
    (r"sd[ ._-]*2[ ._-]*[01]|stable[ ._-]*diffusion[ ._-]*v?2|sd_v2", "Stable Diffusion 2.x"),
    (r"sd[ ._-]*1[ ._-]*[45]|stable[ ._-]*diffusion[ ._-]*v?1|sd_v1|v1-5-pruned", "Stable Diffusion 1.x"),
    (r"wan[ ._-]*2[ ._-]*2", "Wan 2.2"),
    (r"wan[ ._-]*2[ ._-]*1", "Wan 2.1"),
    (r"\bwan\b|wantransformer", "Wan (version unknown)"),
    (r"hunyuan[ ._-]*video", "HunyuanVideo"),
    (r"hunyuan[ ._-]*image", "HunyuanImage"),
    (r"\bltx[ ._-]*2", "LTX-2"),
    (r"ltx[ ._-]*video", "LTX-Video"),
    (r"z[ ._-]*image", "Z-Image"),
    (r"chroma", "Chroma"),
    (r"pixart", "PixArt"),
    (r"qwen[ ._-]*3[ ._-]*5|qwen3_5", "Qwen 3.5"),
    (r"qwen[ ._-]*4", "Qwen 4"),
    (r"qwen[ ._-]*3", "Qwen 3"),
    (r"qwen[ ._-]*2", "Qwen 2"),
    (r"qwen", "Qwen (version unknown)"),
    (r"gemma[ ._-]*4", "Gemma 4"),
    (r"gemma[ ._-]*3", "Gemma 3"),
    (r"gemma", "Gemma"),
    (r"deepseek", "DeepSeek"),
    (r"mistral|mixtral", "Mistral/Mixtral"),
    (r"llama[ ._-]*3", "Llama 3"),
    (r"llama", "Llama"),
    (r"phi[ ._-]*[234]", "Phi"),
    (r"\bclip\b|cliptext|openclip", "CLIP"),
    (r"\bt5\b|t5encoder|umt5", "T5"),
    (r"\bbert\b|bertmodel", "BERT"),
)


def family(text):
    return next((name for pattern, name in FAMILIES if re.search(pattern, text, re.I)), "Unknown")


def variant(architecture, text):
    rules = {
        "SDXL": ((r"noob[ ._-]*ai", "NoobAI"), ("illustrious", "Illustrious"), ("pony", "Pony")),
        "FLUX.1": (("schnell", "Schnell"), ("krea", "Krea"), (r"(?:^|[ ._/-])dev(?:$|[ ._/-])", "Dev")),
    }
    return next((name for pattern, name in rules.get(architecture, ()) if re.search(pattern, text, re.I)), "")


def read_json(path, *, header=False):
    """Read a small JSON file or only the length-prefixed safetensors header."""
    try:
        size = path.stat().st_size
        with path.open("rb") as stream:
            if header:
                length, = struct.unpack("<Q", stream.read(8))
                if length > min(size - 8, 64 << 20):
                    return {}
            else:
                if size > 16 << 20:
                    return {}
                length = size
            obj = json.loads(stream.read(length))
            return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError, RecursionError, struct.error):
        return {}


def gguf_metadata(path):
    """Read GGUF v2/v3 general strings, skipping tokenizer arrays and tensor data."""
    widths = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    wanted = {"general.architecture", "general.name", "general.basename", "general.type",
              "general.base_model.0.name", "adapter.type"}
    result = {}
    end = path.stat().st_size

    def number(fmt):
        return struct.unpack("<" + fmt, stream.read(struct.calcsize("<" + fmt)))[0]

    def string():
        size = number("Q")
        if size > min(16 << 20, end - stream.tell()):
            raise ValueError("Invalid GGUF string")
        return stream.read(size).decode("utf-8")

    def skip(kind, depth=0):
        if kind in widths:
            size = widths[kind]
        elif kind == 8:
            size = number("Q")
        elif kind == 9 and depth < 4:
            item, count = number("I"), number("Q")
            if count > 10_000_000:
                raise ValueError("Oversized GGUF array")
            if item not in widths:
                for _ in range(count):
                    skip(item, depth + 1)
                return
            size = widths[item] * count
        else:
            raise ValueError("Invalid GGUF type")
        if size > end - stream.tell():
            raise ValueError("Truncated GGUF")
        stream.seek(size, 1)

    with path.open("rb") as stream:
        try:
            magic, version, _, count = struct.unpack("<4sIQQ", stream.read(24))
            if magic != b"GGUF" or version not in (2, 3) or count > 100_000:
                return {}
            for _ in range(count):
                key, kind = string(), number("I")
                if kind == 8 and key in wanted:
                    result[key] = string()
                else:
                    skip(kind)
        except (struct.error, ValueError):
            pass
    return result


def detect_role(path, keys):
    folders = {part.casefold() for part in path.parent.parts}
    if (folders & {"lora", "loras", "lycoris", "adapter", "adapters"}
            or re.search(r"^adapter_model|(?:^|[-_])lora(?:[-_]|$)|lycoris", path.stem, re.I)
            or re.search(r"lora_(up|down|a|b)(\.|$)|lora_magnitude_vector|hada_w[12]|lokr_w[12]|"
                         r"\.lora\.(up|down)|\.diff_b$", keys, re.I | re.M)):
        return ADAPTER
    for role, names in (
        ("VAE", {"vae", "vae_approx"}), ("Encoder", {"clip", "text_encoder", "text_encoders", "clip_vision"}),
        ("ControlNet", {"controlnet", "t2i_adapter"}), ("Upscaler", {"upscale_models", "upscalers"}),
        ("Auxiliary", {"embeddings", "ipadapter", "style_models", "gligen", "hypernetworks"}),
    ):
        if folders & names:
            return role
    return "Model"


def tensor_hint(header, keys):
    if re.search(r"^conditioner\.embedders\.1\.", keys, re.M) and re.search(r"^model\.diffusion_model\.", keys, re.M):
        return "SDXL", "SDXL checkpoint conditioner and diffusion-model keys"
    if (re.search(r"lora_te2_|text_encoder_2", keys)
            and re.search(r"lora_unet_.*(down_blocks|up_blocks)|input_blocks|output_blocks", keys)):
        return "SDXL", "Two text encoders plus UNet keys"
    widths = {768: "Stable Diffusion 1.x", 1024: "Stable Diffusion 2.x", 2048: "SDXL"}
    for key, tensor in header.items():
        if isinstance(tensor, dict) and re.search(r"attn2[._]to_[kv].*(lora_down|lora_a)\.weight$", key, re.I):
            shape = tensor.get("shape")
            if isinstance(shape, list) and len(shape) == 2 and shape[1] in widths:
                return widths[shape[1]], f"UNet cross-attention input width {shape[1]}"
    return "Unknown", ""


def inspect(path, name):
    header = read_json(path, header=True) if path.suffix.lower() == ".safetensors" else {}
    keys = "\n".join(header).lower()
    role = detect_role(path, keys)
    metadata = header.get("__metadata__") or {}
    fields = ("ss_sd_model_name", "ss_pretrained_model_name_or_path", "base_model", "base_model_name_or_path")
    base = next((metadata[k] for k in fields if metadata.get(k)), "")
    hints = [metadata.get(k) for k in ("modelspec.architecture", "ss_base_model_version",
             *fields, "modelspec.implementation", "architecture")]
    if str(metadata.get("ss_v2")).lower() == "true":
        hints.append("sd_v2")
    if path.suffix.lower() == ".gguf":
        gg = gguf_metadata(path)
        if gg.get("general.type") == "adapter" or gg.get("adapter.type"):
            role = ADAPTER
        base = gg.get("general.base_model.0.name", "")
        hints.extend(gg.get("general." + key) for key in ("architecture", "name", "basename"))
    if role == ADAPTER:
        adapter = read_json(path.parent / "adapter_config.json").get("base_model_name_or_path")
        if adapter:
            base = adapter
            hints.append(adapter)
    cfg = read_json(path.parent / "config.json")
    hints.extend(cfg.get(k) for k in ("model_type", "_class_name", "architectures"))
    for sidecar in (Path(str(path) + ".civitai.info"), path.with_suffix(".civitai.info"), path.with_suffix(".json")):
        side = read_json(sidecar)
        hint = side.get("baseModel") or (side.get("modelVersion") or {}).get("baseModel")
        if hint:
            hints.append(hint)
            base = base or hint
            break
    evidence = " ".join(str(h) for h in hints if h)
    arch, confidence = family(evidence), "Metadata"
    if arch == "Unknown":
        arch, evidence = tensor_hint(header, keys)
        confidence = "Tensor heuristic" if arch != "Unknown" else "Unknown"
    if arch == "Unknown" or "version unknown" in arch:
        hint = family(f"{name} {path.name} {path.parent}")
        if hint != "Unknown" and (arch == "Unknown" or (
                hint.startswith(arch.split()[0]) and "unknown" not in hint)):
            arch, confidence, evidence = hint, "Name only", "Filename/path hint."
    return role, arch, base if role == ADAPTER else "", evidence, confidence


def external_paths(root):
    """Handle scalar and multiline paths in ComfyUI's extra model configuration."""
    folders = {"checkpoints", "loras", "diffusion_models", "unet", "vae", "text_encoders",
               "clip", "clip_vision", "controlnet", "embeddings", "upscale_models",
               "hypernetworks", "ipadapter", "style_models"}
    for filename in ("extra_model_paths.yaml", "extra_model_paths.yml", "extra_models_config.yaml"):
        config = root / filename
        if not config.is_file():
            continue
        base, block = root, None
        for line in config.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            text = re.sub(r"\s+#.*$", "", line).strip()
            if not text or text.startswith("#"):
                continue
            indent = len(line) - len(line.lstrip())
            if not indent:
                base, block = root, None
            elif block is not None and indent > block:
                yield base / os.path.expandvars(text.strip("\"'"))
            else:
                block = None
                key, _, value = text.partition(":")
                value = os.path.expandvars(value.strip().strip("\"'"))
                if key == "base_path":
                    base = root / value
                elif key in folders and value.startswith("|"):
                    block = indent
                elif key in folders and value and not value.startswith("["):
                    yield base / value


def discover(options, warnings):
    roots = {}
    home = Path.home()
    local = Path(os.getenv("LOCALAPPDATA", home / "AppData/Local"))
    roaming = Path(os.getenv("APPDATA", home / "AppData/Roaming"))

    def paths(option):
        return [Path(os.path.expandvars(p)).absolute() for p in options.get(option, []) if p]

    def env(*names):
        return [Path(os.environ[key]) for key in names if os.environ.get(key)]

    def add(app, path, mode="Files"):
        if path.is_dir():
            roots.setdefault(path.absolute(), (app, mode))

    comfy = set(paths("ComfyRoot") + [Path("D:/Comfy-Desktop/ComfyUI-Shared"), Path("D:/ComfyUI"),
                Path("D:/Comfy-Desktop"), home / "Documents/ComfyUI", home / "ComfyUI",
                local / "ComfyUI", roaming / "ComfyUI"])
    if os.name == "nt":
        import ctypes
        for drive in os.listdrives():
            if ctypes.windll.kernel32.GetDriveTypeW(drive) == 3:  # Fixed disks only
                for folder in Path(drive).glob("*comfy*"):
                    if folder.is_dir():
                        comfy.add(folder)
                        comfy.update(folder.glob("*comfy*"))
    for root in sorted(comfy):
        add("ComfyUI", root if root.name.lower() == "models" else root / "models")
        try:
            for path in external_paths(root):
                add("ComfyUI (external)", path)
        except OSError as exc:
            warnings.append(str(exc))
    for root in paths("ExtraModelPath"):
        add("ComfyUI (external)", root)
    unsloth = home / ".unsloth"
    for root in (paths("HuggingFaceRoot") + [home / ".cache/huggingface/hub", unsloth / "studio/cache/huggingface/hub"]
                 + env("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "TRANSFORMERS_CACHE")
                 + [p / "hub" for p in env("HF_HOME")] + [p / "huggingface/hub" for p in env("XDG_CACHE_HOME")]):
        add(HF, root / "hub" if (root / "hub").is_dir() else root, "HF")
    for root in paths("UnslothRoot") + [unsloth / p for p in ("studio/models", "studio/outputs", "studio/data",
                                        "models", "outputs")] + [local / "Unsloth/models", Path("D:/Unsloth/models")]:
        add("Unsloth", root)
    explicit = paths("OpenWebUIRoot")
    for root in (explicit + [Path("D:/OpenWebUI"), home / ".open-webui", roaming / "Open WebUI",
                            local / "OpenWebUI", local / "Open WebUI"] + env("DATA_DIR", "OPEN_WEBUI_DATA_DIR")):
        for sub in ("", "data", "backend/data"):
            for cache in ("cache/embedding/models", "cache/huggingface/hub"):
                add("Open WebUI cache", root / sub / cache, "HF")
        for sub in ("", "data", "backend/data"):
            for directory in ("models", "cache"):
                add("Open WebUI", root / sub / directory)
        if root in explicit:
            add("Open WebUI (explicit)", root)
    if not options.get("NoOllama"):
        for root in paths("OllamaRoot") + [Path("D:/Ollama/models"), home / ".ollama/models"] + env("OLLAMA_MODELS"):
            add(OLLAMA, root / "models" if (root / "models/manifests").is_dir() else root, "Ollama")
    return roots


def row(app, name, role, arch, size, fmt, path, base, evidence, confidence, revision=""):
    return dict(App=app, Name=name, Role=role, Family=arch, Variant=variant(arch, f"{base} {evidence} {name}"),
                GiB=round(size / 2**30, 3), Bytes=size, Format=fmt, TrainingBase=base, Confidence=confidence,
                Evidence=evidence, CompatibleLocalModels="", Revision=revision, Path=str(path))


def ollama_rows(root, manifest):
    info = read_json(manifest)
    if not info:
        return
    tag = manifest.relative_to(root / "manifests").as_posix()
    tag = tag.removeprefix("registry.ollama.ai/library/").removeprefix("registry.ollama.ai/")
    name = ":".join(tag.rsplit("/", 1))
    config = info.get("config") or {}
    sizes, adapters, metadata = {}, {}, {}
    missing = 0
    for layer in [config, *info.get("layers", [])]:
        digest = layer.get("digest", "")
        if not re.fullmatch("sha256:[0-9a-f]{64}", digest, re.I):
            continue
        blob = root / "blobs" / digest.replace(":", "-")
        if not blob.is_file():
            missing += 1
            continue
        sizes[blob] = blob.stat().st_size
        if layer is config:
            metadata = read_json(blob)
        if layer.get("mediaType", "").endswith(".adapter"):
            adapters[blob] = digest[7:19]
    evidence = " ".join(str(metadata.get(k, "")) for k in ("model_family", "model_type", "model_families"))
    evidence = f"{evidence} {name}".strip()
    arch = family(evidence)
    if missing:
        evidence += f"; {missing} missing blobs"
    if adapters:
        evidence += f"; includes {len(adapters)} adapter layer(s)"
    yield row(OLLAMA, name, "Model", arch, sum(sizes.values()), "Ollama manifest", manifest, "",
              evidence, "Manifest/name")
    for blob, suffix in adapters.items():
        yield row(OLLAMA, f"{name} / adapter {suffix}", ADAPTER, arch, sizes[blob], "Ollama blob", blob,
                  name, "Adapter layer attached to this Ollama tag; included in model total", "Manifest")


SKIP_DIRS = {".venv", "venv", "site-packages", "node_modules", ".git", "__pycache__", "blobs"}
SKIP_FILES = ("optimizer", "scheduler", "rng_state", "training_args", "trainer_state", "scaler",
              "events.out", "tokenizer", "vocab", "merges")


def files(root, warnings):
    for directory, dirs, names in os.walk(root, onerror=lambda exc: warnings.append(str(exc))):
        parent = Path(directory)
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not (parent / d).is_junction()]
        for name in names:
            yield parent / name


def weight_rows(root, app, seen, shards, warnings, prefix="", revision=""):
    groups = defaultdict(list)
    for path in files(root, warnings):
        ext = path.suffix.lower()
        if ext not in WEIGHTS or path.name.lower().startswith(SKIP_FILES) or path in seen:
            continue
        seen.add(path)
        stem = re.sub(r"-\d{3,6}-of-\d{3,6}$", "", path.stem, flags=re.I)
        groups[path.parent, stem, ext[1:]].append(path)
    for (parent, name, fmt), parts in groups.items():
        parts.sort()
        if prefix:
            sub = str(parent.relative_to(root))
            name = f"{prefix} / {name}" if sub == "." else f"{prefix} / {sub} / {name}"
        path = parts[0]
        try:
            role, arch, base, evidence, confidence = inspect(path, name)
            sizes = {p: p.stat().st_size for p in parts}
            if len(parts) > 1:
                path = parent
                evidence = f"{len(parts)} weight shards. {evidence}".strip()
                shards.extend(dict(Path=parent, Name=name, Format=fmt, File=p, Bytes=size)
                              for p, size in sizes.items())
            yield row(app, name, role, arch, sum(sizes.values()), fmt, path, base, evidence, confidence, revision)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            warnings.append(f"Could not inspect {path}: {exc}")


def write_csv(path, columns, records):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, columns)
        writer.writeheader()
        writer.writerows(records)


def scan(report, options, progress):
    """Write a temporary report. Only the parent process can update the library."""
    rows, shards, warnings, seen = [], [], [], set()
    roots = discover(options, warnings)
    for root, (app, mode) in roots.items():
        progress(f"Scanning [{app}] {root}")
        if mode == "Ollama":
            manifests = root / "manifests"
            if manifests.is_dir():
                for manifest in files(manifests, warnings):
                    try:
                        rows.extend(ollama_rows(root, manifest))
                    except (OSError, ValueError, TypeError, AttributeError) as exc:
                        warnings.append(f"Could not read {manifest}: {exc}")
            continue
        for repo in root.glob("models--*"):
            prefix = repo.name[8:].replace("--", "/")
            snapshots = repo / "snapshots"
            if snapshots.is_dir():
                for rev in snapshots.iterdir():
                    if rev.is_dir():
                        rows.extend(weight_rows(rev, HF, seen, shards, warnings, prefix, rev.name))
            elif repo.is_dir():
                rows.extend(weight_rows(repo, HF, seen, shards, warnings, prefix))
        if mode == "Files":
            rows.extend(weight_rows(root, app, seen, shards, warnings))
    write_csv(report / "all-models.csv", COLUMNS, rows)
    write_csv(report / "weight-shards.csv", ["Path", "Name", "Format", "File", "Bytes"], shards)
    write_csv(report / "scanned-folders.csv", ["App", "Path", "Mode"],
              (dict(App=app, Path=root, Mode=mode) for root, (app, mode) in roots.items()))
    (report / "notes.txt").write_text("Scan warnings:\n" + "\n".join(warnings), encoding="utf-8")
