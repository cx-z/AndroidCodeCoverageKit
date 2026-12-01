"""Run the real process worker and report reader against a disposable runtime copy."""

import argparse
import json
import os
import shutil
import sqlite3
from pathlib import Path
import sys
import time

PLATFORM = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(PLATFORM / "server"))
from ioscoverage.projects import ProjectRegistry
from ioscoverage.runtime import RuntimePaths
from ioscoverage.lifecycle.runtime_lock import RuntimeProcessLock
from ioscoverage.analysis.process_orchestrator import ProcessCycleAnalysisOrchestrator
from ioscoverage.analysis.scheduler import AnalysisScheduler
from ioscoverage.storage.analysis_state import AnalysisStateStore
from ioscoverage.storage.reports import CoverageReportStore


def verify(args):
    args.work = args.work.resolve()
    args.runtime = args.runtime.resolve()
    os.chdir(PLATFORM / "server")
    context = json.loads((args.work / "context.json").read_bytes())
    metadata = context["metadata"]
    paths = RuntimePaths.from_root(args.runtime)
    registry = ProjectRegistry.load(paths.projects_file) if paths.projects_file.is_file() else ProjectRegistry.from_document(dict(schema_version=2,projects=[dict(project="runtime-fixture",
        display_name="Runtime Fixture",repository_path=context["repository"]["root"],
        gitlab=dict(host="git.example.test",project_path="fixture/android"),platform="android",
        coverage_engine="jacoco",allowed_application_ids=[metadata["application_id"]])]))
    state = AnalysisStateStore(paths.database)
    with RuntimeProcessLock(paths.server_lock) as lease:
        process = ProcessCycleAnalysisOrchestrator(paths.root,registry.to_document(),Path("/Applications/Xcode263.app/Contents/Developer"),
            runtime_lock_descriptor=lease.lease_descriptor)
        scheduler = AnalysisScheduler(state,lambda:process,cancel_active_analysis=process.cancel_active,
                                      active_analysis_check=process.has_active_process_group)
        scheduler.start()
        try:
            scheduler.request_analysis(metadata["cycle_id"],"manual_retry")
            deadline = time.monotonic()+600
            while time.monotonic() < deadline:
                current = state.get_state(metadata["cycle_id"])
                if current["status"] in ("succeeded","failed"):
                    break
                time.sleep(.2)
            if current["status"] != "succeeded":
                raise AssertionError((current["status"],current.get("error_code")))
            report = CoverageReportStore(paths.analysis_dir,state).get_report(metadata["cycle_id"])
            (paths.root.parent / "report.json").write_text(json.dumps(report,indent=2))
            if report.get("coverage_engine") != "jacoco":
                raise AssertionError("wrong formal engine")
            if args.failure_controls:
                previous = state.get_state(metadata["cycle_id"])
                def wait():
                    deadline = time.monotonic()+600
                    while time.monotonic() < deadline:
                        value = state.get_state(metadata["cycle_id"])
                        if value["status"] in ("succeeded","failed"):
                            return value
                        time.sleep(.2)
                    raise AssertionError("analysis control timed out")
                with sqlite3.connect(paths.database) as db:
                    run_id = db.execute("SELECT id FROM runs WHERE build_id=? LIMIT 1",(metadata["build_id"],)).fetchone()[0]
                payload = paths.data_dir / "cycles" / metadata["cycle_id"] / "runs" / run_id / "payload.exec"
                original = payload.read_bytes()
                try:
                    payload.write_bytes(original+b"wrong")
                    scheduler.request_analysis(metadata["cycle_id"],"manual_retry")
                    failed = wait()
                    if failed["status"] != "failed" or failed["latest_success_orchestration_sha256"] != previous["latest_success_orchestration_sha256"]:
                        raise AssertionError("failure replaced previous success")
                    CoverageReportStore(paths.analysis_dir,state).get_report(metadata["cycle_id"])
                finally:
                    payload.write_bytes(original)
                result_id = report["orchestration_input_sha256"]
                orchestration = paths.analysis_dir / "cycle-latest" / metadata["cycle_id"] / result_id
                saved = paths.root.parent / "saved-orchestration"
                if saved.exists():
                    raise AssertionError("recovery control destination already exists")
                shutil.move(str(orchestration),saved)
                scheduler.request_analysis(metadata["cycle_id"],"manual_retry")
                recovered = wait()
                if recovered["status"] != "succeeded" or recovered["latest_success_orchestration_sha256"] != result_id:
                    raise AssertionError("post-Cycle-publication recovery failed")
                for path in saved.rglob("*"):
                    if path.is_file() and path.read_bytes() != (orchestration / path.relative_to(saved)).read_bytes():
                        raise AssertionError("recovered orchestration changed immutable bytes")
                print("Corrupt input preserved latest success; publication-window recovery matched exact bytes.")
            print("Production process worker, immutable publication and formal report reader passed.")
        finally:
            scheduler.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work",type=Path,required=True)
    parser.add_argument("--runtime",type=Path,required=True,help="Disposable offline runtime copy only")
    parser.add_argument("--failure-controls",action="store_true",help="Mutate only the disposable copy to exercise failure/recovery")
    verify(parser.parse_args())
