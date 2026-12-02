#!/bin/sh
# Compiles the test manifests and resources with the real aapt2, in both the binary format
# (APKs) and the protobuf format (App Bundles), so tests read what Google's tools write.
# Needs the Android SDK: ANDROID_HOME, build-tools 36.0.0 and platforms;android-36.
set -eu
cd "$(dirname "$0")"
sdk="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
aapt2="$sdk/build-tools/36.0.0/aapt2"
jar="$sdk/platforms/android-36/android.jar"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
for name in limits optout game split wear alias services; do
  "$aapt2" link -I "$jar" --manifest "$name.xml" -o "$tmp/$name.apk"
  unzip -p "$tmp/$name.apk" AndroidManifest.xml > "$name.axml"
done
"$aapt2" link --proto-format -I "$jar" --manifest limits.xml -o "$tmp/limits-proto.zip"
unzip -p "$tmp/limits-proto.zip" AndroidManifest.xml > limits.pb
"$aapt2" compile --dir res -o "$tmp/res.zip"
"$aapt2" link -I "$jar" --manifest themed.xml "$tmp/res.zip" -o "$tmp/themed.apk"
unzip -p "$tmp/themed.apk" AndroidManifest.xml > themed.axml
unzip -p "$tmp/themed.apk" resources.arsc > themed.arsc
"$aapt2" link --proto-format -I "$jar" --manifest themed.xml "$tmp/res.zip" -o "$tmp/themed-proto.zip"
unzip -p "$tmp/themed-proto.zip" AndroidManifest.xml > themed-manifest.pb
unzip -p "$tmp/themed-proto.zip" resources.pb > themed-resources.pb
"$aapt2" compile --dir res-release -o "$tmp/release-res.zip"
"$aapt2" link -I "$jar" --manifest release.xml "$tmp/release-res.zip" -o "$tmp/release.apk"
unzip -p "$tmp/release.apk" AndroidManifest.xml > release.axml
for x in network_security_config file_paths safe_paths; do
  unzip -p "$tmp/release.apk" "res/xml/$x.xml" > "release-$x.axml"
done
"$aapt2" link --proto-format -I "$jar" --manifest release.xml "$tmp/release-res.zip" -o "$tmp/release-proto.zip"
unzip -p "$tmp/release-proto.zip" AndroidManifest.xml > release-manifest.pb
unzip -p "$tmp/release-proto.zip" res/xml/network_security_config.xml > release-network_security_config.pb
