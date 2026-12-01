"""Produce the P1 ZIP contract from freshly observed public Gradle inputs."""

from pathlib import Path
import json
import sys
import os
from zipfile import ZipFile, ZipInfo, ZIP_STORED

from .identity import digest, encoded, verify_repository, freeze_repository, durable_copy, file_digest
from .origins import artifacts as resolved_artifacts

SERVER = Path(__file__).resolve().parents[3] / "server"
sys.path.insert(0, str(SERVER))
from ioscoverage.storage.android_class import class_identity, jacoco_class_id
from ioscoverage.storage.android_agp_policy import exclusion_reason
from ioscoverage.storage.android_dex import defined_classes
from ioscoverage.storage.android_d8_policy import generated_origin
from ioscoverage.storage.android_bundle import validate_bundle
from ioscoverage.integrations.git_repository import GitRepository
from ioscoverage.storage.android_smap import kotlin_map
from ioscoverage.storage.android_source_mapping import source_mappings
from ioscoverage.analysis.mapping.jvm_source_non_executable import declared_package


def assemble(context, work, probe_records):
    """Fail on missing business/source ownership rather than reclassify it as external."""
    work = Path(work)
    verify_repository(context["repository"])
    export = json.loads((work / "gradle-inputs.json").read_bytes())
    metadata = context["metadata"]
    if export["build_id"] != metadata["build_id"] or export["variant"] != metadata["variant"]:
        raise ValueError("Gradle export belongs to another Build")
    if export["toolchain"] != context["toolchain"]:
        raise ValueError("effective compiler toolchain differs from prepared identity")
    artifact_owners,artifact_descriptors,external_namespaces = resolved_artifacts(export)
    pipeline = dict(toolchain=export["toolchain"],plugins=export["plugins"],artifacts=artifact_descriptors,modules=[])
    snapshots = []
    def visit(snapshot, gitlink=None):
        snapshots.append((snapshot, gitlink))
        for relative, child in snapshot["children"].items():
            # Parent server contract only resolves a gitlink directly in main.
            visit(child, relative if snapshot is context["repository"] else None)
    visit(context["repository"])
    for compiler in export["compilers"]:
        compiler_root = Path(compiler["git"]["root"]).resolve()
        matching = [s for s,_ in snapshots if Path(s["root"]) == compiler_root]
        if not matching:
            snapshot = freeze_repository(compiler_root)
            if snapshot["commit"] != compiler["git"]["commit"]:
                raise ValueError("independent module Git identity changed")
            snapshots.append((snapshot,None))
        elif matching[0]["commit"] != compiler["git"]["commit"]:
            raise ValueError("compiler used another source commit")
    roots, sources, source_by_file, entries = {}, {}, {}, {}
    modules = {m["module_id"]:m for m in export["modules"]}
    generated_roots = {}
    def bind_root(snapshot,link):
        location = Path(snapshot["root"])
        main = Path(context["repository"]["root"])
        if location.is_relative_to(main):
            relative_root = location.relative_to(main).as_posix()
        else:
            relative_root = "independent:" + ",".join(sorted(c["module_id"] for c in export["compilers"] if c["git"]["root"] == str(location)))
        root_id = "main" if relative_root == "." else "embedded-"+digest(relative_root.encode())[:24]
        record = dict(source_root_id=root_id,kind="main" if snapshot is context["repository"] else "embedded",commit=snapshot["commit"],gitlink_path=link,
            gitlinks={path:child["commit"] for path,child in snapshot["children"].items()})
        for parent,parent_link in snapshots:
            for child_path,child in parent["children"].items():
                if child["root"] == snapshot["root"] and parent is not context["repository"]:
                    record.update(gitlink_path=child_path,gitlink_parent_source_root_id=bind_root(parent,parent_link))
        roots[root_id] = record
        return root_id
    owners = {}
    unresolved = {}
    inline_no_source = set()
    for compiler in export["compilers"]:
        module = compiler["module_id"]
        for filename, expected in compiler["sources"].items():
            path = Path(filename).resolve()
            raw = path.read_bytes()
            candidates = [(s, link) for s, link in snapshots if path.is_relative_to(Path(s["root"]))]
            if not candidates or digest(raw) != expected or Path(filename).is_symlink():
                raise ValueError("compiler source has no unchanged fixed snapshot")
            snapshot, link = max(candidates, key=lambda item: len(item[0]["root"]))
            relative = path.relative_to(snapshot["root"]).as_posix()
            root_id = bind_root(snapshot,link)
            if snapshot["files"].get(relative) != expected:
                build_root = Path(modules[module]["build_directory"]).resolve()
                if not path.is_relative_to(build_root):
                    raise ValueError("compiler source is neither fixed Git nor observed generated output")
                witnesses = [g for g in export["generators"] if g["module_id"] == module and g["outputs"].get(str(path)) == expected]
                if not witnesses:
                    raise ValueError("generated compiler input has no executed generator witness")
                relative = path.relative_to(build_root).as_posix()
                parent_root = root_id
                root_id = "generated-"+digest((module+":"+metadata["variant"]).encode())[:24]
                roots[root_id] = dict(source_root_id=root_id,kind="generated",commit=snapshot["commit"],gitlink_path=None,
                    parent_source_root_id=parent_root,generation=dict(module_id=module,tasks=[]))
                tasks = generated_roots.setdefault(root_id,{})
                for witness in witnesses:
                    task = tasks.setdefault(witness["task"],dict(task=witness["task"],inputs_sha256=witness["inputs_sha256"],outputs={}))
                    task["outputs"][relative] = expected
            key = root_id, relative
            record = dict(source_root_id=root_id, path=relative, archive_path="sources/" + root_id + "/" + relative,
                          sha256=expected, module_id=module)
            if key in sources and sources[key] != record:
                raise ValueError("source belongs to multiple modules")
            sources[key] = source_by_file[str(path)] = record
            entries[record["archive_path"]] = raw
        directory = Path(compiler["directory"])
        actual_classes = {p.relative_to(directory).as_posix():digest(p.read_bytes()) for p in directory.rglob('*.class')}
        if actual_classes != compiler['class_sha256']:
            raise ValueError('frozen compiler class bytes changed')
        source_candidates = {}
        for filename in compiler['sources']:
            source_path = Path(filename).resolve()
            record = source_by_file[str(source_path)]
            package = declared_package(source_path, entries[record['archive_path']].decode('utf-8'))
            source_candidates.setdefault(source_path.name,[]).append((package,record))
        for path in directory.rglob("*.class"):
            raw = path.read_bytes()
            name, source_file = class_identity(raw)
            if name in owners:
                raise ValueError("ambiguous compiler class owner")
            # Every candidate must agree with the declared package; Kotlin's
            # directory layout cannot resolve conflicting or ambiguous ownership.
            package = name.rsplit('/',1)[0].replace('/','.') if '/' in name else ''
            candidates = source_candidates.get(source_file,[])
            matches = [record for declared,record in candidates if declared == package]
            _,_,smap = class_identity(raw,debug=True)
            smap_files,_ = kotlin_map(smap)
            primary_aliases = {alias for filename,alias in smap_files.values() if filename == source_file}
            needs_alias = bool(primary_aliases - {name,source_file})
            if needs_alias or len(matches) != 1:
                if len(matches) > 1 and not needs_alias:
                    raise ValueError('ambiguous compiler source: '+name)
                owners[name] = (module,raw,None)
                unresolved[name] = source_file
            else:
                owners[name] = (module, raw, matches[0])
    while unresolved:
        progress = False
        for name,source_file in list(unresolved.items()):
            module,raw,_ = owners[name]
            _,_,smap = class_identity(raw,debug=True)
            files,_ = kotlin_map(smap)
            aliases = {path for filename,path in files.values() if filename == source_file}
            candidates = { (record['source_root_id'],record['path']):record
                for alias,(owner,compiled,record) in owners.items() if alias in aliases and record is not None
                and Path(record['path']).name == source_file }
            if len(candidates) == 1:
                owners[name] = (module,raw,next(iter(candidates.values())))
                del unresolved[name]
                progress = True
            elif any(alias in inline_no_source or any(a['project'] is None for a,_ in artifact_owners.get(alias,[])) for alias in aliases):
                inline_no_source.add(name)
                del unresolved[name]
                progress = True
        if not progress:
            name = next(iter(unresolved))
            raise ValueError('unresolved compiler SourceFile/SMAP binding: '+name+' SourceFile='+repr(unresolved[name]))
    for root_id,tasks in generated_roots.items():
        roots[root_id]["generation"]["tasks"] = [tasks[key] for key in sorted(tasks)]
    archive = work / "classes"
    classes, transforms = [], {}
    for path in sorted(archive.rglob("*.class")):
        raw = path.read_bytes()
        name, _ = class_identity(raw)
        if name not in probe_records:
            raise ValueError("class probe evidence is missing")
        class_id, probes = probe_records[name]
        if int(class_id) != jacoco_class_id(raw):
            raise ValueError("helper class ID mismatch")
        record = dict(name=name, archive_path="classes/" + name + ".class", sha256=digest(raw),
                      compiler_path="compiler/" + name + ".class", compiler_sha256=digest(raw),
                      module_id="external:unresolved", source_root_id=None, source_path=None,
                      source_module_id=None,
                      source_mappings={},
                      artifact_origins=[],
                      source_status="external/no_source", class_id=class_id,
                      probe_count=0 if exclusion_reason(name, "8.10.1") else probes)
        compiled = raw
        if name in owners:
            module, compiled, source = owners[name]
            if name in inline_no_source:
                record.update(module_id=module,compiler_sha256=digest(compiled),source_status='inline/no_source')
            else:
                record.update(module_id=module, compiler_sha256=digest(compiled), source_root_id=source["source_root_id"],
                              source_path=source["path"], source_module_id=source['module_id'],source_status="bound")
            if compiled != raw:
                transforms[name] = [dict(transform="public-scoped-classes:"+digest(encoded(pipeline["plugins"])),
                                         before=digest(compiled), after=digest(raw))]
        else:
            origin = artifact_owners.get(name)
            if origin is not None:
                if any(a['project'] is not None for a,_ in origin) and not exclusion_reason(name,'8.10.1'):
                    raise ValueError('source-capable project class escaped compiler ownership: '+name)
                exact = [(a,b) for a,b in origin if b == raw]
                candidates = exact or origin
                if len({digest(b) for _,b in candidates}) != 1:
                    raise ValueError('transformed external class has ambiguous original bytes: '+name)
                artifact,compiled = candidates[0]
                components = sorted({a['component'] for a,_ in candidates})
                record['artifact_origins'] = components
                if artifact["project"] is not None:
                    basename = name.rsplit('/',1)[-1].split('$',1)[0]
                    if not exclusion_reason(name,"8.10.1") or basename not in ('R','BuildConfig','Manifest'):
                        raise ValueError("source-capable project class escaped compiler ownership")
                    record.update(module_id=artifact["project"],source_status="generated/no_source")
                else:
                    record["module_id"] = "external:"+artifact["component"] if len(components) == 1 else 'external:shared-class:'+digest(compiled)
            else:
                generated_modules = [m["module_id"] for m in modules.values() if m["namespace"] and
                    (name == m["namespace"].replace('.','/')+'/R' or name.startswith(m["namespace"].replace('.','/')+'/R$'))]
                if not generated_modules:
                    generated_modules = sorted(external_namespaces.get(name.rsplit('/',1)[0].replace('/','.'),set())) if name.rsplit('/',1)[-1].split('$',1)[0] == 'R' else []
                if len(generated_modules) != 1 or not exclusion_reason(name,"8.10.1"):
                    raise ValueError("class has no resolved artifact or generated module owner: "+name)
                record.update(module_id=generated_modules[0],source_status="generated/no_source")
                if generated_modules[0].startswith('external:'):
                    record['artifact_origins'] = [generated_modules[0][len('external:'):]]
            record["compiler_sha256"] = digest(compiled)
            if compiled != raw:
                transforms[name] = [dict(transform="public-scoped-classes:"+digest(encoded(pipeline["plugins"])),before=digest(compiled),after=digest(raw))]
        classes.append(record)
        entries[record["archive_path"]] = raw
        entries[record["compiler_path"]] = compiled
    by_name = {entry['name']:entry for entry in classes}
    for entry in classes:
        entry['source_mappings'] = source_mappings(entry,by_name,entries.__getitem__)
    selected_modules = {component['project'] for component in export['components'] if component['project'] is not None}
    selected_modules.add(context['app_project'])
    for module_id in sorted(selected_modules):
        module = modules[module_id]
        directory = Path(module['directory']).resolve()
        candidates = [(snapshot,link) for snapshot,link in snapshots if directory.is_relative_to(Path(snapshot['root']))]
        if not candidates:
            raise ValueError('selected module has no fixed Git root')
        snapshot,link = max(candidates,key=lambda item:len(item[0]['root']))
        pipeline['modules'].append(dict(module_id=module_id,namespace=module['namespace'],variant=module['variant'],kind=module['kind'],source_root_id=bind_root(snapshot,link),commit=snapshot['commit']))
    names = {c["name"] for c in classes}
    if not set(owners).issubset(names):
        raise ValueError("compiled business class missing from selected APK input")
    packaged = {}
    apk = Path(export["apk"])
    with ZipFile(apk) as package:
        if json.loads(package.read("assets/coverage/build.json")) != metadata:
            raise ValueError("APK metadata does not match prepared identity")
        for filename in package.namelist():
            if filename.startswith("classes") and filename.endswith(".dex"):
                packaged.update(defined_classes(package.read(filename), details=True))
    generated = []
    for name in sorted(set(packaged) - names):
        if name.startswith("org/jacoco/agent/rt/"):
            continue
        origin = generated_origin(name,names)
        generated.append(dict(name=name, origin=origin))
    entries["source-index.json"] = encoded(dict(schema_version=2, roots=sorted(roots.values(), key=lambda r:r["source_root_id"]),
                                                files=sorted(sources.values(), key=lambda r:(r["source_root_id"],r["path"]))))
    entries["class-index.json"] = encoded(dict(schema_version=2, classes=classes))
    entries["build-chain.json"] = encoded(dict(schema_version=2, pipeline=pipeline,build_id=metadata["build_id"], variant=metadata["variant"],
        modules=sorted({c["module_id"] for c in classes}), source_before_sha256=digest(entries["source-index.json"]),
        source_after_sha256=digest(entries["source-index.json"]), transforms=transforms, dex_generated=generated,
        instrumentation_exclusions={c["name"]: reason for c in classes for reason in [exclusion_reason(c["name"],"8.10.1")] if reason}))
    bundle = work / ".analysis_bundle.staging.zip"
    with ZipFile(bundle, "w", compression=ZIP_STORED) as target:
        for name, raw in sorted(entries.items()):
            info = ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.external_attr = 0o100600 << 16
            target.writestr(info, raw)
    with bundle.open('rb') as stream:
        os.fsync(stream.fileno())
    manifest = {k:v for k,v in metadata.items() if k not in ("server_url", "run_upload_token")}
    manifest.update(scope_policy="all-packaged-v1", toolchain=context["toolchain"], artifacts={})
    artifacts = dict(apk=apk, analysis_bundle=bundle)
    for role, path in artifacts.items():
        manifest["artifacts"][role] = dict(filename="app.apk" if role == "apk" else "analysis_bundle.zip",
                                           size=path.stat().st_size, sha256=file_digest(path))
    validate_bundle(artifacts, manifest, GitRepository(Path(context["repository"]["root"])), 2 * 1024**3)
    verify_repository(context["repository"])
    for snapshot,_ in snapshots:
        verify_repository(snapshot)
    final_bundle = work / 'analysis_bundle.zip'
    durable_copy(bundle,final_bundle)
    bundle.unlink()
    artifacts['analysis_bundle'] = final_bundle
    return manifest, artifacts
