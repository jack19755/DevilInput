#!/usr/bin/python3
"""Train the offline, pruned character and word-context model. Uses train splits only."""
import argparse
from collections import Counter, defaultdict
import gc
from hashlib import sha256
import json
from math import log
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT/'corpus/local'
CJK = re.compile('[一-鿿]{2,8}')
DOMAINS = ('chat','tech','tatoeba','web')
VERSION = 12
START = monotonic()


def logit(*args):
    print(round(monotonic()-START,1), *args, flush=True)


def dump(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'))


def tsv(path):
    with path.open(encoding='utf8') as fh:
        for line in fh:
            if line.strip() and not line.startswith('#'):
                yield line.rstrip('\n').split('\t')


def pruned(counter, threshold, maximum):
    return {k:v for k,v in counter.most_common(maximum) if v >= threshold}


def fit_chars(db, phrases):
    # For each order, collect candidate next characters. The denominator
    # keeps all observations including pruned continuations.
    unigram = Counter(ch for s in phrases for ch in s)
    db.execute('INSERT INTO lm VALUES (?,?)',('',dump([sum(unigram.values()),unigram])))
    for n in range(1,5):
        counts=Counter(s[i:i+n+1] for s in phrases for i in range(len(s)-n))
        support=Counter()
        rows=defaultdict(dict)
        for seq,freq in counts.items():
            support[seq[:-1]]+=freq
            if freq >= 3:
                rows[seq[:-1]][seq[-1]]=freq
        del counts
        def records():
            for ctx,vals in rows.items():
                keep = dict(sorted(vals.items(),key=lambda kv:-kv[1])[:50])
                yield ctx, dump([support[ctx],keep])
        db.executemany('INSERT INTO lm VALUES (?,?)', records())
        logit('order',n+1,'contexts',len(rows))
        del rows,support
        gc.collect()


def annotated(base, inputs):
    # A surface may have multiple legal pronunciations. Counts belong to
    # the surface and are not summed across homophones.
    reads = {}
    def add(word, py):
        if CJK.fullmatch(word) and len(word)==len(py.split()) and re.fullmatch('[a-z ]+',py):
            if word in reads and py not in reads[word].split('|'):
                reads[word]+='|'+py
            elif word not in reads:
                reads[word]=py
    for parts in tsv(base):
        if len(parts)==3:
            add(*parts[:2])
    tech={w:int(df) for w,df in tsv(inputs/'tech.terms.tsv') if w in reads}
    special={}
    for path in (LOCAL/'terms.tsv',inputs/'web.terms.tsv'):
        for w,py,_ in tsv(path):
            add(w,py)
            special[w]=py
    topics={}
    for w,py,cues in tsv(LOCAL/'topics.tsv'):
        add(w,py)
        topics[w]=list(dict.fromkeys(cues.split()))
    return reads,tech,special,topics


def fit_words(db, phrases, args):
    reads,tech,special,topics=annotated(args.base,args.inputs)
    logit('seed',len(reads),'IT overlap',len(tech),'custom',len(special))
    # Store bounded samples of positions, not a quadratic map of all word pairs.
    by_word=defaultdict(list)
    counts=Counter()
    pairs=Counter()
    for s in phrases:
        for i in range(len(s)-1):
            pairs[s[i:i+2]]+=1
            for j in range(i+2,min(i+8,len(s))+1):
                w=s[i:j]
                if w in reads:
                    counts[w]+=1
                    if counts[w]<=3500:
                        by_word[w].append((s,i))
    chosen={w for w,n in counts.items() if n>=3} | set(special) | set(topics)
    # A DF is a terminology prior only, not a count of IME selections.
    chosen.update(w for w,df in tech.items() if df>=500 and len(w)>=3)
    main={w:reads[w] for w in chosen if w in reads}
    del reads
    gc.collect()
    logit('observed spans',len(counts),'retained',len(main))
    total=sum(pairs.values())
    pack=defaultdict(list)
    stats=Counter(surfaces=len(main),it_overlap=len(tech))
    for w,read in sorted(main.items()):
        left,right,far=Counter(),Counter(),Counter()
        observations=by_word.get(w,())
        for s,i in observations:
            for k in range(1,min(i,5)+1):
                left[s[i-k:i]]+=1
            j=i+len(w)
            for k in range(1,min(len(s)-j,3)+1):
                right[s[j:j+k]]+=1
            # Skip bigrams separated by at least two characters; count
            # at most once per occurrence, irrespective of repetition.
            if i>=4:
                far.update({s[k:k+2] for k in range(max(0,i-32),i-3)})
        # Keep distinctive cues, discounting words common everywhere.
        rel=[]
        for cue, n in far.items():
            if n < 3:
                continue
            ratio=(n / (len(observations)+10)) / ((pairs[cue]+4)*24/total)
            if ratio >= 3:
                rel.append((round(min(3,log(ratio))*n/(n+5),2),cue))
        distant={cue:val for val,cue in sorted(rel,reverse=True)[:32]}
        l = pruned(left,2,64)
        r = pruned(right,2,32)
        stats.update(local=len(l),future=len(r),distant=len(distant))
        for py in read.split('|'):
            role=3 if special.get(w)==py else 1 if w in tech else 0
            code=py.replace(' ','')
            pack[code].append([w,py,counts[w],role,l,r,distant,topics.get(w,[])])
            stats['readings']+=1
            stats['it' if role==1 else 'custom' if role==3 else 'general']+=1
    db.executemany('INSERT INTO words VALUES (?,?)',
                   ((code,dump(data)) for code,data in sorted(pack.items())))
    logit('vocabulary',dict(stats))
    return dict(stats, codes=len(pack),homophones=sum(len(a)>1 for a in pack.values()))


def fit(args):
    provenance = json.loads((args.split/'summary.json').read_text())
    files=[args.split/(domain+'.train.txt') for domain in DOMAINS]
    for path in files:
        if sha256(path.read_bytes()).hexdigest()!=provenance[path.name]['sha256']:
            raise ValueError('Split has changed: '+path.name)
    phrases=[piece for path in files for line in path.open(encoding='utf8') for piece in line.split()]
    logit('CJK spans',len(phrases),'characters',sum(map(len,phrases)))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
        result=Path(tmp)/'model.db'
        db=sqlite3.connect(result)
        db.executescript('''
            PRAGMA journal_mode=OFF;
            PRAGMA synchronous=OFF;
            CREATE TABLE lm (prefix TEXT PRIMARY KEY, payload TEXT NOT NULL) WITHOUT ROWID;
            CREATE TABLE words (code TEXT PRIMARY KEY, payload TEXT NOT NULL) WITHOUT ROWID;
            CREATE TABLE metadata (id TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
        ''')
        db.execute('PRAGMA user_version='+str(VERSION))
        try:
            fit_chars(db,phrases)
            summary=fit_words(db,phrases,args)
            summary['char_contexts']=db.execute('select count(*)-1 from lm').fetchone()[0]
            summary['splits']=provenance
            summary['seeds']={path.name:sha256(path.read_bytes()).hexdigest()
                  for path in (args.base,LOCAL/'terms.tsv',LOCAL/'topics.tsv',args.inputs/'web.terms.tsv',args.inputs/'tech.terms.tsv')}
            db.execute('insert into metadata values (?,?)',('summary',dump(summary)))
            db.commit()
            db.execute('VACUUM')
            if db.execute('pragma integrity_check').fetchone()[0]!='ok':
                raise ValueError('Database failed integrity check')
        finally:
            db.close()
        result.replace(args.output)
    logit('bytes',args.output.stat().st_size)
    args.output.with_suffix('.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--base',type=Path,default=ROOT.parent/'MoyuIME/dictionary/base.dict.yaml')
    p.add_argument('--inputs',type=Path,default=ROOT/'build/corpus')
    p.add_argument('--split',type=Path,default=ROOT/'build/split')
    p.add_argument('--output',type=Path,default=ROOT/'language.sqlite')
    fit(p.parse_args())
