#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
tools=${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}/build-tools/35.0.0
apk=${1:-build/android/DevilInput-2.2.0-Android.apk}
"$tools/zipalign" -c -P 16 4 "$apk"
cert=$("$tools/apksigner" verify --verbose --print-certs "$apk")
grep -Eq '^Verified using v2 scheme .*: true$' <<<"$cert"
grep -Eq '^Verified using v3 scheme .*: true$' <<<"$cert"
grep -F 'Signer #1 certificate SHA-256 digest:' <<<"$cert"
permissions=$("$tools/aapt2" dump permissions "$apk")
[[ "$permissions" == 'package: org.devilinput.ime' ]] || { echo "Unexpected permissions $permissions" >&2; exit 1; }
badges=$("$tools/aapt2" dump badging "$apk")
grep -Fq "launchable-activity: name='org.devilinput.ime.SetupActivity'" <<<"$badges"
grep -Fq "provides-component:'ime'" <<<"$badges"
grep -Fq "versionName='2.2.0'" <<<"$badges"
python3 -IB "$(dirname "$0")/package.py" verify "$apk"
echo "Verified APK v2/v3 signing, 16 KiB alignment, IME and zero requested permissions"
sha256sum "$apk"
