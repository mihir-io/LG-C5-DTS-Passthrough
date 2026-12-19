#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Check only the freestanding Rust object, excluding the C test executable.
set -eu
cross=$1
obj=$2
"${cross}readelf" -h "$obj" | grep -E 'Machine:.*AArch64'
"${cross}nm" -u "$obj" > "$obj.undefined"
test ! -s "$obj.undefined" || { cat "$obj.undefined"; exit 1; }
"${cross}nm" -g --defined-only "$obj" > "$obj.exports"
awk '$2 == "T" {print $3}' "$obj.exports" | LC_ALL=C sort > "$obj.symbols"
printf 'c5_audio_v1_%s\n' property route slot start status unmute > "$obj.expected"
cmp "$obj.expected" "$obj.symbols"
"${cross}objdump" --no-show-raw-insn -d "$obj" > "$obj.asm"
# Remove annotated target addresses first. For example, "b b0 <function+0xb0>"
# is a branch to hex b0. A real b0 register operand has no such annotation.
sed -E 's/[[:space:]]+[[:xdigit:]]+ <[^>]+>.*$//' "$obj.asm" > "$obj.operands"
if grep -E '(^|[[:space:],])(bl|blr|[vqhsdzbp][0-9]+)([[:space:],.]|$)' "$obj.operands"; then
    echo 'Review ARM64 code generation' >&2
    exit 1
fi
"${cross}size" "$obj" > "$obj.size"
cat "$obj.size"
awk 'END {exit !(NR == 2 && $1 > 0 && $2 == 0 && $3 == 0)}' "$obj.size"
