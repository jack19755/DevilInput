#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline only. A record is a hard boundary even for the dialogue archives."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'lab'))
from prepare_context import BLOCK, PII, NOISE, HAN, simplify, digest

B=ROOT/'build'
OUT=B/'discourse'
POOLS={'chat17':'chat','assistant17':'prompt','extra17':'extra'}
OLD=('daily','tech','chat','tatoeba')
STOP=re.compile('[。！!？?；;]')

def inputs(split):
    for name,slug in POOLS.items():
        suffix='' if split=='train' else '.'+split
        yield name,B/'expand'/name/(slug+suffix+'.txt')
    for name in OLD:
        yield name,B/'corpus'/f'{name}.{split}.txt'

def rows(f,convert):
    def flush(group):
        for line in convert('\n'.join(group)).splitlines():
            line=unicodedata.normalize('NFKC',line)
            if not line or len(line)>512 or BLOCK.search(line) or PII.search(line) or NOISE.search(line):
                continue
            parts=HAN.findall(line)
            if not parts or sum(map(len,parts))<5:continue
            yield '。'.join(parts),sum(bool(HAN.search(p)) for p in STOP.split(line))>1
    with f.open(encoding='utf-8') as src:
        batch=[]
        for line in src:
            batch.append(line.strip())
            if len(batch)>=512:
                yield from flush(batch)
                batch.clear()
        if batch:yield from flush(batch)

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    convert,close=simplify()
    seen=set()
    manifest={}
    try:
        for split in ('test','dev','train'):
            total=Counter()
            sources={}
            out=OUT/(split+'.txt')
            with out.open('w') as stream:
                for name,path in inputs(split):
                    stats=Counter()
                    for line,full in rows(path,convert):
                        plain=line.replace('。','')
                        key=hashlib.blake2b(plain.encode(),digest_size=16).digest()
                        if key in seen:continue
                        seen.add(key)
                        stats['records']+=1
                        stats['characters']+=len(plain)
                        stats['multiple_spans']+=int('。' in line)
                        stats['multiple_sentences']+=int(full)
                        print(line,file=stream)
                    sources[name]=dict(stats,sha256=digest(path))
                    total.update(stats)
                    print(split,name,stats,flush=True)
            manifest[split]=dict(total=total,sources=sources,sha256=digest(out))
    finally:
        close()
    (OUT/'sources.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')

if __name__=='__main__':main()
