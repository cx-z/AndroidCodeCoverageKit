# Android coverage development

Source repository: [AndroidCodeCoverageKit](https://github.com/cx-z/AndroidCodeCoverageKit).
Keep this checkout in the platform's `android_sdk/` directory beside `server/`;
the build tools and verification scripts share the server's Python analysis and
artifact validation modules. Source commits are separate from packaged SDK releases.

Current scope: **Debug/main-process support is implemented; P4 follow-up classification gaps and shared-service activation are tracked in the latest development status. No SDK publication.**
The implementation and acceptance contracts are in
[`../tasks/android_coverage_technical_design.md`](../tasks/android_coverage_technical_design.md)
and [`../tasks/android_coverage_execution_plan.md`](../tasks/android_coverage_execution_plan.md).
Development status is tracked separately in
[`../tasks/android_coverage_development_status.md`](../tasks/android_coverage_development_status.md).

Start with [`p0/README.md`](p0/README.md). The server implements Android registration/receipt schemas, v5 migration and an explicit
trusted engine dispatch with explicit unavailable handling for missing helper installations; see [`../server/docs/android_protocol.md`](../server/docs/android_protocol.md).
P2 implementation includes the [build tool](build_tool/README.md),
[public Gradle exporter](gradle/coverage.init.gradle), [runtime AAR](runtime/README.md)
and [locked helper](helper/README.md). The separate formal analyzer uses fixed originals/source snapshots, same-Build OR, strict instruction-line evidence and immutable publication. Capability reports installed helper availability; it is false when configuration or tool identities are missing/invalid. Stage and target-device evidence are tracked separately; cross-Build compiler proofs and MR history are implemented by T11/T12.

Both accepted variants use the same runtime AAR and generic build/analysis path.
The [runtime console](runtime/README.md#coverage-console) provides an SDK-owned
detail page, manual server URL override and health/probe/upload diagnostics;
hosts supply only their Debug navigation entry.
The explicitly derived, SHA-pinned `jacoco-0.8.16-asm-bounds-v1` core handles
supported complex class control flow with finite ASM budgets; see the helper
README for provenance and reproducible verification. No consumer/flavor branch
or module whitelist selects instrumentation. The device agent stays upstream
0.8.16; host network-tool fixes belong to their owning SDK.

## P3 development

Production helper compiler structures, independent Build completions, formal
method/fragment proofs and the shared MR line adapter are now implemented. Web
provides Android/JaCoCo/variant and strict partial semantics plus root-isolated
full Build source inspection. P3 isolated acceptance has passed; see the latest tasks development status for
proof boundaries and separate target-device/resource acceptance evidence. P4 target-device, iOS compatibility and deployment-kit gates, including the subsequently reopened source-classification and real-browser checks, have passed within the documented scope. Live service activation requires operator authorization.
`verification/verify_history_structure.py` exercises real Java/Kotlin compiler
and exec inputs; `verify_history_pipeline.py` exercises real fixture APK Builds,
HTTP and the production worker. Neither constitutes T15/T16 device acceptance.

## P4 acceptance and delivery boundary

Target-host device, multiple Build/launch, real GitLab/MV3/Web, minimal new iOS
compatibility, isolated cleanup/migration/failure and standalone analysis-kit
verification have recorded evidence. See the latest task development status and acceptance record for the full matrix, subsequent gaps and
which adversarial cases use isolated real inputs. The only first-phase process is
the main process. Native, Release/R8, dynamic code and IPC remain unsupported.
Android original inputs and independent completed evidence are retained; LLVM
compaction never authorizes Android deletion. Capacity includes successive
immutable results and decoded historical graphs, not just exec bytes. Volume
optimization is a separate next phase. No live deployment or SDK publication is
implied by acceptance. Both platforms share one extension/server origin and the
existing Cycle/report pages. Registration, analyzer installation and matching
Cycle/Build/Run receipt are still required in that actual runtime.

The completed source-classification sidecar uses `android-source-classification/2`:
missing XML rows alone never prove non-measurability. Compiler/source/root binding
and method line-table completeness are checked before structural exclusions;
measured instructions and valid historical hits take precedence. Unproven full
Build rows remain unknown. See `server/docs/android_protocol.md` and the final P4
acceptance record for evidence and resource limits.
