#!/bin/sh
set -eu
: "${NDK:?Set NDK to the relocated webOS Homebrew toolchain}"
: "${PAIR:?Set PAIR to the verified supervisor and driver directory}"
export LC_ALL=C
mkdir -p build/service
app=80384845ffd39b4672c9376c3f54397f2663949438b24ef9c3b420b57b3c5bbf
mod=3781a20533591f38c6e2565b89db7c4bd36d368e19b2c532d1afe850b2b7c438
(cd "$PAIR" && printf '%s  c5-supervisor\n%s  earc_route-5.4.ko\n' "$app" "$mod" | sha256sum --check)
printf '#define APP_SHA "%s"\n#define DRIVER_SHA "%s"\n' "$app" "$mod" > build/pair.h
install -m 755 "$PAIR/c5-supervisor" build/service/
install -m 644 "$PAIR/earc_route-5.4.ko" service/services.json build/service/
flags=$("$NDK/bin/pkg-config" --cflags --libs luna-service2 glib-2.0)
cc -std=c11 -Wall -Wextra -Werror -O2 tests/operations.c -o build/operations
build/operations
compile() {
    "$NDK/bin/arm-webos-linux-gnueabi-gcc" -std=c11 -Wall -Wextra -Werror -Os -s \
        -Wl,-z,relro,-z,now,-z,noexecstack -fstack-protector-strong -fPIE -pie \
        -D_FORTIFY_SOURCE=2 -Ibuild "$1" -o "$2" $flags
}
compile service/bridge.c build/service/c5-audio-service
compile tests/native.c build/native-check
# The SDK ships a link-time libc. Run the test with a Linux ARM runtime
# and the webOS SDK's LS2 and GLib. No changes to package linking.
sysroot="$NDK/arm-webos-linux-gnueabi/sysroot"
runtime=${ARM_RUNTIME:-/usr/arm-linux-gnueabi}
(cd build/service && qemu-arm -L "$runtime" -E LD_LIBRARY_PATH="$runtime/lib:$sysroot/usr/lib:$sysroot/lib" ../native-check)
readelf -d build/service/c5-audio-service | grep NEEDED
echo "Native request tests and ARM pair checks passed."
