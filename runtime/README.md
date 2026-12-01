# Android runtime AAR

This independent Android library is not the P0 synchronous snapshot exporter.
It builds using the validated AGP 8.10.1, JDK 21 and SDK 35. It is built locally as an independent AAR; remote publication/deployment is separate.

Coverage Debug uses the non-exported init provider to call `CoverageRuntime.install(application)` early. The same singleton serves Debug upload/status controls. `upload()` is the only network trigger; `status()` reads a volatile
status string. Secondary processes remain unavailable. Ordinary Debug/Release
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
Host Debug navigation belongs in the host integration. Generic build/engine
compatibility belongs in the common tooling, with explicit version/identity and
resource bounds, rather than consumer-specific runtime behavior.
