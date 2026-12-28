#!/usr/bin/env bash
# Local, previously prepared training partitions only. No network or desktop.
set -euo pipefail
cd "$(dirname "$0")/.."
d=build/discourse
mkdir -p "$d"
py=(/usr/bin/python3 -IB)
opts=(-std=c++17 -O3 -Wall -Wextra -march=native)
"${py[@]}" lab/prepare_discourse.py
g++ "${opts[@]}" -ffast-math neural/pretrain_discourse.cc -o "$d/pretrain"
nice -n 12 "$d/pretrain" "$d" 5 | tee "$d/encoder.log"
"${py[@]}" lab/discourse_labels.py
g++ "${opts[@]}" neural/train_discourse.cc -o "$d/fit"
nice -n 12 "$d/fit" "$d" 9 | tee "$d/fit.log"
"${py[@]}" lab/record_discourse.py
