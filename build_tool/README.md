# Coverage Debug build gates (T08)

This production build path is separate from the P0 snapshot JSON and P1 APK
repacking adapter. It exports all supported packaged classes from public APIs,
including source, generated inputs and precompiled artifacts. Read the tasks
development status for the actual device/report gate; registration alone does
not prove runtime acceptance.

Run with `PYTHONPATH=android_sdk/build_tool python3 -m coverage_android` from the
platform directory. Supply packaging and restricted Run credentials through
`COVERAGE_PACKAGING_TOKEN` and `COVERAGE_RUN_UPLOAD_TOKEN`; never CLI arguments.
The tokens must differ. Packaging credentials exist only in the HTTP client.
The private context and generated APK asset contain only the restricted token.
Keep the context outside the source checkout, never under a tracked directory.

For `build`, set `JAVA_HOME` to the validated host JDK directory on that command's
environment as well as supplying `--java .../bin/java`. Gradle selects its JVM
from `JAVA_HOME`; `--java` selects the helper executable. No global Java selection
needs to change.

Keep that process-local `JAVA_HOME` for `register` too: Android's `apksigner`
launcher also selects Java from it. If signing verification fails after a valid
registration, correct the tool environment and repeat `register` with the exact
frozen artifacts; do not rebuild or rebind the registered Build.

The prepare config has exactly these fields:

Select the complete variant name: standard `debug` and flavored names such as
`googleDebug` are supported. The Gradle exporter selects the public AGP
`buildType == 'debug'`; Release variants remain unavailable.

```json
{
  "repository": "/absolute/clean/git/root",
  "server_url": "http://coverage-host:port",
  "cycle_id": "canonical-uuid",
  "target_ref": "registered-target-ref",
  "app_project": ":app",
  "variant": "googleDebug",
  "application_id": "host.application.id",
  "version_name": "host-version",
  "version_code": 1,
  "toolchain": {"agp":"8.10.1","gradle":"8.13","kotlin":"1.8.10","jdk":"21"}
}
```

Commands, in order:

```sh
python3 -m coverage_android --work /private/context prepare --config /private/config.json
python3 -m coverage_android --work /private/context build --gradle /absolute/gradle --java /absolute/jdk/bin/java --helper /absolute/helper/install/android-coverage-helper
python3 -m coverage_android --work /private/context register --apksigner /absolute/build-tools/apksigner --distribution /private/new-distribution
```

Build the standalone `../helper` with the validated Gradle/JDK before use. Its
dependency lock and SHA-256 verification metadata are versioned. Build the standalone `../runtime` AAR before prepare as well. Build contexts
are single-use; retry registration with the same immutable products, or prepare
a new identity to rebuild. Source changes require a new clean fixed commit;
the tool does not commit, stage, stash, switch refs, or hide modifications.

`../gradle/coverage.init.gradle` is opt-in Coverage Debug mode. Ordinary invocations
without this init script inject no metadata. Only the full selected Debug variant
receives generated assets through the public variant sources API. Class input
uses public ALL ScopedArtifact.CLASSES, APK selection uses public SingleArtifact.APK
and BuiltArtifactsLoader. No production intermediates path is guessed. All
compiler executions bind Build identity as an input, disable cache reuse, and
record actual before/after source inputs and destination directories. Generated source roots bind executed generator/compiler inputs and exact output SHA maps. Ambiguous or missing business source bindings fail explicitly. Independent Git roots and nested gitlinks retain their own immutable identities.

For each SourceFile, ownership must match both the compiler task's frozen source
inventory and the source's lexical package declaration. Kotlin source directories
need not mirror packages; a matching directory never overrides a conflicting
declaration or chooses between two same-package candidates. Comments and literal
payload cannot declare a package. Default packages are supported; unsupported or
ambiguous package syntax fails closed. Exact SMAP alias proof remains available
for inline-generated classes.

Java package ownership translates Unicode escapes before recognizing comments
and tokens, following [JLS 3.3](https://docs.oracle.com/javase/specs/jls/se21/html/jls-3.html#jls-3.3).
Backslash eligibility and repeated `u` markers are observed, translated characters
are not recursively decoded, and malformed eligible escapes reject ownership.
This translation applies only to package binding. Source-line nonmeasurement
continues to decline original Java files containing Unicode escape spellings;
logical translated lines never replace physical coverage coordinates.

Registration checks artifact bytes, POST receipt, GET manifest, APK metadata and
APK signature before publishing a private directory with `app.apk` and
`verified.json`. A raw build-directory APK is not a verified distribution.

Tests: `PYTHONPATH=android_sdk/build_tool python3 -m unittest discover -s android_sdk/build_tool/tests -q`.
Real HTTP verification: `../verification/verify_build_registration.py` consumes a
fresh disposable fixture context without repacking its APK.

`finalize --java ... --helper ...` may resume only post-build validation of frozen
outputs after a validation interruption. It rechecks plugin/AAR/source/compiler
identities and never recompiles under an old Build ID. Exact existing artifact
bytes may be recovered; conflicts stop distribution. A rebuild requires prepare.

Variant selection is a build-context input, not an SDK flavor switch. The
opt-in plugin uses the common SHA-pinned `jacoco-0.8.16-asm-bounds-v1` derived
core described in `../helper/README.md` for AGP native instrumentation. The same
verified helper installation performs class inventory and server analysis.
Prepare binds the profile; build/export/finalize verify the installation manifest
SHA and record it in build-chain plugin proof. Replacing an engine requires a
new context/Build, never rebinding an old APK. No module exclusion or selective
instrumentation fallback hides a resource-limit failure. Consumer acceptance
results and remaining limits are recorded in the task development status.
