#!/bin/sh
# Builds boB's Android app into releases/VERSION. It has no dependencies, so this only needs a JDK (17 or newer) and, in ANDROID_HOME,
# the Android SDK's platforms/android-36 and build-tools/36.0.0.
#
# KEYS is a folder outside this repository with bob.jks and its password in the file "password". Android only installs an update
# signed with the same key as the app it replaces, so keep a copy of that folder, and never commit it. It was made with:
#   keytool -genkeypair -keystore bob.jks -storepass:file password -alias bob -keyalg RSA -keysize 4096 -validity 20000 -dname CN=boB
# DEBUG=/some/file.apk makes one to look inside with Chrome (chrome://inspect) instead.
set -e
KEYS=${KEYS:-$HOME/.config/bob-android}
[ -f "$KEYS/bob.jks" ] || { echo "No signing key in $KEYS"; exit 1; }
cd "$(dirname "$0")"
tools=$ANDROID_HOME/build-tools/36.0.0 jar=$ANDROID_HOME/platforms/android-36/android.jar
version=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' ../buddy/__init__.py)
code=$(echo "$version" | awk -F. '{ print (($1 * 100 + $2) * 100 + $3) * 100 + $4 }')  # 0.9.2.1 is 90201: must grow with every version
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
"$tools/aapt2" compile --dir res -o "$work/res.zip"
"$tools/aapt2" link -o "$work/app.apk" -I "$jar" --manifest AndroidManifest.xml --java "$work/gen" --min-sdk-version 28 --target-sdk-version 35 \
  ${DEBUG:+--debug-mode} --version-name "$version" --version-code "$code" "$work/res.zip"
find src "$work/gen" -name '*.java' > "$work/files"
javac --release 11 -classpath "$jar" -d "$work/classes" "@$work/files"
"$tools/d8" --release --min-api 28 --lib "$jar" --output "$work" $(find "$work/classes" -name '*.class')
(cd "$work" && zip -q app.apk classes.dex)
"$tools/zipalign" -f 4 "$work/app.apk" "$work/aligned.apk"
to=${DEBUG:-../releases/$version/boB-$version-android.apk}
"$tools/apksigner" sign --ks "$KEYS/bob.jks" --ks-pass "file:$KEYS/password" --v4-signing-enabled false --out "$to" "$work/aligned.apk"
"$tools/apksigner" verify --print-certs "$to" | head -2
ls -l "$to"
