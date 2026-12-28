#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check native candidate order and float32 score bits against a 2.0 snapshot.

Run python3 -IB lab/compare_neural.py --base build/perf21/baseline --new ./hunshi_neural.so
Both trusted local libraries read the same baseline weights. Only synthetic
inputs are used. No desktop, live IME or network access is required.
"""
import argparse
from contextlib import ExitStack
import ctypes as C
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import random
from string import ascii_lowercase
from time import process_time_ns

ROOT = Path(__file__).resolve().parents[1]
LIB = 'hunshi_neural.so'
TOKEN, FLOAT = C.c_uint16, C.c_float
IDS, SCORES = C.POINTER(TOKEN), C.POINTER(FLOAT)
HANDLE, PATH, INT = C.c_void_p, C.c_char_p, C.c_int
MAXLEN = 32

# Keep the original prefix order and random draw sequence reproducible.
TYPING = """
nimingtainyoukognma nihaimieshiuma zhnegliyixai xiabnayiqichifnba
nimingtnyoukongma pinyinsrf nimingtianykma qingjcyixiadaima
xbyiqichifanba xbyiqichifnba qingbwozhengliyixa yxiang shjain
nizaiduozhaoyixierichangyongyudeyangben nikankanwoshibushidacuozile
qingbangwogaiyixiazheduandaima xianquchifanbaxiawuzailiao
"""


def load(stack, library, base, sizes, digest):
    lib = C.CDLL(str(library))

    def bind(name, result, *types):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, types
        return fn

    def open_model(name, types, *args):
        handle = bind(name + '_open', HANDLE, *types)(*args)
        if not handle:
            raise RuntimeError(f'{library}: {name}_open failed with models in {base}')
        stack.callback(bind(name + '_close', None, HANDLE), handle)
        return handle

    def file(name):
        return os.fsencode(base / name)

    pair = open_model('hs', (PATH, PATH, INT, IDS), file('forward.nn'),
                      file('reverse.nn'), len(sizes), sizes)
    context = open_model('context', (PATH, INT, IDS), file('context.nn'), len(sizes), sizes)
    spell = open_model('spell', (PATH, PATH), file('spelling.bin'), digest)
    noisy = open_model('noisy', (PATH, PATH, HANDLE), file('noisy_fwd.nn'),
                       file('noisy_rev.nn'), spell)
    return {
        'hs_decode': partial(bind('hs_decode', INT, HANDLE, IDS, INT, IDS, INT,
                                  IDS, INT, IDS, SCORES), pair),
        'context_search': partial(bind('context_search', INT, HANDLE, IDS, IDS, INT,
                                       IDS, INT, INT, IDS, SCORES), context),
        'noisy_search': partial(bind('noisy_search', INT, HANDLE, HANDLE, PATH,
                                     IDS, IDS, SCORES), noisy, spell),
    }


def cases(syllables, count, seed):
    rng = random.Random(seed)
    prefixes = [s[:n] for s in TYPING.split() for n in range(4, len(s) + 1)]
    # Token zero marks missing history. Each syllable owns a contiguous range.
    starts, vocab = [0], 1
    for _, chars in syllables:
        starts.append(vocab)
        vocab += len(chars)
    shi = next(i for i, (py, _) in enumerate(syllables, 1) if py == 'shi')
    for i in range(count):
        # hs_decode, context_search and noisy_search read 5, 10 and 8 slots.
        history = (TOKEN * 10)(*(rng.randrange(vocab) if i % 3 else 0 for _ in range(10)))
        n, k = 2 + i % (MAXLEN - 1), 1 + i % 5
        py = [rng.randint(1, len(syllables)) for _ in range(n)]
        if i % 8 == 0:
            py = [shi] * n
        sounds = (TOKEN * n)(*py)
        seeds = (TOKEN * (n * k))(*(starts[p] + rng.randrange(len(syllables[p-1][1]))
                                    for p in py * k))
        raw = prefixes[i % len(prefixes)] if i % 2 else ''.join(
            rng.choices(ascii_lowercase, k=rng.randint(4, 64)))
        # Native ABI: function, arguments, row capacity, ID stride, score stride.
        yield (
            ('hs_decode', (history, n, sounds, k, seeds, 19), 19, n, 2),
            ('context_search', (history, sounds, n, seeds, k, 16), 16, n, 2),
            ('noisy_search', (raw.encode('ascii'), history), 32, MAXLEN, 6),
        )


def compare(engines, samples):
    stats = {name: dict(calls=0, rows=0, base_ns=0, new_ns=0) for name in engines['base']}
    for i, sample in enumerate(samples):
        for name, args, capacity, width, fields in sample:
            results = {}
            counter = stats[name]
            # Alternate order to reduce systematic warm-cache bias.
            for side in (('base', 'new') if i % 2 else ('new', 'base')):
                ids = (TOKEN * (capacity * width))()
                scores = (FLOAT * (capacity * fields))()
                fn = engines[side][name]
                start = process_time_ns()
                rows = fn(*args, ids, scores)
                counter[side + '_ns'] += process_time_ns() - start
                if not 0 <= rows <= capacity or (rows == 0 and name != 'noisy_search'):
                    raise RuntimeError(f'{side} {name} case {i}: invalid row count {rows}')
                results[side] = (rows, bytes(ids)[:rows * width * C.sizeof(TOKEN)],
                                 bytes(scores)[:rows * fields * C.sizeof(FLOAT)])
            base, new = results['base'], results['new']
            if base[0] != new[0]:
                raise ValueError(f'{name} case {i}: rows {base[0]} != {new[0]}')
            # Compare bytes directly, including signed zero and last-bit changes.
            for label, a, b, stride in (
                ('id', base[1], new[1], width * C.sizeof(TOKEN)),
                ('score', base[2], new[2], fields * C.sizeof(FLOAT)),
            ):
                if a != b:
                    pos = next(j for j, (x, y) in enumerate(zip(a, b)) if x != y)
                    raise ValueError(f'{name} case {i} row {pos // stride} {label} '
                                     f'byte {pos % stride}: {a[pos]:02x} != {b[pos]:02x}')
            counter['calls'] += 1
            counter['rows'] += base[0]
    for counter in stats.values():
        for side in engines:
            elapsed = counter.pop(side + '_ns')
            counter[side + '_mean_cpu_us'] = round(elapsed / counter['calls'] / 1000, 1)
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', '--baseline', type=Path, default=ROOT / 'build/perf21/baseline',
                        help='directory containing the baseline shared library and models')
    parser.add_argument('--new', type=Path, default=ROOT / LIB,
                        help='new shared library or directory containing it')
    parser.add_argument('--cases', type=int, default=1200, help='number of cases per API')
    parser.add_argument('--seed', type=int, default=15931)
    args = parser.parse_args()
    if args.cases < 1:
        parser.error('--cases must be positive')
    base = args.base.resolve()
    new = (args.new / LIB if args.new.is_dir() else args.new).resolve()
    if new.samefile(base / LIB):
        parser.error('baseline and new library are the same file')
    data = (base / 'syllables.json').read_bytes()
    syllables = json.loads(data)
    sizes = (TOKEN * len(syllables))(*(len(chars) for _, chars in syllables))
    digest = sha256(data).digest()
    with ExitStack() as stack:
        engines = {'base': load(stack, base / LIB, base, sizes, digest),
                   'new': load(stack, new, base, sizes, digest)}
        stats = compare(engines, cases(syllables, args.cases, args.seed))
    print(json.dumps(dict(bitwise_equal=True, seed=args.seed, cases=args.cases,
                          calls=sum(v['calls'] for v in stats.values()),
                          rows=sum(v['rows'] for v in stats.values()),
                          methods=stats), indent=2))


if __name__ == '__main__':
    main()
