#!/usr/bin/python3
"""End-to-end comparison. Reads only authored cases and held-out public partitions."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'lab'))
from lexicon import Dictionary,Decoder
from discourse_labels import tail,OUT

def public(split,groups):
    readings={w:''.join(parts) for parts,group in groups.items() for w in group}
    pattern=re.compile('|'.join(sorted(readings,key=lambda w:(-len(w),w))))
    used=set()
    for i,line in enumerate((OUT/(split+'.txt')).open()):
        fields=line.strip().split('。')
        found=False
        for j,clause in enumerate(fields[1:],1):
            for match in pattern.finditer(clause):
                prefix=clause[:match.start()]
                if len(prefix)>24:continue
                before=tail('。'.join(fields[:j]),32-len(prefix))
                w=match.group()
                if len(before.replace('。',''))<3 or (before,prefix,w) in used:continue
                used.add((before,prefix,w))
                yield f'public{i}',before,prefix,readings[w],w
                found=True
                break
            if found:break

def authored():
    for line in (ROOT/'lab/discourse_holdout.tsv').read_text().splitlines():
        if line and not line.startswith('#'):
            key,before,prefix,raw,gold=line.split('\t')
            yield key,tail(before,32-len(prefix)),prefix,raw,gold

def score(rows):
    counts=Counter()
    lat=[]
    for key,before,prefix,raw,gold,plain,prior,learned,ms in rows:
        counts['n']+=1
        counts['no_previous']+=plain==gold
        counts['prior']+=prior==gold
        counts['new']+=learned==gold
        counts['fixed']+=prior!=gold and learned==gold
        counts['lost']+=prior==gold and learned!=gold
        counts['changed']+=prior!=learned
        lat.append(ms)
    lat.sort()
    if lat:
        counts['p95_ms']=round(lat[int(.95*len(lat))],3)
    return dict(counts)

def run(cases, model, decoder):
    results=[]
    for key,before,prefix,raw,gold in cases:
        earlier=tuple(before.strip('。').split('。'))
        top=[]
        for ctx,mode in [((),False),(earlier,False),(earlier,True)]:
            start=time.perf_counter()
            decoder.refresh(raw,prefix,earlier=ctx,discourse=mode)
            elapsed=(time.perf_counter()-start)*1000
            top.append(decoder.items[0][0] if decoder.items else '')
        results.append((key,before,prefix,raw,gold,*top,elapsed))
    if not model.discourse or not model.phrases:raise RuntimeError('Unexpected fallback')
    return results

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('split',choices=['dev','test','authored'])
    args=parser.parse_args()
    m=Dictionary()
    d=Decoder(m)
    try:
        groups=json.loads((ROOT/'discourse.json').read_bytes())['groups']
        cases=authored() if args.split=='authored' else public(
            args.split,{tuple(k.split()):v for k,v in groups.items()})
        results=run(cases,m,d)
        summary={'all':score(results),
                 'multiple_clauses':score([r for r in results if '。' in r[1]]),
                 'sha256':sha256((ROOT/'discourse.nn').read_bytes()).hexdigest()}
        if args.split=='authored':
            summary['paired']=score([r for r in results if r[0].startswith('p')])
            summary['controls']=score([r for r in results if r[0].startswith('guard')])
        (OUT/(args.split+'.eval.json')).write_text(json.dumps(results,ensure_ascii=False))
        (OUT/(args.split+'.scores.json')).write_text(json.dumps(summary,indent=2)+'\n')
        print(summary,flush=True)
    finally:
        d.close();m.close()
if __name__=='__main__':main()
