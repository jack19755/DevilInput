#!/usr/bin/python3
"""Historical dialogue ablation for the Python engine.

Pass --engine-dir with an extracted, trusted 2.1.0 (or earlier) complete
package. For the shared C++ pipeline compare full engines with perf22.py.
"""
import json
from hashlib import sha256
from collections import Counter,defaultdict
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'lab')]
from corpus.contrast import prepare
if '--engine-dir' in sys.argv:
    pos=sys.argv.index('--engine-dir')
    if pos+1==len(sys.argv):raise SystemExit('Expected an extracted engine directory')
    engine=Path(sys.argv[pos+1]).resolve()
    if not (engine/'lexicon.py').is_file():raise SystemExit('Missing lexicon.py')
    sys.path.insert(0,str(engine))
import lexicon,short_eval,eval12,eval14
PUBLIC='1b9840c7c1e1acc486d5f9f5754d68d2b68968964d67becb1274d9e7420048a4'
OUT=ROOT/'build/bench16'

def evaluate(d,items):
    totals=defaultdict(Counter)
    for j,(domain,word,spelling) in enumerate(items):
        code=spelling.replace(' ','')
        modes={}
        for enabled in ((False,True) if j%2 else (True,False)):
            d.model.phrases.dialogue_enabled=enabled
            hit,page,_=short_eval.query(d,code,'',word,True)
            modes[enabled]=(hit,page[0] if page else '')
        (a,u),(b,v)=modes[False],modes[True]
        stats=dict(n=1,old1=int(a==1),new1=int(b==1),old5=int(a!=0),new5=int(b!=0),
                   gain=int(a!=1 and b==1),loss=int(a==1 and b!=1),changed=int(u!=v),
                   gain5=int(not a and b>0),loss5=int(a>0 and not b))
        for k in ['all',domain]:
            totals[k].update(stats)
        for key in ('再','在','用语','用于','大错','打错','错字'):
            if key not in word:
                continue
            i=word.index(key)
            def matches(x):
                return int(len(x)==len(word) and x[i:i+len(key)]==key)
            totals['word/'+key].update(n=1,old1=matches(u),new1=matches(v))
    d.model.phrases.dialogue_enabled=True
    eval14.verify_model(d.model)
    if not d.model.phrases.usage:raise RuntimeError('Usage classifier missing')
    return {k:dict(v) for k,v in totals.items()}

def controls(d):
    for name,rows in [
        ('short',json.loads((ROOT/'build/bench15/test.short.json').read_bytes())['items']),
        ('clean',eval14.old.source('test')),('single',eval14.old.load('test')[0]),
        ('complex',eval14.load('test')[0])]:
        logs=Counter()
        for row in rows:
            left,code,gold=row[-3:]
            ranks=[]
            for option in (False,True):
                d.model.phrases.dialogue_enabled=option
                ranks.append(short_eval.query(d,code,left,gold,True)[:2])
            (a,u),(b,v)=ranks
            logs.update(n=1,old1=int(a==1),new1=int(b==1),old5=int(a!=0),new5=int(b!=0),
                        gain=int(a!=1 and b==1),loss=int(a==1 and b!=1),changed=int(u[:1]!=v[:1]),
                        gain5=int(not a and b>0),loss5=int(a>0 and not b))
        base=json.loads((ROOT/f'docs/bench15/test.{name}.metrics.json').read_bytes())['metrics']['all']
        if (base['on_top1'],base['on_top5'])!=(logs['old1'],logs['old5']):
            raise ValueError('Prior benchmark differs')
        eval14.verify_model(d.model)
        eval12.frozen_json(OUT/(name+'.metrics.json'),dict(logs))
        print(name,dict(logs),flush=True)


def main():
    if not hasattr(lexicon,'FullPinyin'):
        raise SystemExit('Historical test requires --engine-dir pointing to a trusted Python engine. '
                         'Use lab/perf22.py to evaluate 2.2.0.')
    tasks={'contrast':prepare.challenge()}
    if '--public' in sys.argv:
        public=(OUT/'public.json').read_bytes()
        if sha256(public).hexdigest()!=PUBLIC: raise ValueError('Unexpected corpus')
        tasks['public']=json.loads(public)['items']
    for split in ('dev','test'):
        if '--'+split in sys.argv:
            tasks[split]=json.loads((OUT/f'{split}.zai.json').read_bytes())
    model=lexicon.Dictionary()
    d=lexicon.Decoder(model)
    try:
        for name,rows in tasks.items():
            scores=evaluate(d,rows)
            payload=dict(source=sha256(json.dumps(rows,ensure_ascii=False).encode()).hexdigest(),
                         metrics=scores)
            eval12.frozen_json(OUT/(name+'.metrics.json'),payload)
            print(name,scores['all'])
            for k,v in scores.items():
                if k!='all':print(k,v['n'],v['old1'],v['new1'])
        if '--controls' in sys.argv:
            controls(d)
    finally:
        d.close()
        model.close()

if __name__=='__main__':main()
