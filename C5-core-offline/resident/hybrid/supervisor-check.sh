#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Optional host test for the existing Rust supervisor, separate from the ABI.
set -eu
export LC_ALL=C
host=$(rustc -vV | awk '$1 == "host:" { print $2 }')
test -n "$host"
export CARGO_TARGET_DIR="$PWD/out/supervisor-target"
check='valgrind --tool=memcheck --error-exitcode=86 --leak-check=full --show-leak-kinds=all --errors-for-leak-kinds=definite,indirect --track-origins=yes'
(
    cd ../../supervisor
    cargo test --offline --locked --all-targets
)
printf '%s\n' '#[test] fn control() {}' > out/control.rs
rustc --edition 2021 --test out/control.rs -o out/control
$check out/control --test-threads=1
# Under Valgrind the default rustix boot-clock lookup failed even without
# supervisor code. The test feature changes auxiliary vector retrieval only.
cd ../../supervisor
cargo test --offline --locked --all-targets --config "target.$host.runner='$check'" \
    --features rustix/use-libc-auxv -- --test-threads=1
