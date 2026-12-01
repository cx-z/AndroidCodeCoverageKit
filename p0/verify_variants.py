"""Check real cross-variant exec rejection; never assume class bytes always encode a variant."""
import argparse
from pathlib import Path
import subprocess


def run(java, execution):
    fixture = Path(__file__).parent / "fixture"
    command = [str(java), "-cp", str(fixture / "helper/build/install/helper/lib/*"), "coverage.helper.ProbeReport"]
    outputs = []
    for variant in ("primaryDebug", "alternateDebug"):
        result = subprocess.run(command + [str(fixture / "app/build/p0" / variant / "report-classes"), str(execution)],
                                capture_output=True, timeout=60)
        outputs.append(result)
    assert outputs[0].returncode == 0, outputs[0].stderr
    if outputs[1].returncode == 0:
        # Equal bytecode can legitimately share JaCoCo IDs. Build metadata must reject such a mismatch.
        raise AssertionError("cross-variant bytecode matched: payload alone cannot prove variant; envelope identity required")
    assert not outputs[1].stdout and b"class/probe mismatch" in outputs[1].stderr, outputs[1].stderr
    print("primary device exec accepted with primary classes; rejected with alternate classes before output")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("java", type=Path)
    parser.add_argument("execution", type=Path)
    args = parser.parse_args()
    run(args.java, args.execution)
