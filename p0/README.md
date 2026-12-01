# P0 fixture and helper

This is a diagnostic application, not the T09 durable SDK. It has no network,
credentials, instrumentation runner or production service dependencies. Snapshot
collection runs synchronously for measurement; numbered files can be overwritten
after a restart. Do not use it for QA retention or upload.

Prerequisites: Gradle 8.13, AGP 8.10.1, Kotlin 1.8.10, JDK 21, Android SDK 35,
JaCoCo 0.8.16. Set `JAVA_HOME` and `ANDROID_HOME` locally; paths and device identity
do not belong in source configuration. Invoke the installed Gradle 8.13 binary:

```sh
gradle :app:assemblePrimaryDebug :app:reportPrimaryDebugClasses :helper:installDist
```

Install the fixture APK from `app/build/outputs/apk/primary/debug/` on an authorized
device. Wait for installation and Activity readiness. Tap Kotlin A and Java A,
then Snapshot. A/B are independent; Snapshot status must show a successful save.
Use the local diagnostic export to run:

```sh
helper/build/install/helper/bin/helper app/build/p0/primaryDebug/report-classes /tmp/a.exec > /tmp/a.tsv
python3 ../check_golden.py /tmp/a.tsv
python3 ../verify_controls.py "$JAVA_HOME/bin/java" app/build/p0/primaryDebug/report-classes /tmp/a.exec
```

Tap Kotlin B, Java B, Suspend, Resume, Snapshot for the cumulative control;
check its TSV with `--paths ab`. Every `GOLD:` source marker is an explicit
expectation. The checker aggregates all method/class contributors before deciding
complete/partial/miss, retaining package identity for same-basename sources.

The helper instruments archived bytes in memory only to derive the expected
class ID/probe count, discards those instrumented copies, validates every exec
entry, then analyzes original bytes with JaCoCo. `CorruptExecution` creates real
wrong-ID/probe controls; it must preserve at least one hit because the exec writer
omits entries whose probes are all false. Truncated and empty inputs must fail.

## Instrumentation boundary

The current product choice is **all-module collection**, following the user's
permission to choose whichever is easier to implement. The fixture now uses AGP
app-level coverage. Both Android library modules and the JVM module participate;
a library-local `enableAndroidTestCoverage = false` does not exclude it. The
checker explicitly requires the `disabled` module's executed method to be covered.
The name `disabled` is a historical control name, not the current collection scope.

`archivePrimaryDebugClasses` reads the public app ALL ScopedArtifact.CLASSES
stream before AGP JaCoCo instrumentation; `reportPrimaryDebugClasses` copies that
original class archive for the helper. Runtime implementation and multi-release
metadata have explicit diagnostic archive exclusions. Original byte matching is
checked by class ID and expected probes, not assumed from class names.

The unused `OfflineClasses` class is retained as a historical P0 experiment.
Library-early instrumentation caused Kotlin inline private `$jacocoInit` access
errors. App-late selective instrumentation passed the fixture but is no longer
wired into the build; production does not need a module whitelist.

All-module collection still requires automatic packaged-module inventory and
fixed source/version binding for business code, including embedded Git roots.
Third-party precompiled classes may generate probes; they require class validation
and explicit external/no-source classification, without fabricated source lines
or MR denominator entries. The external JVM module here is a separate source
root, not yet an independently versioned Git repository fixture.

P0 prototype gates have supporting evidence in the development status matrix.
This does not deliver production inventory, SDK, registration, cumulative reports
or the MR resolver. A successful TSV alone is never sufficient for P0.

## Additional P0 controls

`inventoryPrimaryDebug` and `inventoryAlternateDebug` discover local project
dependencies from the variant's resolved runtime graph, then obtain source roots
and original compiler output directories through Gradle task properties. Compiler
source hashes are recorded before and after actual compiler tasks and verified
again during freeze; no post-build source text is silently rebound to old classes. This
fixture currently uses main source sets and unflavored libraries; production
flavor/generated-source inventory is not implemented. It does not scan Git for a
module whitelist or exclude a module because it belongs to another repository.

`ClassEvidence` retains class SHA/ID/probe count, SourceFile, SMAP, method ownership,
access flags, symbolic operands, label targets and exception intervals. The Python
bundle freezes exact source bytes and selected original classes. It is a trusted
local P0 snapshot, not the server ZIP protocol or a signed compiler attestation.
Existing host transforms legitimately change compiled bytes. The index retains
the compiler SHA and a trusted pipeline witness binding both before/after SHAs;
unexplained differences fail. Probe matching always uses the transformed,
pre-JaCoCo archive. A witness is not a reproducible-build or malicious-compiler
attestation.
Business row normalization rejects wrong class/source/method identities and
out-of-range lines, without clamping synthetic line numbers.

```sh
gradle :app:inventoryPrimaryDebug :app:inventoryAlternateDebug :helper:installDist
python3 ../verify_sources.py "$JAVA_HOME/bin/java" primaryDebug --report /tmp/ab.tsv
python3 ../verify_sources.py "$JAVA_HOME/bin/java" alternateDebug
python3 ../verify_variants.py "$JAVA_HOME/bin/java" /tmp/a.exec
python3 ../check_golden.py /tmp/suspended.tsv --suspended
python3 ../verify_history.py "$JAVA_HOME"
```

For the expanded coroutine control: A, Snapshot; Suspend, Snapshot; B, Resume,
Snapshot. Resume must remain unhit in the middle snapshot. Kotlin when and
safe-call/Elvis remain partial until both configured paths run.

History controls compile independent A/B/C/D/restore/copy/changed-control Java
versions and run each in a separate JVM with real offline probes. Their fixed
snapshot Git diffs reuse the server's line mapping and ambiguity veto. No Git
commit is created. The history projection is a prototype, **not** the production
MR resolver or its exact-three-ref shortcut. Equal-source/zero-current-hit checks
cannot replace the later T12 production exact-ref test.

Formal proof is deliberately bounded to pure static integer methods and
straight-line entry prefixes ending at an empty-stack boundary. It compares
owner/descriptor/access, exact operands, source mapping, CFG and exception
restrictions. Branches, exception handlers, heap accesses, calls and unsupported
operations fail proof. General Kotlin/inline/coroutine reference-dependency proof
is still unimplemented; this prototype does not declare T11 complete.

`host.init.gradle` enables AGP coverage and archives the public pre-JaCoCo ALL
class stream without editing target-host source. Run it only under the user's host
validation authorization; it does not switch submodules or modify gitlinks.
Its output is diagnostic runtime data under `/private/tmp/android-p0-host/`.
Existing workspace problems may be ignored for this validation under the user's
latest instruction; actual build failures still need evidence and minimum fixes.

Keep APKs, exec files, logs and reports in ignored build directories or temporary
runtime output. This directory does not authorize production deployment.

The host byte audit (`verify_host_pipeline.py`) checks an explicit target class
from compiler output through the transformed archive, JaCoCo output and D8
output. It requires the existing hook before JaCoCo, no existing probes, the
archived class ID in the inserted probes, and both hook and probes in final dex.
`auditP0CoveragePipeline` records task outputs for that diagnostic. P0 commands
use known AGP task names for inspection; production must retain public artifact
APIs rather than making intermediates paths a stable protocol.

`verify_kotlin_history.py` uses the cached exact Kotlin 1.8.10 compiler and its
fixed dependencies to run the same independent-version controls as Java. Both
include a missing-runtime control that must fail without producing an exec.
`verify_git_source.py` additionally reads a real independent repository's fixed
Git blob, checks source bytes and its parent's gitlink, and records class/source
identities without committing or switching branches. These tools do not turn
source equality into probe hits or bypass the trusted-build boundary.
