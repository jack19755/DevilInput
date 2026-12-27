#!/usr/bin/python3
"""Paired offline benchmark of raw-key decoding, on frozen synthetic inputs.

Use --prepare-only first. Compare with --split dev before freezing the model.
--single and --clean replay the prior one-error and correct-pinyin controls.
No desktop, personal text, model outputs or key history enter sample selection.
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
import eval_typo as old

OUT = ROOT / 'build/bench14'
RECIPE = 'hsmw-raw-keys-v1-20261227'
VOCAB = '0a825bce1f0710188e97df1e55f296e5ac91f079e2598432fab590f08b8f60ac'
PLANS = {
    'dev': 'f4f6ff48614e868d452099aeaaf4569e74d5f21c9648554a9955b2107c62d83d',
    'test': 'c76a3832d9ce52f24fa0cf6e3af798af42ec24408f5c0ed3d544d585f9465157',
}
FAMILIES = ('two', 'drop2', 'mixed', 'hybrid')


def priority(*parts):
    return sha256('/'.join((RECIPE, *map(str,parts))).encode()).digest()


def inventory():
    data = (ROOT / 'syllables.json').read_bytes()
    if sha256(data).hexdigest() != VOCAB:
        raise ValueError('Unexpected syllable inventory')
    readings = defaultdict(list)
    syllables = set()
    for sound, letters in json.loads(data):
        syllables.add(sound)
        for ch in letters:
            readings[ch].append(sound)
    return readings, syllables


def align(clean, text, readings):
    # Recover only the boundaries of the frozen untoned transcription. The
    # characters themselves are never used to choose a key, edit or row.
    paths = [[]]
    for ch in text:
        paths = [parts+[s] for parts in paths for s in readings[ch]
                 if clean.startswith(''.join(parts)+s)]
    result, = [parts for parts in paths if ''.join(parts)==clean]
    return result


def complete(code, syllables):
    """Can *all* letters be read as one or more full syllables?"""
    ends = {0}
    for i in range(len(code)):
        if i in ends:
            ends.update(j for j in range(i+1, min(i+7,len(code))+1)
                        if code[i:j] in syllables)
    return len(code) in ends


def errors(code, *seed):
    # Choose an operation, then an eligible key, then any neighbouring letter.
    for op in sorted(('replace','transpose','double','delete'),
                     key=lambda op:priority(*seed,'op',op)):
        for _,_,broken in sorted(old.edits(code,op), key=lambda e:(
                priority(*seed,op,e[0]), priority(*seed,op,e[0],e[1]))):
            yield broken


def only_one(x, y):
    if len(x) < len(y):
        x,y = y,x
    if len(x) != len(y):
        return len(x)==len(y)+1 and any(y==x[:i]+x[i+1:] for i in range(len(x)))
    diff = [i for i,(a,b) in enumerate(zip(x,y)) if a!=b]
    if len(diff) < 2:
        return True
    i = diff[0]
    return diff==[i,i+1] and x[i:i+2]==y[i:i+2][::-1]


def adjacent_deletions(code):
    return [code[:i] + code[i+2:] for i in range(len(code)-1)]


def variants(parts, family):
    clean = ''.join(parts)
    if family=='drop2':
        yield from sorted(adjacent_deletions(clean),key=lambda s:priority(family,clean,s))
    elif family=='two':
        # One typo on each side of the midpoint. Reject cancellations and
        # adjacent double omissions, which have their own stratum.
        n = len(clean)//2
        right = list(errors(clean[n:],clean,'right'))
        dropped = set(adjacent_deletions(clean))
        for a in errors(clean[:n],clean,'left'):
            for b in right:
                if a+b not in dropped and not only_one(clean,a+b):
                    yield a+b
    elif family in ('mixed','hybrid'):
        indices = sorted((i for i,s in enumerate(parts) if len(s)>1),
                         key=lambda i:priority(family,clean,i))
        count = min(len(indices)-1,max(1,(len(parts)+1)//3))
        if count < 1:
            return
        for k in range(len(indices)):
            order = indices[k:] + indices[:k]
            initial = set(order[:count])
            mix = [s[0] if i in initial else s for i,s in enumerate(parts)]
            if family=='mixed':
                yield ''.join(mix)
            else:
                for j in order[count:]:
                    for s in errors(mix[j],clean,'extra',j):
                        yield ''.join(mix[:j]+[s]+mix[j+1:])
    else:
        raise ValueError('Unknown error family')


def schedule(rows, split, used):
    tasks = []
    for kind in ('sentence','word'):
        for dom in ('chat','tech','tatoeba','daily'):
            if kind=='word' and dom=='daily':
                continue
            pool = [i for i,(d,k,*_) in enumerate(rows) if (d,k)==(dom,kind)]
            pool.sort(key=lambda i:priority(split,'draw',i))
            selected = []
            for i in pool:
                code = rows[i][3]
                if code not in used:
                    selected.append(i)
                    used.add(code)
                if len(selected)==(80 if dom=='daily' else 40):
                    break
            if len(selected)!=(80 if dom=='daily' else 40):
                raise ValueError('Insufficient unique source codes')
            selected.sort(key=lambda i:len(rows[i][3]))
            # Four neighbouring lengths, four different tasks.
            for b in range(0,len(selected),4):
                ops = sorted(FAMILIES,key=lambda f:priority(split,dom,kind,b,f))
                tasks.extend(zip(selected[b:b+4],ops))
    return sorted(tasks,key=lambda t:priority(split,'order',t[0]))


def generate():
    readings, _ = inventory()
    sources = {s:old.source(s) for s in old.HASHES}
    used = set()
    schedules = {s:schedule(rows,s,used) for s,rows in sources.items()}
    for split, tasks in schedules.items():
        cases = []
        for i,family in tasks:
            _,_,_,clean,text = sources[split][i]
            parts = align(clean,text,readings)
            for n,broken in enumerate(variants(parts,family)):
                if broken and broken not in used:
                    used.add(broken)
                    # Retain indices only. The digest detects any differences
                    # in the raw keys after regeneration.
                    cases.append([i,family,n,sha256(broken.encode()).hexdigest()])
                    break
            else:
                raise ValueError(f'No unique variant for {split}/{i}/{family}')
        yield split,dict(recipe=RECIPE,inputs=old.HASHES[split],vocab=VOCAB,cases=cases)


def load(split):
    readings,_ = inventory()
    rows = old.source(split)
    data = (OUT/f'{split}.plan.json').read_bytes()
    plan = json.loads(data)
    if (sha256(data).hexdigest()!=PLANS[split] or plan['recipe']!=RECIPE
            or tuple(plan['inputs'])!=old.HASHES[split]
            or plan['vocab']!=VOCAB or len(plan['cases'])!=320):
        raise ValueError('Invalid benchmark plan')
    out = []
    for i,family,n,digest in plan['cases']:
        domain,kind,left,clean,gold = rows[i]
        parts = align(clean,gold,readings)
        code = next(v for j,v in enumerate(variants(parts,family)) if j==n)
        if code==clean or digest!=sha256(code.encode()).hexdigest():
            raise ValueError('Corrupted benchmark input')
        out.append((domain,kind,family,left,code,gold))
    return out,PLANS[split]


def query(decoder, enabled, code, left, gold):
    start = perf_counter_ns()
    decoder.refresh(code,left[-32:],robust=enabled,refine=False)
    ms = (perf_counter_ns()-start)/1e6
    page = tuple(w for w,_ in decoder.items[:5])
    rank = 0
    if gold in page:
        i = page.index(gold)
        if decoder.select(i)==(gold,len(code)):
            rank = i+1
    return rank,page,ms


def evaluate(decoder, rows):
    _,syllables = inventory()
    counts = defaultdict(Counter)
    times = defaultdict(list)
    for i,(domain,kind,family,left,code,gold) in enumerate(rows):
        labels = ['all',kind+'/all','task/'+family,kind+'/'+family,
                  kind+'/domain/'+domain,'input/'+('full' if complete(code,syllables) else 'other')]
        if left:
            labels.append('left/'+('7-12' if len(left)<=12 else '13-20' if len(left)<=20 else '21-32'))
        if len(code)<4:
            labels.append('input/under4')
        pair = {}
        for enabled in ((False,True) if i%2==0 else (True,False)):
            rank,page,ms = query(decoder,enabled,code,left,gold)
            pair[enabled] = rank,page
            times[kind+('/on' if enabled else '/off')].append(ms)
        (a,oldpage),(b,newpage) = pair[False],pair[True]
        data = dict(n=1,off_top1=int(a==1),off_top5=int(a>0),on_top1=int(b==1),on_top5=int(b>0),
                    gain=int(a!=1 and b==1),loss=int(a==1 and b!=1),
                    gain5=int(a==0 and b>0),loss5=int(a>0 and b==0),
                    changed1=int(oldpage[:1]!=newpage[:1]),changed5=int(oldpage!=newpage))
        for label in labels:
            counts[label].update(data)
    timing = {k:dict(n=len(t),median_ms=round(median(t),3),
                     p95_ms=round(sorted(t)[(95*len(t)-1)//100],3)) for k,t in times.items()}
    return {k:dict(c) for k,c in sorted(counts.items())},timing


def verify_model(model):
    if not (model.ranker and model.neural and model.speller and model.robust):
        raise RuntimeError('Missing model or unexpected fallback during benchmark')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--split',choices=old.HASHES,default='dev')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--prepare-only',action='store_true')
    group.add_argument('--clean',action='store_true')
    group.add_argument('--single',action='store_true')
    args = parser.parse_args()
    split = args.split
    if args.prepare_only:
        _,sounds = inventory()
        for s,record in generate():
            frozen_json(OUT/f'{s}.plan.json',record)
            rows,digest = load(s)
            print(s,len(rows),digest,'fully segmentable',sum(complete(r[4],sounds) for r in rows))
            print(dict(sorted(Counter((r[1],r[2]) for r in rows).items())))
        return
    if args.clean:
        rows = [(d,k,'clean',left,code,gold) for d,k,left,code,gold in old.source(split)]
        digest = list(old.HASHES[split])
        tag = 'clean.'
    elif args.single:
        rows,digest = old.load(split)
        tag = 'single.'
        prior = json.loads((ROOT/f'docs/bench131/{split}.metrics.json').read_bytes())
        if digest!=prior['plan_sha256']:
            raise ValueError('Mismatched 1.3.1 control plan')
    else:
        rows,digest = load(split)
        tag = ''
    print(split,len(rows),digest,flush=True)
    sys.path.insert(0,str(ROOT))
    import lexicon
    model = lexicon.Dictionary()
    decoder = None
    try:
        verify_model(model)
        decoder = lexicon.Decoder(model)
        metrics,timing = evaluate(decoder,rows)
        verify_model(model)
    finally:
        if decoder:
            decoder.close()
        model.close()
    result = dict(recipe=RECIPE,split=split,plan_sha256=digest,metrics=metrics,timing=timing)
    frozen_json(OUT/f'{split}.{tag}metrics.json',result)
    print('Group N off(1/5) on(1/5) top1(gain/loss) top5(gain/loss) changed(1/5)')
    for label,r in metrics.items():
        print(label,r['n'],*(f"{r[k+'_top1']}/{r[k+'_top5']}" for k in ('off','on')),
              f"{r['gain']}/{r['loss']}",f"{r['gain5']}/{r['loss5']}",
              f"{r['changed1']}/{r['changed5']}")
    print('Full-query wall time (ms)',timing)


if __name__=='__main__':
    main()
