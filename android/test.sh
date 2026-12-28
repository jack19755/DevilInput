#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
cd "$(dirname "$0")/.."
out=$PWD/build/android/host
mkdir -p "$out"
ndk=${ANDROID_NDK_HOME:-$HOME/android-ndk/android-ndk-r27c}
cmake -S android -B "$out" -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DNDK_JNI_HEADER="$ndk/toolchains/llvm/prebuilt/linux-x86_64/sysroot/usr/include/jni.h"
cmake --build "$out" -j "${JOBS:-2}" --target devil native_tests
"$out/native_tests" .
javac --release 17 -encoding UTF-8 -d "$out" \
   android/app/src/main/java/org/devilinput/ime/{NativeDecoder,Conversion,RecentText}.java android/tests/DecoderTest.java
java -ea -Xcheck:jni -Djava.library.path="$out" -cp "$out" org.devilinput.ime.DecoderTest "$PWD"
