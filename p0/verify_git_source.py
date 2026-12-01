"""Read-only fixed Git blob proof for an independently versioned host source root."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from frozen_inputs import digest, read_evidence


def run(java, source, compiled_class, archive, name):
    def git(*args):
        return subprocess.run(["git", "-C", str(source.parent), *args], check=True, capture_output=True, timeout=30).stdout
    root = Path(git("rev-parse", "--show-toplevel").decode().strip())
    commit = git("rev-parse", "HEAD").decode().strip()
    path = source.relative_to(root).as_posix()
    blob = git("show", commit + ":" + path)
    assert blob == source.read_bytes(), "working source differs from fixed Git blob"
    blob_id = git("rev-parse", commit + ":" + path).decode().strip()
    parent = subprocess.run(["git", "-C", str(root.parent), "rev-parse", "--show-toplevel"],
                            capture_output=True, text=True, timeout=30)
    gitlink = None
    if parent.returncode == 0:
        parent_root = Path(parent.stdout.strip())
        relative_root = root.relative_to(parent_root).as_posix()
        tree = subprocess.run(["git", "-C", str(parent_root), "ls-tree", "HEAD", "--", relative_root],
                              check=True, capture_output=True, text=True, timeout=30).stdout
        fields = tree.split()
        assert fields and fields[0] == "160000" and fields[2] == commit, "parent gitlink/version mismatch"
        gitlink = dict(path=relative_root, commit=fields[2])
    libraries = Path(__file__).parent / "fixture/helper/build/install/helper/lib/*"
    text = subprocess.run([str(java), "-cp", str(libraries), "coverage.helper.ClassEvidence", str(archive), name],
                          check=True, capture_output=True, text=True, timeout=60).stdout
    entry = read_evidence(text)[name]
    assert entry["source"] == source.name and entry["sha256"] == digest(archive / (name + ".class"))
    output = Path(tempfile.mkdtemp(prefix="android-p0-git-source-"))
    (output / "source.txt").write_bytes(blob)
    (output / "binding.json").write_text(json.dumps(dict(
        source_root_id=root.name, revision=commit, repo_path=path, git_blob=blob_id, parent_gitlink=gitlink,
        source_sha256=hashlib.sha256(blob).hexdigest(), compiler_sha256=digest(compiled_class),
        archived_sha256=entry["sha256"], archived_class_id=entry["class_id"],
        requires_transform_witness=digest(compiled_class) != entry["sha256"]), indent=2))
    # Deliberately do not assert that SourceFile alone proves compiler provenance.
    print("Independent source root fixed Git blob matches source; class/source identities recorded")
    print("Evidence:", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for arg in ("java", "source", "compiled_class", "archive"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("internal_name")
    args = parser.parse_args()
    run(args.java, args.source, args.compiled_class, args.archive, args.internal_name)
