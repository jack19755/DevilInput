#!/usr/bin/env bash
# Requires the local, filtered 1.3 training partitions. Never uses desktop text.
set -eu
cd "$(dirname "$0")/.."
if [[ ${1:-} != --encoded ]]; then
    /usr/bin/python3 -IB lab/prepare13.py --encode-only
fi
cmp syllables.json build/nn/vocab.json
/usr/bin/python3 -IB - <<'PY'
import json
with open('build/nn/noisy.tsv','w') as f:
    for t,s in json.load(open('syllables.json')):print(t,len(s),file=f)
PY
g++ -std=c++17 -O3 -march=native -ffast-math -Wall -Wextra neural/train_noisy.cc -o build/nn/train_noisy
nice -n 12 build/nn/train_noisy build/nn fwd 6 noisy_fwd.nn > build/nn/noisy_fwd.log &
f=$!
nice -n 12 build/nn/train_noisy build/nn rev 6 noisy_rev.nn > build/nn/noisy_rev.log &
r=$!
rc=0
wait "$f" || rc=1
wait "$r" || rc=1
if [[ "$rc" == 0 ]]; then /usr/bin/python3 -IB lab/record14.py; fi
exit "$rc"
