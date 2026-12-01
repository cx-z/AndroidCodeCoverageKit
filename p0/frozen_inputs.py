"""P0 immutable input bundle; local build paths are never a server protocol."""
import base64
import hashlib
import json
from pathlib import Path
import shutil


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def class_binding(name, compiled_sha, archived_sha, transforms):
    """A trusted build may declare a proven transform; an unexplained byte change is rejected."""
    if compiled_sha == archived_sha:
        return dict(compiler_sha256=compiled_sha, transform=None)
    witness = transforms.get(name)
    if not witness or not witness.get("pipeline_id") or witness.get("before") != compiled_sha or witness.get("after") != archived_sha:
        raise ValueError("compiled/archive bytes differ without transform provenance")
    return dict(compiler_sha256=compiled_sha, transform=dict(witness))


def read_evidence(text):
    """Decode helper records without erasing method ownership, lines or SMAP."""
    classes = {}
    for row in text.splitlines():
        fields = row.split("\t")
        kind, name = fields[:2]
        if kind == "C":
            _, _, source, sha, identity, probes, smap = fields
            if name in classes:
                raise ValueError("duplicate class")
            classes[name] = dict(source=source, sha256=sha, class_id=identity,
                                 probes=int(probes), smap=base64.b64decode(smap).decode(), methods={})
        elif kind == "M":
            method = base64.b64decode(fields[2]).decode()
            classes[name]["methods"][method] = dict(owner=name, identity=method, access=int(fields[3]),
                exceptions=base64.b64decode(fields[4]).decode(), instructions=[])
        elif kind == "I":
            method = base64.b64decode(fields[2]).decode()
            classes[name]["methods"][method]["instructions"].append(dict(
                index=int(fields[3]), line=int(fields[4]), operation=base64.b64decode(fields[5]).decode()))
        else:
            raise ValueError("unknown evidence record")
    return classes


def freeze(config, archived, evidence, destination):
    """Bind module ownership by exact compiled bytes, then copy fixed source and class snapshots."""
    if destination.exists():
        raise ValueError("bundle already exists")
    owners = {}
    for module in config["modules"]:
        for directory in module["classes"]:
            root = Path(directory)
            for path in root.rglob("*.class"):
                name = path.relative_to(root).as_posix()[:-6]
                if name in owners:
                    raise ValueError("ambiguous module class ownership")
                owners[name] = (module, digest(path))
    if not owners:
        raise ValueError("missing module output")
    if set(owners) - set(evidence):
        raise ValueError("missing archived module classes")
    records = {}
    sources = {}
    for name, entry in evidence.items():
        path = archived / (name + ".class")
        if digest(path) != entry["sha256"]:
            raise ValueError("archive class mismatch")
        record = dict(entry)
        if name not in owners:
            record.update(origin="external", source_key=None)
        else:
            module, compiled_sha = owners[name]
            record.update(class_binding(name, compiled_sha, entry["sha256"], config.get("transforms", {})))
            record.update(origin=module["module_id"], source_root_id=module["source_root_id"])
            package = name.rsplit("/", 1)[0] if "/" in name else ""
            candidates = []
            for root in map(Path, module["sources"]):
                candidate = root / package / entry["source"]
                if candidate.is_file():
                    candidates.append(candidate)
            if len(candidates) != 1:
                raise ValueError("missing/ambiguous module source")
            source = candidates[0]
            declarations = module.get("source_digests", [])
            if not declarations or any(declaration.get(str(source)) != digest(source) for declaration in declarations):
                raise ValueError("source differs from compiler input snapshot")
            key = module["source_root_id"] + "/" + package + "/" + entry["source"]
            record["source_key"] = key
            sources[key] = dict(sha256=digest(source), text=source.read_bytes().decode("utf-8"))
        records[name] = record
    destination.mkdir(parents=True)
    for name in records:
        target = destination / "classes" / (name + ".class")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(archived / (name + ".class"), target)
    # This is a fixture snapshot identity, not an attestation of a trusted compiler.
    manifest = dict(schema=1, policy="p0-symbolic-v1", variant=config["variant"], classes=records, sources=sources)
    (destination / "index.json").write_text(json.dumps(manifest, sort_keys=True))
    return manifest


def verify(bundle, variant, expected_index_sha=None):
    """Reject wrong variant, class bytes and snapshot text before interpreting counters."""
    if expected_index_sha is not None and digest(bundle / "index.json") != expected_index_sha:
        raise ValueError("index identity mismatch")
    index = json.loads((bundle / "index.json").read_text())
    if index["variant"] != variant:
        raise ValueError("variant mismatch")
    for name, entry in index["classes"].items():
        if digest(bundle / "classes" / (name + ".class")) != entry["sha256"]:
            raise ValueError("class snapshot mismatch")
    for entry in index["sources"].values():
        if hashlib.sha256(entry["text"].encode()).hexdigest() != entry["sha256"]:
            raise ValueError("source snapshot mismatch")
    return index


def normalize_business_rows(index, rows):
    """Bind filtered JaCoCo rows to fixed source identities, never clamp synthetic line numbers."""
    result = {}
    for row in rows:
        entry = index["classes"].get(row["class"])
        if entry is None:
            raise ValueError("unindexed class row")
        if not entry.get("source_key"):
            continue  # Explicit archived external/no-source entry, not a guessed business source.
        if row["source"] != entry["source"] or row["method"] not in entry["methods"]:
            raise ValueError("class/source/method row mismatch")
        line = int(row["line"])
        if not 1 <= line <= len(index["sources"][entry["source_key"]]["text"].splitlines()):
            raise ValueError("source line out of range")
        key = (entry["source_key"], line)
        counts = result.setdefault(key, [0, 0])
        counts[0] += int(row["covered"])
        counts[1] += int(row["missed"])
    return {key: dict(covered=hit, missed=miss, state="covered" if hit > 0 and miss == 0 else "uncovered",
                      partial=hit > 0 and miss > 0) for key, (hit, miss) in result.items()}
