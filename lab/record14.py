#!/usr/bin/python3
"""Describe the noisy transducer and bind both weights to their vocabulary."""
from hashlib import sha256
from pathlib import Path
import json

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'build/nn'
files=('noisy_fwd.nn','noisy_rev.nn','syllables.json','spelling.bin')
history={}
for direction in ('fwd','rev'):
    logs=(DATA/f'noisy_{direction}.log').read_text().splitlines()[1:]
    history[direction]=[dict(part.split('=') for part in line.split() if
                             part.startswith(('epoch=','nll='))) for line in logs]
    if not history[direction]:
        raise ValueError('Empty training run')
terms=[]
for f in ('topics','terms'):
    for line in (ROOT/f'corpus/local/{f}.tsv').read_text().splitlines():
        if not line or line.startswith('#'):continue
        word,py,hint=line.split('\t')
        terms.append([word,py,hint.split() if f=='topics' else []])
terms.append(['拼音输入法','pin yin shu ru fa',[]])
metadata=dict(terms=terms,architecture='bidirectional_noisy_span_to_hanzi_v1',hidden=64,
              quantization='row-wise int8',history=history,
              training=json.loads((DATA/'encoded.json').read_text()),
              parameters={f:sha256((ROOT/f).read_bytes()).hexdigest() for f in files})
(ROOT/'noisy.json').write_text(json.dumps(metadata,indent=2,ensure_ascii=False)+'\n')
