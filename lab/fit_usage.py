#!/usr/bin/python3
"""Fit a small local 在/再 classifier. Public training partitions only."""
import json
import math
import sys
from collections import Counter
from pathlib import Path
from hashlib import sha256
from random import Random

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from short_rank import usage_features

def fit():
    rows=[]
    inputs={}
    for sub in ['split','split13']:
        folder=ROOT/'build'/sub
        desc=json.loads((folder/'summary.json').read_text())
        for name in sorted(n for n in desc if n.endswith('.train.txt')):
            f=folder/name
            digest=sha256(f.read_bytes()).hexdigest()
            if digest!=desc[name]['sha256']:
                raise ValueError('Changed training split')
            inputs[name]=digest
            for text in f.read_text().split():
                for i,ch in enumerate(text):
                    if ch in ('再','在'):
                        rows.append((int(ch=='再'),usage_features(text[:i],text[i+1:])))
    counts=Counter(x for _,xs in rows for x in xs)
    keys=sorted(k for k in counts if counts[k]>=4)
    ids={k:i for i,k in enumerate(keys)}
    data=[(y,[ids[x] for x in fs if x in ids]) for y,fs in rows]
    # AdaGrad logistic regression with modest shrinkage. Raw sentences
    # and feature counts are not part of the fitted model.
    w=[0.]*len(keys)
    g=[.2]*len(keys)
    w[ids['bias']]=-2.0
    rng=Random(153)
    for epoch in range(8):
        rng.shuffle(data)
        for y,row in data:
            p=1/(1+math.exp(-sum(w[t] for t in row)))
            for t in row:
                d=y-p-.002*w[t]
                g[t]+=d*d
                w[t]+=.20*d/math.sqrt(g[t])
    words={key:round(w[i],4) for i,key in enumerate(keys) if abs(w[i])>=.04}
    counts=[sum(y==i for y,_ in rows) for i in (0,1)]
    print('在/再',counts,'weights',len(words))
    path=ROOT/'usage.json'
    path.write_text(json.dumps(dict(format=1,inputs=inputs,counts=counts,weights=words),
                               ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n')
    print(path.stat().st_size,sha256(path.read_bytes()).hexdigest())

if __name__=='__main__':
    fit()
