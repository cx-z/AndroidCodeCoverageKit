"""Repeat rejection controls against a real P0 exec and its original classes."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def verify(java, classes, execution):
    """Keep all mutated inputs temporary; require a valid positive control first."""
    libraries = Path(__file__).parent / "fixture/helper/build/install/helper/lib/*"
    prefix = [str(java), "-cp", str(libraries)]
    report = prefix + ["coverage.helper.ProbeReport", str(classes)]
    positive = subprocess.run(report + [str(execution)], capture_output=True, timeout=60)
    assert positive.returncode == 0 and positive.stdout.startswith(b"class\t"), positive.stderr
    with tempfile.TemporaryDirectory(prefix="coverage-p0-controls-") as temp:
        for kind in ("id", "probes", "truncated", "empty"):
            bad = Path(temp) / (kind + ".exec")
            if kind in ("id", "probes"):
                subprocess.run(prefix + ["coverage.helper.CorruptExecution", str(execution), str(bad), kind],
                               check=True, capture_output=True, timeout=60)
            else:
                bad.write_bytes(execution.read_bytes()[:20] if kind == "truncated" else b"")
            result = subprocess.run(report + [str(bad)], capture_output=True, timeout=60)
            assert result.returncode != 0 and not result.stdout, (kind, result.returncode)
            if kind in ("id", "probes"):
                assert b"class/probe mismatch" in result.stderr, result.stderr
            print(kind, "rejected before report output")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("java", type=Path)
    parser.add_argument("classes", type=Path)
    parser.add_argument("execution", type=Path)
    args = parser.parse_args()
    verify(args.java, args.classes, args.execution)
