#!/usr/bin/env bash
# Uses existing public text partitions only. Nothing in this script contacts the desktop or a network.
set -euo pipefail
cd "$(dirname "$0")/.."
D=build/disamb
mkdir -p "$D"
opts=(-std=c++17 -O3 -Wall -Wextra)
if [[ ${1:-} != --prepared ]]; then
    g++ "${opts[@]}" neural/encode_context.cc -o "$D"/encode
    g++ "${opts[@]}" -ffast-math -march=native neural/train_context.cc -o "$D"/train
    /usr/bin/python3 -IB lab/prepare_context.py --vocabulary prompt extra chat
fi
/usr/bin/python3 -IB lab/context_split.py > "$D"/prepare.log
nice -n 12 "$D"/train "$D" 4 "$D"/context.nn > "$D"/train.log 2>"$D"/progress.log
