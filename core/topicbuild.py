#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile matching pronunciation groups from the shared offline vocabulary."""
import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
vocab = dict(json.loads((root / "syllables.json").read_bytes()))
groups = {}
for word, reading, cues in json.loads((root / "noisy.json").read_bytes())["terms"]:
    if cues:
        groups.setdefault(reading, {})[word] = cues

# New classes provide pronunciation labels only. Do not embed training
# examples, generated hints or model-specific handcrafted lexical rules.
metadata = json.loads((root / "discourse.json").read_bytes())
labels = []
for reading, group in metadata["groups"].items():
    if not 2 <= len(reading.split()) <= 4 or len(group) < 2:
        raise ValueError(f"Invalid discourse group {reading}")
    for word in group:
        groups.setdefault(reading, {}).setdefault(word, [])
        labels.append(word)
if sorted(labels) != metadata["words"][1:] or len(set(labels)) != len(labels):
    raise ValueError("Inconsistent discourse labels")

def literals(strings, prefix=""):
    return "{" + ",".join(prefix + json.dumps(s, ensure_ascii=False) for s in strings) + "}"

rows = []
for reading, group in sorted(groups.items()):
    if len(group) < 2:
        continue
    parts = reading.split()
    for word in group:
        if len(parts) != len(word) or any(c not in vocab[py] for c, py in zip(word, parts)):
            raise ValueError(f"Unaligned topic word {word}")
    words = ["{" + "L" + json.dumps(word, ensure_ascii=False) + "," + literals(dict.fromkeys(cues), "L") + "}"
             for word, cues in group.items()]
    rows.append("{" + literals(parts) + ",{" + ",".join(words) + "}},")
data = ("\n".join(rows) + "\n").encode("utf-8")
target = Path(sys.argv[1])
if not target.exists() or target.read_bytes() != data:
    target.write_bytes(data)
