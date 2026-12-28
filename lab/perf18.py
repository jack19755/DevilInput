#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare independent offline decoders, without connecting to desktop IBus.

By default replay 345 key positions after one warm-up. Use --quality-only to
replay the full local holdouts once per decoder, or --quality for both. Each
engine directory must contain its Python modules, native .so and weights.
Reports contain aggregate numbers and case indices only.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
import multiprocessing
import os
import resource
from pathlib import Path
from statistics import median
import sys
import tempfile
from time import perf_counter_ns, process_time_ns

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / 'lab'
BUILD = ROOT / 'build'
SUITES = ('single', 'complex', 'long', 'history', 'clean', 'short', 'public')
ENGINES = ('base', 'new')


def typing_cases():
    # Keep the same 26 synthetic strings and 345 steps as the 1.7.0 probe.
    groups = {
        'short': 'nihao haode nizaima xiexie shijian zhengliyixia yijiansanlian xiawujian',
        'sentence': ('qingshurunindemima nimingtianyoukongma qingbangwogaiyixiazheduandaima '
                     'xianquchifanbaxiawuzailiao nikankanwoshibushidacuozile '
                     'nizaiduozhaoyixierichangyongyudeyangben'),
        'typo': 'haoed nihoa nimingtainyoukognma xbyiqichifnba zhnegliyixai pinyinsrf',
    }
    for label, words in groups.items():
        for word in words.split():
            yield label, word, '', (), None
    for raw, prefix, previous in [
        ('meishi', '', ('我想吃火锅','你有什么推荐')),
        ('youhao', '', ('换了一辆车','跑了一趟高速就没油了')),
        ('biancheng', '', ('最近我想学写程序','先从基础语法开始')),
        ('youxiang', '请告诉我你的', ('我想给你发邮件',)),
        ('qingjianchayixiayouxiang', '', ('我们在讨论汽车的油耗',)),
        ('denglu', '用户', ('账号密码',)),
    ]:
        yield 'history', raw, prefix, previous, None


def holdouts(suites, *, domains=False, split='test'):
    # The existing loaders validate the frozen edit plans and reconstruct
    # correct, single, two-error, dropped-letter and abbreviated spellings.
    def case(domain, *fields):
        return (domain, fields) if domains else fields
    if split not in ('dev','test'):
        raise ValueError('Unknown evaluation partition')
    sys.path.insert(0, str(LAB))
    import eval14
    for suite in suites:
        if suite in ('single', 'complex'):
            source = eval14.old if suite == 'single' else eval14
            for domain, _, family, prefix, raw, gold in source.load(split)[0]:
                yield case(domain, suite+'/'+family, raw, prefix[-32:], (), gold)
        elif suite == 'history':
            import discourse_eval
            groups = json.loads((ROOT/'discourse.json').read_bytes())['groups']
            readings = {tuple(k.split()): v for k,v in groups.items()}
            sources = [('authored', discourse_eval.authored())] if split=='test' else []
            sources.append(('public', discourse_eval.public(split, readings)))
            for name, rows in sources:
                for _, previous, prefix, raw, gold in rows:
                    yield case(name, 'history/'+name, raw, prefix, tuple(previous.split('。')), gold)
        elif suite == 'public':
            if split=='dev':
                continue  # This set has no independent development partition.
            for domain,gold,py in json.loads((BUILD/'bench16/public.json').read_bytes())['items']:
                yield case(domain, 'public', py.replace(' ',''), '', (), gold)
        else:
            if suite == 'clean':
                rows = eval14.old.source(split)
            else:
                path = {'long':f'disamb/{split}.cases.json','short':f'bench15/{split}.short.json'}[suite]
                rows = json.loads((BUILD/path).read_bytes())['items']
            for domain,kind,prefix,raw,gold in rows:
                yield case(domain, suite+'/'+kind, raw, prefix[-32:], (), gold)


def check_components(m):
    # 2.2 reports the native model set instead of constructing Python
    # ranking, spelling and network objects solely for diagnostics.
    core = getattr(m, 'core', None)
    if hasattr(core, 'features'):
        mask = core.features
        if type(mask) is not int or mask & 31 != 31:
            raise RuntimeError(f'Incomplete native model set: {mask!r}')
        return
    for name in ('ranker', 'neural', 'speller', 'robust', 'phrases', 'disambiguator', 'discourse'):
        if getattr(m, name, None) is None:
            raise RuntimeError(f'Unexpected fallback: {name}')
    if not m.phrases.usage:
        raise RuntimeError('Missing local word preferences')
    if hasattr(m.neural,'fast') and (not m.neural.fast or not m.ranker.native):
        raise RuntimeError('Missing native acceleration')


def replay(d, case, typing, offsets, *, routing=False, probe=None):
    _, code, prefix, previous, gold = case
    d.clear()
    result = []
    lengths=range(1 if typing else len(code), len(code)+1)
    if typing=='backspace':
        start_at=max(1,len(code)-3)
        for length in range(start_at,len(code)+1):
            d.refresh(code[:length],prefix,earlier=previous)
            d.ensure(10)
        lengths=range(len(code)-1,start_at-1,-1)
    for length in lengths:
        raw = code[:length]
        if probe:
            probe.begin_step()
        start, cpu = perf_counter_ns(), process_time_ns()
        d.refresh(raw, prefix, earlier=previous)
        d.ensure(10)
        elapsed = perf_counter_ns()-start, process_time_ns()-cpu
        route = (getattr(d, 'route', 'legacy'), length, getattr(d,'method','legacy')) if routing else ()
        if probe:
            route += (probe.end_step(),)
        words = tuple(word for word, _ in d.items[:10])
        hints = tuple((d.corrections.get(w), w in d.multi) for w in words)
        # select() mutates libpinyin. Do not select while extending a string.
        # Check further slots on fresh decodes instead of sharing that mutation.
        selected = []
        if length == lengths[-1]:
            slots = list(range(min(offsets, len(words))))
            if gold in words[:5] and words.index(gold) not in slots:
                slots.append(words.index(gold))
            for slot in slots:
                if selected:
                    d.clear()
                    d.refresh(raw, prefix, earlier=previous)
                    d.ensure(10)
                    if tuple(w for w,_ in d.items[:10]) != words:
                        raise RuntimeError('Fresh and incremental candidate lists differ')
                selected.append((slot, *d.select(slot)))
        result.append((elapsed, words, hints, tuple(selected), *route))
    check_components(d.model)
    d.clear()
    return result


def worker(root, pipe, runner=replay, factory=None):
    # A separate interpreter and dedicated native instances per engine.
    sys.path.insert(0, str(root))
    import lexicon
    if Path(lexicon.__file__).resolve().parent != root:
        raise RuntimeError('Loaded wrong engine')
    start=perf_counter_ns()
    m = lexicon.Dictionary() if factory is None else factory(lexicon)
    d = lexicon.Decoder(m)
    try:
        check_components(m)
        pipe.send(round((perf_counter_ns()-start)/1e6,2))
        while True:
            command = pipe.recv()
            if command is None:
                break
            if command=='rss':
                pipe.send(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
                continue
            pipe.send(runner(d, *command))
    finally:
        d.close()
        m.close()
        pipe.close()


@contextmanager
def engine(root, runner=replay, *, factory=None):
    ctx = multiprocessing.get_context('spawn')
    parent, child = ctx.Pipe()
    process = ctx.Process(target=worker, args=(root.resolve(), child, runner, factory))
    process.start()
    child.close()
    try:
        init=parent.recv()
        if not init:
            raise RuntimeError('Engine initialization failed')
        parent.load_ms=init
        yield parent
    finally:
        if process.is_alive():
            try:
                parent.send(None)
            except BrokenPipeError:
                pass
        parent.close()
        process.join()


def timings(pairs):
    result = {'count': len(pairs)}
    for name, series in zip(('wall', 'cpu'), zip(*pairs)):
        s = sorted(series)
        def percentile(p):
            return round(s[(p*len(s)-1)//100]/1e6, 4)
        result[name+'_ms'] = dict(p50=round(median(s)/1e6, 4), p95=percentile(95),
                                  p99=percentile(99), mean=round(sum(s)/len(s)/1e6, 4))
    return result


def compare(pipes, cases, typing, args):
    counts = defaultdict(Counter)
    clocks = defaultdict(lambda: defaultdict(list))
    changes = []
    limited = Counter()
    plan = sha256()
    rows = []
    for case in cases:
        group = case[0]
        if args.limit and limited[group] >= args.limit:
            continue
        limited[group] += 1
        plan.update(json.dumps(case, ensure_ascii=False).encode()+b'\n')
        rows.append(case)
    if not rows:
        raise RuntimeError('Empty benchmark')
    # Untimed first pass checks the exact snapshots for each key position.
    # For the quality task use only one pass, with the full spelling.
    for cycle in range(args.repeats+1 if typing else 1):
        for i, case in enumerate(rows):
            label, code, _, _, gold = case
            groups = {'all', label, label.split('/')[0]}
            results = {}
            for name in ENGINES[::1 if (cycle+i)%2 else -1]:
                pipe = pipes[name]
                pipe.send((case, typing, args.offsets if not cycle else 0))
                results[name] = pipe.recv()
            if len(results['base']) != len(results['new']):
                raise RuntimeError('Unequal step counts')
            for pos, pair in enumerate(zip(results['base'], results['new']), 1):
                if cycle or not typing:
                    for name, item in zip(ENGINES, pair):
                        for group in groups:
                            clocks[group][name].append(item[0])
                if cycle:
                    continue
                (_, a, ha, sa), (_, b, hb, sb) = pair
                delta = dict(first=a[:1]!=b[:1], top5=a[:5]!=b[:5], top10=a!=b,
                             hints=ha!=hb, selection=sa!=sb)
                if any(delta.values()) and len(changes)<40:
                    changes.append(dict(case=i+1, group=label, step=pos if typing else len(code),
                                        fields=[k for k,v in delta.items() if v]))
                stats = dict(n=1, selected_slots=len(sa), **delta)
                if gold is not None:
                    def rank(slots):
                        return next((k+1 for k,w,n in slots if k<5 and w==gold and n==len(code)), 0)
                    x,y = rank(sa), rank(sb)
                    stats.update(base1=x==1,new1=y==1,base5=x>0,new5=y>0,
                                 lost1=x==1 and y!=1,lost5=x>0 and y==0,
                                 fixed1=x!=1 and y==1,fixed5=x==0 and y>0)
                for group in groups:
                    counts[group].update(stats)
    return dict(cases=len(rows), sha256=plan.hexdigest(), counts=dict(counts),
                timing={g:{k:timings(p) for k,p in v.items()} for g,v in clocks.items()},
                differences=changes)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, default=BUILD/'perf18/baseline')
    parser.add_argument('--new', type=Path, default=ROOT)
    parser.add_argument('--repeats', type=int, default=3, help='timed replay passes')
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--quality', action='store_true', help='also run the labelled controls')
    mode.add_argument('--quality-only', action='store_true', help='skip timing replay')
    parser.add_argument('--suites', default=','.join(SUITES), help='comma-separated groups')
    parser.add_argument('--limit',type=int,default=0,help='first N cases per subgroup, 0=all')
    parser.add_argument('--offsets', type=int, default=1, choices=range(1,11),
                        help='check consumption at this many final slots plus the gold slot')
    parser.add_argument('--json', type=Path, help='optional aggregate report path')
    parser.add_argument('--backspace',action='store_true',help='separate three-step deletion replay')
    parser.add_argument('--strict',action='store_true',help='exit 1 if any difference is found')
    args=parser.parse_args()
    suites=args.suites.split(',')
    if args.repeats<=0 or args.limit<0 or set(suites)-set(SUITES):
        parser.error(f'repeats must be positive, limit nonnegative, suites within {SUITES}')
    report={'repeats':args.repeats,'offsets':args.offsets,'limit':args.limit}
    with ExitStack() as stack:
        temp=stack.enter_context(tempfile.TemporaryDirectory(prefix='perf18-'))
        os.environ.update(HOME=temp,XDG_RUNTIME_DIR=temp,XDG_CACHE_HOME=temp,XDG_DATA_HOME=temp)
        for name in ('DBUS_SESSION_BUS_ADDRESS','IBUS_ADDRESS','DISPLAY','WAYLAND_DISPLAY'):
            os.environ.pop(name,None)
        pipes={k:stack.enter_context(engine(path))
               for k,path in zip(ENGINES,(args.baseline,args.new))}
        if not args.quality_only:
            report['typing']=compare(pipes,typing_cases(),True,args)
        if args.backspace:
            report['backspace']=compare(pipes,typing_cases(),'backspace',args)
        if args.quality or args.quality_only:
            report['quality']=compare(pipes,holdouts(suites),False,args)
        report['resources']={}
        for key,pipe in pipes.items():
            pipe.send('rss')
            report['resources'][key]=dict(init_ms=pipe.load_ms,peak_kib=pipe.recv())
    if args.json:
        args.json.parent.mkdir(exist_ok=True,parents=True)
        args.json.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    failed=False
    for label in ('typing','backspace','quality'):
        if label not in report:continue
        group=report[label]
        print(label,dict(group['counts']['all']))
        print('overall',group['timing']['all'])
        failed |= bool(group['differences'])
    if failed and args.strict:
        sys.exit(1)

if __name__=='__main__':
    main()
