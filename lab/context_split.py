#!/usr/bin/python3
"""Prepare held-out sentences before combining disambiguation corpora."""
from collections import Counter,defaultdict
from hashlib import sha256
from pathlib import Path
import gc,json,sys,subprocess

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'lab'))
from prepare_context import B,OUT,digest
import eval12,eval14

# Deduplicate actual spans globally; no repeated raising of chat weights.
QUOTAS={'prompt':3600000,'extra':2600000,'chat':6000000}
RECIPE='context-16.0'
SOURCE={'prompt':'assistant','extra':'followup','chat':'casual'}

def older():
    for p in (B/'split',B/'split13'):
        meta=json.loads((p/'summary.json').read_bytes())
        for f in sorted(p.glob('*.train.txt')):
            if digest(f)!=meta[f.name]['sha256']:raise ValueError(f)
            yield f

def previous():
    tests=set();codes=set()
    for split in ('dev','test'):
        for _,_,left,code,gold in eval14.old.source(split):
            tests.add(left[-6:]+gold)
            codes.add(code)
        for _,_,left,code,gold in json.loads((B/f'bench15/{split}.short.json').read_bytes())['items']:
            tests.add(gold)
            codes.add(code)
        for _,text,py in json.loads((B/f'bench16/{split}.zai.json').read_bytes()):
            tests.add(text)
            codes.add(py.replace(' ',''))
    for _,text,py in json.loads((B/'bench16/public.json').read_bytes())['items']:
        tests.add(text);codes.add(py.replace(' ',''))
    for line in (ROOT/'corpus/contrast/everyday.tsv').read_text().splitlines():
        if not line or line.startswith('#'):continue
        _,text,py=line.split('\t')
        tests.add(text);codes.add(py.replace(' ',''))
    return tests,codes

class Exclude:
    def __init__(self,words):
        self.exact=set(words)
        self.buckets=defaultdict(list)
        for w in words:
            if len(w)>=5:self.buckets[w[:5]].append(w)
    def __contains__(self,s):
        if s in self.exact:return True
        for i in range(len(s)-4):
            group=self.buckets.get(s[i:i+5])
            if group and any(s.startswith(w,i) for w in group):
                return True
        return False

def baselines():
    # For new held-out texts, avoid even occurrences inside previous training runs.
    return [s for f in older() for s in f.read_text().split()]

def sample(datasets):
    tests,codes=previous()
    vocab,_=eval12.vocabulary([ROOT.parent/'MoyuIME/dictionary'/f'{n}.dict.yaml'
                               for n in ('8105','base')])
    candidates={}
    reserved=set()
    for split in ('test','dev'):
        for name in datasets:
            f=OUT/f'{name}.{split}.txt'
            pool=[]
            for w in f.read_text().splitlines():
                reserved.add(w)
                if not 6<=len(w)<=16:continue
                t=eval12.segment(w,vocab)
                if not all(p for _,_,p in t):continue
                code=''.join(p.replace(' ','') for _,_,p in t)
                pool.append((eval12.digest(RECIPE+w),w,code))
            candidates[split,name]=sorted(pool)
    del vocab
    gc.collect()
    existing=Exclude({w for pool in candidates.values() for _,w,_ in pool})
    seen=set()
    for s in baselines():
        for i in range(len(s)-4):
            for w in existing.buckets.get(s[i:i+5],()):
                if s.startswith(w,i):seen.add(w)
    for split in ('test','dev'):
        selected=[]
        for name in datasets:
            pool=candidates[split,name]
            groups=[[(w,c) for _,w,c in pool if len(w)==i][::-1] for i in range(6,17)]
            n=0
            while n<160 and any(groups):
                for q in groups:
                    while q and n<160:
                        w,code=q.pop()
                        if w in seen or w in tests or code in codes:continue
                        selected.append([SOURCE[name],'sentence','',code,w])
                        seen.add(w);codes.add(code);tests.add(w);n+=1
                        break
            print(split,name,n,flush=True)
            if n<30:raise RuntimeError('Insufficient '+name+' held-out sentences')
        eval12.frozen_json(OUT/f'{split}.cases.json',dict(recipe=RECIPE,items=selected))
    return reserved,tests

def build():
    evidence={};sources=list(QUOTAS)
    for source in sources:
        meta=json.loads((OUT/f'{source}.json').read_bytes())
        for split in ('dev','test','train'):
            if digest(OUT/f'{source}.{split}.txt')!=meta[split]['clean']:raise ValueError(source)
        evidence[source]=meta
    reserved,tests=sample(sources)
    ban=Exclude(tests)
    used=set()
    with (OUT/'dev.han').open('w') as f:
        for src in sources:
            chars=0
            for s in (OUT/f'{src}.dev.txt').read_text().splitlines():
                if s in used or s in ban or not 4<=len(s)<=32:continue
                f.write(src+' '+s+'\n')
                used.add(s);chars+=len(s)
                if chars>=48000:break
    used.update(reserved)
    summary={}
    with (OUT/'train.han').open('w') as f:
        def process(name,path,limit,local=False):
            c=Counter()
            with path.open() as lines:
                for line in lines:
                    for w in line.split():
                        if not 2<=len(w)<=64:continue
                        if w in used:
                            c['duplicates']+=1;continue
                        if w in ban:
                            c['heldout']+=1;continue
                        used.add(w)
                        c['selected']+=len(w)
                        f.write(name+' '+w+'\n')
                    if limit and c['selected']>=limit:break
            summary[name]=dict(c,sha256=digest(path))
            print(name,dict(c),flush=True)
            return c['selected']
        for p in older():
            process('base_'+p.name.partition('.')[0],p,0,True)
        remaining=sum(QUOTAS.values())
        for source in sources:
            limit=QUOTAS[source] if source!='chat' else min(8500000,remaining)
            remaining-=process(source,OUT/f'{source}.train.txt',limit)
    del used
    gc.collect()
    subprocess.run([str(OUT/'encode'),str(OUT)],check=True)
    counts={}
    for part in ('train','dev'):
        counts[part]={}
        for line in (OUT/(part+'.counts')).read_text().splitlines():
            src,n,spans,lost=line.split()
            counts[part][src]=dict(hanzi=int(n),sentences=int(spans),unmapped=int(lost))
    total=sum(row['hanzi'] for row in counts['train'].values())
    data=dict(recipe=RECIPE,counts=counts,total=total,provenance=evidence,quota=QUOTAS,filtered=summary,
              files={n:digest(OUT/n) for n in ('train.ids','dev.ids','groups.txt','test.cases.json','dev.cases.json')})
    eval12.frozen_json(OUT/'manifest.json',data)
    print('Effective training characters',total,counts,flush=True)
    if total<10_000_000:raise RuntimeError('Need more unique training text')

if __name__=='__main__':build()
