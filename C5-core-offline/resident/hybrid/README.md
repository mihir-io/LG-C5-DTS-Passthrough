# Offline C and Rust audio comparison

The six decisions in [policy.rs](policy.rs) matched the C reference on native x86-64 Linux and on emulated AArch64. This experiment builds **user-space tests only**. The [C5 driver](../README.md), its build, and the [Rust supervisor](../../supervisor/README.md) are unchanged. See the [C module review](AUDIT.md) for the work still required before a hardware trial.

## What runs

```mermaid
flowchart LR
    A[Generated inputs] --> C[C test harness]
    B[Recorded status rows] --> C
    C --> D[Original C decision]
    C --> E[Integer arguments by value]
    E --> F[Rust C ABI]
    F --> G[Safe Rust policy]
    D --> H{Same return value?}
    G --> H
    H -->|No| I[Fail with case number]
    H -->|Yes| J[Check counts and recorded outcomes]
```

The C side owns the sample. [abi.h](abi.h) declares the six entry points. [abi.rs](abi.rs) translates fixed-width integers into typed values. No C pointer, slice, reference, string, allocator or callback crosses this boundary. All six results are integers. The functions make decisions about a supplied sample and cannot control audio.

The policy uses `#![no_std]` and `#![forbid(unsafe_code)]`. The ABI crate denies unsafe code by default. Its only exceptions are the six generated [Rust 2024 export attributes](https://doc.rust-lang.org/edition-guide/rust-2024/unsafe-attributes.html). The test executable reserves the `c5_audio_v1_` names. Each function body forbids unsafe code. The linker cannot establish that a separately maintained C declaration matches the Rust signature. The boundary tests exercise both calling conventions with high bits, negative results and out-of-range flags.

## Reproduce on Linux

Start at the repository root. Native tests need GNU Make, a C11 compiler with pthread support and Rust with edition 2024 support. The complete check also needs Rustfmt, Clippy, the [freestanding ARM64 target](https://doc.rust-lang.org/rustc/platform-support/aarch64-unknown-none.html), GNU AArch64 cross GCC and binutils, static ARM64 libc, QEMU user mode, Valgrind, Cppcheck and GNU patch. Run the following toolchain setup once if needed.

```sh
rustup component add rustfmt clippy
rustup target add aarch64-unknown-none-softfloat
cd C5-core-offline/resident/hybrid
make -j3 check
```

The targets can also run separately from the same directory.

| Command | Coverage |
| --- | --- |
| `make native` | Four Rust unit tests, existing C rules suite, same suite with four C5 calls delegated to Rust, six-way differential test and status replay |
| `make arm64` | Build the Rust object and static ARM64 Linux test programs, inspect the object, run under QEMU and compare the report with native output |
| `make memcheck` | Run four native executables under [Memcheck](https://valgrind.org/docs/manual/mc-manual.html) and the four-thread replay under [Helgrind](https://valgrind.org/docs/manual/hg-manual.html) |
| `make quality` | Compare Cppcheck messages on the pinned source and a temporary review copy with the existing C5 diff applied, then check the test sources |
| `make format clippy` | Check Rust formatting and reject compiler and Clippy warnings in both crates |

All generated files go under the ignored `out/` directory. The check does not connect to a device, generate a loadable module or need root privileges. The reference uses the [pinned C source](../../../upstream/README.md) shipped in this repository. No firmware files or private logs are needed.

## Results

The builder used Rust 1.100.1, GCC 15.2.0 for both architectures, QEMU 10.2.1, Valgrind 3.26.0 and Cppcheck 2.19.0. The following counts are **per architecture**. The two runs exercise the same inputs.

| Decision | C reference | Comparisons |
| --- | --- | ---: |
| Decoder slot | `c5_slot` | 11 |
| Output route | `c5_route` | 2,105,344 |
| Status event | `c5_output_status` | 1,411,344 |
| Mute eligibility | `c5_unmute` | 811,008 |
| Start eligibility | `earc_input_start_match` | 2,304 |
| Input property | `earc_input_property` | 506,520 |
| **Total** | **Zero differences** | **4,836,531** |

[check.c](check.c) enumerates the selected ranges and boundary cases. The matrix includes both decoder slots, single and combined outputs, flags other than 0 and 1, a retired output, wide indices, the 191,999 to 192,000 Hz transition and previously populated properties. Equality shows agreement on this matrix. A mistake shared with the reference could pass comparison, so the suite also keeps independent expectations in [rules_test.c](../rules_test.c) and the Rust unit tests.

### Recorded status replay

[observed.c](observed.c) groups 639 status log occurrences into 32 distinct rows. They come from earlier native, direct ARC, standalone, advertising and LG profile experiments. Repeated reads can include the same event. The counters measure log coverage, not distinct streams.

| Recorded decision | Occurrences |
| --- | ---: |
| Optical core accepted | 7 |
| HDMI return core accepted | 159 |
| HDMI return HD accepted | 153 |
| Left to stock handling | 320 |

The logs preserve the event output type and matched slot. They omit the transport tag of the cached owner. For a slot of 0 or 1 the test checks both HDMI return and Optical ownership. For an absent slot it checks initial and retired ownership. C and Rust must agree on **both** candidates, and at least one candidate must explain the historical decision. All 32 rows passed. For 22 rows both candidates were consistent with the record. The replay cannot recover the missing state or reproduce event timing.

Four native threads repeated the 32 rows for 256 passes apiece with both interpretations, giving 65,536 additional paired status comparisons. Each worker has its own count and shares only immutable samples. This exercises reentrancy of the decisions, excluding the live driver's synchronization.

### Tool results and limitations

* Memcheck reported zero errors, zero suppressed errors and zero bytes in use at exit in the reference suite, hybrid suite, comparison and replay. The Memcheck and native reports matched.
* Helgrind reported zero errors on the threaded replay. Its default `helgrind-glibc2X-005` suppression covered seven reports in two contexts. There are no project suppression files.
* The ARM64 Rust object had six exported functions, 874 bytes of text, zero data and BSS, and no undefined symbols. The [object check](object-check.sh) found no branch-and-link or floating-point or vector register operands in the disassembly it inspected. These observations depend on the compiler and flags. QEMU ran a Linux executable using that object. It did not run a TV kernel.
* Cppcheck produced the same 21 style messages on both versions of the driver. The 12 messages in the test build were all in shared upstream headers. See the [source review](AUDIT.md#cppcheck) for the breakdown.
* Rustfmt and Clippy passed. No measurement here establishes firmware compatibility, scheduling deadlines, DSP behavior or safe unloading.

The generated files `out/host.txt`, `out/arm64.txt`, `out/*.memcheck`, `out/observed.helgrind` and `out/*.cppcheck` contain the local results. Run the checks again after any compiler, ABI or reference change.

## Optional supervisor control

With the dependencies in the supervisor lockfile already cached, run `make supervisor-memcheck`. This separate target runs the existing Rust tests with the normal dependency configuration first. It then runs an empty Rust test as a baseline and both project test executables under Memcheck. Read `out/supervisor.log` for the individual reports. No supervisor sources, lockfile or build defaults change.

On this builder, running the default supervisor under Valgrind stopped in `rustix 1.1.6` during the first boot-clock lookup. A standalone program containing only a `clock_gettime(ClockId::Boottime)` call reproduced the same invalid read in `check_elf_base` under Memcheck. Both native variants worked. The Valgrind run uses the [rustix use-libc-auxv feature](https://github.com/bytecodealliance/rustix#features) to read the auxiliary vector through libc. That combination also passed the standalone clock control. This isolates the observed failure to the interaction with instrumentation on this host. It leaves the default clock lookup unverified under Memcheck.

All 77 supervisor tests and six packet example tests passed natively and with the instrumented test configuration. The separate Rust runs fail on Memcheck errors and definite or indirect leaks. All loss categories remain visible. Each Rust test binary reported zero definite and indirect loss, 64 bytes possibly lost and 548 bytes still reachable. The empty Rust test produced the same three allocation sizes and categories. The possible loss originated in Rust test-thread bookkeeping. The four hybrid binaries use stricter leak criteria and had zero bytes in use at exit.
