"""Compile independent A/B/C/D JVM classes and exercise real offline probes, not mock counters."""
import argparse
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile

from frozen_inputs import read_evidence
from history_projection import complete_lines, formal_proof, project

SOURCE = """package fixture;
public class History {
    public static int login() { return 101; } // login
    public static int other() { return 202; } // other
    public static int fragment() {
        int kept = 10; // kept
        int edited = 20; // edited
        return kept + edited; // result
    }
    public static int partial(boolean first) { if (first) return 1; else return 2; } // partial
    public static void exercise(boolean hit) { if (hit) { login(); fragment(); partial(true); } }
}
"""


def marker(source, label):
    return next(i for i, line in enumerate(source.splitlines(), 1) if line.endswith("// " + label))


def run(java_home, output, versions=None, compiler=None, source_name="History.java"):
    """All subprocesses and files belong to this isolated fixture; no user Git history is written."""
    library = Path(__file__).parent / "fixture/helper/build/install/helper/lib/*"
    prefix = [str(java_home / "bin/java"), "-Djacoco-agent.output=none", "-Djacoco-agent.dumponexit=false", "-cp", str(library)]
    if versions is None:
        versions = dict(A=SOURCE, B=SOURCE.replace("return 202", "return 303"),
        C=SOURCE.replace("int edited = 20", "int edited = 30"), D="// shifted\n" * 10 + SOURCE,
        Restore=SOURCE, Copy=SOURCE.replace("    public static int partial", "    public static int copy() {\n        int kept = 10; // kept\n        return kept;\n    }\n    public static int partial"),
        Control=SOURCE.replace("        int kept = 10;", "        if (System.nanoTime() == 0) return 0;\n        int kept = 10;"))
    baseline = versions["A"]
    builds = {}
    for name, source in versions.items():
        root = output / name
        root.mkdir(parents=True)
        file = root / source_name
        file.write_text(source)
        classes = root / "classes"
        if compiler is None:
            subprocess.run([str(java_home / "bin/javac"), "-g", "--release", "8", "-d", str(classes), str(file)],
                           check=True, capture_output=True, timeout=30)
        else:
            compiler(file, classes)
        execution = root / "execution.exec"
        subprocess.run(prefix + ["coverage.helper.OfflineRun", str(classes), str(root / "instrumented"), str(execution),
                                "true" if name == "A" else "false"], check=True, capture_output=True, timeout=30)
        report = subprocess.run(prefix + ["coverage.helper.ProbeReport", str(classes), str(execution)],
                                check=True, capture_output=True, text=True, timeout=30).stdout
        (root / "lines.tsv").write_text(report)
        raw = subprocess.run(prefix + ["coverage.helper.ClassEvidence", str(classes)],
                             check=True, capture_output=True, text=True, timeout=30).stdout
        evidence = read_evidence(raw)["fixture/History"]
        (root / "class-evidence.json").write_text(json.dumps(evidence, indent=2))
        builds[name] = dict(source=source, evidence=evidence, complete=complete_lines(list(csv.DictReader(io.StringIO(report), delimiter="\t")), "fixture/History"))
    old = builds["A"]
    mismatched = subprocess.run(prefix + ["coverage.helper.ProbeReport", str(output / "B/classes"), str(output / "A/execution.exec")],
                                capture_output=True, timeout=30)
    assert mismatched.returncode != 0 and not mismatched.stdout and b"class/probe mismatch" in mismatched.stderr
    assert marker(baseline, "login") in old["complete"]
    assert marker(baseline, "partial") not in old["complete"]
    no_agent_jars = [str(path) for path in (Path(__file__).parent / "fixture/helper/build/install/helper/lib").glob("*.jar")
                     if not path.name.startswith("org.jacoco.agent-")]
    missing_runtime = subprocess.run([str(java_home / "bin/java"), "-cp", os.pathsep.join(no_agent_jars),
        "coverage.helper.OfflineRun", str(output / "A/classes"), str(output / "missing-runtime-classes"),
        str(output / "missing-runtime.exec"), "true"], capture_output=True, timeout=30)
    assert missing_runtime.returncode != 0 and b"NoClassDefFoundError" in missing_runtime.stderr and b"org/jacoco/" in missing_runtime.stderr
    assert not (output / "missing-runtime.exec").exists()
    checks = ["A execution with same-name B class: rejected before output", "missing runtime: explicit failure, no fake exec"]
    for name in ("B", "C", "D", "Restore"):
        current = builds[name]
        assert all(marker(current["source"], label) not in current["complete"] for label in ("login", "kept", "partial"))
        states = project(old["source"], current["source"], old["complete"], current["complete"])
        for label in ("login", "kept"):
            assert states[marker(current["source"], label)] == "covered", (name, label, states)
        assert states[marker(current["source"], "partial")] != "covered"
        if name != "Restore":
            assert old["evidence"]["class_id"] != current["evidence"]["class_id"]
        # No current probe hits were fabricated by MR projection.
        assert all(marker(current["source"], label) not in current["complete"] for label in ("login", "kept", "partial"))
        checks.append(name + ": history retained despite no current business-method hits")
    copy = builds["Copy"]
    copied_line = max(i for i, line in enumerate(copy["source"].splitlines(), 1) if line.endswith("// kept"))
    assert project(baseline, copy["source"], old["complete"])[copied_line] != "covered"
    checks.append("copy: no borrowed green")
    for name in ("B", "D"):
        current = builds[name]
        assert formal_proof(baseline, current["source"], old["evidence"]["methods"]["login()I"],
            current["evidence"]["methods"]["login()I"], marker(current["source"], "login")) == "pure_static_method"
    current = builds["C"]
    assert formal_proof(baseline, current["source"], old["evidence"]["methods"]["fragment()I"],
        current["evidence"]["methods"]["fragment()I"], marker(current["source"], "kept")) == "pure_entry_prefix"
    for name in ("C", "Control"):
        current = builds[name]
        assert formal_proof(baseline, current["source"], old["evidence"]["methods"]["fragment()I"],
            current["evidence"]["methods"]["fragment()I"], marker(current["source"], "result")) is None
    checks += ["formal: unchanged pure method retained across class changes and line shift",
               "formal: same-method pure entry fragment retained; edited/dependent/changed-control rejected"]
    (output / "checks.json").write_text(json.dumps(checks, indent=2))
    print("\n".join(checks))
    print("Evidence:", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("java_home", type=Path)
    args = parser.parse_args()
    run(args.java_home, Path(tempfile.mkdtemp(prefix="android-p0-history-")))
