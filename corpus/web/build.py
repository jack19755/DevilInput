#!/usr/bin/python3
"""Build a deterministic training-only Chinese messaging vocabulary."""
import argparse
from collections import defaultdict
import hashlib
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
SYSTEM = Path('/usr/share/ibus-libpinyin/network.txt')
SEED_HASH = '34f52f1034db1550a2c9444218bcb3893ed75a97bbfa727808241655c4cec98f'
HAN = re.compile(r'[一-鿿]+')
PINYIN = re.compile('[a-z]+')
ALIAS = {'谁': {'shui', 'shei'}, '呀': {'ya'}}


def validate_legacy(terms, base):
    sounds = defaultdict(set)
    for row in base.read_text(encoding='utf8').split('\n...\n', 1)[1].splitlines():
        if row.strip() and not row.startswith('#'):
            ch, py, _ = row.split('\t')
            sounds[ch].add(py)
    bad = [(w, ch, py, sorted(sounds[ch])) for w, p in terms.items()
           for ch, py in zip(w, p.split()) if py not in sounds[ch] | ALIAS.get(ch, set())]
    if bad:
        raise ValueError(bad)


def load():
    terms, phrases = {}, []
    for lineno, line in enumerate((HERE/'phrases.txt').read_text(encoding='utf8').splitlines(), 1):
        if not line.strip() or line.startswith('#'):
            continue
        head, *examples = line.strip().split('|')
        word, *reading = head.lower().replace('ü', 'v').split()
        if (word in terms or not HAN.fullmatch(word) or len(word) != len(reading)
                or not all(PINYIN.fullmatch(py) for py in reading)):
            raise ValueError((lineno, head))
        if len(examples) < 2 or any(word not in s or not HAN.fullmatch(s) for s in examples):
            raise ValueError((lineno, examples))
        terms[word] = ' '.join(reading)
        phrases.extend(examples)
    if len(set(phrases)) != len(phrases):
        raise ValueError('Duplicate utterance')
    return terms, phrases


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, default=HERE.parents[1]/'build/corpus')
    p.add_argument('--check-characters', type=Path, help='Optional Rime 8105.dict.yaml')
    args = p.parse_args()
    terms, phrases = load()
    if args.check_characters:
        validate_legacy(terms, args.check_characters)
    if SYSTEM.is_file() and hashlib.sha256(SYSTEM.read_bytes()).hexdigest() == SEED_HASH:
        seed = {}
        for line in SYSTEM.read_text(encoding='utf8').splitlines():
            if line and not line.startswith('#'):
                word, py, _ = line.split()
                seed[word] = py.replace("'", ' ')
        overlap = seed.keys() & terms.keys()
        print('system seed matches', len(overlap))
        if any(terms[w] != seed[w] for w in overlap):
            raise ValueError('System seed reading disagreement')
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out/'web.terms.tsv').write_text(''.join(f'{w}\t{terms[w]}\t100\n' for w in sorted(terms)), encoding='utf8')
    (args.out/'web.train.txt').write_text(''.join(s+'\n' for s in phrases), encoding='utf8')
    print(f'{len(terms)} terms, {len(phrases)} sentences, {sum(map(len, phrases))} characters')


if __name__ == '__main__':
    main()
