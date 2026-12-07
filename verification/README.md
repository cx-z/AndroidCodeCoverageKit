# Android registration and device verification

## Console regression checks

Run `JAVA_HOME=<validated-jdk-21> python3 -m unittest discover -s android_sdk/verification/tests -v`
from the platform directory. The runtime tests compile the real runtime, queue,
configuration and transports, substituting only the Android platform APIs and an
optional agent fixture. They use temporary queue files, real serial executors,
gzip loopback HTTP and strict receipts. The JSON test dependency is read from the
Gradle cache or `COVERAGE_TEST_JSON_JAR`. They cover unavailable capture recovery,
sanitized preparation failures, incremental snapshot/acknowledgement counts and
the absence of historical receipt reads during intermediate upload callbacks.
They do not validate Android lifecycle delivery, UI rendering, real JaCoCo output
or directory fsync/power-loss durability.

`verify_host_upload.py` now follows the host's “代码覆盖率” entry into the SDK
console. `host_coverage_console.py` locates the upload button and result state in
the observed, scrollable form, and reads completion without opening old status
dialogs or navigating back out of the console. Its navigation tests use synthetic
UI hierarchies, never a phone or service. Before any upload it requires the form
to show the isolated package default origin and no persisted user override;
it refuses a different destination instead of changing user configuration.
The actual host verifier still requires
the separately authorized isolated host context described below; local tests do
not substitute for its device/worker acceptance.

`verify_source_classification.py --result <completed-formal-directory> --output
<new-private-directory>` validates the original completion and replays JVM
nonmeasurement from frozen source, original line inventory and pinned JaCoCo
counters. It records every resolved/remaining unknown, unchanged measurable
counts, sidecar SHA/size, runtime and process peak RSS. It never edits the source
result, DB, APK or exec. Use a real host result for capacity evidence; a fixture
does not establish host resource budgets. New production results publish this
sidecar through the normal immutable analysis path.

P2 development also provides `verify_build_registration.py` for freshly built
T08 fixture contexts: real HTTP registration, GET verification, APK signature,
private distribution and exact replay, with no APK repacking. It requires
`--work`, new `--output`, and `--apksigner` paths. This is separate from the P1
repacking adapter below.

`verify_runtime_upload.py` uses an already installed, separately authorized
disposable SDK validation APK. It observes its SDK UPLOAD button, creates an
isolated server, registers the actual Build, temporarily reverses the fixture's
loopback port, verifies SDK gzip uploads/receipt cleanup, and removes only that
mapping on exit. Arguments: `--work`, new `--output`, `--adb`. It never proves a
formal report or target-host acceptance. Do not use it with business packages or a
real service endpoint. Use the current device matrix and tasks development status for actual acceptance coverage.

This verifier consumes the existing P0 fixture's original compiler/class archives,
pre/post compiler source digests and APK DEX. It freezes those source bytes in a
new temporary Git repository, adds schema 2 metadata to a copy of the APK, aligns
and signs that copy with a temporary fixture key, and verifies the signature.
It then exercises the real HTTP server and private process worker with a new
isolated registry/database/runtime. It does not install the APK or touch a deployed
service. Repacking/signing here is a test adapter, not the T08 build plugin.

From the platform directory (all paths below should be absolute):

```sh
python3 android_sdk/verification/verify_p1_server.py \
  --output /private/tmp/p1-registration-unique \
  --jdk "$ANDROID_JDK_HOME" \
  --build-tools "$ANDROID_BUILD_TOOLS" \
  --execution /private/tmp/p0-captured.exec
```

Use the cached JDK 21 / Android build-tools 35.0.0 and the P0 primaryDebug exec.
The output directory must not exist. The P0 fixture outputs and helper installDist
must already be present as described in ../p0/README.md. The verifier checks
pre/post source snapshots before using them; changed/missing inputs fail instead
of silently rebinding the current source. It does not rebuild or alter the host.
All commits made by this harness are inside its newly created temporary fixture
repository, never inside a workspace repository.

Expected: Build creation and exact replay, durable Run receipt, one persisted
generation, explicit android_analysis_not_available from the production worker,
and no increment on Run replay. evidence.json records input digests and receipts;
APK, class bundle, temporary signing key, SQLite and evidence stay under --output.
No real credentials are used. This proves P1 receipt/dispatch, not device SDK
retention, a usable Android report, or final target-host/iOS acceptance.

## P2 production-path and device verification

`serve_host_pipeline.py` creates only a new isolated registry/runtime/Cycle and
runs actual prepare → build → register → GET/APK/signature → private distribution.
It never repacks the APK. `--resume` only resumes frozen validation and exact
registration against that stopped disposable runtime. The service can receive
explicit device uploads and uses the real process worker/formal analyzer.
`create_runtime_fixture.py` creates a source-only Activity fixture in a new temp
Git repository; its fixture commits never mutate a workspace repository.

`device_queue_matrix.py` is restricted to `coverage.fixture.p2`. It observes the
actual upload/status controls, checks private queue byte identities and applies
503/409/wrong-receipt/held-response faults only through `http_faults.py` in the
isolated service after real Run commit. Cases cover finite retries, actual read
timeouts with concurrent periodic saves, force-stop before receipt, complete
staging recovery, capacity failure and receipt-based cleanup recovery. The last
case constructs the exact post-receipt/pre-unlink state from original server
bytes; it is not a physical power-loss claim. Existing old-Build pending objects
must retain their identity and payload. All outputs remain private runtime data.

`verify_device_union.py` uses normal Activity A-only/B-only launches, actual SDK
snapshots/HTTP and completion-validated ReportStore reads. It verifies strict
partial red, unloaded red, same-Build OR and repeat counts. Full Build inspection
is separate from MR diff, including independent source roots.

`verify_formal_analysis.py --failure-controls` operates only on an offline
runtime copy. It runs the real isolated worker/lease/scheduler/report reader,
proves corrupt input cannot replace latest success, and recovers the exact
Cycle-published/orchestration-unpublished window. Full deployment/resource
acceptance, T11/T12 inheritance and T15/T16 final field acceptance remain separate.

`verify_host_upload.py` reads the already-opened host Debug controls and requires
normal initialization snapshots plus no prior automatic upload. `--receipt-types`
returns a fractional size and numeric received_at after real persistence; the SDK
must retain every object, then acknowledge exact replays with normal receipts.
It waits for the real async report and reads main/independent source files.

`verify_pending_device.py` uses preserved old-package objects and a new empty
runtime to exercise actual 202 receipts, durable server retention and later exact
Build promotion. It never edits the old object's Build/launch/payload.

`create_runtime_negative_fixture.py` and `verify_runtime_unavailable_device.py`
exercise missing and real older runtimes. A test-only Application bootstrap
initializes the real old offline agent before providers without generating a
probe entry or exec; this isolates the SDK version check from an uninitialized
agent. These APKs are negative controls outside the distribution/analysis gate.

`verify_helper_failures.py` feeds altered ID/name/probe framing from a real exec
into the real locked helper, then executes actual timeout and JVM-failure
controls. Every case must fail without engine output. This complements the real
worker/latest-success and publication-window controls, rather than substituting
for them.

`verify_worker_rejection.py` intentionally poisons only an already successful
disposable service with a new wrong-class-ID Run. The real HTTP request commits
and schedules it, then the actual Java helper must fail while that input and the
previous completion-verified report remain. Do not run against a deployed runtime;
there is no negative-input deletion or success recovery shortcut for that Build.

`verify_engine_profile.py` validates the common bounded-computation derivative
without consumer code. Required arguments are `--java`, `--helper`, `--agent`
(upstream runtime Jar), `--d8`, `--android-jar`, and a new `--output` directory.
It reproduces the exact derived SHA in UTC and Asia/Shanghai, verifies the only
changed upstream class, rejects an already derived input, reproduces the default
ASM budget failure on generated Java control flow, executes original/instrumented
code with JVM verification, captures real exec, creates a real report and checks
D8's exact class/name/probe binding. Optional `--compare-classes` compares every
instrumented byte identity in an existing original-class archive against upstream.
The Java probe lives under `verification/java`; no production runtime hook is used.

`verify_formal_analysis.py` allows 600 seconds for full host archive verification
and immutable report publication. This verification wait does not change the
production helper's 120-second timeout, heap, process group or lease bounds.

## P3 development verification

`verify_history_structure.py --java <jdk21/bin/java> --output <new temp directory>`
compiles and executes independent A/B/local-edit/shift/restore/control versions,
runs the production helper, and checks production formal history decisions with
unchanged current counters and partial red. It reuses only the P0 offline JVM
execution harness, not the P0 proof implementation.

`verify_history_pipeline.py --output <new disposable pipeline output>
--java <jdk21/bin/java> --gradle <gradle8.13> --apksigner <build-tools35/apksigner>` exercises
two real registered fixture APK Builds, exact archived class JVM exec, HTTP upload,
production process worker and formal detail reads. Its dedicated temp-source guard
prevents use against business repositories or deployed services. It requires the
History fixture added to the source-only runtime fixture and a running isolated
`serve_host_pipeline.py`. This is JVM exec of APK-bound originals, not new device
execution or T15/T16 acceptance. Full P3 matrix/UI acceptance remains separate.

`verify_graph_history.py` and `verify_kotlin_graph.py` compile independent fixed
Git fixtures, capture real JVM exec and use production normalization/proofs.
They cover branches/loops/exception slices, changed guards/catch types, symbols,
root/module/source rejection and Kotlin cross-file inline/reified/default/lambda/
coroutine origins. Class IDs come from actual ClassInventory, and inputs retain
real source Git commits and class/exec/engine hashes.

`verify_p3_pipeline.py --output <new /private/tmp directory> --java <jdk21/bin/java>
--gradle <gradle8.13> --apksigner <build-tools35>` owns a fresh runtime/source Git,
builds/registers two APKs, produces independent APK-bound JVM exec, uploads via
HTTP and uses the production worker. It verifies B with no Run, then B zero hits,
exact-ref history, C with no Build plus late A, local evidence corruption, bad exec
preservation, immutable issued views and real report/source credential reads. It
stops only its own service on exit and preserves all inputs/results.

`serve_p3_browser.py --pipeline <that pipeline directory> --output <new temp dir>`
serves those real resolver outputs to production Web and extension content/API/DOM/
viewport/renderer code in a neutral browser fixture. Only GitLab/message transport
is substituted. Browser checks cover inline/parallel, fold/unfold/scroll, exact row
SHA rejection, late responses, four-state equality and separate formal/MR ratios.
This does not install an extension into a production GitLab tab or replace T15.

## P4 runtime-copy resource verification

`verify_p4_runtime.py --source <stopped disposable host pipeline> --output <new
/private/tmp directory>` copies its runtime, inventories every managed file by
size/SHA, runs production cleanup dry-run/apply, verifies zero Android byte
changes, and runs the current process worker/report reader. It samples its own
process descendants every 0.5 seconds and records per-process Python/Java RSS,
elapsed time, managed growth and method-structure bytes. Sampling is an observed
lower bound, not a heap limit or a multi-Build throughput guarantee. Analysis
failure remains a failing exit code. All outputs stay outside Git.

Use only stopped disposable inputs. This does not snapshot live databases,
authorize real cleanup, install APKs or replace T15/T16 field tests.
