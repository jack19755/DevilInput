#!/usr/bin/python3
"""Offline diagnostic: fixed handwritten cases, the local system model, no desktop I/O."""
import argparse
import csv
from ctypes import byref
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from lab import stock as lx

guess_with_prefix = lx.api('guess_sentence_with_prefix', lx.B, lx.P, lx.S)
predict = lx.api('guess_predicted_candidates', lx.B, lx.P, lx.S)


def words(instance, limit=5):
    n = lx.U()
    lx.count(instance, byref(n))
    output = []
    for num in range(n.value):
        ptr, s = lx.P(), lx.S()
        if lx.candidate(instance, num, byref(ptr)) and ptr and lx.value(
                instance, ptr, byref(s)) and s.value:
            word = s.value.decode()
            if word not in output:
                output.append(word)
            if len(output) >= limit:
                break
    return output


def decode(instance, letters, prefix=''):
    lx.reset(instance)
    if lx.parse(instance, letters.encode('ascii')) != len(letters):
        raise ValueError('Unparsed test code: ' + letters)
    if prefix:
        guess_with_prefix(instance, prefix.encode())
    else:
        lx.guess(instance)
    lx.candidates(instance, 0, lx.SORT)
    return words(instance)


def following(instance, prefix):
    lx.reset(instance)
    if not predict(instance, prefix.encode()):
        return []
    return words(instance)


def evaluate(instance, cases):
    rows = []
    for line in cases.read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        prefix, letters, expected = line.split('\t')
        if not prefix or not letters.isascii() or not letters.isalpha() or not expected:
            raise ValueError('Invalid test item')
        start = perf_counter_ns()
        plain = decode(instance, letters)
        middle = perf_counter_ns()
        ctx = decode(instance, letters, prefix)
        end = perf_counter_ns()
        rows.append((prefix, letters, expected, plain, ctx, middle - start, end - middle))
    return rows


def report(rows, totals):
    print('手写诊断题数', len(rows))
    for name, col in [('仅拼音', 3), ('前文和拼音', 4)]:
        correct = [sum(row[2] in row[col][:k] for row in rows) for k in (1, 3, 5)]
        print(name, 'Top1/3/5', correct)
        times = sorted(row[col + 2] / 1e6 for row in rows)
        print('整条查询耗时 ms，P50 / P95', round(median(times), 3),
              round(times[(len(times) * 95 - 1) // 100], 3))
    plus = minus = 0
    for left, code, gold, old, new, *_ in rows:
        before, after = old[0] if old else '∅', new[0] if new else '∅'
        if before == after:
            continue
        plus += int(after == gold)
        minus += int(before == gold)
        print(f'前文 {left} / {code}  目标 {gold}  {before} → {after}')
    print('首选改对', plus, '首选改错', minus)
    print('仅给前文时的原生联想')
    for prefix, suggestions in totals.items():
        print(prefix, '→', '、'.join(suggestions) or '无')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--cases', type=Path, default=HERE / 'cases.tsv')
    p.add_argument('--tsv', type=Path, help='Save candidate strings without timing information')
    args = p.parse_args()
    model = lx.Dictionary()
    instance = lx.allocate(model.context)
    if not instance:
        model.close()
        raise RuntimeError('libpinyin allocation failed')
    try:
        rows = evaluate(instance, args.cases)
        if not rows:
            raise ValueError('No input cases')
        results = {prefix: following(instance, prefix)
                   for prefix in ('会议', '明天', '用户', '修改', '无线', '请稍等', '代码', '我想')}
        report(rows, results)
        if args.tsv:
            with args.tsv.open('w', newline='', encoding='utf-8') as fp:
                writer = csv.writer(fp, delimiter='\t', lineterminator='\n')
                writer.writerow(['前文', '输入', '预期', '无上下文前五项', '带上下文前五项'])
                for left, code, gold, old, new, *_ in rows:
                    writer.writerow((left, code, gold, ' '.join(old), ' '.join(new)))
    finally:
        lx.release(instance)
        model.close()


if __name__ == '__main__':
    main()
