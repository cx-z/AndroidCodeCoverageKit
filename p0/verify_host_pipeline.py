"""Audit actual compiler -> host transform -> JaCoCo -> D8 bytes without installing the host app."""
import argparse
import json
from pathlib import Path
import struct
import subprocess
from zipfile import ZipFile

from frozen_inputs import class_binding, digest, read_evidence


def run(java, compiler, archive, pipeline, name):
    original, transformed = compiler / (name + ".class"), archive / (name + ".class")
    before, after = digest(original), digest(transformed)
    assert before != after, "control requires an actual host transformation"
    raw = transformed.read_bytes()
    assert b"installH5Capture" in raw and b"$jacocoInit" not in raw
    witness = {name: dict(pipeline_id="p0-host-transform-chain-v1", before=before, after=after)}
    class_binding(name, before, after, witness)
    for missing in ({}, {name: dict(witness[name], before="0" * 64)}):
        try:
            class_binding(name, before, after, missing)
        except ValueError:
            pass
        else:
            raise AssertionError("missing/wrong transform witness accepted")
    libraries = Path(__file__).parent / "fixture/helper/build/install/helper/lib/*"
    text = subprocess.run([str(java), "-cp", str(libraries), "coverage.helper.ClassEvidence", str(archive), name],
                          capture_output=True, text=True, check=True, timeout=60).stdout
    evidence = read_evidence(text)[name]
    records = json.loads(pipeline.read_text())
    post = []
    dex = []
    for task in records:
        for output in map(Path, task["outputs"]):
            if "jacoco" in task["task"]:
                direct = output / (name + ".class")
                if direct.is_file():
                    post.append(direct.read_bytes())
                for jar in output.rglob("*.jar"):
                    with ZipFile(jar) as zipped:
                        if name + ".class" in zipped.namelist():
                            post.append(zipped.read(name + ".class"))
            elif "dexBuilder" in task["task"]:
                direct = output / (name + ".dex")
                if direct.is_file():
                    dex.append(direct)
    assert len(post) == 1, ("missing/ambiguous post-JaCoCo target", len(post))
    assert b"$jacocoInit" in post[0] and b"installH5Capture" in post[0]
    assert struct.pack(">q", int(evidence["class_id"])) in post[0], "probes not bound to archived class ID"
    assert dex and any(b"installH5Capture" in p.read_bytes() and b"$jacocoInit" in p.read_bytes() for p in dex)
    result = dict(internal_name=name, binding=witness[name], class_id=evidence["class_id"], probes=evidence["probes"],
                  checks=["host call present before JaCoCo", "no pre-existing probes", "post probes use archived class ID",
                          "host call and probes survive D8", "unexplained transform rejected"])
    (pipeline.parent / "byte-audit.json").write_text(json.dumps(result, indent=2))
    print("\n".join(result["checks"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for argument in ("java", "compiler", "archive", "pipeline"):
        parser.add_argument(argument, type=Path)
    parser.add_argument("internal_name")
    args = parser.parse_args()
    run(args.java, args.compiler, args.archive, args.pipeline, args.internal_name)
