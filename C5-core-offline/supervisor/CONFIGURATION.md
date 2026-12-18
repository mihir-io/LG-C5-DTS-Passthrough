# Keeping the C5 model setting off flash

On the tested C5 running 33.31.69, a file bind changes what a new reader opens. It cannot safely redirect the running configuration service's saves. A directory bind and a RAM-backed OverlayFS both redirect more settings than intended. The supervisor still has its original guarded lab path. There is no live model overlay or boot change in this work.

## What LG reads and writes

The saved `configd` executable matched the running TV's executable byte for byte. This firmware stores the factory override in `/var/preferences/configd_factory_db.json` on ext4. The only override listed on the test set was `tv.model.edidType`, also recorded in the service's `usrDefined` array. The main cache is separate. The factory file may gain more keys over time.

Offline analysis and a local replay of the ARM control flow showed the following. In the replay, JSON operations, logging and storage calls were simulated. It did not start a second LG service.

| Path | Observation |
| --- | --- |
| Normal startup with a valid main cache and no queued factory changes | The manager loads main, permission and factory data, then combines main and factory. A separate startup branch can flush queued changes to the factory file. |
| `getConfigs` | Reads the in-memory unified database. |
| `reloadConfigs` | The manager callback sends `reloadDone`. We found no factory file read in that callback. |
| `setConfigs` after startup | The effective database combines main, volatile and then factory data. A factory value for the same key can supersede a volatile value. This agrees with the previous volatile trial. |
| Reconfiguration | Clears the volatile layer and reapplies the cached factory layer. Other caches can be rebuilt and saved. |
| Factory save failure | `JsonDB::flush` returns failure with the dirty flag still set. The factory update path discards that result and proceeds to the unified database update. In the replay a subsequent successful flush cleared the dirty flag. |

Reading the desired value from the API cannot establish that a save was isolated. A later flush after removing a mount could save a pending change to flash. A prefilled RAM copy would have to be visible when the service actually reads the factory file. Removing the copy would leave a cached override until the service changed it. Restarting the live service was outside this test.

## Filesystem experiment

The [C probe](../configd_bind_test.c) creates a private mount namespace, makes mount propagation private, then creates two disposable tmpfs filesystems. It uses synthetic JSON only. It watches directory events around the same [GLib write helper](https://docs.gtk.org/glib/func.file_set_contents.html) used by the C5 and checks original, overlaid and reopened content. It repeats the failed save with a GLib error object for the diagnosis. The [replacement operation](https://docs.gtk.org/glib/func.file_set_contents_full.html) uses a temporary sibling for this existing nonempty file.

The Linux builder with GLib 2.88.0 and the C5 with GLib 2.72.3 gave the same results.

| Test | Result |
| --- | --- |
| Ordinary file | GLib created and closed a temporary sibling, then replaced the target successfully. |
| File bind | A preexisting descriptor read the original. A new open saw the RAM copy. GLib created and wrote a sibling on the parent filesystem, failed to rename it over the mount point with `Device or resource busy`, then deleted the sibling. Neither version changed. |
| Directory bind | Both model and unrelated settings saved. Both changes disappeared from the normal path on unmount. |
| [OverlayFS](https://docs.kernel.org/filesystems/overlayfs.html) with an upper layer in RAM | The prefilled model and a second file initially visible only in the lower layer both saved to the upper layer. Both originals stayed unchanged. |

A bind on the real factory file would leave its temporary siblings in the flash-backed parent. Overlaying the real preferences directory could lose other services' legitimate changes. A private namespace for an independent helper also leaves the existing service's view unchanged. The probe never mounted anything over a TV configuration path. Both database hashes, the service PID, the stock model and the mount state matched afterward.

## Preserving unrelated writes

See [recovery without SSH](BOOT_RECOVERY.md) for boot dependencies, the local app's single-setting rollback contract and the limits of a permanent change.

Prefer a derived value used only by the HDMI components that actually require DTS admission. Keep LG's own authoritative object, writes and unrelated clients on the stock model. The derived view should exist only while the driver and selected output are ready. A first step is to identify each consumer that consults the model before decoder startup and verify its refresh behavior.

The [offline Rust tests](src/tests/model_views.rs) exercise two logical objects with synthetic data. They check additions, deletions, unrelated model keys, the override list, a serialization round trip and conflicting snapshots. A possible full-document translation restores only the original model field before save. This assumes exclusive ownership throughout the transaction. These tests do not provide a live interception point, crash consistency, byte preservation or locking. An asynchronous copier could acknowledge a write before it is durable or overwrite a newer change. Restoring an old whole-file backup has the same stale-data hazard.

A permanent model edit would be present at startup even if the audio driver did not load. The measured service started before the audio components. Several audio and video units require it. Direct dependencies alone cannot guarantee that network recovery works during a failed boot. No permanent edit, reboot or failure injection into the running service was attempted.

## Related work

[Mokto's tvlauncher](https://github.com/Mokto/tvlauncher/tree/1a60489dcce6b8bc9be98504b8177b4d61e62a95) illustrates why scope matters.

* Its [Home switch](https://github.com/Mokto/tvlauncher/blob/1a60489dcce6b8bc9be98504b8177b4d61e62a95/takeover.sh#L191-L247) binds an executable and lets the next launch open the replacement. A rewritable JSON database has different save semantics.
* Its [Rust player](https://github.com/Mokto/tvlauncher/blob/1a60489dcce6b8bc9be98504b8177b4d61e62a95/src/ff/lossless.rs#L719-L756) caches the first model query and interprets a DTS substring as native support. A global `TrueHD+dts` could change that player's route for its lifetime. This has not been tested on the C5.
* The [core extractor](https://github.com/Mokto/tvlauncher/blob/1a60489dcce6b8bc9be98504b8177b4d61e62a95/src/ff/lossless.rs#L601-L683) operates on packets available inside the player. It is a useful reference for a future internal player. It cannot provide access to the C5's HDMI input packets. The [C1 high-bitrate driver](https://github.com/Mokto/earc_route) illustrates scoping a route to the lifetime of a player session and shares upstream ancestry with this project's driver.

No external launcher code was installed or executed.
