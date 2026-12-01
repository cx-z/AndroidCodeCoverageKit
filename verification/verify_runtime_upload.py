"""Device SDK -> isolated P1 HTTP acceptance; this does not assert formal analysis.

Requires an already authorized, installed disposable validation APK. Coordinates
its explicit upload button through the observed UI hierarchy, not business login.
Only a loopback SDK endpoint and a new runtime directory are accepted.
"""

import argparse
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

PLATFORM = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(PLATFORM / "server"), str(PLATFORM / "android_sdk/build_tool")]
from coverage_android.transport import PackagingClient
from coverage_android.identity import durable_json
from ioscoverage.projects import ProjectRegistry
from ioscoverage.runtime import RuntimePaths
from ioscoverage.server.bootstrap import create_server
from ioscoverage.lifecycle.runtime_lock import RuntimeProcessLock


def verify(args):
    context = json.loads((args.work / "context.json").read_bytes())
    metadata = context["metadata"]
    manifest = json.loads((args.work / "manifest.json").read_bytes())
    url = urlsplit(metadata["server_url"])
    if url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port:
        raise ValueError("disposable device fixture must use an explicit loopback port")
    args.output.mkdir(mode=0o700,parents=True,exist_ok=False)
    registry = ProjectRegistry.from_document(dict(schema_version=2,projects=[dict(project="runtime-fixture",
        display_name="Runtime Fixture",repository_path=context["repository"]["root"],
        gitlab=dict(host="git.example.test",project_path="fixture/android"),platform="android",
        coverage_engine="jacoco",allowed_application_ids=[metadata["application_id"]])]))
    paths = RuntimePaths.from_root(args.output / "runtime")
    paths.prepare_directories()
    logger = logging.getLogger("runtime-fixture")
    logger.addHandler(logging.NullHandler())
    logger.propagate = False
    def adb(*arguments):
        return subprocess.run([str(args.adb),*arguments],check=True,capture_output=True,timeout=30).stdout
    with RuntimeProcessLock(paths.server_lock) as lease:
        server = create_server("127.0.0.1",0,"fixture-operator",paths,registry,
            packaging_token="fixture-packaging",run_upload_token=metadata["run_upload_token"],
            enable_repository_sync=False,runtime_process_lock=lease,logger=logger)
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        reversed_port = False
        try:
            with server.config.coverage_store._database() as db:
                db.execute("INSERT INTO coverage_cycles VALUES (?,1,'runtime-fixture',NULL,NULL,'main',?,?,'active','fixture','fixture')",
                    (manifest["cycle_id"],manifest["git_sha"],manifest["git_sha"]))
            transport = PackagingClient("http://127.0.0.1:" + str(server.server_port),"fixture-packaging")
            transport.register(manifest,{role:args.work / descriptor["filename"] for role,descriptor in manifest["artifacts"].items()})
            remote = "tcp:" + str(url.port)
            if remote.encode() in adb("reverse","--list"):
                raise ValueError("device reverse port already in use")
            adb("reverse",remote,"tcp:" + str(server.server_port))
            reversed_port = True
            adb("shell","uiautomator","dump","/data/local/tmp/coverage-runtime-upload.xml")
            xml = ET.fromstring(adb("shell","cat","/data/local/tmp/coverage-runtime-upload.xml"))
            nodes = [node for node in xml.iter("node") if node.get("package") == metadata["application_id"] and node.get("text") == "SDK UPLOAD"]
            if len(nodes) != 1:
                raise ValueError("validation SDK upload button is not visible")
            x1,y1,x2,y2 = map(int,re.findall(r"\d+",nodes[0].get("bounds")))
            adb("shell","input","tap",str((x1+x2)//2),str((y1+y2)//2))
            deadline = time.monotonic() + 20
            count = 0
            while time.monotonic() < deadline:
                with server.config.coverage_store._database() as db:
                    count = db.execute("SELECT COUNT(*) FROM runs WHERE build_id=? AND state='uploaded'",(manifest["build_id"],)).fetchone()[0]
                pending = adb("shell","run-as",metadata["application_id"],"find","no_backup/coverage-v1","-name","payload.exec").strip()
                if count and not pending:
                    break
                time.sleep(.2)
            if not count or pending:
                raise AssertionError("SDK upload or receipt cleanup did not complete")
            durable_json(args.output / "evidence.json",dict(uploaded_runs=count,gzip_sdk_http=True,
                durable_receipts=True,pending_payloads_cleared=True,formal_analysis_available=False))
            print("SDK gzip HTTP uploads and durable receipt cleanup passed: %d Runs" % count)
        finally:
            if reversed_port:
                adb("reverse","--remove","tcp:" + str(url.port))
            server.shutdown()
            server.server_close()
            thread.join(5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--adb",type=Path,required=True)
    args = parser.parse_args()
    args.work = args.work.resolve()
    args.output = args.output.resolve()
    os.chdir(PLATFORM / "server")
    verify(args)
