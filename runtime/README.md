# Android runtime AAR

This independent Android library is not the P0 synchronous snapshot exporter.
It builds using the validated AGP 8.10.1, JDK 21 and SDK 35. It is built locally as an independent AAR; remote publication/deployment is separate.

Coverage Debug uses the non-exported init provider to call `CoverageRuntime.install(application)` early. The same singleton serves Debug upload/status controls; `status()` reads a volatile
status string. Network access occurs only for explicit Run upload or console
health/probe actions. Secondary processes remain unavailable. Ordinary Debug/Release
must not include the AAR or metadata asset. The opt-in Gradle exporter supplies both only in Coverage Debug.

One scheduled serial executor owns initialization, foreground 30-second
snapshots, best-effort background snapshots, upload snapshots, queue enumeration,
receipt acknowledgement and batch state. A separate single network executor receives frozen envelope/payload values and returns receipts to the owner; blocked HTTP cannot block periodic disk saves. Capture always uses getExecutionData(false).
The SDK checks both envelope JaCoCo version 0.8.16 and the locked runtime API's
full version 0.8.16.202610240946. Missing/wrong runtime yields no synthetic exec.

Private no-backup data is partitioned by Build/main/launch/run; installation and
launch IDs are random. Each completed object retains original metadata,
credential/origin, SHA/size and exec. Files and directories are synced before
atomic publication. Over-installation does not rebind pending objects. There is
no IPC, cross-launch client merge, latest-only deletion, automatic networking or
background upload service.

Uploads gzip the multipart body, retry the original object at most three times
for transport/5xx failures, reject redirects and retain rejected/unknown receipts.
200/201/202 receipts require matching Run/Cycle/Build/format/digests/size/state and
typed flags, integral JSON size and string received_at. Fractional size is not truncated into an accepted echo. Receipt bytes are synced before confirmed exec cleanup; restart
rechecks and resyncs a surviving receipt before cleanup. Queue capacity is 128 MiB;
full capacity fails snapshotting visibly, preserves all pending data, and still
permits explicit upload of earlier objects. Complete interrupted temporary objects are SHA/identity checked, re-fsynced and atomically promoted under their original Build/launch. Incomplete objects are retained and count against capacity. Receipt/envelope retention is currently unbounded within that cap.

Compilation alone does not prove power-loss safety or Android lifecycle behavior.
Actual device failure/recovery gates and remaining acceptance status are recorded in the tasks development status. SDK distribution, performance/resource budgets and full lifecycle operations remain separate from P2.

## Consumer independence

The runtime must not branch on a consumer's project name, package prefix,
product flavor, vendor dependency or business class. Application/variant/Build
identity comes from validated metadata and is retained on each immutable object.
Host Debug navigation supplies the entry; the SDK owns the independent native
detail Activity through `CoverageRuntime.install(application).openConsole(activity)`.
Generic build/engine
compatibility belongs in the common tooling, with explicit version/identity and
resource bounds, rather than consumer-specific runtime behavior.

## Coverage console

The non-exported `CoverageConsoleActivity` has the same form and operations as
the iOS SDK console: current Cycle/Build/variant, pending and validated receipt
counts, latest snapshot size/time, manual coverage upload, editable server URL,
address source, Save, Restore package default, GET `/health`, test-file upload,
request results and application settings. Android has no cross-launch merge;
the console explains this instead of exposing an ineffective switch. Recent
upload failures describe the last batch, not a durable failed-object category.
The SDK-owned day/night palette follows the iOS console: blue/white primary
actions, secondary surfaces with blue labels, a rounded URL field and status
panel, plus orange/green/red working/success/failure headings. Typed presentation
state supplies the status color without parsing messages or altering operation
availability. The theme applies only to the console Activity, not the host app.
The header centers its title using a trailing spacer matched to the measured
back-button width, preserving symmetry when the available width changes.
Width synchronization is posted after the current layout traversal so the
initial spacer update triggers a fresh measurement.
The Activity skips re-rendering the same immutable snapshot, so idle polling
does not continuously rewrite text or reset selection.

Opening the console and saving/restoring an address do not send requests.
Only a normalized URL is persisted in private SharedPreferences. User edits
allow http/https private or link-local IPv4 and non-empty `.local` roots with an
optional port 1–65535. User info, non-root paths, query, fragment, public IP and
general DNS names are rejected, matching the iOS boundary. Restore removes only
the override and displays the current package metadata URL.

A manual console action validates the typed URL, saves a changed override and
freezes the destination for that operation. Run uploads retain each original
envelope, Cycle/Build, payload and restricted token; only the request destination
changes. Failed or mismatched receipts retain data under the existing rules.
The public no-argument `upload()` also uses a saved override, and otherwise keeps
each envelope's original destination for compatibility. The console's unchanged
package default follows that same trusted-envelope route, including loopback-only
isolated fixtures. Manually edited or saved overrides still require the LAN-root
validation above; package defaults never authorize arbitrary loopback edits.
No token is copied to
preferences, UI or errors. Health is unauthenticated; the probe uses the current
package token, uploads only generated JSON and validates size/SHA echo. Neither
diagnostic follows redirects. Leaving the page stops UI polling; an explicitly
started operation remains runtime-owned and can complete without the Activity.

The serial runtime owner publishes immutable console state. The main-thread
Activity only renders and forwards intent; read-only counts do not trigger
queue cleanup. Configuration and health require the configuration store, probe
requires validated package metadata/token, and coverage upload requires the queue
and configuration store. These operations do not require a working capture agent:
when a new snapshot cannot be captured, existing pending objects remain uploadable
with their original tokens. Restore additionally requires a package default URL.
Upload-preparation errors update the sanitized public `status()` as well as the
console message, preserving legacy observers' failure signal.

Counts are owner-confined and fully checked at initialization and upload batch
boundaries. Successful snapshot saves and receipt acknowledgements update them
incrementally; callback rendering never traverses historical receipts. A storage
failure invalidates the cached counts rather than claiming confirmation, with a
boundary recheck restoring accurate counts. Receipt acceptance and payload cleanup
always retain their existing disk validations, independently of display counts.

Existing `status()`/`upload()` APIs remain available. Rebuild the
standalone AAR before building a new Coverage package; ordinary Debug/Release
continue to omit the runtime. Local validation uses `assembleDebug`,
`testDebugUnitTest` and `lintDebug`; these do not establish target-device visual
or lifecycle acceptance.
