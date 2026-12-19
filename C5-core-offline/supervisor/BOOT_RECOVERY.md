# C5 recovery if SSH is unavailable

For the proposed first driver trial see [One-use startup permission](BOOT_TRIAL.md). That experiment protects against repeating a driver attempt. Restoring a saved model override is a separate responsibility.

**Lab policy for firmware 33.31.69** — keep `TrueHD+dts` enabled across playback checks in the same guarded session. Return to `TrueHD` when the temporary session ends. A permanent installation could retain the enabled value across normal starts. No independent way to restore the factory key before LG consumes it has been verified on this TV. The initial offline investigation was followed by the two controlled startup trials below.

## What survives

The live lab path asked LG's configuration service to save one key. An independent process requested the original value after the trial. In the captured model comparison, the effective model and factory file both followed `TrueHD` → `TrueHD+dts` → `TrueHD`. Only the four added bytes differed. The main database hash stayed constant. A separate volatile request left the model at `TrueHD` in all four samples. Early stage reports did not retain both file hashes. See the [configuration investigation](CONFIGURATION.md) and [guarded setter](src/device/profile.rs).

A fully saved override should survive loss of power. The [GLib helper](https://docs.gtk.org/glib/func.file_set_contents.html) uses consistent replacement for an existing nonempty file. [Durability is a separate guarantee](https://docs.gtk.org/glib/flags.FileSetContentsFlags.html). An interruption around the replacement could leave either version, including during rollback. Readback alone does not prove a durable write.

On this set both a normal software restart and a physical power interruption preserved the completed, flushed override. The temporary driver, badge and custom startup scripts were absent. The software restart found the override in memory and on disk at 32.79 seconds and restored it before LG's final boot milestone. On the physical outage trial LG completed startup at 34.42 seconds. The setting was still active at 53.19 seconds, with unmuted 48 kHz PCM over eARC. All six monitored services were active with zero automatic restarts. The kernel boot ID repeated across the power cut. We checked the uptime reset, startup logs and the actual disconnection.

LG generated both DTS descriptors on all four sockets without the driver. This did not enable the kernel audio path by itself. After single-key rollback the previous offer stayed on two ports for over a minute. A stock restart and selection of the inactive source restored all four EDID hashes, both database hashes and normal audio. The checks cover this firmware with the measured eARC receiver. They do not cover power loss during a write, an automatically loaded module or a firmware update. No deliberate interruption of a write is planned.

## Evidence from this set

* The saved `configd` matched the TV. Offline ARM replay reached the factory database load from the normal cached startup and the snapshot resume callback. The latter schedules the load after the snapshot readiness call. The test stubbed storage, the system wait and external dependencies. It does not predict elapsed time, HDMI success or a broken boot.
* On one running system the reported process start times were about 2.37 s for `configd`, 3.00 s for audio output, 10.31 s for device reset, 12.22 s for external inputs, 14.40 s for the network manager and 29.13 s for the SSH daemon handling our session. The storage-ready signal can arrive after the configuration process starts. These observations are neither deadlines nor measurements of the exact factory file read.
* Audio output, video output and device reset require `configd`. The network manager and the service bus had no direct requirement on it. This leaves open the possibility of network recovery, without guaranteeing that a working network and remote login will start.
* The installed [Homebrew Channel 0.8.0 startup logic](https://github.com/webosbrew/webos-homebrew-channel/blob/v0.8.0/services/startup.sh) checks a marker it sets during its own startup. The failsafe branch skips the normal startup scripts. The [emergency network fallback](https://repo.webosbrew.org/apps/org.webosbrew.hbchannel/) depends on reaching Homebrew and having a working network. It offers no automatic rollback of LG's model key. Do not induce crashes to trigger it.
* LG's local storage protection list contains the parent directory and main database but omits the factory filename. The saved device reset component references this list from its storage overflow handling. The reset path also delegates work to platform storage components. This evidence cannot establish whether a user reset would remove the override.

## Recovery options

| What still works | Recovery action and limit |
| --- | --- |
| webOS and the configuration service, with SSH unavailable | The planned local app should offer **Disable DTS and restore TrueHD** even without a network, connected receiver or active HDMI source. Today there is no installed DTS app. If Homebrew opens and the network works, check the existing SSH setting there. |
| A local recovery helper can run but Home is unavailable | A future independent helper could request the same one-key restore if the service responds. It must work without the player, laptop or DTS driver. A late helper cannot cover a failure that prevents it from starting. |
| A failed startup during Homebrew initialization | Its own failsafe may skip custom scripts. The factory value remains in effect. The failsafe is not a recovery path for failures earlier in LG's boot. |
| No menu, network or local helper | After power is off, disconnect HDMI and USB devices and try one cold start following [LG's troubleshooting guidance](https://www.lg.com/za/support/product-support/troubleshoot/help-library/cs-CT20230028-20150759138533/). This may isolate a device negotiation failure. It cannot erase the saved value. If the TV still fails, seek LG service. |

[LG's user reset](https://www.lg.com/us/support/help-library/how-to-reset-your-lg-tv-to-factory-settings--20155565123582) requires working menus and can remove apps, accounts and settings. It could remove the very tools needed for repair. [LG's standard USB update](https://www.lg.com/us/support/help-library/lg-tv-how-to-manually-update-software-CT10000018-20154165668198) needs a compatible package and on-screen confirmation. Neither is a verified offline restoration procedure for this key.

## Service decision on startup

Keep three things separate. The app records the user's preference. LG holds the actual model key. A small independent recovery record would track whether the last attempt ended cleanly. On this set, `getBootStatus` showed a normal, completed boot with snapshot resume. `getPowerOnReason` reported `localKey`. These fields describe the current boot and its trigger. Neither proves that the previous shutdown was clean. No previous journal boot was available to compare.

The following is an offline policy for an installation that has already verified ownership, a working restore path and compatibility with the current firmware.

| Previous state and user preference | Current saved and effective value | Service decision |
| --- | --- | --- |
| Clean, enabled | `TrueHD+dts` | Record the active session and leave LG's key alone. Check driver and HDMI setup separately. |
| Clean, enabled | `TrueHD` | Record the active session durably before enabling the one field. Verify both views. |
| Clean, disabled | Either known value | Restore only if still enabled. Never start the driver. |
| Credible crash signal, interrupted session or recovery hold | `TrueHD+dts` | Record a recovery hold first, restore only the owned key, verify it and stay disabled pending explicit acknowledgement. |
| Same failure conditions | `TrueHD` | Keep the hold. No LG write and no automatic retry. |
| Service unavailable, unowned override, unknown model or inconsistent reads | Any | Block activation and report recovery incomplete. Avoid speculative writes. |

A startup-success marker alone would miss a later crash. To cover the entire active period, keep a durable marker until verified clean shutdown or disable. A power cut or lost shutdown notification can look like a crash. Prefer requiring manual re-enablement over repeated boot failures. An ordinary standby wake in a surviving process should recheck the actual state without treating its own marker as a previous failed launch. An interrupted restore must leave the hold in force even if the user preference still says enabled.

This policy assumes an opportunity to run. A marker saved by a late service cannot cover a failure before it starts on a subsequent boot. A guard for that gap must operate before LG loads the field, or the permanent override must remain off. The tests keep automatic enable blocked when that prerequisite is missing.

## Local app and rollback design

1. Keep the app's preference for DTS separate from the saved factory value. On disable, first stop future reapplication, shut down the active driver safely and retire owned EDID and badge changes. Keep the restore action available if the driver was never loaded.
2. Verify that this installation owns the override and originally recorded `TrueHD`. Read the current model and factory field again. If both are already stock, report success without writing. Stop on an unknown model, mismatched evidence or unresponsive service.
3. Use LG's normal configuration service with the single payload `{"configs":{"tv.model.edidType":"TrueHD"}}`. Preserve the current override list and all other fields. Never copy a stale factory database back over newer preferences.
4. Verify the service value, the saved field and all untouched fields against a fresh pre-change snapshot. If they disagree, leave automatic reapplication disabled and report recovery incomplete. Verify actual input capabilities and stock audio separately when hardware is available.

The [Rust tests](src/tests/model_views/recovery.rs) exercise these decisions on synthetic objects. No live storage writer or startup mechanism is included. The existing lab guard retains its strict whole-file checks.

Before a permanent trial, prove that a recovery mechanism runs with access to the correct storage **before both load paths**, even when Homebrew, the UI, SSH and configuration service never start. An unconfirmed trial must revert on the next boot without depending on a normal shutdown. Rehearse missing confirmation, interruption during restoration and repeated recovery using a disposable setting first. If that execution point cannot be verified, keep LG's factory setting stock and pursue an HDMI-only runtime view.
