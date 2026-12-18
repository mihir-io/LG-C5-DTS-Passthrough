# C5 ARC and eARC supervisor

One Rust executable handles device observations, audio decisions, driver control and recovery on the test C5. The audio driver is [upstream C](../../upstream/README.md). The crate forbids unsafe Rust in its own sources. That check covers neither dependencies nor the kernel or driver.

This is a bounded experiment for one firmware build, HDMI layout and set of measured receiver profiles. A workstation coordinates the external sources and checks the result. Nothing starts at boot. The active experiment temporarily changes a flash-backed LG model setting. Independent guards can restore it after an ordinary failure. Loss of power or a kernel hang can prevent recovery.

## Build and check

Run these commands in this directory on Linux with a recent Rust toolchain.

```sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo build --release --locked
```

The TV build uses the `armv7-unknown-linux-musleabihf` target and an ARM cross linker. Compiling the supervisor does not produce the kernel module. Device experiments require a matching separately built module, the original measured profiles and an external test source. Private recordings and device credentials are excluded. See [validation](VALIDATION.md) for the tested combinations and limits.

## How a session works

1. [Device inspection](src/device/mod.rs) checks the firmware, services, receiver, menu, database hashes, four HDMI EDIDs and stock PCM. After a receiver swap a separate stock check can refresh an inactive HDMI 3 profile by selecting the input and returning to HDMI 1. [Driver checks](src/device/driver.rs) compare the selected audio module and eight stock module digests against the tested build.
2. [Guards](src/device/guard.rs) run as separate processes of the same binary. They own the temporary model, driver, test input selection and specific menu changes. They use message deadlines and hard time limits so a lost controller cannot renew a session indefinitely.
3. [Live monitoring](src/device/live.rs) correlates audio counters, source format, decoder slot, underflow and clock checks. [Direct ARC](src/arc.rs) restricts inputs 1 and 3 to DTS core. [eARC](src/earc.rs) supports core and HD. [Output verification](src/output.rs) requires a fresh matching driver callback.
4. [Resident monitoring](src/device/resident.rs) tracks input, HDMI presence, display and sound changes. It suspends recovery on conflicting user actions. [EDID repair](src/repair.rs) checks the measured profile before allowing a targeted update.
5. [Restoration](src/device/profile.rs) checks ownership before changing each input, verifies the original device records and checks PCM after driver removal. A delayed HDMI 3 record has a narrowly scoped refresh path.

The device modes use fixed operations. The JSON decision interface and `--replay` exercise the same policy code without opening an active hardware session. The original comparison scripts, lab orchestration and measurements are retained on the development workstation. The native C5 path has no Python dependency.
