#!/usr/bin/env bash
# Refit the local models offline. Existing IBus installation remains untouched.
set -euo pipefail
cd "$(dirname "$0")/.."
./neural/build.sh --trainer
/usr/bin/python3 -IB lab/eval13.py --prepare-only --legacy-only
/usr/bin/python3 -IB lab/prepare13.py "$@"
/usr/bin/python3 -IB lab/eval13.py --prepare-only "$@"
cp build/nn/vocab.json syllables.json
nice -n 12 build/nn/train build/nn fwd 6 forward.nn > build/nn/fwd.log &
forward=$!
nice -n 12 build/nn/train build/nn rev 6 reverse.nn > build/nn/rev.log &
reverse=$!
status=0
wait "$forward" || status=1
wait "$reverse" || status=1
if [[ "$status" != 0 ]]; then exit "$status"; fi
/usr/bin/python3 -IB lab/record13.py
/usr/bin/python3 -IB lab/fit_spelling.py
./neural/build.sh
