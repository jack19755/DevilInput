#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Build directly with the installed Android SDK + NDK. No dependency downloads.
set -euo pipefail
cd "$(dirname "$0")/.."
sdk=${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}
tools=$sdk/build-tools/35.0.0
platform=$sdk/platforms/android-35/android.jar
out=$PWD/build/android
main=android/app/src/main
sign=${DEVIL_SIGN_DIR:-$HOME/.android/devilinput}
apk="$out/DevilInput-2.2.0-Android.apk"
if [[ ! -r $sign/signing.p12 || ! -r $sign/store.pass ]]; then
    echo 'Missing signing material. Restore the existing key or run android/init-signing.sh for a new identity.' >&2
    exit 1
fi
export ABIS='arm64-v8a x86_64'
bash android/native-build.sh
mkdir -p "$out"/{src,dex}
classes=$(mktemp -d "$out/classes.XXXXXXXX")
trap 'rm -r -- "$classes"' EXIT
"$tools/aapt2" compile --dir "$main/res" -o "$out/res.zip"
"$tools/aapt2" link -I "$platform" --manifest "$main/AndroidManifest.xml" --java "$out/src" \
   -o "$out/resources.apk" "$out/res.zip"
javac --release 17 -encoding UTF-8 -classpath "$platform" -d "$classes" \
   "$out/src/org/devilinput/ime/R.java" "$main"/java/org/devilinput/ime/*.java
"$tools/d8" --min-api 24 --release --lib "$platform" --output "$out/dex" "$classes"/org/devilinput/ime/*.class
python3 -IB android/package.py add "$out/resources.apk" $ABIS
"$tools/zipalign" -P 16 -f 4 "$out/resources.apk" "$out/aligned.apk"
"$tools/apksigner" sign --ks "$sign/signing.p12" --ks-key-alias devilinput \
    --ks-pass "file:$sign/store.pass" --v2-signing-enabled true --v3-signing-enabled true \
    --v4-signing-enabled false --out "$apk" "$out/aligned.apk"
bash android/check-apk.sh "$apk"
