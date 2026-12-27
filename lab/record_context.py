#!/usr/bin/python3
"""Publish a verified model checkpoint in the project only."""
from pathlib import Path
from hashlib import sha256
import json, re, sys
ROOT=Path(__file__).resolve().parents[1]
D=ROOT/'build/disamb'

def sha(path):
    return sha256(path.read_bytes()).hexdigest()

def publish():
    manifest=json.loads((D/'manifest.json').read_bytes())
    for name,expected in manifest['files'].items():
        if sha(D/name)!=expected:raise ValueError(name)
    log=(D/'train.log').read_text().splitlines()
    if not log[0].startswith(f"targets={manifest['total']} "):raise ValueError('Unexpected corpus size')
    if manifest['total']<10000000:raise ValueError('Training corpus too small')
    history=[]
    for line in log[1:]:
        row=re.fullmatch(r'epoch=(\d+) hanzi acc=([\d.]+) nll=([\d.]+) pinyin acc=([\d.]+) nll=([\d.]+)( saved)? elapsed=[\d.]+',line)
        if not row:raise ValueError('Invalid training log')
        epoch,hacc,hloss,pacc,ploss,saved=row.groups()
        history.append(dict(epoch=int(epoch),accuracy=float(hacc),nll=float(hloss),
                            syllable_only_accuracy=float(pacc),syllable_only_nll=float(ploss),saved=bool(saved)))
    if not history:raise ValueError('No epoch')
    if '--interim' not in sys.argv and len(history)!=4:raise ValueError('Training not finished')
    best=min(history,key=lambda h:h['nll']+h['syllable_only_nll'])
    if not best['saved']:raise ValueError('Checkpoint mismatch')
    paths=('neural/net.hpp','neural/context.hpp','neural/train_context.cc','neural/encode_context.cc',
           'lab/prepare_context.py','lab/context_split.py')
    data=dict(architecture='masked_hanzi_conditional_v1',width=64,window=10,quantization='int8-rowwise',
              checkpoint=best['epoch'],history=history,corpus=manifest,
              parameters={'syllables.json':sha(ROOT/'syllables.json'),'context.nn':sha(D/'context.nn')},
              sources={n:sha(ROOT/n) for n in paths})
    for filename,blob in [('context.nn',(D/'context.nn').read_bytes()),
                          ('context.json',(json.dumps(data,indent=2,ensure_ascii=False)+'\n').encode())]:
        tmp=ROOT/(filename+'.new')
        tmp.write_bytes(blob)
        tmp.replace(ROOT/filename)
    print('Saved',best,data['parameters']['context.nn'])
if __name__=='__main__':publish()
