#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Package only the inference weights, training recipe and data digests."""
from pathlib import Path
from hashlib import sha256
import json
import shutil
ROOT=Path(__file__).resolve().parents[1]
D=ROOT/'build/discourse'
def main():
    labels=json.loads((D/'labels.json').read_bytes())
    sources=json.loads((D/'sources.json').read_bytes())
    weights=D/'discourse.nn'
    if weights.read_bytes()[:8]!=b'HSDISC01':raise ValueError('Unknown model')
    meta=dict(architecture='clause_cbow_tanh_v1',hidden=48,window=32,features=42000,
              pretrain_epochs=5,finetune_epochs=9,pretrain=sources['train'],
              parameters={'discourse.nn':sha256(weights.read_bytes()).hexdigest(),
                          'syllables.json':sha256((ROOT/'syllables.json').read_bytes()).hexdigest()},
              **labels)
    shutil.copyfile(weights,ROOT/'discourse.nn')
    (ROOT/'discourse.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2)+'\n')
if __name__=='__main__':main()
