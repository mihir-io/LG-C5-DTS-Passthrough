# C5 ARC and eARC supervisor

This crate contains the decision process for the C5. It builds for 32-bit ARM Linux with musl. The crate forbids unsafe Rust. That guarantee covers this crate's source code. It does not extend to the standard library, dependencies, the existing C driver or the rest of webOS.

The executable stays in an anonymous memory file on the TV. It takes one versioned session over standard input, emits JSON decisions and has no device writer or shell command interface. Nothing starts automatically on boot. The current experiments still need the laptop, a Python device adapter and independent driver and model rollback processes. The guarded model selection temporarily touches the TV's configuration database. A power loss before cleanup could interrupt restoration.

## Native device modes

The same executable also has a native webOS interface. Run `python -B native_build.py` from the parent directory to build and replay it. The host stages a hash-checked archive in a private temporary directory on the C5's RAM filesystem and removes the listed files at exit. The `--c5-inspect` mode reads the installed LG services, audio hardware, configuration hashes and all four input EDIDs. The original in-memory Python loader is retained for historical comparisons.

The guard test runs separate processes from this same executable and checks both rolling and absolute deadlines. The compatibility rehearsal compares all eight pinned stock module digests and the exact upstream image. The audio diagnostic uses the package's self-unloading mode and verifies a new, complete PCM report. The native loader implements the compatibility checks for this build in Rust. It does not invoke the Python embedded in the legacy shell loader. Both the upstream binary and the private inputs are deliberately excluded from source control.

## What the supervisor controls

* [ARC](src/arc.rs) checks the Yamaha handshake, the full measured HDMI profiles, both restricted source readbacks, decoder ownership, clock, output, underflow and stable intervals. Only HDMI 1 and 3 can be targeted. Both get core only. A settings excursion suspends playback until the return is measured.
* [eARC](src/earc.rs) evaluates route, timing, clock, format and menu events and decides whether the resident lease can renew. Early audio status remains provisional until physical activation and matching output evidence. [EDID repair](src/repair.rs) allows one publication on a verified return to stock. LG regeneration requires no pulse.
* [Output validation](src/output.rs) matches the driver acceptance with the relevant codec, decoder slot, sample rate, channel count and callback window. The timer uses microseconds from boot. A decoder label alone does not establish output.
* [The protocol](src/main.rs) rejects invalid requests, owner changes and time regressions. The interactive worker times out after 12 seconds without a complete message. The on-device adapter has its own reply deadline. A worker failure ends permission to proceed. The independent watchdogs retain their original deadlines.

## Build and validation

Run the following commands from the parent project in its existing Python environment. The build script uses the designated SSH builder, sends only the crate source and lockfile, runs rustfmt, Clippy and tests, builds Linux and ARM release artifacts and checks the returned ELF digest. The untracked build directory holds the executable and validation reports. No TV connection is used by these three commands.

```text
python -B rust_build.py
python -B rust_replay.py
python -B rust_faults.py
```

Replay runs the same decision logic on native Linux and under ARM emulation. Historical recordings were sampled at different cadences. The translator aligns the closest decoder row to each clock reading, uses the measured fast-sampler windows for early status, and reconstructs the normalized route for recovery traces that contain only EDID events. The replay checks observed outcomes and compares the complete decision sequences across architectures. It cannot establish timing or sound at the Yamaha.

[The test loader](../rust_host.py) requires matching local build, replay, fault and on-device replay hashes before live use. [The ARC controller](../arc_live.py) uses Rust for the restricted core experiments. [The eARC controller](../rust_earc.py) binds the same executable to the resident sampler. [The lab adapter](../rust_lab.py) pins current boot identity to a verified OREI configuration. The original Python record builders and result verifiers remain available for independent comparisons.

The device adapters still execute vetted reads, device-specific preconditions, EDID transactions, high-rate monitoring, test choreography and rollback. They can veto an unsafe operation independently. This is a supervised test setup. It is not a standalone boot service.
