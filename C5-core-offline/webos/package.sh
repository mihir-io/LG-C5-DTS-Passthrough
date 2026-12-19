#!/bin/sh
# Build in a clean directory on Linux. Keep device captures outside the package.
set -eu
umask 022
ulimit -c 0
sh build-service.sh
sh build-ui.sh
id=org.c5dts.passthrough
version=$(node -p "require('./ui/appinfo.json').version")
stem=${id}_${version}
mkdir -p build/dist
stage=$(mktemp -d "$PWD/build/pkg.XXXXXXXX")
ares-package --check build/ui build/service
ares-package build/ui build/service --outdir "$stage"
# CLI 3.2.6 chooses 'all' from index.html. The companion service is ARM.
# Keep the CLI-generated package layout and metadata, with owner-only writes.
(
 cd "$stage"
 test -f "${stem}_all.ipk"
 mkdir data meta
 ar x "${stem}_all.ipk"
 tar -xzf data.tar.gz -C data
 tar -xzf control.tar.gz -C meta
 grep -qx 'Architecture: all' meta/control
 sed -i 's/^Architecture: all$/Architecture: arm/' meta/control
 (cd data && tar --format=gnu --sort=name --owner=0 --group=0 --numeric-owner --mode='go-w' -czf ../data.tar.gz usr)
 (cd meta && tar --format=gnu --owner=0 --group=0 --numeric-owner --mode='go-w' -czf ../control.tar.gz control)
 ar rcD "${stem}_arm.ipk" debian-binary control.tar.gz data.tar.gz
 ar t "${stem}_arm.ipk" | tr '\n' ' ' | grep -qx 'debian-binary control.tar.gz data.tar.gz '
)
download=LG-C5-DTS-Passthrough_${version}_arm.ipk
artifact=build/dist/$download
cp "$stage/${stem}_arm.ipk" "$artifact"
ares-package -i "$artifact"
extract=$(mktemp -d "$PWD/build/check.XXXXXXXX")
ar p "$artifact" data.tar.gz | tar -xzf - -C "$extract"
app="$extract/usr/palm/applications/$id"
svc="$extract/usr/palm/services/$id.service"
for file in c5-audio-service c5-supervisor earc_route-5.4.ko services.json; do
 cmp "build/service/$file" "$svc/$file"
done
test -x "$svc/c5-audio-service" && test -x "$svc/c5-supervisor"
test -f "$app/dts.svg" && test -f "$app/Inter.woff2"
cmp "$PAIR/NOTICE" "$app/notices/NOTICE"
cmp "$PAIR/GPL-2.0.txt" "$app/notices/GPL-2.0.txt"
test -z "$(find "$extract" -type l -print -quit)"
test -z "$(find "$extract" -type f -perm /022 -print -quit)"
test -z "$(find "$extract" -name '*.cjs' -o -name 'fixture*' -o -name '*.py')"
for js in "$app"/*.js; do node --check "$js"; done
node tests/package.cjs "$extract" "$stage/meta/control" "$artifact"
printf '%s\n' "$app" > build/test-app-path
(cd build/dist && sha256sum "$download" > "$download.sha256" && cat "$download.sha256")
