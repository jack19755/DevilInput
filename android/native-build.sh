#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
cd "$(dirname "$0")/.."
ndk=${ANDROID_NDK_HOME:-$HOME/android-ndk/android-ndk-r27c}
for abi in ${ABIS:-arm64-v8a x86_64}; do
    out=build/android/$abi
    cmake -G Ninja -S android -B "$out" -DCMAKE_TOOLCHAIN_FILE="$ndk/build/cmake/android.toolchain.cmake" \
        -DANDROID_ABI="$abi" -DANDROID_PLATFORM=android-24 -DANDROID_STL=c++_static \
        -DANDROID_SUPPORT_FLEXIBLE_PAGE_SIZES=ON -DCMAKE_BUILD_TYPE=Release
    cmake --build "$out" --target "${1:-devil}" -j "${JOBS:-2}"
done
