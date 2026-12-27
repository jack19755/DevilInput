#!/usr/bin/python3
"""Reproducible held-out diagnostics, selected without access to the ranking model.

Run --prepare-only to freeze the items. The default run reuses the exact items
for all engines and reports counts, not sentences. Do not distribute build/bench.
Uses oracle untoned full pinyin and inferred word boundaries. For the long-prefix
task the last 7–32 characters simulate correct continuous previous commits.
The sentence task uses complete uninterrupted 6–12 character CJK runs, not a
sliding window. Neither task covers real typing errors, latency or user habits.
"""
import argparse
from collections import Counter, defaultdict
import gc
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
DOMAINS = ('chat', 'tech', 'tatoeba')
WORD_LIMIT, SENTENCE_LIMIT = 120, 40
RECIPE = 'oracle-han-12-v2'
HAN = re.compile(r'[一-鿿]+')
PY = re.compile(r'[a-z]+(?: [a-z]+)*')
MODES = ('v11', 'v12_six', 'v12_long')


def digest(text):
    return sha256(text.encode()).hexdigest()


def frozen_json(path, value):
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf8', delete=False) as tmp:
        json.dump(value, tmp, ensure_ascii=False, sort_keys=True, indent=2)
        tmp.write('\n')
    os.replace(tmp.name, path)


def vocabulary(tables):
    # Reject any form with multiple dictionary pronunciations. Include such
    # forms as segment boundaries, but never assign them a guessed spelling.
    vocab = {}
    for table in tables:
        with table.open(encoding='utf-8-sig') as src:
            for line in src:
                if line.strip() == '...':
                    break
            for line in src:
                if line.startswith('#'):
                    continue
                entry = line.rstrip('\n').split('\t')
                if len(entry) != 3:
                    continue
                word, py, weight = entry
                if (len(word) > 4 or not HAN.fullmatch(word) or not weight.isdecimal()
                        or not PY.fullmatch(py) or len(word) != py.count(' ') + 1):
                    continue
                # A fixed per-token penalty favors longer dictionary words.
                cost = 130 - int(10 * math.log10(1 + int(weight)))
                old = vocab.get(word)
                if old:
                    py = py if py == old[0] else ''
                    cost = min(cost, old[1])
                vocab[word] = py, cost
    alternatives = Counter(py for word, (py, _) in vocab.items()
                           if py and len(word) in (2, 3))
    ambiguous = {py for py, n in alternatives.items() if n >= 2}
    if not ambiguous:
        raise ValueError('Rime word table missing or empty')
    return vocab, ambiguous


def segment(run, vocab):
    n = len(run)
    scores = [0] * (n+1)
    following = [0] * n
    for i in range(n-1, -1, -1):
        scores[i], following[i] = scores[i+1] + 200, i+1
        for j in range(i+1, min(n, i+4)+1):
            entry = vocab.get(run[i:j])
            if entry and scores[j] + entry[1] < scores[i]:
                scores[i], following[i] = scores[j] + entry[1], j
    tokens = []
    i = 0
    while i < n:
        j = following[i]
        word = run[i:j]
        tokens.append((i, word, vocab.get(word, ('', 0))[0]))
        i = j
    return tokens


def bucket(kind, left, gold):
    if kind == 'sentence':
        return (len(gold),)
    return len(gold), 0 if len(left) <= 12 else 1 if len(left) <= 20 else 2


def sample(path, domain, vocab, ambiguous, split, used_keys):
    # Priorities depend only on the recipe and the input, never on output ranks.
    pools = defaultdict(list)
    for row_num, row in enumerate(path.read_text(encoding='utf8').splitlines()):
        for run in row.split():
            if not HAN.fullmatch(run) or len(run) < 6:
                continue
            tokens = segment(run, vocab)
            if (len(run) <= 12 and len(tokens) >= 3 and all(t[2] for t in tokens)
                    and any(len(t[1]) > 1 for t in tokens)):
                code = ''.join(t[2].replace(' ', '') for t in tokens)
                pools['sentence', bucket('sentence','',run)].append(
                    (digest(RECIPE + '/sentence/' + run), row_num, '', code, run))
            for i, word, py in tokens:
                if i < 7 or py not in ambiguous:
                    continue
                left = run[max(i-32, 0):i]
                if word in left:
                    continue
                # Even different utterances may contain the same local phrase.
                # Make identical short-context targets disjoint across splits.
                tie = digest(RECIPE + '/fold/' + left[-6:] + '/' + word)
                if (int(tie[:2], 16) < 128) != (split == 'dev'):
                    continue
                key = digest(RECIPE + '/word/' + left + '/' + word)
                pools['word', bucket('word',left,word)].append(
                    (key, row_num, left, py.replace(' ', ''), word))
    picks = []
    for kind, limit in [('word',WORD_LIMIT), ('sentence',SENTENCE_LIMIT)]:
        queues = [sorted(pools[k], reverse=True) for k in sorted(pools) if k[0] == kind]
        used_rows, codes, words = set(), Counter(), Counter()
        while len(used_rows) < limit and any(queues):
            for q in queues:
                while q and len(used_rows) < limit:
                    _, row_num, left, code, gold = q.pop()
                    signature = (left[-6:], code, gold)
                    if signature in used_keys:
                        continue
                    if row_num in used_rows or codes[code] >= 3 or words[gold] >= (2 if left else 1):
                        continue
                    used_keys.add(signature)
                    used_rows.add(row_num)
                    codes[code] += 1
                    words[gold] += 1
                    picks.append([domain, kind, left, code, gold])
                    break
        if not used_rows:
            raise ValueError(f'No eligible {kind} examples for {domain}')
    return picks


def load_cases(args):
    tables = [args.dictionary / f'{k}.dict.yaml' for k in ('8105', 'base')]
    parts = [args.corpus / f'{d}.{args.split}.txt' for d in DOMAINS]
    expected = dict(recipe=RECIPE, split=args.split,
                    inputs={p.name:sha256(p.read_bytes()).hexdigest() for p in tables + parts})
    path = args.bench / f'{args.split}.cases.json'
    if not path.exists() or args.prepare_only:
        vocab, ambiguous = vocabulary(tables)
        items, used_keys = [], set()
        for d, p in zip(DOMAINS, parts):
            items.extend(sample(p, d, vocab, ambiguous, args.split, used_keys))
        del vocab, ambiguous
        gc.collect()
        frozen_json(path, dict(expected, items=items))
    content = json.loads(path.read_text(encoding='utf8'))
    items = content.pop('items')
    if content != expected:
        raise ValueError('Inputs changed since sample creation. Rebuild with --prepare-only.')
    groups = Counter((d,k) for d,k,*_ in items)
    print('样本', dict(groups), 'SHA-256', sha256(path.read_bytes()).hexdigest(), flush=True)
    print('同音题前文长度分布', dict(Counter(('7–12','13–20','21–32')[bucket(k,left,gold)[1]]
              for _,k,left,_,gold in items if k=='word')), flush=True)
    return items, sha256(path.read_bytes()).hexdigest()


def rank(decoder, mode, code, left, gold):
    if mode == 'v11':
        decoder.refresh(code, left[-6:], enhanced=False)
    else:
        decoder.refresh(code, left[-6:] if mode == 'v12_six' else left[-32:], neural=False, correction=False)
    for i, (item, _) in enumerate(decoder.items[:5]):
        if item == gold:
            # Partial-selection entries are not full matches.
            actual, consumed = decoder.select(i)
            if actual == gold and consumed == len(code):
                return i + 1
    return 0


def evaluate(decoder, items):
    counts = defaultdict(Counter)
    for i, (domain, kind, left, code, gold) in enumerate(items):
        # Rotate execution order to avoid a systematic warm-cache advantage.
        order = MODES[i%3:] + MODES[:i%3]
        result = {mode: rank(decoder,mode,code,left,gold) for mode in order}
        a, b, c = [result[mode] == 1 for mode in MODES]
        row = {'n':1, 'gain':int(c and not a), 'loss':int(a and not c),
               'long_gain':int(c and not b), 'long_loss':int(b and not c)}
        for mode, r in result.items():
            row[mode+'_top1'] = int(r == 1)
            row[mode+'_top5'] = int(r != 0)
        counts[kind + '/' + domain].update(row)
        counts[kind + '/all'].update(row)
        if kind == 'word':
            label = ('7–12','13–20','21–32')[bucket(kind,left,gold)[1]]
            counts['left/' + label].update(row)
    return {group:dict(c) for group,c in sorted(counts.items())}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--split', choices=('dev','test'), default='dev')
    p.add_argument('--dictionary', type=Path, default=ROOT.parent/'MoyuIME/dictionary')
    p.add_argument('--corpus', type=Path, default=ROOT / 'build/split')
    p.add_argument('--bench', type=Path, default=ROOT / 'build/bench')
    p.add_argument('--prepare-only', action='store_true')
    args = p.parse_args()
    items, digest_ = load_cases(args)
    if args.prepare_only:
        return
    sys.path.insert(0, str(ROOT))
    import lexicon
    model = lexicon.Dictionary()
    decoder = None
    start = time.monotonic()
    try:
        decoder = lexicon.Decoder(model)
        metrics = evaluate(decoder, items)
    finally:
        if decoder:
            decoder.close()
        model.close()
    print('命中次数 / N（首选、前五）    1.1    1.2-六字    1.2-长前文     相对1.1改对、改错     仅延长前文改对、改错')
    for k, row in metrics.items():
        hits = '   '.join(f"{row[mode+'_top1']},{row[mode+'_top5']}" for mode in MODES)
        print(k, row['n'], '  ', hits, '  ', row['gain'], row['loss'], '  ', row['long_gain'],row['long_loss'])
    print('测评秒数', round(time.monotonic()-start,2))
    frozen_json(args.bench / f'{args.split}.metrics.json',
                {'split':args.split, 'cases_sha256':digest_, 'metrics':metrics})


if __name__ == '__main__':
    main()
