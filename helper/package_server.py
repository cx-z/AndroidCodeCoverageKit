"""Build a private relocatable analysis kit without SDK, Gradle or cache inputs."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

PLATFORM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLATFORM / "server"))
from ioscoverage.analysis.android.toolchain import verify_helper


def package(args):
    """Copy only server code, verified helper/source materials and dedicated JDK."""
    output = args.output.resolve()
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    os.umask(0o077)
    manifest = verify_helper(args.helper)
    shutil.copytree(PLATFORM / "server/ioscoverage", output / "server/ioscoverage",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    sources = output / "android_sdk/helper"
    for relative in manifest["sources"]:
        target = sources / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PLATFORM / "android_sdk/helper" / relative, target)
    shutil.copytree(args.helper, output / "helper")
    shutil.copytree(args.jdk, output / "jdk", symlinks=True)
    config = output / "smoke-runtime/config"
    config.mkdir(parents=True)
    (config / "android_analysis.json").write_text(json.dumps(dict(
        java=str(output / "jdk/bin/java"), helper_home=str(output / "helper"))))
    # Isolated Python imports and empty build/cache environment prove layout closure.
    smoke = "import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);from ioscoverage.analysis.android.toolchain import load;load(Path(sys.argv[2]));print('standalone installation verified')"
    result = subprocess.run([sys.executable, "-I", "-c", smoke, str(output / "server"), str(config.parent)],
                            cwd=output, env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, check=True)
    java = subprocess.run([str(output / "jdk/bin/java"), "-version"], cwd=output,
                          env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, check=True)
    files = {}
    for path in sorted(output.rglob("*")):
        if path.is_file() and not path.is_symlink() and "__pycache__" not in path.parts:
            files[path.relative_to(output).as_posix()] = dict(size=path.stat().st_size,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    (output / "package.json").write_text(json.dumps(dict(schema_version=1, files=files,
        java_version=java.stderr, smoke=result.stdout, deployed=False), indent=2))
    print(result.stdout.strip())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("helper", "jdk", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    package(parser.parse_args())
