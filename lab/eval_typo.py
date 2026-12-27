#!/usr/bin/python3
"""Deterministic single-typo benchmark. No desktop, personal text or network.

Run --prepare-only before scoring. Both dev/test manifests reference immutable
source rows by index and include neither sentences nor user input. Sampling,
QWERTY perturbation and deduplication use only the pinyin and domain, never
gold characters, decoder output or whether the corrupted code is valid pinyin.
A synthetic single-error test is not an estimate of real-world typo frequency.
"""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'lab'))
from eval12 import frozen_json

OUT = ROOT / 'build/bench_typo'
RECIPE = 'hsmw-qwerty-v1-seed-20261227'
HASHES = {
    'dev': ('188c95c83d594a01e0f106d0e893cc2c21cba142595c29b178c575a186ee40c8',
            '872d690534f7fe3cb372bca7fddca3d5180a897288c576b388e5220cdae75791'),
    'test': ('baeda781a6516f59cde1e07f36d14c943554125e713bb17a58c3afdcaa2c0cb5',
             '619073ba017d0af97d5b65caf1e8b9589fce8e5b4396fe4254b787551b34514e'),
}
OPS = ('delete', 'insert', 'replace', 'transpose')
# Standard staggered QWERTY letter keys, measured in quarters of a key.
XY = {ch: (4*x + (0, 1, 3)[y], y)
      for y, line in enumerate(('qwertyuiop', 'asdfghjkl', 'zxcvbnm'))
      for x, ch in enumerate(line)}
NEIGHBORS = {ch: sorted(c for c, (u,v) in XY.items()
                       if (y == v and abs(x-u) == 4)
                       or (abs(y-v) == 1 and abs(x-u) <= 3))
             for ch, (x,y) in XY.items()}


def digest(*parts):
    return sha256('/'.join([RECIPE, *map(str,parts)]).encode()).digest()


def source(split):
    paths = (ROOT/'build/bench'/f'{split}.cases.json',
             ROOT/'build/bench13'/f'{split}.daily.json')
    rows = []
    for path, expected in zip(paths, HASHES[split]):
        data = path.read_bytes()
        if sha256(data).hexdigest() != expected:
            raise ValueError(f'Unexpected benchmark input {path.name}')
        rows.extend(json.loads(data)['items'])
    return rows


def edits(code, op):
    for i, c in enumerate(code):
        head, tail = code[:i], code[i+1:]
        if op == 'delete':
            yield i, '', head+tail
        elif op == 'transpose':
            if tail and c != tail[0]:
                yield i, '', head+tail[0]+c+tail[1:]
        elif op == 'double':
            yield i+1, c, head+c+c+tail
        elif op == 'adjacent':
            for letter in NEIGHBORS[c]:
                for pos in [i,i+1]:
                    if (pos and code[pos-1] == letter) or code[pos:pos+1] == letter:
                        continue
                    yield pos, letter, code[:pos]+letter+code[pos:]
        elif op == 'replace':
            for letter in NEIGHBORS[c]:
                yield i, letter, head+letter+tail


def prepare():
    used = set()
    inserts = Counter()
    manifests = {}
    for split in HASHES:
        rows = source(split)
        cases = []
        for kind in ('sentence','word'):
            for domain in ('chat','tech','tatoeba','daily'):
                if domain == 'daily' and kind == 'word':
                    continue
                indices = [i for i,(d,k,_,code,_) in enumerate(rows)
                           if (d,k)==(domain,kind)]
                size = 20 if kind=='word' else 80 if domain=='daily' else 40
                if len(indices)<size or len(indices)%size:
                    raise ValueError('Unbalanced source strata')
                # One draw per length quantile; each four adjacent quantiles
                # get one of each error class, independently permuted.
                key = lambda i: rows[i][3]
                indices.sort(key=lambda i:(len(key(i)), digest('sort',key(i),i)))
                stride = len(indices)//size
                for block in range(0,size,4):
                    ops = sorted(OPS, key=lambda o:digest(split,domain,kind,block,o))
                    for offset,category in enumerate(ops):
                        start = (block+offset)*stride
                        op = category
                        if category == 'insert':
                            op = ('adjacent','double')[inserts[split,kind]%2]
                            inserts[split,kind]+=1
                        choices = sorted(indices[start:start+stride],
                                         key=lambda i:digest('draw',split,i,key(i)))
                        for i in choices:
                            code = key(i)
                            if code in used:
                                continue
                            variants = [v for v in edits(code,op) if v[2] not in used]
                            if not variants:
                                continue
                            position,letter,broken = min(variants,key=lambda v:digest(
                                'edit',code,op,v[0],v[1],v[2]))
                            used.update([code,broken])
                            cases.append([i,op,position,letter])
                            break
                        else:
                            raise ValueError(f'No unique code in {split} {kind} {domain} block {block}')
        cases.sort(key=lambda r:digest('schedule',split,r[0]))
        manifests[split] = dict(recipe=RECIPE,inputs=HASHES[split],cases=cases)
    for split,record in manifests.items():
        path = OUT/f'{split}.plan.json'
        frozen_json(path,record)
        print(split,len(record['cases']),sha256(path.read_bytes()).hexdigest())


def load(split):
    data = (OUT/f'{split}.plan.json').read_bytes()
    plan = json.loads(data)
    if (plan['recipe']!=RECIPE or tuple(plan['inputs'])!=HASHES[split]
            or len(plan['cases'])!=260):
        raise ValueError('Unexpected typo benchmark plan')
    rows=source(split)
    result=[]
    for i,op,pos,letter in plan['cases']:
        domain,kind,left,code,gold=rows[i]
        broken=next(s for j,c,s in edits(code,op) if (j,c)==(pos,letter))
        if not broken or code==broken:
            raise ValueError('Invalid edit')
        result.append((domain,kind,op,left,broken,gold))
    return result,sha256(data).hexdigest()


def query(d, enabled, code, left, gold):
    start=perf_counter_ns()
    if enabled:
        d.refresh(code,left[-32:],robust=False,refine=False)
    else:
        d.refresh(code,left[-32:],correction=False,refine=False)
    ms=(perf_counter_ns()-start)/1e6
    for i,(item,_) in enumerate(d.items[:5]):
        if item==gold:
            actual,n=d.select(i)
            if actual==gold and n==len(code):
                return i+1,ms
    return 0,ms


def evaluate(d,rows):
    counts=defaultdict(Counter)
    times=defaultdict(list)
    for i,(domain,kind,op,left,code,gold) in enumerate(rows):
        ranks={}
        for enabled in ((False,True) if i%2==0 else (True,False)):
            rank,ms=query(d,enabled,code,left,gold)
            ranks[enabled]=rank
            times[kind+('/on' if enabled else '/off')].append(ms)
        a,b=ranks[False],ranks[True]
        entry=dict(n=1,off_top1=int(a==1),off_top5=int(a>0),
                   on_top1=int(b==1),on_top5=int(b>0),
                   gain=int(b==1 and a!=1),loss=int(a==1 and b!=1),
                   gain5=int(b>0 and not a),loss5=int(a>0 and not b))
        labels=['all',kind+'/all',kind+'/'+op,kind+'/domain/'+domain]
        if op in ('adjacent','double'):
            labels.append(kind+'/insert')
        if kind=='sentence':
            labels.append('sentence/'+('daily' if domain=='daily' else 'legacy'))
        for label in labels:
            counts[label].update(entry)
    metrics={label:dict(c) for label,c in sorted(counts.items())}
    timing={label:dict(n=len(t),median_ms=round(median(t),3),
                       p95_ms=round(sorted(t)[(95*len(t)-1)//100],3))
            for label,t in times.items()}
    return metrics,timing


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-only',action='store_true')
    parser.add_argument('--clean',action='store_true',
                        help='compare on all 640 correctly spelled controls')
    parser.add_argument('--split',choices=HASHES,default='dev')
    args=parser.parse_args()
    if args.prepare_only:
        prepare()
        for split in HASHES:
            rows,_=load(split)
            print(split,dict(sorted(Counter((row[1],row[2]) for row in rows).items())))
        return
    rows,checksum=load(args.split)
    if args.clean:
        rows=[(domain,kind,'untouched',left,code,gold)
              for domain,kind,left,code,gold in source(args.split)]
        checksum=list(HASHES[args.split])
    print(args.split,len(rows),checksum,flush=True)
    sys.path.insert(0,str(ROOT))
    import lexicon
    model=lexicon.Dictionary()
    d=None
    try:
        d=lexicon.Decoder(model)
        metrics,timing=evaluate(d,rows)
        if not (model.speller and model.neural and model.ranker):
            raise RuntimeError('A fallback invalidated this benchmark')
    finally:
        if d:d.close()
        model.close()
    label='clean.' if args.clean else ''
    frozen_json(OUT/f'{args.split}.{label}metrics.json',dict(
        recipe=RECIPE,split=args.split,plan_sha256=checksum,metrics=metrics,timing=timing))
    print('Group N off(top1/top5) on(top1/top5) top1(gain/loss) top5(gain/loss)')
    for label,r in metrics.items():
        print(label,r['n'],*(f"{r[k+'_top1']}/{r[k+'_top5']}" for k in ('off','on')),
              f"{r['gain']}/{r['loss']}",f"{r['gain5']}/{r['loss5']}")
    print('Wall time (ms)',timing)


if __name__=='__main__':
    main()
