#!/bin/sh
# Builds the program for every kind of box into releases/VERSION, two files each: one for boxes that already run boB, which
# the server also sends them over Wi-Fi, and one for new boxes. Commit that folder, and attach its files to the release on GitHub.
# Only the newest KEEP versions stay in releases/. The older ones are still on GitHub, under Releases.
set -e
KEEP=5
cd "$(dirname "$0")/.."
version=$(sed -n 's/^#define VERSION "\(.*\)"/\1/p' src/version.h)
[ -n "$version" ]
"${PIO:-pio}" run
to=../releases/$version
mkdir -p "$to"
for board in $(sed -n 's/^\[env:\(.*\)\]/\1/p' platformio.ini); do
  made=${PLATFORMIO_BUILD_DIR:-.pio/build}/$board
  cp "$made/firmware.factory.bin" "$to/boB-$version-$board-full-0x0.bin"
  # From 0xe000: also says to start the first of the box's two programs, as an update over Wi-Fi may have left it on the second.
  tail -c +57345 "$made/firmware.factory.bin" > "$to/boB-$version-$board-update-0xe000.bin"
done
ls -l "$to"
cd ../releases
for old in $(ls -d [0-9]*/ | tr -d / | sort -V | head -n -$KEEP); do
  [ "$old" = "$version" ] && continue
  echo "Removing releases/$old: only the newest $KEEP are kept here"
  rm -r "./$old"
done
