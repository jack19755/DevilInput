#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
mkdir -p build/nn
opts=(-O3 -std=c++17 -Wall -Wextra)
if [[ ${1:-} == --trainer ]]; then
    g++ "${opts[@]}" -march=native -ffast-math neural/train.cc -o build/nn/train
else
    # Do not require AVX2 or a particular vendor's CPU at runtime.
    tmp=$(mktemp ./build/nn/loader.XXXXXXXX)
    trap 'rm -- "$tmp" 2>/dev/null || true' EXIT
    /usr/bin/python3 -IB core/topicbuild.py build/nn/topic.inc
    /usr/bin/python3 -IB core/phrasebuild.py build/nn/phrase.inc
    /usr/bin/python3 -IB core/statbuild.py --models . --output desktop.bin
    g++ "${opts[@]}" -pthread -Ibuild/nn -fno-math-errno -fno-signed-zeros -fno-trapping-math -fassociative-math \
        -fPIC -shared -Wl,-z,relro,-z,now neural/decode.cc neural/spelling.cc neural/noisy.cc neural/context.cc neural/discourse.cc neural/ngram.cc core/decoder.cpp core/ubuntu.cc -o "$tmp"
    chmod 755 "$tmp"
    mv "$tmp" hunshi_neural.so
fi
