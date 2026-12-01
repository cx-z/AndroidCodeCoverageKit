"""Build a frozen source/class index and exercise corruption/ownership negative controls."""
import argparse
import copy
import csv
import json
from pathlib import Path
import subprocess
import tempfile

from frozen_inputs import digest, freeze, read_evidence, verify, normalize_business_rows


def rejected(action, label):
    try:
        action()
    except ValueError:
        print(label, "rejected")
        return
    raise AssertionError(label + " incorrectly accepted")


def run(java, variant, report=None):
    fixture = Path(__file__).parent / "fixture"
    root = fixture / "app/build/p0" / variant
    config = json.loads((root / "module-inputs.json").read_text())
    classes = root / "report-classes"
    # Business bytecode is bounded for this prototype. Full exec validation still uses the complete archive.
    raw = subprocess.run([str(java), "-cp", str(fixture / "helper/build/install/helper/lib/*"),
        "coverage.helper.ClassEvidence", str(classes), "coverage/"], check=True, capture_output=True, text=True, timeout=60).stdout
    evidence = read_evidence(raw)
    output = Path(tempfile.mkdtemp(prefix="android-p0-sources-"))
    index = freeze(config, classes, evidence, output / "bundle")
    identity = digest(output / "bundle/index.json")
    verify(output / "bundle", variant, identity)
    assert {entry["origin"] for entry in index["classes"].values()} - {"external"} == {":app", ":enabled", ":disabled", ":external"}
    assert any(entry["smap"] for entry in index["classes"].values())
    enabled = index["classes"]["coverage/enabled/Shared"]["source_key"]
    external = index["classes"]["coverage/external/Shared"]["source_key"]
    assert enabled != external and enabled.startswith("enabled/") and external.startswith("external/")
    rejected(lambda: verify(output / "bundle", "wrongDebug"), "wrong variant")
    path = output / "bundle/index.json"
    original = path.read_bytes()
    modified = copy.deepcopy(index)
    modified["sources"][enabled]["text"] += "// wrong source\n"
    path.write_text(json.dumps(modified))
    rejected(lambda: verify(output / "bundle", variant), "corrupt source")
    path.write_bytes(original)
    modified = copy.deepcopy(index)
    modified["classes"]["coverage/enabled/Shared"]["source_key"] = external
    path.write_text(json.dumps(modified))
    rejected(lambda: verify(output / "bundle", variant, identity), "swapped source index identity")
    path.write_bytes(original)
    cls = output / "bundle/classes/coverage/enabled/Shared.class"
    original_class = cls.read_bytes()
    cls.write_bytes(original_class + b"wrong")
    rejected(lambda: verify(output / "bundle", variant), "corrupt class")
    cls.write_bytes(original_class)
    incomplete = dict(evidence)
    del incomplete["coverage/enabled/Shared"]
    rejected(lambda: freeze(config, classes, incomplete, output / "missing"), "missing module class")
    duplicate = copy.deepcopy(config)
    duplicate["modules"].append(duplicate["modules"][0])
    rejected(lambda: freeze(duplicate, classes, evidence, output / "duplicate"), "duplicate module ownership")
    ambiguous = copy.deepcopy(config)
    for module in ambiguous["modules"]:
        module["sources"] *= 2
    rejected(lambda: freeze(ambiguous, classes, evidence, output / "ambiguous-source"), "ambiguous source root")
    wrong_inputs = copy.deepcopy(config)
    for module in wrong_inputs["modules"]:
        module["source_digests"] = [{}]
    rejected(lambda: freeze(wrong_inputs, classes, evidence, output / "wrong-compiler-input"), "source differs from compiler snapshot")
    if report:
        with report.open() as stream:
            rows = [r for r in csv.DictReader(stream, delimiter="\t") if r["class"].startswith("coverage/")]
        normalized = normalize_business_rows(index, rows)
        assert normalized
        wrong = copy.deepcopy(rows)
        wrong[0]["line"] = "999999"
        rejected(lambda: normalize_business_rows(index, wrong), "synthetic line outside frozen source")
        wrong = copy.deepcopy(rows)
        wrong[0]["source"] = "Wrong.kt"
        rejected(lambda: normalize_business_rows(index, wrong), "wrong row source identity")
        (output / "normalized.json").write_text(json.dumps([
            dict(source_key=key[0], line=key[1], **value) for key, value in normalized.items()], indent=2))
    print("Bound", len(evidence), "classes to", len(index["sources"]), "source snapshots; SMAP preserved")
    print("Evidence:", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("java", type=Path)
    parser.add_argument("variant", choices=["primaryDebug", "alternateDebug"])
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    run(args.java, args.variant, args.report)
