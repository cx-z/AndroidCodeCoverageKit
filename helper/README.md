# Locked JaCoCo engine helper

Build `installDist` with the validated Gradle/JDK. Dependency versions and SHA-256
verification metadata are committed source inputs. `ClassInventory` derives
class IDs/probe counts from original bytes for the build tool.

`platform.coverage.SameBuildReport classes output exec...` validates every exec
independently against all originals before OR merging. It writes merged.exec,
jacoco.xml and method-lines.tsv; absent/unloaded classes remain in analysis, and
covered/missed instruction counts remain separate. Duplicate inputs do not
inflate line evidence. Wrong class/name/probes, truncation and missing sessions
fail before creating output.

The helper alone emits engine intermediates. The server's separate
`ioscoverage/analysis/android` owner validates same-Build inputs and original
artifacts, applies fixed AGP exclusions and exact source-root/SMAP bindings,
aggregates all contributors before line decisions, computes fixed Git diff and
publishes fsynced immutable completion. It retains full tool/input identities and merged.exec. XML/instruction rows are
private intermediates; the server consumed policy may omit them only after
normalization/classification freeze complete raw facts. Partial/unloaded evidence stays red.

`installDist` produces engine.json binding source/build inputs and installed jar
SHA. Operator runtime config names the JDK 21 java and helper_home; the server
validates that installation and the locked external dependency SHA allowlist.
Missing/stale installations stay unavailable. The existing controlled worker
process group and runtime lease own the helper, with 512 MiB heap, two CPU workers
and 120-second timeout. Installed availability is separate from device acceptance.

The common engine profile is `jacoco-0.8.16-asm-bounds-v1`, explicitly a derived
core, not the upstream Jar. `engine-profile.json` pins the upstream core, exact
writer class and derived Jar SHA-256. `EngineBudgetPatch` changes only the pinned
ClassWriter constructor to set ASM's per-method allocation/operation budgets to
256 MiB / 2 billion; it does not change probe or coverage semantics. Limits remain
finite, and the process heap/timeout above still apply. No consumer, variant,
dependency or class-name rule selects this patch.

`prepareEngineProfile` reproducibly builds the derivative without modifying the
dependency cache. The original Jar is retained under `upstream/`, outside the
installed `lib/` classpath. The derivative contains a provenance marker; the
server and build producer verify its exact bytes and installation/source manifest.
The opt-in Gradle integration uses the same core and pinned ASM jars for AGP's
native JaCoCo instrumenter. Build-chain proof and analysis result identity retain
the engine profile and its SHA. The device agent/runtime remain upstream 0.8.16.

`../verification/verify_engine_profile.py` exercises timezone-independent Jar
reproduction, rejection of re-patched inputs, a generic control-flow case that
exceeds upstream ASM's default budget, actual JVM verification/behavior, runtime
exec, report and D8 probe identity. `--compare-classes` additionally compares all
instrumented bytes of an existing archive with the upstream core.

Optional `--analysis-classes file` selects presentable fixed-source classes;
every original still participates in strict exec class/name/ID/probe validation.
This bounds analysis heap without fabricating third-party source. Do not invoke
with different Build inputs. Cross-Build inheritance and MR projection use server-owned evidence proofs;
the helper never merges exec across Builds.

The helper also emits `method-structure.tsv`: method descriptors/access,
fully typed symbolic operands (including bootstrap constants), executable target
coordinates, exception ranges, source lines and stack boundaries. Constant-pool
indices, label object identities and frame serialization are not semantic keys.
The server keeps this evidence under completion and uses a separate conservative
compiler proof owner; exec remains strictly same-Build. Stage acceptance and
unsupported fragment/inline cases are recorded in the task status.

`MethodFlow` uses SHA-pinned ASM-analysis 9.11.1 for reaching-value and labeled
normal/ordered-catch edges. Graph extraction is bounded per method (20,000 tree
nodes, two million local-slot/node product, 200,000 interpreter operations);
unavailable graphs are explicit evidence, never fragment proof. The server
compares dependency/control slices and precise source/SMAP origins. The added
analysis Jar is excluded from AGP instrumentation's existing pinned classpath.
Current reports and original exec stay independent of historical proof results.

## Server analysis kit

`package_server.py --helper <verified installDist> --jdk <dedicated JDK21 home>
--output <new private directory>` copies server analysis code, helper, upstream
lineage, pinned verification/profile/source materials and dedicated JDK. It checks
the copied installation using isolated Python imports and executes copied Java
with only the system executable path in its environment. `package.json` records
file sizes/SHA and Java version. Credentials, registry, runtime databases, Android
SDK and Gradle caches are not package inputs.

Keep `server/` and `android_sdk/helper/` in this relative layout: installation
verification deliberately checks source materials. Generated
`smoke-runtime/config/android_analysis.json` uses absolute extraction paths.
After moving a kit, prepare operator-owned runtime configuration with new absolute
`java` and `helper_home` paths and repeat verification. A registered fixed Git
repository remains required; iOS retains its normal Python/Xcode environment.
The packager does not deploy services or change global Java/Xcode selections.
Resource/deployment acceptance and remaining limits belong in platform tasks.

## Controlled graph omission

`SameBuildReport classes output [--analysis-classes file]
[--skip-method-structure] exec...` accepts each option once before exec inputs.
Default invocation still extracts and writes the full method structure. The new
flag omits only `MethodStructure.append` and `method-structure.tsv`; all original
class/name/ID/probe/session checks (including unselected classes), selection,
OR merge, XML, method-lines, metadata and merged exec remain identical. Unknown,
duplicate/incomplete flags or absent exec fail. Output is always this invocation's
new private directory, never a published fixed object.

Only the server may authorize this mode after full exact fixed-object completion,
input/role/physical/logical validation and durability sync. Fresh classification
uses the object's bounded graph stream and this Run's XML/raw; it cannot use old
classification or recreate a whole plaintext TSV. Absence uses default generation;
corrupt or partial existing objects reject. Other fixed roles still generate and
compare. See the server's `docs/android_fixed_storage.md`.

Build a new isolated `installDist` with the locked JDK/Gradle/dependencies. Source,
jar and `engine.json` identities must agree; the server checks adjacent helper
source even if its jar has not changed. Deploy or roll back the server, helper
source and installed manifest/jars as a verified pair under separate operator
authorization. Never change a production source checkout early or edit a manifest
to imitate an old installation. Tool changes legitimately require a new first
object. No JaCoCo/ASM/JDK/Gradle or SDK/APK upgrade is part of this mode.

`verification/verify_method_structure_skip.py --java <java> --helper <installDist>
--output <new-private-directory>` compiles tiny classes and a test-only observer,
counts actual append entries and checks default/skip output equality, selection,
OR and negative exec/option cases without modifying the helper installation.
