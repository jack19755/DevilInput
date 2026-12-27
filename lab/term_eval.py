#!/usr/bin/python3
"""Paired offline checks for technical terms and misleading full-pinyin matches.

These deliberately use the packaged vocabulary. They measure integration and
overcorrection, not generalization to previously unseen technical terms.
Run /usr/bin/python3 -IB lab/term_eval.py from the project root.
"""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'lab')]
from eval12 import frozen_json

OUT = ROOT / 'build/bench15/term.metrics.json'
RECIPE = 'technical-terms-v1'
# Each frame and its term are typed in one uninterrupted composition.
FRAMES = (
    ('standalone', '{}', '{}'),
    ('woxiangliaojie', 'wo xiang liao jie {}', '我想了解{}'),
    ('qingjiancha', 'qing jian cha {}', '请检查{}'),
    ('zenmeyong', '{} zen me yong', '{}怎么用'),
)

# Pinyin with manually checked boundaries, complete reference, intended
# substring and a confusable alternative. Do not pass any labels to the IME.
BOUNDARIES = (
    ('wo dui ben di bu shu', '我对本地不熟', '本地不熟', '本地部署'),
    ('ta gang lai dui ben di bu shu', '他刚来对本地不熟', '本地不熟', '本地部署'),
    ('qing shu ru fa piao hao ma', '请输入发票号码', '输入发票', '输入法'),
    ('qing shu ru fa jian ren di zhi', '请输入发件人地址', '输入发件人', '输入法'),
    ('qing shu ru fa che shi jian', '请输入发车时间', '输入发车', '输入法'),
    ('gai bian shu ru fang shi', '改变输入方式', '输入方式', '输入法'),
    ('qing xuan ze shu ru fang fa', '请选择输入方法', '输入方法', '输入法'),
    ('qi wen fen bu shi fen jun yun', '气温分布十分均匀', '分布十分', '分布式'),
    ('ren kou fen bu shi yi tu', '人口分布示意图', '分布示意图', '分布式'),
    ('ta wei fu wu yuan dian zan', '他为服务员点赞', '为服务员', '微服务'),
    ('zhe shi ci pin', '这是次品', '次品', '词频'),
    ('zhe ci pin chang le hen duo mei shi', '这次品尝了很多美食', '这次品尝', '词频'),
)
HOMOPHONES = (
    ('tai feng ji jiang deng lu', '台风即将登陆', '登陆', '登录'),
    ('qing jian cha qi che you xiang', '请检查汽车油箱', '油箱', '邮箱'),
    ('qing que ren hui yi shi jian', '请确认会议时间', '时间', '事件'),
    ('wo men kai che jin cheng', '我们开车进城', '进城', '进程'),
    ('jia xiang de xian cheng', '家乡的县城', '县城', '线程'),
    ('bu yao zhao jie kou', '不要找借口', '借口', '接口'),
    ('wo men bi ci bu shu', '我们彼此不熟', '不熟', '部署'),
    ('zhe shi yi ge hao zhu yi', '这是一个好主意', '主意', '注意'),
    ('tong nian de hui yi', '童年的回忆', '回忆', '会议'),
    ('hai zi de shi li', '孩子的视力', '视力', '实例'),
    ('qian tu wu xian', '前途无限', '无限', '无线'),
    ('yi jian yi fu', '一件衣服', '一件', '一键'),
)


def cases(data):
    terms = [(w, py) for w, py, cues in data['terms'] if not cues]
    if len(terms) != 42 or len({w for w, _ in terms}) != 42:
        raise ValueError('Unexpected technical vocabulary, version the benchmark first')
    for frame, code, text in FRAMES:
        for word, py in terms:
            yield 'terms', frame, code.format(py), text.format(word), word, ''
    for group, samples in (('boundaries', BOUNDARIES), ('homophones', HOMOPHONES)):
        for row in samples:
            yield 'controls', group, *row


def validate(rows):
    vocab = dict(json.loads((ROOT / 'syllables.json').read_bytes()))
    seen = set()
    for _, _, py, gold, wanted, avoid in rows:
        pieces = py.split()
        raw = ''.join(pieces)
        if (raw in seen or len(pieces) != len(gold) or wanted not in gold or
                (avoid and avoid in gold) or
                not all(ch in vocab.get(s, '') for ch, s in zip(gold, pieces))):
            raise ValueError(f'Invalid benchmark example: {py} {gold}')
        seen.add(raw)


def query(decoder, raw, gold, wanted, avoid, enabled):
    decoder.refresh(raw, refine=enabled,disambiguate=False)
    page = tuple(word for word, _ in decoder.items[:5])
    # Choosing a native partial candidate can mutate the decoding instance.
    # Refresh for each additional test before checking consumption.
    hits = {}
    for i, word in enumerate(page):
        if i and wanted not in word and not (avoid and avoid in word):
            continue
        if i:
            decoder.refresh(raw, refine=enabled,disambiguate=False)
            if page != tuple(w for w, _ in decoder.items[:5]):
                raise RuntimeError('Unstable candidate order')
        if decoder.select(i) != (word, len(raw)):
            continue
        if i == 0:
            hits['consumed'] = 1
        if wanted in word and not (avoid and avoid in word):
            hits.setdefault('target', i+1)
        if word == gold:
            hits.setdefault('exact', i+1)
        if avoid and avoid in word:
            hits.setdefault('confusion', i+1)
    return hits, page


def measure(decoder, rows):
    groups = defaultdict(Counter)
    for i, (kind, name, py, gold, wanted, avoid) in enumerate(rows):
        raw = ''.join(py.split())
        off, on = False, True
        pair = {mode: query(decoder, raw, gold, wanted, avoid, mode)
                for mode in ((off, on) if i % 2 == 0 else (on, off))}
        (a, before), (b, after) = pair[off], pair[on]
        sums = dict(n=1, changed1=int(before[:1] != after[:1]),
                    changed5=int(before != after),
                    off_consumed=int('consumed' in a), on_consumed=int('consumed' in b))
        for metric in ('target', 'exact', 'confusion'):
            if metric == 'confusion' and not avoid:
                continue
            for limit in (1, 5):
                x = a.get(metric, 6) <= limit
                y = b.get(metric, 6) <= limit
                key = metric + str(limit)
                sums['off_'+key] = int(x)
                sums['on_'+key] = int(y)
                sums['added_'+key] = int(y and not x)
                sums['removed_'+key] = int(x and not y)
        for label in (kind+'/all', kind+'/'+name):
            groups[label].update(sums)
    return {label: dict(values) for label, values in sorted(groups.items())}


def main():
    import lexicon
    rows = list(cases(json.loads((ROOT / 'noisy.json').read_bytes())))
    validate(rows)
    digest = sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()
    model = lexicon.Dictionary()
    decoder = None
    try:
        decoder = lexicon.Decoder(model)
        metrics = measure(decoder, rows)
        if not all((model.ranker, model.neural, model.speller, model.robust, model.phrases)):
            raise RuntimeError('Model unavailable or fallback during evaluation')
    finally:
        if decoder:
            decoder.close()
        model.close()
    frozen_json(OUT, dict(recipe=RECIPE, inputs_sha256=digest, metrics=metrics,
                          counts={'target': 'Contains intended substring and no confusable form',
                                  'exact': 'Matches the entire reference',
                                  'consumed': 'First candidate consumes the complete input',
                                  'confusion': 'Contains the confusable form (lower is better)',
                                  'rank': '1 or top 5, full consumption required'}))
    print('Group N   target@1/5 off->on    exact@1/5 off->on    consumed@1 off->on')
    for label, r in metrics.items():
        print(label, r['n'], *(f"{r['off_'+m+'1']}/{r['off_'+m+'5']} -> "
                              f"{r['on_'+m+'1']}/{r['on_'+m+'5']}"
                              for m in ('target', 'exact')),
              r['off_consumed'], '->', r['on_consumed'])
    print(OUT)


if __name__ == '__main__':
    main()
