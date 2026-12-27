#!/usr/bin/python3
"""Compare 1.5.1 and the masked neural context model on fixed, offline inputs."""
import argparse
from collections import Counter,defaultdict
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'lab')]
import eval14,eval12,lexicon,term_eval
from corpus.contrast import prepare

D=ROOT/'build/disamb'

def read(path):
    return json.loads(path.read_bytes())

def query(d,raw,left,gold,on):
    start=perf_counter_ns()
    d.refresh(raw,left[-32:],disambiguate=on)
    ms=(perf_counter_ns()-start)/1e6
    page=[w for w,_ in d.items[:5]]
    if gold in page:
        i=page.index(gold)
        if d.select(i)==(gold,len(raw)):
            return i+1,page,ms
    return 0,page,ms

def check(model):
    eval14.verify_model(model)
    if not model.disambiguator or not model.phrases or not model.phrases.usage:
        raise RuntimeError('A fallback prevents comparison')

def score(d,rows,near):
    totals=defaultdict(Counter);times=defaultdict(list)
    for i,(domain,kind,left,raw,gold) in enumerate(rows):
        result={}
        for on in ((True,False) if i%2 else (False,True)):
            rank,page,ms=query(d,raw,left,gold,on)
            result[on]=(rank,page)
            times['new' if on else 'old'].append(ms)
        (a,old),(b,new)=result[False],result[True]
        counts=dict(n=1,old1=int(a==1),new1=int(b==1),old5=int(a>0),new5=int(b>0),
                    gain=int(a!=1 and b==1),loss=int(a==1 and b!=1),gain5=int(not a and b>0),
                    loss5=int(a>0 and not b),changed=int(old[:1]!=new[:1]),changed5=int(old!=new))
        labels=['all',kind+'/all',kind+'/'+domain]
        if kind=='sentence':
            labels.append('length/'+('5-9' if len(gold)<10 else '10-12' if len(gold)<=12 else '13+'))
            if near is not None:
                similar=sha256(gold.encode()).hexdigest() in near
                labels.append('similar' if similar else 'no_similar')
                labels.append(('similar/' if similar else 'no_similar/')+domain)
        for label in labels:totals[label].update(counts)
    check(d.model)
    timing={k:dict(median=round(median(v),3),p95=round(sorted(v)[(len(v)*95-1)//100],3))
            for k,v in times.items()}
    return dict(input_digest=sha256(json.dumps(rows,ensure_ascii=False).encode()).hexdigest(),
                metrics={k:dict(v) for k,v in totals.items()},query_ms=timing)

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--split',choices=('dev','test'),default='dev')
    cli.add_argument('--controls',action='store_true')
    args=cli.parse_args()
    split=args.split
    meta=read(ROOT/'context.json')
    path=D/f'{split}.cases.json'
    if sha256(path.read_bytes()).hexdigest()!=meta['corpus']['files'][path.name]:
        raise ValueError('Changed held-out inputs')
    sets={'new':read(path)['items'],'prior':eval14.old.source(split)}
    near=read(D/'near.json') if split=='test' else {}
    if args.controls:
        sets['short']=read(ROOT/f'build/bench15/{split}.short.json')['items']
        sets['single']=[(a,b,d,e,f) for a,b,_,d,e,f in eval14.old.load(split)[0]]
        sets['complex']=[(a,b,d,e,f) for a,b,_,d,e,f in eval14.load(split)[0]]
        sets['public']=[('public','sentence','',py.replace(' ',''),w)
                        for _,w,py in read(ROOT/'build/bench16/public.json')['items']]
        sets['contrast']=[('contrast','sentence','',py.replace(' ',''),w)
                          for _,w,py in prepare.challenge()]
        sets['terms']=[(domain,'sentence','',py.replace(' ',''),w)
                       for domain,_,py,w,_,_ in term_eval.cases(read(ROOT/'noisy.json'))]
    m=lexicon.Dictionary()
    d=lexicon.Decoder(m)
    try:
        check(m)
        for task,rows in sets.items():
            similar=near.get({'new':'test','prior':'prior_test'}.get(task,''))
            report=score(d,rows,similar)
            report['model']=meta['parameters']['context.nn']
            baseline={'prior':'clean','short':'short','single':'single','complex':'complex',
                      'public':'public','contrast':'contrast'}.get(task)
            if baseline and split=='test':
                match=read(ROOT/f'docs/bench151/{baseline}.metrics.json')
                if 'metrics' in match:match=match['metrics']['all']
                for pos in ('1','5'):
                    if report['metrics']['all']['old'+pos]!=match['new'+pos]:
                        raise ValueError('Mismatch with 1.5.1: '+task)
            eval12.frozen_json(D/f'{split}.{task}.metrics.json',report)
            for key,r in report['metrics'].items():
                if key=='all' or (task in ('new','prior','terms') and
                        (key.startswith('sentence/') or key=='no_similar')):
                    print(task,key,*[r[k] for k in ('n','old1','new1','old5','new5','gain','loss','gain5','loss5')],flush=True)
    finally:
        d.close();m.close()
if __name__=='__main__':main()
