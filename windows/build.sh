#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
cd "$(dirname "$0")/.."
out="$PWD/build/win22"
dist="$out/dist"
bin="$out/payload"
obj="$out/obj"
mkdir -p "$bin" "$obj" "$dist"
version=2.2.0
stem="DevilInput-$version-x64"
py=${PYTHON:-/usr/bin/python3}
prefix=${CROSS:-x86_64-w64-mingw32-}
cxx=${prefix}g++
rust=${RUSTC:-rustc}
models=${MODEL_DIR:-$PWD}
if [[ -n ${RIME_DIR:-} && -z ${CORE_DICTIONARY:-} ]]; then
    "$py" -IB core/lexbuild.py --output "$obj" --models "$models" --dictionary "$RIME_DIR"
    export CORE_DICTIONARY="$obj/dictionary.bin"
fi
"$py" -B core/topicbuild.py "$obj/topic.inc"
"$py" -IB core/phrasebuild.py "$obj/phrase.inc"
"$py" windows/icon.py "$obj/brand.ico"
rc(){
    "${prefix}windres" -I"$obj" -Iwindows -D"IS_$1" windows/version.rc -O coff -o "$obj/$1.res"
}
rc TIP
rc PREVIEW
rc SETUP
# Use the same floating-point conventions as neural/build.sh.
flags=(-I"$obj" -Icore -std=c++17 -O3 -Wall -Wextra -DNOMINMAX -D_UNICODE -DUNICODE
       -fno-math-errno -fno-signed-zeros -fno-trapping-math -fassociative-math
       "-ffile-prefix-map=$PWD=." -ffunction-sections -fdata-sections)
link=(-static -static-libgcc -static-libstdc++ -Wl,--gc-sections,--no-insert-timestamp -s)
libs=(-lcomctl32 -limm32 -lole32 -loleaut32 -luuid -luser32 -lgdi32 -ladvapi32 -lshell32)
compile(){
    local f=$1 n=${1##*/}
    local o="$obj/${n%.*}.o"
    if [[ ! -f $o || $f -nt $o || windows/build.sh -nt $o ||
          ( $f == core/decoder.cpp && ( "$obj/topic.inc" -nt $o || "$obj/phrase.inc" -nt $o ) ) ]] || find windows core neural -name '*.hpp' -newer "$o" -print -quit | grep -q .; then
        "$cxx" "${flags[@]}" -c "$f" -o "$o.new" && mv "$o.new" "$o"
    fi
}
jobs=()
batch(){
    local p
    local failed=0
    for p in "${jobs[@]}"; do wait "$p" || failed=1; done
    jobs=()
    return "$failed"
}
files=(neural/{decode,context,spelling,noisy,ngram}.cc core/decoder.cpp windows/{engine,service,register,popup,preview,check,comtest,tsftest}.cpp)
for f in "${files[@]}"; do
    compile "$f" &
    jobs+=("$!")
    if [[ ${#jobs[@]} -eq 3 ]]; then batch; fi
done
batch
common=("$obj"/{engine,decoder,decode,context,noisy,spelling,ngram}.o)
"$cxx" "${link[@]}" -shared windows/DevilInput.def "$obj"/{service,register,popup}.o "${common[@]}" "$obj/TIP.res" -o "$bin/DevilInput.dll" "${libs[@]}"
"$cxx" "${link[@]}" -municode -mwindows "$obj"/{preview,popup}.o "${common[@]}" "$obj/PREVIEW.res" -o "$bin/DevilInput-Preview.exe" "${libs[@]}"
"$cxx" "${link[@]}" -municode "$obj/check.o" "${common[@]}" -o "$bin/DevilInput-Check.exe" "${libs[@]}"
"$cxx" "${link[@]}" -municode "$obj/comtest.o" -o "$bin/DevilInput-ComTest.exe" "${libs[@]}"
"$cxx" "${link[@]}" -municode "$obj/tsftest.o" -o "$bin/DevilInput-TsfTest.exe" "${libs[@]}"
# Stage validated copies, then derive the native index only from those bytes.
"$py" -IB windows/package.py "$models" "$stem" "$dist" --stage
"$py" -IB core/statbuild.py --models "$bin" --output "$bin/desktop.bin"
"$py" -IB windows/package.py "$models" "$stem" "$dist"
DEVIL_PAYLOAD_RS="$out/payload.rs" "$rust" --edition=2021 --target x86_64-pc-windows-gnu \
    --remap-path-prefix="$PWD=." --remap-path-prefix="$("$rust" --print sysroot)=/rust" \
    -C "linker=${prefix}gcc" -C "link-arg=$obj/SETUP.res" -C link-arg=-Wl,--no-insert-timestamp \
    -C opt-level=s -C strip=symbols windows/setup.rs -o "$dist/$stem-Setup.exe"
cd "$dist"
sha256sum "$stem-Setup.exe" "$stem-Portable.zip" | tee SHA256SUMS
