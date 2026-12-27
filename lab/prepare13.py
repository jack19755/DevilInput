#!/usr/bin/python3
"""Split new chat data, then annotate training utterances for the conditional LM."""
import argparse
from collections import Counter,defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'lab'))
from prepare12 import simplify, HAN, BLOCK

BUILD = ROOT/'build'
OLDER = BUILD/'split'
NEW = BUILD/'split13'
OUT = BUILD/'nn'
SOURCES = ('daily','life')
SEEDS = {'8105':'1f9a42b91dea6982baee2551981780271aeffd78876662b9c9f324e56b37b120',
         'base':'1de30492140ebe050d221f29af612f8ec3c1e8045487c8777c89c131c8e715cb'}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def split():
    """Existing evaluation files are immutable. New tests also exclude prior training text."""
    NEW.mkdir(parents=True,exist_ok=True)
    summary=json.loads((OLDER/'summary.json').read_text())
    checks,seen,fragments = {},set(),set()
    for name,desc in summary.items():
        p=OLDER/name
        if digest(p)!=desc['sha256']:
            raise ValueError(f'1.2 partition changed: {name}')
        for line in p.open(encoding='utf-8'):
            pieces=line.split()
            seen.add(''.join(pieces))
            fragments.update(pieces)
    clean,close=simplify()
    try:
        for part in ('test','dev','train'):
            added=set()
            for source in SOURCES:
                if source=='life' and part!='train':
                    continue
                name=f'{source}.{part}.txt'
                path=BUILD/'corpus'/name
                tally=Counter()
                with path.open(encoding='utf8') as inp, (NEW/name).open('w',encoding='utf8') as out:
                    for line in inp:
                        tally['input']+=1
                        s=unicodedata.normalize('NFKC',line).strip()
                        if BLOCK.search(s):
                            continue
                        pieces=[x for x in HAN.findall(clean(s)) if 2<=len(x)<=96]
                        key=''.join(pieces)
                        if not key or key in seen:
                            continue
                        seen.add(key)
                        keep=[x for x in pieces if x not in fragments and x not in added]
                        if not keep:
                            continue
                        added.update(keep)
                        tally['rows']+=1
                        tally['chars']+=sum(map(len,keep))
                        out.write(' '.join(keep)+'\n')
                checks[name]=dict(tally,sha256=digest(NEW/name),input_sha256=digest(path))
                print(name,dict(tally),flush=True)
            fragments.update(added)
    finally:
        close()
    (NEW/'summary.json').write_text(json.dumps(checks,indent=2)+'\n')


def build_vocab(directory):
    """Lower cost for attested high-priority words; never form polyphone products."""
    lex,syllables={},defaultdict(set)
    def record(w,py,weight):
        if len(w)>8 or not HAN.fullmatch(w) or not re.fullmatch('[a-z]+(?: [a-z]+)*',py):
            return
        sounds=py.split()
        if len(sounds)!=len(w):
            return
        for ch,s in zip(w,sounds):
            syllables[s].add(ch)
        cost=130-int(10*math.log10(1+weight))
        if w not in lex or lex[w][0]>cost:
            lex[w]=cost,py
    for name,expected in SEEDS.items():
        path=directory/(name+'.dict.yaml')
        if digest(path)!=expected:
            raise ValueError(f'Seed changed: {path}')
        with path.open(encoding='utf-8-sig') as src:
            for line in src:
                if line.strip()=='...':
                    break
            for line in src:
                row=line.rstrip('\n').split('\t')
                if len(row)==3 and row[2].isdecimal() and not row[0].startswith('#'):
                    record(row[0],row[1],int(row[2]))
    for path in (ROOT/'corpus/local/terms.tsv',ROOT/'corpus/local/topics.tsv',BUILD/'corpus/web.terms.tsv'):
        for line in path.read_text().splitlines():
            if not line or line.startswith('#'):
                continue
            word,py,_=line.split('\t')
            record(word,py,500000)
    groups=[[s,''.join(sorted(cs))] for s,cs in sorted(syllables.items())]
    ids={}
    for s,chars in groups:
        for ch in chars:
            ids[ch,s]=len(ids)+1
    assert len(ids)<65535
    return lex,groups,ids


def encode(run,lex,ids):
    n=len(run)
    best=[0]*(n+1)
    step=[1]*n
    for i in range(n-1,-1,-1):
        best[i]=best[i+1]+205
        for j in range(i+1,min(n,i+8)+1):
            entry=lex.get(run[i:j])
            if entry and entry[0]+best[j]<best[i]:
                step[i]=j-i
                best[i]=entry[0]+best[j]
    out=[]
    i=0
    while i<n:
        w=run[i:i+step[i]]
        if w in lex:
            for ch,s in zip(w,lex[w][1].split()):
                out.append(ids[ch,s])
        else:
            out.append(0)
        i+=len(w)
    return out


def annotate(directory):
    OUT.mkdir(parents=True,exist_ok=True)
    exclusion=(BUILD/'bench13/exclude.txt').read_text().splitlines()
    if len(exclusion)!=240:
        raise ValueError("Prepare the frozen baseline exclusions before training")
    heldout=re.compile('|'.join(map(re.escape,exclusion)))
    lex,groups,ids=build_vocab(directory)
    with (OUT/'groups.txt').open('w') as f:
        f.write(' '.join(str(len(chars)) for _,chars in groups)+'\n')
    (OUT/'vocab.json').write_text(json.dumps(groups,ensure_ascii=False,separators=(',',':'))+'\n')
    stats={}
    for part in ('train','dev'):
        with (OUT/(part+'.ids')).open('w') as out:
            for directory in (OLDER,NEW):
                for src in sorted(directory.glob('*.'+part+'.txt')):
                    n=Counter()
                    for row in src.open(encoding='utf8'):
                        for segment in row.split():
                            if heldout.search(segment):
                                n['blocked']+=1
                                continue
                            encoded=encode(segment,lex,ids)
                            n['unknown']+=encoded.count(0)
                            for piece in re.split(r'\b0\b',' '.join(map(str,encoded))):
                                tokens=piece.split()
                                if len(tokens)>=2:
                                    n['tokens']+=len(tokens)
                                    n['spans']+=1
                                    out.write(' '.join(tokens)+'\n')
                    print(src.name,dict(n),flush=True)
                    stats[src.name]=dict(n,sha256=digest(src))
    (OUT/'encoded.json').write_text(json.dumps(stats,indent=2)+'\n')


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--dictionary',type=Path,default=ROOT.parent/'MoyuIME/dictionary')
    cli.add_argument('--split-only',action='store_true')
    cli.add_argument('--encode-only',action='store_true')
    a=cli.parse_args()
    if not a.encode_only:
        split()
    if not a.split_only:
        annotate(a.dictionary)
