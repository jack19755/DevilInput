#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Create once. Refuse to overwrite even a partially populated signing folder.
set -euo pipefail
umask 077
dir="${DEVIL_SIGN_DIR:-$HOME/.android/devilinput}"
mkdir -m 700 "$dir"
openssl rand -hex 32 > "$dir/store.pass"
chmod 600 "$dir/store.pass"
keytool -genkeypair -keystore "$dir/signing.p12" -storetype PKCS12 -storepass:file "$dir/store.pass" \
    -keyalg RSA -keysize 3072 -validity 10950 -alias devilinput -dname 'CN=DevilInput Android Personal'
chmod 600 "$dir/signing.p12"
