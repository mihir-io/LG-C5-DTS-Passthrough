#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Build a review copy from the pinned source plus the existing resident diff.
# There is no kernel build or live driver operation in this script.
set -eu
export LC_ALL=C
kmod=$1
out=$2
copy=$out/review
mkdir -p "$copy/target/aud-hal" "$copy/platform" "$copy/core"
cp "$kmod"/core/*.h "$copy/core/"
cp "$kmod"/platform/*.h "$copy/platform/"
cp "$kmod"/target/aud-hal/*.h ../c5_output.h "$copy/target/aud-hal/"
patch --silent --batch --fuzz=0 -p1 -o "$copy/target/aud-hal/earc_route.c" \
    "$kmod/target/aud-hal/earc_route.c" < ../driver.patch
cppcheck --version
check_style() {
    name=$1
    shift
    log="$out/$name.cppcheck"
    cppcheck --quiet --std=c11 --platform=unix64 --enable=style,portability,performance \
        --template='{file}:{line}: {severity}: {id}: {message}' "$@" 2> "$log"
    if grep -E ': (error|internal|portability|performance): ' "$log"; then
        exit 1
    fi
    awk -F ': ' '{print $2, $3}' "$log" | sort | uniq -c > "$log.summary"
    sed -E 's#^.*/([^/:]+):[0-9]+: #\1 #g' "$log" | sort > "$log.normalized"
    echo "$name"
    cat "$log.summary"
}
check_style upstream "$kmod/target/aud-hal/earc_route.c"
check_style resident "$copy/target/aud-hal/earc_route.c"
check_style harness -I"$kmod/target/aud-hal" check.c legacy.c observed.c
diff -u "$out/upstream.cppcheck.normalized" "$out/resident.cppcheck.normalized"
