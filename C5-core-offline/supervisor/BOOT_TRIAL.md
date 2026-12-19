# One-use startup permission

C5 · webOS 25 · 33.31.69 · 19 December 2026

**Before the first trial, require permission for one attempt and consume it before entering the driver.** If the driver hangs, the next fresh startup can skip the experiment without a working network, UI, supervisor or USB drive. This protects against repeating a driver failure. It cannot reboot a frozen kernel, repair damaged storage, or undo a saved model value before LG reads it.

This page records the [original test-only prototype](src/tests/boot_permit.rs). The [launcher implementation](LAUNCHER.md) now includes a separate owner, durable permissions and cleanup logic in the release build. The launcher has been validated offline only. No startup service or persistent file was installed on the TV.

## What the C5 could see in time

These observations are from one existing snapshot boot. Times are seconds on the TV's boot clock. The HDMI service start is a comparison point. We still lack the instant of the first externally readable HDMI EDID.

| Time | Observation | Use in a recovery plan |
|---:|---|---|
| 10.643 | LG's power service recorded a remote-key start | Earliest retained reason on this boot |
| 11.374 | The boot manager received the power-on reason | Possible manual veto, pending a real on-set button comparison |
| 11.380 | Boot manager requested the HDMI app | App startup can precede writable storage readiness |
| 11.451 | `mount-readwrite.service` finished | Candidate point to verify the actual persistent directory |
| 12.513 | `extinput-integration` started | First of the three monitored HDMI services |
| 14.656 | udev process started | Discovery via udev would already be late |
| 15.090 | Physical device manager started | It requires udev and the service bus |
| ~15.35–15.38 | Estimated creation times of the eight hardware USB root hub objects | A drive still needs enumeration and a readable filesystem |
| 15.465–15.573 | Hardware hubs recorded by udev | Independent check of the late timing |
| 16.331 | Physical device manager reported ready | Its configured USB root is `/tmp/usb/` |
| ~27.93 | Homebrew startup marker | Too late to protect an earlier trial |

**USB.** No mass-storage device was attached. Three readings of each hardware root hub gave comparable estimates. We excluded the two virtual hubs, checked that the monotonic and boot clocks agreed and found zero recorded successful suspends. We subtracted the kernel's [connected duration](https://github.com/torvalds/linux/blob/v5.4/drivers/usb/core/sysfs.c#L364-L372) from uptime. Upstream Linux initializes that counter during [USB device allocation](https://github.com/torvalds/linux/blob/v5.4/drivers/usb/core/usb.c#L635-L644). These are estimates of the current hub objects on LG's kernel. A hub registration, a udev timestamp and a drive mount are three separate events. This capture cannot exclude a prior controller instance or establish timing with a drive present on another boot.

Do not interpret an empty USB folder as proof that a user has declined recovery. A future late check could recognize a fixed disable marker on an already mounted volume, suppress rearming and offer restoration. Never run programs or accept paths from the drive. An early attempt must remain recoverable if no drive ever appears.

**Power button.** LG's installed boot table distinguishes `localKey` and `remoteKey`. An earlier observation returned `localKey`, while the timestamped boot returned `remoteKey`. No controlled comparison ties each to a physical action on this firmware yet. Verify the two inputs on cold start and standby separately. During a trial only a fresh, explicitly approved reason should allow progress. A local-key veto, an unknown reason or a timeout should leave the driver off. A wake reason cannot establish that the preceding shutdown was clean.

**Storage.** The early `var.mount` timestamp is misleading. The manager's mount table contains both a read-only lower view and a later writable ext4 bind at `/var`. LG's writable mount script performs the relocation. The completed boot showed identical device and inode numbers for `/var/lib` and the corresponding path under LG's common data volume. A future gate must establish that identity, the expected filesystem, the private directory and the writable mount again at decision time. The original system unit locations had read-only backing. No supported way to include a new job in the initial or restored boot transaction has been verified. The measured interval from storage readiness to external input was roughly 1.06 seconds. It is not a scheduling guarantee.

## Proposed trial

1. Keep the stock model for the first tests. A separate explicit action prepares one valid record, bound to the exact installation, software, kernel, module and trial. Synchronize the file and parent directory. Do not allow any other writer to create or replace a permit during consumption.
2. Let the stock manager skip the entire optional job unless `once` exists and `spent` is absent. This check belongs outside the experimental loader. LG's normal jobs must never require success from the experiment. Use no automatic restarts and a bounded start timeout. A [systemd condition](https://www.freedesktop.org/software/systemd/man/250/systemd.unit.html#Conditions%20and%20Asserts) can skip a job. Ordering only applies to jobs actually scheduled. A [service timeout](https://www.freedesktop.org/software/systemd/man/250/systemd.service.html#TimeoutStartSec=) cannot recover a blocked kernel.
3. Have a minimal, independently validated component claim the record before reaching experimental code. Move `once` to `spent` in the same directory, [sync the directory](https://man7.org/linux/man-pages/man2/fsync.2.html) and read back the expected identity, contents and absence of the original. Only the invocation that actually performed the move can continue. Existing `spent` is never authorization. Enforce a private directory and serialized issuance. The test uses [rename](https://man7.org/linux/man-pages/man2/rename.2.html) with those assumptions. Deployment would need directory-relative operations and protection against replacement and mount changes.
4. Recheck firmware, actual post-resume audio readiness, any manual veto and the time budget. Keep DTS off on uncertainty. Only then may the next stage begin. A successful trial also consumes the permit. The normal supervisor must never bypass this decision.
5. A fresh startup after a failed attempt should run without the driver. A surviving process after standby must check current ownership and state. Never resume an old authorization from a snapshot. The kernel boot ID repeated on this TV across a physical power loss. A later production policy could authorize a future attempt after a verified clean exit with the driver safely retired. A missed clean exit would keep DTS off pending inspection.

**Failure boundary.** If the gate fails before consumption, the original record may remain. If power is lost before directory synchronization, either directory state may survive. No driver attempt is allowed in this interval. A fault in the early integration itself could still recur. Rehearse the gate with a harmless payload first. An earlier snapshot must never restore execution after authorization and replay the handoff. The running manager reported its runtime watchdog disabled. The existence of a watchdog device alone does not establish that a hardware reset will occur.

**Wear.** A one-use trial changes storage when explicitly prepared and consumed. A disabled launch, polling, ordinary wake in the same process and changes of codec require no state writes. A permanent policy should keep routine state in RAM and avoid rewriting an unchanged LG field. The C5 exposed both [eMMC lifetime estimates](https://raw.githubusercontent.com/torvalds/linux/v5.4/drivers/mmc/core/mmc.c) in the lowest reported band and normal reserve status. These [coarse estimates](https://www.congatec.com/fileadmin/user_upload/Documents/Application_Notes/AN50_eMMC_Lifetime.pdf#page=12) cannot measure the cost of an individual update. [ext4 journal traffic](https://docs.kernel.org/filesystems/ext4/journal.html) and flash management can exceed the byte count of the record.

## What was tested

* On the running C5, `systemd-analyze condition` evaluated two path conditions using existing and absent stand-in paths. Only `once` present with `spent` absent succeeded. Both present, neither present and spent alone skipped. No units were loaded for this test. All six monitored LG services remained active with zero automatic restarts.
* On the Linux builder the same condition table matched. A mock transaction with an optional trial and inert commands passed unit verification. No service was installed or started.
* All 109 native tests passed. The four new tests also passed with the ARM build under QEMU. They cover incomplete records, a stale build, a symbolic link, conflicting markers, unavailable storage, interruptions around the rename and sync, a denied handoff, a successful handoff and 16 simultaneous contenders. Only one contender advanced. The tests use a fixed placeholder identity.
* A separate ext4 exercise killed a disposable process at five boundaries and tried three fresh processes after each kill. Before the rename exactly one future attempt remained possible. After the rename, after directory sync, after verification and at simulated handoff, zero fresh processes advanced. Process death leaves the kernel and its filesystem cache running. This does not test a power cut, physical flash durability or the C5's snapshot implementation.

## Loading at the first DTS packet

LG's HDMI watcher distinguishes DTS core and HD before deciding whether to change the codec. With `TrueHD+dts` it can also keep the existing selection. A repeated identical notification may therefore fail to start a decoder that was rejected earlier.

On two recorded DTS core transitions the stock kernel reported refusal 0.6 and 0.5 ms after the input changed to DTS. On a separate [idle initialization](IDLE-STARTUP.md) the interval from reporting the layout to active was 46.582 ms. The complete load and checks took longer. These are individual observations, not fixed bounds. A passive notification gives no guarantee of meeting the first request. Linux's [module request facility](https://www.kernel.org/doc/html/v5.4/core-api/kernel-api.html#module-loading) still uses a userspace loader. A trampoline in RAM would itself require prior installation.

An on-demand design would need a supported way to defer the individual DTS request, let unrelated audio proceed, and recheck input, pipeline, codec, output and receiver after readiness. Cancel stale requests on any change. On success dispatch the current request once. On failure leave that DTS stream stopped without stalling normal HDMI processing. No supported point to hold or reissue that request has been verified. A previously rejected request is not automatically replayed by this module. The simpler comparison is an already initialized driver that stays idle until DTS arrives.

A saved `TrueHD+dts` may still advertise unsupported audio after a skipped boot. [Restoring the owned configuration field and checking every live HDMI offer](BOOT_RECOVERY.md) remain separate from preventing a second module load.
