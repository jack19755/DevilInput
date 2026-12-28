#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
cd "$(dirname "$0")/.."
out="$PWD/build/win20"
dist="$out/dev-dist"
bin="$out/payload"
obj="$out/obj"
mkdir -p "$bin" "$obj" "$dist"
version=2.0.0-win-dev.1
stem="DevilInput-$version-x64"
py=${PYTHON:-/usr/bin/python3}
prefix=${CROSS:-x86_64-w64-mingw32-}
cxx=${prefix}g++
"$py" -B core/topicbuild.py "$obj/topic.inc"
"$py" windows/icon.py "$obj/brand.ico"
rc(){
    "${prefix}windres" -I"$obj" -Iwindows -D"IS_$1" windows/version.rc -O coff -o "$obj/$1.res"
}
rc TIP
rc PREVIEW
rc SETUP
flags=(-I"$obj" -Icore -std=c++17 -O2 -Wall -Wextra -DNOMINMAX -D_UNICODE -DUNICODE -ffunction-sections -fdata-sections)
link=(-static -static-libgcc -static-libstdc++ -Wl,--gc-sections,--no-insert-timestamp -s)
libs=(-lcomctl32 -limm32 -lole32 -loleaut32 -luuid -luser32 -lgdi32 -ladvapi32 -lshell32)
compile(){
    local f=$1 n=${1##*/}
    local o="$obj/${n%.*}.o"
    if [[ ! -f $o || $f -nt $o || windows/build.sh -nt $o ||
          ( $f == core/decoder.cpp && "$obj/topic.inc" -nt $o ) ]] || find windows core neural -name '*.hpp' -newer "$o" -print -quit | grep -q .; then
        "$cxx" "${flags[@]}" -c "$f" -o "$o.new" && mv "$o.new" "$o"
    fi
}
jobs=()
batch(){
    local p
    for p in "${jobs[@]}"; do wait "$p"; done
    jobs=()
}
files=(neural/{decode,context,spelling,noisy}.cc core/decoder.cpp windows/{engine,service,register,popup,preview,check,comtest,tsftest}.cpp)
for f in "${files[@]}"; do
    compile "$f" &
    jobs+=("$!")
    if [[ ${#jobs[@]} -eq 3 ]]; then batch; fi
done
batch
common=("$obj"/{engine,decoder,decode,context,noisy,spelling}.o)
"$cxx" "${link[@]}" -shared windows/DevilInput.def "$obj"/{service,register,popup}.o "${common[@]}" "$obj/TIP.res" -o "$bin/DevilInput.dll" "${libs[@]}"
"$cxx" "${link[@]}" -municode -mwindows "$obj"/{preview,popup}.o "${common[@]}" "$obj/PREVIEW.res" -o "$bin/DevilInput-Preview.exe" "${libs[@]}"
"$cxx" "${link[@]}" -municode "$obj/check.o" "${common[@]}" -o "$bin/DevilInput-Check.exe" "${libs[@]}"
"$cxx" "${link[@]}" -municode "$obj/comtest.o" -o "$bin/DevilInput-ComTest.exe" "${libs[@]}"
"$cxx" "${link[@]}" -municode "$obj/tsftest.o" -o "$bin/DevilInput-TsfTest.exe" "${libs[@]}"
models=${MODEL_DIR:-$PWD}
if [[ -n ${CORE_DICTIONARY:-} ]]; then
    cp -- "$CORE_DICTIONARY" "$bin/dictionary.bin"
else
    "$py" -B core/lexbuild.py --output "$bin" --models "$models" --dictionary "${RIME_DIR:-$out/rime}"
fi
"$py" windows/package.py "$models" "$stem" "$dist"
DEVIL_PAYLOAD_RS="$out/payload.rs" "${RUSTC:-rustc}" --edition=2021 --target x86_64-pc-windows-gnu \
    -C "linker=${prefix}gcc" -C "link-arg=$obj/SETUP.res" -C link-arg=-Wl,--no-insert-timestamp \
    -C opt-level=s -C strip=symbols windows/setup.rs -o "$dist/$stem-Setup.exe"
cd "$dist"
sha256sum "$stem-Setup.exe" "$stem-Portable.zip" | tee SHA256SUMS
