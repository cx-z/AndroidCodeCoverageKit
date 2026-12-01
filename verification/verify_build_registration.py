"""Register a freshly built T08 artifact in a new runtime; never repack the APK.

The --work context must come from the build tool, using a disposable fixed Git
fixture. No deployed registry/database or device is accessed by this verifier.
"""

import argparse
import json
import logging
import os
from pathlib import Path
import sys
import threading
from unittest.mock import patch

PLATFORM = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(PLATFORM / "server"), str(PLATFORM / "android_sdk/build_tool")]
from coverage_android.__main__ import register
from coverage_android.identity import durable_json, digest
from ioscoverage.projects import ProjectRegistry
from ioscoverage.runtime import RuntimePaths
from ioscoverage.server.bootstrap import create_server
from ioscoverage.lifecycle.runtime_lock import RuntimeProcessLock


def verify(args):
    """Use actual production HTTP storage and CLI GET/APK/distribution gates."""
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    context = json.loads((args.work / "context.json").read_bytes())
    manifest = json.loads((args.work / "manifest.json").read_bytes())
    registry = ProjectRegistry.from_document(dict(schema_version=2,projects=[dict(project="android-build-fixture",
        display_name="Android Build Fixture",repository_path=context["repository"]["root"],
        gitlab=dict(host="git.example.test",project_path="fixture/android"), platform="android",
        coverage_engine="jacoco",allowed_application_ids=[manifest["application_id"]])]))
    paths = RuntimePaths.from_root(args.output / "runtime")
    paths.prepare_directories()
    logger = logging.getLogger("build-verification")
    logger.addHandler(logging.NullHandler())
    logger.propagate = False
    with RuntimeProcessLock(paths.server_lock) as lease:
        server = create_server("127.0.0.1",0,"fixture-operator",paths,registry,
            packaging_token="fixture-packaging",run_upload_token="fixture-run",
            enable_repository_sync=False,runtime_process_lock=lease,logger=logger)
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with server.config.coverage_store._database() as db:
                db.execute("INSERT INTO coverage_cycles VALUES (?,1,'android-build-fixture',NULL,NULL,'main',?,?,'active','fixture','fixture')",
                    (manifest["cycle_id"],manifest["git_sha"],manifest["git_sha"]))
            # Keep immutable package metadata and source context intact. Override
            # only the client connection factory to target this isolated listener.
            from coverage_android.transport import PackagingClient
            connection = PackagingClient("http://127.0.0.1:" + str(server.server_port), "fixture-packaging")
            with patch("coverage_android.__main__.client",return_value=connection):
                register(argparse.Namespace(work=args.work,apksigner=args.apksigner,distribution=args.output / "distribution"))
                register(argparse.Namespace(work=args.work,apksigner=args.apksigner,distribution=args.output / "replay-distribution"))
            expected = manifest["artifacts"]["apk"]["sha256"]
            for name in ("distribution", "replay-distribution"):
                if digest((args.output / name / "app.apk").read_bytes()) != expected:
                    raise AssertionError("distributed APK changed")
            durable_json(args.output / "evidence.json",dict(apk_sha256=expected,
                build_id=manifest["build_id"],build_registered=True,get_verified=True,
                signature_verified=True,exact_replay=True,repacked=False))
            print("Real build registration, GET, signature, distribution and replay passed.")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--apksigner",type=Path,required=True)
    args = parser.parse_args()
    args.work = args.work.resolve()
    args.output = args.output.resolve()
    os.chdir(PLATFORM / "server")
    verify(args)
