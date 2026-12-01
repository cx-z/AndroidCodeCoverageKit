"""Prepare/build/register/verify gates for an explicitly selected Coverage Debug APK."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import uuid

from .identity import durable_json, durable_copy, encoded, digest, freeze_repository, git, verify_repository
from .transport import PackagingClient

SDK = Path(__file__).resolve().parents[2]


def client(endpoint):
    return PackagingClient(endpoint, os.environ.get("COVERAGE_PACKAGING_TOKEN"))


def prepare(args):
    """Freeze a clean actual checkout and server Cycle before creating dynamic assets."""
    config = json.loads(args.config.read_bytes())
    allowed = {"repository", "server_url", "cycle_id", "target_ref", "app_project", "variant",
               "application_id", "version_name", "version_code", "toolchain"}
    if set(config) != allowed:
        raise ValueError("configuration fields do not match Coverage Debug schema")
    if not re.fullmatch(r"debug|[A-Za-z][A-Za-z0-9]*Debug", config["variant"]):
        raise ValueError("select a full Debug variant")
    if not re.fullmatch(r"(?::[A-Za-z0-9_-]+)+", config["app_project"]):
        raise ValueError("invalid app project path")
    if type(config["version_code"]) is not int or config["version_code"] <= 0:
        raise ValueError("invalid version code")
    if config["toolchain"] != dict(agp="8.10.1", gradle="8.13", kotlin="1.8.10", jdk="21"):
        raise ValueError("only the validated toolchain is supported")
    for field in ("cycle_id",):
        if str(uuid.UUID(config[field])) != config[field]:
            raise ValueError("noncanonical UUID")
    run_token = os.environ.get("COVERAGE_RUN_UPLOAD_TOKEN")
    if not run_token or run_token == os.environ.get("COVERAGE_PACKAGING_TOKEN"):
        raise ValueError("a distinct restricted Run credential is required")
    repository = freeze_repository(config["repository"])
    if args.work.resolve().is_relative_to(Path(repository["root"])):
        raise ValueError("prepared context must be outside the source checkout")
    transport = client(config["server_url"])
    capabilities = transport.request("GET", "/api/v1/capabilities")
    capability = capabilities.get("platforms", {}).get("android", {})
    if capability.get("registration") is not True or capability.get("build_schema") != 2:
        raise ValueError("Android registration unavailable")
    cycle = transport.request("GET", "/api/v1/cycles/" + config["cycle_id"])["cycle"]
    if cycle["head_sha"] != repository["commit"] or cycle["status"] != "active":
        raise ValueError("Cycle head differs from clean checkout or Cycle is inactive")
    target_ref = config["target_ref"]
    if not isinstance(target_ref, str) or target_ref.startswith("-"):
        raise ValueError("invalid target ref")
    target = git(repository["root"], "rev-parse", "--verify", target_ref + "^{commit}").decode().strip()
    base = git(repository["root"], "merge-base", repository["commit"], target).decode().strip()
    metadata = dict(schema_version=2, platform="android", coverage_engine="jacoco", build_id=str(uuid.uuid4()),
        cycle_id=config["cycle_id"], git_sha=repository["commit"], target_sha_at_build=target, merge_base_sha=base,
        application_id=config["application_id"], variant=config["variant"], version_name=config["version_name"],
        version_code=config["version_code"], jacoco_version="0.8.16", process_scope="main",
        server_url=config["server_url"], run_upload_token=run_token)
    args.work.mkdir(mode=0o700, parents=True, exist_ok=False)
    durable_json(args.work / "metadata.json", metadata)
    durable_json(args.work / "context.json", dict(schema_version=1, repository=repository,
        metadata=metadata, app_project=config["app_project"], toolchain=config["toolchain"],
        engine_profile=json.loads((SDK / 'helper/engine-profile.json').read_bytes()),
        runtime_aar_sha256=digest((SDK / "runtime/build/outputs/aar/coverage-runtime-debug.aar").read_bytes()),
        plugin_sha256=digest((SDK / "gradle/coverage.init.gradle").read_bytes())))


def build(args):
    """Execute the public artifact exporter with real compiler work, then assemble ZIP."""
    from .bundle import assemble
    from ioscoverage.analysis.android.toolchain import verify_helper
    context = json.loads((args.work / "context.json").read_bytes())
    verify_repository(context["repository"])
    plugin = SDK / "gradle/coverage.init.gradle"
    if digest(plugin.read_bytes()) != context["plugin_sha256"]:
        raise ValueError("build plugin changed since prepare")
    runtime = SDK / "runtime/build/outputs/aar/coverage-runtime-debug.aar"
    if digest(runtime.read_bytes()) != context["runtime_aar_sha256"]:
        raise ValueError("runtime AAR changed since prepare")
    if (args.work / "gradle-inputs.json").exists():
        raise ValueError("build context already used; prepare a fresh Build")
    engine = verify_helper(args.helper)
    if engine['profile'] != context['engine_profile']:
        raise ValueError('engine profile changed since prepare')
    subprocess.run([str(args.gradle.resolve()), "--no-configuration-cache", "--no-build-cache", "--rerun-tasks",
        "-I", str(plugin), "-Dcoverage.context=" + str((args.work / "context.json").resolve()),
        "-Dcoverage.runtime.aar=" + str(runtime),
        "-Dcoverage.engine.home=" + str(args.helper.resolve()),
        "-Dcoverage.engine.manifest.sha256=" + digest((args.helper / 'engine.json').read_bytes()),
        context["app_project"] + ":coverageExport"], cwd=context["repository"]["root"], check=True)
    finalize(args)


def finalize(args):
    """Resume only post-build validation of frozen, identity-bound outputs; never rebuild."""
    from .bundle import assemble
    from ioscoverage.analysis.android.toolchain import verify_helper
    context = json.loads((args.work / "context.json").read_bytes())
    if (args.work / 'manifest.json').exists():
        raise ValueError('Build is already finalized')
    verify_repository(context['repository'])
    if digest((SDK / 'gradle/coverage.init.gradle').read_bytes()) != context['plugin_sha256']:
        raise ValueError('build exporter changed after prepare')
    if digest((SDK / 'runtime/build/outputs/aar/coverage-runtime-debug.aar').read_bytes()) != context['runtime_aar_sha256']:
        raise ValueError('runtime AAR changed during or after the build')
    engine = verify_helper(args.helper)
    export = json.loads((args.work / 'gradle-inputs.json').read_bytes())
    if engine['profile'] != context['engine_profile'] or export['engine_manifest_sha256'] != digest((args.helper / 'engine.json').read_bytes()):
        raise ValueError('engine installation changed during or after the build')
    result = subprocess.run([str(args.java.resolve()), "-Xmx512m", "-cp", str(args.helper.resolve() / "lib/*"),
        "platform.coverage.ClassInventory", str(args.work / "classes")], capture_output=True, check=True, timeout=120)
    probes = {}
    for line in result.stdout.decode().splitlines():
        name, class_id, count = line.split("\t")
        if name in probes:
            raise ValueError("duplicate helper class identity")
        probes[name] = (class_id, int(count))
    manifest, artifacts = assemble(context, args.work, probes)
    # Copy the exact APK, never repackage or resign after the metadata gate.
    durable_copy(artifacts["apk"], args.work / "app.apk")
    durable_json(args.work / "manifest.json", manifest)


def register(args):
    """GET-recheck exact persisted identity, then atomically publish a private distribution."""
    context = json.loads((args.work / "context.json").read_bytes())
    verify_repository(context["repository"])
    manifest = json.loads((args.work / "manifest.json").read_bytes())
    if set(manifest['artifacts']) != {'apk','analysis_bundle'} or manifest['artifacts']['apk']['filename'] != 'app.apk' or manifest['artifacts']['analysis_bundle']['filename'] != 'analysis_bundle.zip':
        raise ValueError('unexpected Build artifact roles or filenames')
    artifacts = {role: args.work / descriptor["filename"] for role, descriptor in manifest["artifacts"].items()}
    for role, path in artifacts.items():
        descriptor = manifest["artifacts"][role]
        if path.is_symlink() or path.stat().st_size != descriptor["size"] or digest(path.read_bytes()) != descriptor["sha256"]:
            raise ValueError("built artifact changed before registration")
    transport = client(context["metadata"]["server_url"])
    receipt = transport.register(manifest, artifacts)
    if any(receipt.get(k) != manifest[k] for k in ("build_id", "cycle_id")) or receipt.get("artifact_state") != "ready":
        raise ValueError("registration receipt identity mismatch")
    persisted = transport.request("GET", "/api/v1/builds/" + manifest["build_id"])["build"]
    if persisted.get("manifest") != manifest or persisted.get("artifact_state") != "ready":
        raise ValueError("GET verification differs from registered Build")
    from zipfile import ZipFile
    with ZipFile(artifacts["apk"]) as apk:
        if json.loads(apk.read("assets/coverage/build.json")) != context["metadata"]:
            raise ValueError("final APK metadata mismatch")
    subprocess.run([str(args.apksigner.resolve()), "verify", str(artifacts["apk"])], check=True, capture_output=True, timeout=60)
    verify_repository(context["repository"])
    if args.distribution.exists():
        raise ValueError("distribution destination already exists")
    staging = args.distribution.parent / (".coverage-" + uuid.uuid4().hex)
    staging.mkdir(mode=0o700)
    try:
        with (staging / "app.apk").open("xb") as stream:
            os.chmod(stream.name, 0o600)
            with artifacts["apk"].open("rb") as source:
                shutil.copyfileobj(source, stream)
            stream.flush()
            os.fsync(stream.fileno())
        if digest((staging / "app.apk").read_bytes()) != manifest["artifacts"]["apk"]["sha256"]:
            raise ValueError("distribution APK bytes changed")
        durable_json(staging / "verified.json", dict(build_id=manifest["build_id"],
            apk=manifest["artifacts"]["apk"], manifest_sha256=digest(encoded(manifest))))
        os.rename(staging, args.distribution)
        directory = os.open(args.distribution.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except BaseException:
        # Preserve failed staging for inspection; it never has the distribution name.
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("prepare")
    p.add_argument("--config", type=Path, required=True)
    b = commands.add_parser("build")
    b.add_argument("--gradle", type=Path, required=True)
    b.add_argument("--java", type=Path, required=True)
    b.add_argument("--helper", type=Path, required=True)
    f = commands.add_parser("finalize")
    f.add_argument("--java",type=Path,required=True)
    f.add_argument("--helper",type=Path,required=True)
    r = commands.add_parser("register")
    r.add_argument("--apksigner", type=Path, required=True)
    r.add_argument("--distribution", type=Path, required=True)
    args = parser.parse_args()
    args.work = args.work.resolve()
    try:
        globals()[args.command](args)
    except (ValueError, OSError, subprocess.SubprocessError, KeyError):
        # Exceptions from tools, URLs or APK metadata can include credentials.
        parser.exit(1, "Coverage gate failed; no verified distribution was published.\n")


if __name__ == "__main__":
    main()
