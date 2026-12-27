#!/usr/bin/python3
"""Blind short-utterance audit, using the local partitioned corpora only."""
from pathlib import Path
import sys, json, argparse
from hashlib import sha256
from collections import Counter,defaultdict
from statistics import median
from time import perf_counter_ns

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'lab')]
import eval12,eval14
OUT=ROOT/'build/bench15'
CORPUS=(ROOT/'build/split',ROOT/'build/split13')
DOMAINS=('daily','chat','tech','tatoeba')
RECIPE='short-utterances-v1'
def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def prepare():
    vocab,_=eval12.vocabulary([ROOT.parent/'MoyuIME/dictionary'/f'{name}.dict.yaml'
                               for name in ('8105','base')])
    train=set()
    for folder in CORPUS:
        for name,meta in json.loads((folder/'summary.json').read_text()).items():
            f=folder/name
            if digest(f)!=meta['sha256']:raise ValueError(name)
            if '.train.' in name:
                train.update(w for w in f.read_text().split() if 2<=len(w)<=4)
    # Exclude the old benchmarks and keep identical codes out of both folds.
    used={c for split in ('dev','test') for _,_,_,c,_ in eval14.old.source(split)}
    for split in ('dev','test'):
        items=[]
        for src in DOMAINS:
            folder=CORPUS[int(src=='daily')]
            rows=(folder/f'{src}.{split}.txt').read_text().splitlines()
            pool=[]
            for i,row in enumerate(rows):
                for w in row.split():
                    if not 2<=len(w)<=4 or w in train:continue
                    parts=eval12.segment(w,vocab)
                    if not all(t[2] for t in parts):continue
                    code=''.join(t[2].replace(' ','') for t in parts)
                    pool.append((eval12.digest(RECIPE+'/'+w),i,code,w))
            seen=set()
            for _,i,code,w in sorted(pool):
                if i in seen or code in used:continue
                items.append([src,'short','',code,w])
                seen.add(i)
                used.add(code)
                if len(seen)==150:break
            print(split,src,len(seen))
        path=OUT/f'{split}.short.json'
        eval12.frozen_json(path,dict(recipe=RECIPE,items=items))
        print(digest(path),len(items),Counter(len(w) for *_,w in items))

HASHES={'dev':'dc4065426d282238d9eaf28a6c0467b82f0b7784b444d23b373391efda06ea9e',
        'test':'3447becbb3616e4a4bf10fd2e3403d0aaef554ee4486ff98d78880cd8a7e4805'}

def train_fragments(rows):
    # Existing word combinations are common. Also show the subset which
    # never even occurred inside a longer local training fragment.
    targets={row[-1] for row in rows}
    seen=set()
    for folder in CORPUS:
        summary=json.loads((folder/'summary.json').read_bytes())
        for path in folder.glob('*.train.txt'):
            if digest(path)!=summary[path.name]['sha256']:
                raise ValueError('Unexpected training corpus')
            for run in path.read_text().split():
                for i in range(len(run)-1):
                    for j in range(i+2,min(i+4,len(run))+1):
                        if run[i:j] in targets:
                            seen.add(run[i:j])
    return seen


def query(d,code,left,gold,enabled):
    t=perf_counter_ns()
    d.refresh(code,left[-32:],refine=enabled,disambiguate=False)
    elapsed=(perf_counter_ns()-t)/1e6
    page=tuple(w for w,_ in d.items[:5])
    idx=page.index(gold) if gold in page else None
    ok=idx is not None and d.select(idx)==(gold,len(code))
    return (idx+1 if ok else 0),page,elapsed

def measure(d,rows,report=False):
    seen=train_fragments(rows) if rows[0][1]=="short" else set()
    counts=defaultdict(Counter)
    times=defaultdict(list)
    for i,(domain,kind,category,left,code,gold) in enumerate(rows):
        pair={}
        for enabled in ((False,True) if i%2==0 else (True,False)):
            rank,page,ms=query(d,code,left,gold,enabled)
            pair[enabled]=(rank,page)
            times['on' if enabled else 'off'].append(ms)
        (a,before),(b,after)=pair[False],pair[True]
        metrics=dict(n=1,off_top1=int(a==1),off_top5=int(a>0),on_top1=int(b==1),on_top5=int(b>0),
                     gain=int(a!=1 and b==1),loss=int(a==1 and b!=1),
                     gain5=int(a==0 and b>0),loss5=int(a>0 and b==0),
                     changed=int(before[:1]!=after[:1]),changed5=int(before!=after))
        if report and (metrics['loss'] or metrics['loss5']):
            print('dev regression',domain,code,left[-5:],gold,after[:2])
        groups=['all',kind+'/'+domain,kind+'/all']
        if category:
            groups.append('task/'+category)
        if kind=='short':
            groups.append('length/'+str(len(gold)))
            groups.append('overlap/'+('seen' if gold in seen else 'unseen'))
        for key in groups:
            counts[key].update(metrics)
    return dict(metrics={k:dict(c) for k,c in sorted(counts.items())},
                timing={k:dict(median_ms=round(median(v),3),
                        p95_ms=round(sorted(v)[(95*len(v)-1)//100],3)) for k,v in times.items()})

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-only',action='store_true')
    parser.add_argument('--split',choices=HASHES,default='dev')
    parser.add_argument('--report-dev',action='store_true')
    parser.add_argument('--controls',action='store_true')
    args=parser.parse_args()
    if args.prepare_only:
        prepare()
        return
    split=args.split
    path=OUT/f'{split}.short.json'
    if digest(path)!=HASHES[split]:
        raise ValueError('Unexpected short-pinyin benchmark')
    tasks={'short':[(domain,kind,'',left,code,gold)
                    for domain,kind,left,code,gold in json.loads(path.read_bytes())['items']],
           'clean':[(domain,kind,'',left,code,gold)
                    for domain,kind,left,code,gold in eval14.old.source(split)]}
    if args.controls:
        tasks['single']=eval14.old.load(split)[0]
        tasks['complex']=eval14.load(split)[0]
    import lexicon
    model=lexicon.Dictionary()
    d=lexicon.Decoder(model)
    try:
        for task,rows in tasks.items():
            result=measure(d,rows,args.report_dev and split=='dev')
            eval14.verify_model(model)
            if not model.phrases:
                raise RuntimeError('Unexpected phrase model fallback')
            if task!='short':
                key={'single':'single.','complex':'','clean':'clean.'}[task]
                old=json.loads((ROOT/f'docs/bench14/{split}.{key}metrics.json').read_bytes())['metrics']['all']
                for n in ('top1','top5'):
                    if old['on_'+n]!=result['metrics']['all']['off_'+n]:
                        raise ValueError('1.4 baseline changed')
            eval12.frozen_json(OUT/f'{split}.{task}.metrics.json',dict(recipe=RECIPE,split=split,
                         task=task,inputs_sha256=eval12.digest(json.dumps(rows,ensure_ascii=False)),**result))
            print(task,flush=True)
            for group,score in result['metrics'].items():
                print(group,*(score[k] for k in ('n','off_top1','on_top1','off_top5','on_top5',
                                                  'gain','loss','gain5','loss5')))
    finally:
        d.close()
        model.close()

if __name__=='__main__':
    main()
