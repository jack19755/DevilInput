#!/usr/bin/python3
"""Small, deliberately constrained Mandarin homophone experiment.

Use --fetch for the pinned Tatoeba export (network, no cache) or supply a local
--input file. Prints counts only. Source and license: https://tatoeba.org/en/downloads
CC BY 2.0 FR, contributors to Tatoeba. No sentences are included in this project.
"""
import argparse
import bz2
from collections import Counter
from ctypes import byref
import hashlib
from pathlib import Path
import re
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab import stock as lp

URL = 'https://downloads.tatoeba.org/exports/per_language/cmn/cmn_sentences.tsv.bz2'
# Last-Modified: Sat, 26 Dec 2026 06:39:01 GMT. The public endpoint rotates.
SHA256 = 'dc296c9808dabaf2c5c6ed17d74a9fdf7331fb1a4b171fe555acbe720884a010'
GROUPS = {
    'shijian': '时间 事件 实践',
    'zhuyi': '注意 主意 主义',
    'huoche': '火车 货车',
    'jilu': '记录 纪录',
    'zhongzhi': '终止 中止 种植',
    'zhili': '治理 智力 致力',
    'gongshi': '公式 公示 共识',
    'youxiang': '邮箱 油箱 有向',
    'yijian': '一件 意见 一键',
}
LOOKUP = {w: code for code, words in GROUPS.items() for w in words.split()}
TARGET = re.compile('|'.join(LOOKUP))
PREFIX = re.compile('[一-鿿]{1,6}$')
guess_with_prefix = lp.api('guess_sentence_with_prefix', lp.B, lp.P, lp.S)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_archive(args):
    if args.fetch:
        opener = urllib.request.build_opener(NoRedirect())
        with opener.open(URL, timeout=25) as response:
            data = response.read(4_000_001)
    else:
        with args.input.open('rb') as src:
            data = src.read(4_000_001)
    if len(data) > 4_000_000:
        raise SystemExit('Archive exceeds the agreed sample size')
    digest = hashlib.sha256(data).hexdigest()
    print('archive SHA-256', digest)
    if digest != SHA256:
        if not args.allow_new_snapshot:
            raise SystemExit('Snapshot changed. Supply the pinned file or pass --allow-new-snapshot for a new experiment.')
        print('WARNING: new snapshot, not directly comparable with the report.')
    decoder = bz2.BZ2Decompressor()
    content = decoder.decompress(data, max_length=30_000_000)
    if not decoder.eof or decoder.unused_data:
        raise SystemExit('Oversized or invalid archive')
    return content.decode('utf-8').splitlines()


def split(rows):
    """Fixed holdout by Chinese character sequence, before counting contexts."""
    test, seen, train = [], set(), Counter()
    for row in rows:
        fields = row.split('\t')
        if len(fields) < 3 or fields[1] != 'cmn':
            continue
        s = fields[2]
        key = ''.join(re.findall('[一-鿿]', s))
        if key in seen:
            continue
        seen.add(key)
        held_out = hashlib.sha256(key.encode()).digest()[0] < 64
        for match in TARGET.finditer(s):
            word = match[0]
            code = LOOKUP[word]  # Oracle segmentation and pronunciation.
            left = PREFIX.search(s[:match.start()])
            if not left:
                continue
            hist = left[0]
            if held_out:
                test.append((code, hist, word))
            else:
                for n in range(1, min(3, len(hist)) + 1):
                    train[code, hist[-n:], word] += 1
    return train, test


def decode(instance, code, prefix=''):
    lp.reset(instance)
    lp.parse(instance, code.encode())
    if prefix:
        guess_with_prefix(instance, prefix.encode())
    else:
        lp.guess(instance)
    lp.candidates(instance, 0, lp.SORT)
    num = lp.U()
    lp.count(instance, byref(num))
    result = []
    for idx in range(min(20, num.value)):
        ptr, string = lp.P(), lp.S()
        if (lp.candidate(instance, idx, byref(ptr)) and ptr
                and lp.value(instance, ptr, byref(string)) and string.value):
            result.append(string.value.decode())
    if not result:
        raise RuntimeError('No candidate for an evaluation code')
    return result


def rerank(code, prefix, base, train):
    # Restricted to hand-listed words actually retrieved in the top 20.
    # No gold word is passed at inference. This is not a production ranker.
    allowed = [w for w in GROUPS[code].split() if w in base]
    for n in range(min(3, len(prefix)), 0, -1):
        counts = [(train[code, prefix[-n:], w], w) for w in allowed]
        if not counts:
            break
        hits, word = max(counts)
        if hits >= 3 and hits / sum(item[0] for item in counts) >= .75:
            return word
    return base[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument('--input', type=Path, help='local cmn_sentences.tsv.bz2')
    src.add_argument('--fetch', action='store_true', help='retrieve one public archive in memory')
    parser.add_argument('--allow-new-snapshot', action='store_true')
    args = parser.parse_args()
    rows = read_archive(args)
    train, test = split(rows)
    print('rows', len(rows), 'held-out occurrences', len(test))
    model = lp.Dictionary()
    instance = lp.allocate(model.context)
    if not instance:
        model.close()
        raise RuntimeError('Unable to allocate libpinyin test instance')
    scores = {code: Counter() for code in [*GROUPS, 'total']}
    try:
        for code, hist, word in test:
            a, b = decode(instance, code), decode(instance, code, hist)
            r = rerank(code, hist, a, train)
            for name in (code, 'total'):
                scores[name].update({
                    'n': 1, 'A1': word == a[0], 'B1': word == b[0], 'C1': word == r,
                    'A5': word in a[:5], 'B5': word in b[:5],
                    'B_gain': a[0] != word and b[0] == word,
                    'B_loss': a[0] == word and b[0] != word,
                    'C_gain': a[0] != word and r == word,
                    'C_loss': a[0] == word and r != word,
                })
    finally:
        lp.release(instance)
        model.close()
    for key, values in scores.items():
        print(key, dict(values))


if __name__ == '__main__':
    main()
