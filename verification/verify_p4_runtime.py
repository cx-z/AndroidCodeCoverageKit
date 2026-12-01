"""Measure current analysis and cleanup on a new private copy of host evidence.

Never runs against the input runtime. Hash inventories and process samples stay
under --output; a failed analysis is evidence, not an acceptance success.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

PLATFORM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLATFORM / "server"))
from ioscoverage.lifecycle.cleanup import RuntimeDataCleaner
from ioscoverage.runtime import RuntimePaths


def inventory(root):
    """Bind every regular managed file without following links."""
    result = {}
    for tree in (root / "data", root / "analysis"):
        for path in sorted(tree.rglob("*")):
            if path.is_symlink():
                raise ValueError("runtime copy must not contain links")
            if path.is_file():
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                result[path.relative_to(root).as_posix()] = dict(size=path.stat().st_size, sha256=digest.hexdigest())
    return result


def write(path, value):
    """Persist private verification evidence outside source repositories."""
    path.write_text(json.dumps(value, indent=2, sort_keys=True))


def verify(args):
    """Own one new runtime copy, worker process and cleanup experiment."""
    source = args.source.resolve()
    output = args.output.resolve()
    if not output.is_relative_to(Path("/private/tmp")) or output.is_relative_to(source):
        raise ValueError("output must be a new independent /private/tmp directory")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    os.umask(0o077)
    runtime = output / "runtime"
    shutil.copytree(source / "runtime", runtime)
    before = inventory(runtime)
    write(output / "before.json", before)
    paths = RuntimePaths.from_root(runtime)
    cleaner = RuntimeDataCleaner(paths)
    write(output / "cleanup-dry.json", cleaner.run())
    write(output / "cleanup-apply.json", cleaner.run(apply=True))
    if inventory(runtime) != before:
        raise AssertionError("Android cleanup changed protected files")
    started = time.monotonic()
    command = [sys.executable, str(PLATFORM / "android_sdk/verification/verify_formal_analysis.py"),
               "--work", str(source / "work"), "--runtime", str(runtime)]
    peaks = {}
    with (output / "analysis.log").open("wb") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        samples = []
        while process.poll() is None:
            rows = subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,rss=,comm="], capture_output=True, text=True, check=True)
            parsed = [row.strip().split(None, 3) for row in rows.stdout.splitlines()]
            owned = {process.pid}
            for _ in range(8):
                owned.update(int(row[0]) for row in parsed if len(row) == 4 and int(row[1]) in owned)
            sample = []
            for row in parsed:
                if len(row) == 4 and int(row[0]) in owned:
                    name = "java" if Path(row[3]).name == "java" else "python"
                    peaks[name] = max(peaks.get(name, 0), int(row[2]) * 1024)
                    sample.append(dict(pid=int(row[0]), parent=int(row[1]), rss_bytes=int(row[2])*1024, kind=name))
            samples.append(dict(seconds=time.monotonic()-started, processes=sample))
            time.sleep(.5)
    after = inventory(runtime)
    write(output / "after.json", after)
    write(output / "process-samples.json", samples)
    write(output / "evidence.json", dict(exit_code=process.returncode, seconds=time.monotonic()-started,
          sampled_peak_rss_bytes=peaks, sampling_interval_seconds=.5,
          managed_bytes_before=sum(v['size'] for v in before.values()),
          managed_bytes_after=sum(v['size'] for v in after.values()),
          original_files_preserved=all(after.get(k)==v for k,v in before.items()),
          method_structure_bytes=sum(v['size'] for k,v in after.items() if k.endswith(('method-structure.tsv','method-structure.tsv.gz'))),
          cleanup_preserved_android=True))
    print((output / "evidence.json").read_text(), flush=True)
    return process.returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Stopped disposable host pipeline directory")
    parser.add_argument("--output", type=Path, required=True)
    sys.exit(verify(parser.parse_args()))
