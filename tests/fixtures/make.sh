#!/bin/sh
# Compiles the test manifests with the real aapt2, so the tests read real binary XML.
# Needs the Android SDK: ANDROID_HOME, build-tools 36.0.0 and platforms;android-36.
set -eu
cd "$(dirname "$0")"
sdk="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
tmp="$(mktemp -d)"
for name in limits optout game split; do
  "$sdk/build-tools/36.0.0/aapt2" link -I "$sdk/platforms/android-36/android.jar" \
    --manifest "$name.xml" -o "$tmp/$name.apk"
  unzip -p "$tmp/$name.apk" AndroidManifest.xml > "$name.axml"
done
rm -rf "$tmp"
