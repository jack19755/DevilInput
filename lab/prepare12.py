"""Simplify and deduplicate public records before training, with held-out splits first."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'lab'))
from tatoeba_eval import read_archive
from build_public import C, evaluation

HAN = re.compile('[一-鿿]+')
BLOCK = re.compile(r'@|://|www\.|\d{5}|claude\.(?:com|ai)\b',re.I)
SPLITS = ('test','dev','train')
DOMAINS = ('tatoeba','chat','tech','web')


def simplify():
    so = C.CDLL('libopencc.so.1.1')
    f = evaluation.lp.bind
    ptr, raw = C.c_void_p, C.c_char_p
    start = f(so, 'opencc_open', ptr, raw)
    convert = f(so, 'opencc_convert_utf8', ptr, ptr, raw, C.c_size_t)
    free = f(so, 'opencc_convert_utf8_free', None, ptr)
    close = f(so, 'opencc_close', C.c_int, ptr)
    ctx = start(b'/usr/share/opencc/t2s.json')
    if ctx in (None,ptr(-1).value):
        raise RuntimeError('OpenCC required to unify simplified/traditional')
    def convert_text(text):
        b = text.encode()
        v = convert(ctx,b,len(b))
        if not v:
            raise RuntimeError('Failed to simplify corpus')
        try:
            return C.string_at(v).decode()
        finally:
            free(v)
    return convert_text, lambda: close(ctx)


def extract_tatoeba(args, folder):
    raw = read_archive(args)
    splits = {name:[] for name in SPLITS}
    for line in raw:
        parts = line.split('\t')
        if len(parts)<3 or parts[1]!='cmn' or BLOCK.search(parts[2]):
            continue
        key = ''.join(HAN.findall(parts[2]))
        h = hashlib.sha256(key.encode()).digest()[0]
        split = 'test' if h < 64 else 'dev' if h < 83 else 'train'
        splits[split].append(parts[2])
    for k, lines in splits.items():
        (folder/f'tatoeba.{k}.txt').write_text('\n'.join(lines)+'\n')


def process(source, target):
    target.mkdir(parents=True,exist_ok=True)
    stats, seen, fragments = {}, set(), set()
    simplify_text, close = simplify()
    try:
        for split in SPLITS:
            held = set()
            for domain in DOMAINS:
                if domain == 'web' and split != 'train':
                    continue
                name = f'{domain}.{split}.txt'
                path = source/name
                counts = Counter()
                with path.open(encoding='utf8') as inp, (target/name).open('w',encoding='utf8') as out:
                    for row in inp:
                        counts['input']+=1
                        row = unicodedata.normalize('NFKC',row).strip()
                        if BLOCK.search(row):
                            continue
                        runs = [s for s in HAN.findall(simplify_text(row)) if len(s)>=2]
                        key = ''.join(runs)
                        if not key or key in seen:
                            continue
                        seen.add(key)
                        keep = []
                        for s in runs:
                            # Do not reuse an entire CJK utterance from another split.
                            if s in fragments:
                                continue
                            if split!='train':
                                held.add(s)
                            keep.append(s)
                        if not keep:
                            continue
                        counts['rows']+=1
                        counts['chars']+=sum(map(len,keep))
                        out.write(' '.join(keep)+'\n')
                counts['sha256'] = hashlib.sha256((target/name).read_bytes()).hexdigest()
                stats[name]=dict(counts)
                print(name,counts['rows'],counts['chars'],flush=True)
            fragments.update(held)
    finally:
        close()
    (target/'summary.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    group=p.add_mutually_exclusive_group()
    group.add_argument('--input',type=Path)
    group.add_argument('--fetch',action='store_true',help='explicitly fetch the pinned Tatoeba snapshot')
    p.add_argument('--extract-only',action='store_true')
    p.add_argument('--source',type=Path,default=ROOT/'build/corpus')
    p.add_argument('--target',type=Path,default=ROOT/'build/split')
    args=p.parse_args()
    args.allow_new_snapshot=False
    args.source.mkdir(parents=True,exist_ok=True)
    if args.fetch or args.input:
        extract_tatoeba(args,args.source)
    if not args.extract_only:
        process(args.source,args.target)
