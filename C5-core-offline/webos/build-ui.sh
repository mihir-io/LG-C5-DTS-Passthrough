#!/bin/sh
set -eu
mkdir -p build/ui/notices
cp ui/*.js ui/*.css ui/*.html ui/appinfo.json build/ui/
node design.cjs
logo=build/dts-simple-16.0.0.svg
if [ ! -s "$logo" ]; then
    curl -fsSL --max-time 25 -A 'LG-C5-DTS-Passthrough/0.1 (https://github.com/mihir-io/LG-C5-DTS-Passthrough)' \
      https://raw.githubusercontent.com/simple-icons/simple-icons/16.0.0/icons/dts.svg -o "$logo"
fi
printf '%s  %s\n' 1e468dc7745e630ce5365b80c8f4778b859578601d2ae4d2e8dba6863060ab80 "$logo" | sha256sum -c -
cp "$logo" build/ui/dts.svg
font="$(node -p "require.resolve('@fontsource-variable/inter/files/inter-latin-wght-normal.woff2')")"
cp "$font" build/ui/Inter.woff2
cp "$(dirname "$font")/../LICENSE" build/ui/notices/Inter.txt
cp "$(node -p "require.resolve('qrcode-generator')")" build/ui/qr.js
cp "$PAIR/GPL-2.0.txt" "$PAIR/NOTICE" build/ui/notices/
cp notices.txt build/ui/notices/
