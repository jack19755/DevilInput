#!/usr/bin/python3
"""Paired offline comparison with the frozen 1.2 benchmark plus unseen daily speech.

Run --prepare-only before scoring. --legacy-only needs no new corpus. Raw cases
are private build artifacts, not part of the release. Timing is for complete
decoder queries, not per-keystroke latency or screen rendering.
"""
import argparse
from collections import Counter, defaultdict
import gc
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys
import tempfile
from time import perf_counter_ns, process_time_ns

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OLD_TRAIN = ROOT / 'build/split'
sys.path.insert(0, str(HERE))
import eval12 as old

SPLITS = ('dev', 'test')
MODES = ('v12', 'v13')
DAILY_N = 160
RECIPE = 'daily-utterance-v1'
FROZEN = {'dev': '188c95c83d594a01e0f106d0e893cc2c21cba142595c29b178c575a186ee40c8',
          'test': 'baeda781a6516f59cde1e07f36d14c943554125e713bb17a58c3afdcaa2c0cb5'}


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def legacy(split):
    path = ROOT / 'build/bench' / f'{split}.cases.json'
    if sha(path) != FROZEN[split]:
        raise ValueError(f'Original {split} cases changed. Rebuild with eval12.py --prepare-only.')
    cases = read(path)
    record = read(ROOT / 'docs/bench' / f'{split}.metrics.json')
    if record['cases_sha256'] != FROZEN[split] or len(cases['items']) != 480:
        raise ValueError('Inconsistent 1.2 benchmark')
    return cases, record['metrics']


def freeze_exclusions(directory):
    # Match the entire original trial as a *substring* during neural training.
    sentences=sorted({gold for split in SPLITS for _,kind,_,_,gold
                      in legacy(split)[0]['items'] if kind=='sentence'})
    if len(sentences)!=240:
        raise ValueError('Expected 240 distinct 1.2 evaluation sentences')
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/'exclude.txt'
    with tempfile.NamedTemporaryFile(dir=directory,mode='w',encoding='utf8',delete=False) as tmp:
        tmp.write('\n'.join(sentences)+'\n')
    Path(tmp.name).replace(path)
    print('1.2 exclusions',len(sentences),sha(path))


def training_files(args):
    return sorted({*args.corpus.glob('*.train.txt'), *OLD_TRAIN.glob('*.train.txt')})


def source_files(args):
    hold = {s: args.corpus / f'daily.{s}.txt' for s in SPLITS}
    train = training_files(args)
    if not any(p.parent == args.corpus and p.name.startswith('daily.') for p in train):
        raise ValueError('Missing daily.train.txt for leakage check')
    for folder in (OLD_TRAIN,args.corpus):
        for name,meta in read(folder/'summary.json').items():
            if sha(folder/name)!=meta['sha256']:
                raise ValueError(f'{folder/name} differs from the prepared split')
    tables = [args.dictionary / f'{k}.dict.yaml' for k in ('8105', 'base')]
    return hold, train, tables


def signature(args):
    hold, train, tables = source_files(args)
    return dict(recipe=RECIPE, legacy=FROZEN, limit=DAILY_N,
                inputs={p.parent.name+'/'+p.name:sha(p) for p in [*hold.values(),*train,*tables]})


def fragments(path):
    with path.open(encoding='utf8') as stream:
        for row_idx,line in enumerate(stream):
            for run in line.split():
                if old.HAN.fullmatch(run):
                    yield row_idx,run


def contained(candidates, paths):
    # Do not even take a substring of a longer training example. Only
    # index the possible held-out utterances; no corpus-wide n-gram table.
    buckets = defaultdict(set)
    for sentence in candidates:
        if len(sentence)>=6:
            buckets[sentence[:6]].add(sentence)
    found=set()
    for path in paths:
        for _,run in fragments(path):
            for start in range(len(run)-5):
                words=buckets.get(run[start:start+6])
                if words:
                    found.update(w for w in words if run.startswith(w,start))
    return found


def near_copies(candidates, paths):
    # A one-character substitution in a short dialogue turn often changes
    # only a name or a particle. Filter same-length templates as well.
    masks=defaultdict(set)
    for sentence in candidates:
        for i in range(len(sentence)):
            masks[sentence[:i]+'*'+sentence[i+1:]].add(sentence)
    found=set()
    for path in paths:
        for _,run in fragments(path):
            if 6<=len(run)<=16:
                for i in range(len(run)):
                    hits=masks.get(run[:i]+'*'+run[i+1:])
                    if hits:
                        found.update(hits)
    return found


def daily_items(path,vocab,forbidden,old_codes):
    pools = defaultdict(list)
    for row,run in fragments(path):
        if not 6 <= len(run) <= 16 or run in forbidden:
            continue
        parts=old.segment(run,vocab)
        if len(parts)<3 or not all(p[2] for p in parts):
            continue
        code=''.join(p[2].replace(' ','') for p in parts)
        if code in old_codes:
            continue
        pools[len(run)].append((old.digest(RECIPE+'/'+run),row,run,code))
    lengths=sorted(pools)
    queues=[sorted(pools[n],reverse=True) for n in lengths]
    items,used_rows,seen_codes,seen_phrases=[],set(),set(),set()
    while len(items)<DAILY_N and any(queues):
        for q in queues:
            while q and len(items)<DAILY_N:
                _,row,run,code=q.pop()
                if row in used_rows or code in seen_codes or run in seen_phrases:
                    continue
                items.append(['daily','sentence','',code,run])
                used_rows.add(row)
                seen_codes.add(code)
                seen_phrases.add(run)
                break
    if not items:
        raise ValueError('No usable daily utterances')
    return items


def prepare(args):
    config=signature(args)
    hold,train,tables=source_files(args)
    historical,old_codes=set(),set()
    overlap={}
    for split in SPLITS:
        old_cases,_=legacy(split)
        if any(sha(p)!=old_cases['inputs'][p.name] for p in tables):
            raise ValueError('Different pronunciation lexicon from 1.2')
        old_sentences={w for _,kind,_,_,w in old_cases['items'] if kind=='sentence'}
        historical.update(left+gold for _,_,left,_,gold in old_cases['items'])
        old_codes.update(code for _,kind,_,code,_ in old_cases['items'] if kind=='sentence')
        overlap[split]=len(contained(old_sentences,sorted(OLD_TRAIN.glob('*.train.txt'))))
    potential={s:{w for _,w in fragments(p) if 6<=len(w)<=16} for s,p in hold.items()}
    combined=set.union(*potential.values())
    shared=potential['test'] & potential['dev']
    excluded=contained(combined,train)
    similar=near_copies(combined,train)
    # Permit no daily item that can be read verbatim from a historical case
    # or from a longer utterance on the other side of the new split.
    previous=contained(combined,sorted([*OLD_TRAIN.glob('*.dev.txt'),*OLD_TRAIN.glob('*.test.txt')]))
    previous.update(w for w in combined if any(w in s for s in historical))
    forbidden=excluded | shared | previous | similar
    vocab,_=old.vocabulary(tables)
    samples={}
    for split in SPLITS:
        other='test' if split=='dev' else 'dev'
        cross=contained(potential[split], [hold[other]])
        cross.update(near_copies(potential[split], [hold[other]]))
        samples[split]=daily_items(hold[split],vocab,forbidden | cross,old_codes)
        old_codes.update(r[3] for r in samples[split])
    del vocab
    gc.collect()
    if config!=signature(args):
        raise ValueError('Source data changed during corpus preparation')
    sums={}
    for split,items in samples.items():
        path=args.bench / f'{split}.daily.json'
        old.frozen_json(path,{'items':items,'split':split})
        sums[split]=sha(path)
        print('daily',split,len(items),'lengths',dict(sorted(Counter(len(i[-1]) for i in items).items())),sums[split])
    audit={'legacy_sentence_substrings_in_train':overlap,'daily_pool':len(combined),
           'daily_pool_in_train':len(excluded),'daily_pool_cross_split':len(shared),
           'daily_pool_one_replace_train_only':len(similar-excluded),
           'daily_pool_in_legacy':len(previous)}
    print('Exclusion audit',audit)
    old.frozen_json(args.bench/'manifest.json',dict(config=config,digests=sums,audit=audit))


def cases(args):
    previous,reference=legacy(args.split)
    block=previous['items']
    hashes={'legacy':FROZEN[args.split]}
    if not args.legacy_only:
        manifest=read(args.bench/'manifest.json')
        path=args.bench/f'{args.split}.daily.json'
        if manifest['config']!=signature(args) or sha(path)!=manifest['digests'][args.split]:
            raise ValueError('Daily data changed. Re-freeze before evaluation.')
        hashes['daily']=sha(path)
        block=block+read(path)['items']
    return block,reference,hashes


def rank(d,neural,code,left,gold):
    start, cpu=perf_counter_ns(),process_time_ns()
    d.refresh(code,left[-32:],neural=neural,correction=False,refine=False)
    elapsed=(perf_counter_ns()-start)/1e6
    process=(process_time_ns()-cpu)/1e6
    for i,(word,_) in enumerate(d.items[:5]):
        if word==gold:
            actual,n=d.select(i)
            if actual==gold and n==len(code):
                return i+1,elapsed,process
    return 0,elapsed,process


def audit_key(kind,left,gold):
    # For homophone questions, compare the final six context characters
    # and the complete target. Repetition of the target word alone is normal.
    return left[-6:]+gold if kind=='word' else gold


def evaluate(d,items,overlap=()):
    totals=defaultdict(Counter)
    elapsed=defaultdict(list)
    for i,(domain,kind,left,code,gold) in enumerate(items):
        # Counterbalance each pair on the same input. Left and code are
        # identical, and no gold characters enter the decoder.
        results={}
        for mode in (MODES if i%2==0 else reversed(MODES)):
            result=rank(d,mode=='v13',code,left,gold)
            results[mode]=result[0]
            elapsed[kind,mode].append(result[1:])
        a,b=[results[m]==1 for m in MODES]
        metrics=dict(n=1,gain=int(b and not a),loss=int(a and not b))
        for mode,r in results.items():
            metrics[mode+'_top1']=int(r==1)
            metrics[mode+'_top5']=int(r>0)
        totals[kind+'/'+domain].update(metrics)
        if domain!='daily':
            totals[kind+'/all'].update(metrics)
            group = 'seen_fragment' if audit_key(kind,left,gold) in overlap else 'no_fragment'
            totals[kind+'/'+group].update(metrics)
        if kind=='word':
            label=('7–12','13–20','21–32')[old.bucket(kind,left,gold)[1]]
            totals['left/'+label].update(metrics)
        elif domain=='daily':
            label='6–9' if len(gold)<10 else '10–12' if len(gold)<=12 else '13–16'
            totals['daily/'+label].update(metrics)
    timing={}
    for (kind,mode),pairs in sorted(elapsed.items()):
        row={'n':len(pairs)}
        for clock,values in zip(('wall','cpu'),zip(*pairs)):
            row[clock+'_median_ms']=round(median(values),3)
            row[clock+'_p95_ms']=round(sorted(values)[(95*len(values)-1)//100],3)
        timing[kind+'/'+mode]=row
    return dict(sorted(totals.items())),timing


def check_reference(metrics,reference):
    for key,ref in reference.items():
        measured=metrics[key]
        for old_name,new_name in [('n','n'),('v12_long_top1','v12_top1'),('v12_long_top5','v12_top5')]:
            if ref[old_name]!=measured[new_name]:
                raise ValueError(f'1.2 baseline mismatch in {key} {new_name}: expected '
                                 f'{ref[old_name]}, got {measured[new_name]}')


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--split',choices=SPLITS,default='dev')
    cli.add_argument('--legacy-only',action='store_true')
    cli.add_argument('--prepare-only',action='store_true')
    cli.add_argument('--corpus',type=Path,default=ROOT/'build/split13')
    cli.add_argument('--bench',type=Path,default=ROOT/'build/bench13')
    cli.add_argument('--dictionary',type=Path,default=ROOT.parent/'MoyuIME/dictionary')
    args=cli.parse_args()
    if args.prepare_only:
        freeze_exclusions(args.bench)
        if args.legacy_only:
            for split in SPLITS:
                print(split,len(legacy(split)[0]['items']),FROZEN[split])
        else:
            prepare(args)
        return
    items,reference,hashes=cases(args)
    print(args.split,len(items),hashes,flush=True)
    queries={audit_key(kind,left,gold) for domain,kind,left,code,gold in items}
    # Keep historical overlap groups tied to the original 1.2 training data.
    # Training 1.3 excludes these 240 sentences before fitting the neural model.
    overlap=contained(queries, sorted(OLD_TRAIN.glob('*.train.txt')))
    if any(domain=='daily' and gold in overlap for domain,kind,left,code,gold in items):
        raise ValueError('Daily held-out sentence overlaps training')
    sys.path.insert(0,str(ROOT))
    import lexicon
    model=lexicon.Dictionary()
    if not model.neural or not model.ranker:
        model.close()
        raise RuntimeError("Cannot measure 1.3 without both models")
    d=None
    try:
        d=lexicon.Decoder(model)
        metrics,timing=evaluate(d,items,overlap=overlap)
        if not model.neural or not model.ranker:
            raise RuntimeError("A runtime fallback invalidated the comparison")
    finally:
        if d: d.close()
        model.close()
    check_reference(metrics,reference)
    tag='legacy.' if args.legacy_only else ''
    out=args.bench/f'{args.split}.{tag}metrics.json'
    old.frozen_json(out,dict(split=args.split,digests=hashes,metrics=metrics,timing=timing))
    print('Group  N   1.2 top1/top5   1.3 top1/top5  gain/loss')
    for key,row in metrics.items():
        print(key,row['n'], *(f"{row[m+'_top1']}/{row[m+'_top5']}" for m in MODES),row['gain'],row['loss'])
    print('Complete query timing (ms):',timing)


if __name__=='__main__':
    main()
