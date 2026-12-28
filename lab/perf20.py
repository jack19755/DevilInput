#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline comparison of the 1.8 baseline with the shared-core decoder.

Reuse the frozen 1.8 cases and timing boundaries. Only synthetic/held-out
inputs reach independent workers. Reports have aggregates and case IDs, not
input text. Compare correctness by words AND consumed key lengths. A change
in the ordering of alternatives is not by itself a top-1 accuracy regression.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import perf18 as old

ROOT = old.ROOT
BUILD = old.BUILD / 'perf20'
MAX_EXAMPLES = 40


def snapshot(d, raw, left, earlier, width):
    d.refresh(raw, left, earlier=earlier)
    d.ensure(width)
    return (d.spelling(), tuple((w, d.corrections.get(w), w in d.multi)
                                for w, _ in d.items[:width]))


def audit(d, case, width):
    """Exercise append/undo/interior edits against a cleared second instance.

    Native selection mutates the context. Inspect each candidate on a fresh
    instance so as not to corrupt the next keystroke in the incremental one.
    """
    _, code, left, earlier, _ = case
    steps = [code[:i] for i in range(1, len(code)+1)]
    steps += [code[:-i] for i in range(1, min(4, len(code)))]
    mid = len(code)//2
    steps.extend([code, code[:mid]+'x'+code[mid:], code,
                  code[:mid]+code[mid+1:], code])
    check = type(d)(d.model)
    stats = Counter()
    errors = []

    def problem(name, step, slot=-1):
        stats[name] += 1
        if len(errors)<MAX_EXAMPLES:
            errors.append(dict(step=step, slot=slot, reason=name))

    d.clear()
    try:
        for step, raw in enumerate(steps,1):
            live = snapshot(d,raw,left,earlier,width)
            stats['steps'] += 1
            stats['core_steps'] += getattr(d,'route','legacy')=='core'
            check.clear()
            if live != snapshot(check,raw,left,earlier,width):
                problem('replay_mismatch',step)
            for slot,(label,_,_) in enumerate(live[1]):
                if slot:
                    check.clear()
                    snapshot(check,raw,left,earlier,width)
                word,used = check.select(slot)
                stats['slots'] += 1
                if not 0 < used <= len(raw) or not word or word != label.removesuffix('〔分段〕'):
                    problem('invalid_selection',step,slot)
                elif used < len(raw):
                    stats['partial'] += 1
                    if raw[used]=="'":
                        problem('separator_left',step,slot)
        old.check_components(d.model)
    finally:
        check.close()
        d.clear()
    return stats,errors


def dispatch(d, task, *args):
    if task=='audit':
        return audit(d,*args)
    return old.replay(d,*args,routing=True)


def add_metrics(stats, base, new, gold):
    (_, a, ha, sa, _, length, _) = base
    (_, b, hb, sb, route, n, _) = new
    if length!=n:
        raise RuntimeError('Different input lengths')
    if route not in ('core','legacy'):
        raise RuntimeError('Unknown route')
    same = a==b
    reorder = not same and Counter(a)==Counter(b)
    # Compare the hints and consumed lengths for the same label, not merely
    # the same slot. Preserve the position-based comparison as a separate metric.
    hints_a, hints_b = dict(zip(a,ha)),dict(zip(b,hb))
    offsets_a = {a[i]:used for i,_,used in sa}
    offsets_b = {b[i]:used for i,_,used in sb}
    def invalid(words, selections):
        return sum(not 0 < used <= length or not word or
                   word!=words[slot].removesuffix('〔分段〕')
                   for slot,word,used in selections)
    stats.update(n=1,core=route=='core',legacy=route=='legacy',
                 selected_slots=len(sb),base_selected_slots=len(sa),
                 first=a[:1]!=b[:1],top5=a[:5]!=b[:5],top10=not same,
                 unchanged=same,reorder_only=reorder,different_words=not same and not reorder,
                 hints=ha!=hb,selection=sa!=sb,
                 shared_hint_change=any(hints_a[w]!=hints_b[w] for w in hints_a.keys() & hints_b.keys()),
                 shared_offset_change=any(offsets_a[w]!=offsets_b[w] for w in offsets_a.keys() & offsets_b.keys()),
                 base_invalid=invalid(a,sa),new_invalid=invalid(b,sb),
                 base_partial=sum(0<used<length for _,_,used in sa),
                 new_partial=sum(0<used<length for _,_,used in sb))
    if gold is not None:
        def rank(slots):
            return next((i+1 for i,w,used in slots if i<5 and w==gold and used==length), 0)
        x,y = rank(sa),rank(sb)
        stats.update(base1=x==1,new1=y==1,base5=x>0,new5=y>0,
                     lost1=x==1 and y!=1,lost5=x>0 and y==0,
                     fixed1=x!=1 and y==1,fixed5=x==0 and y>0)


def totals(stats):
    data = dict(stats)
    n=stats['n']
    data['core_pct']=round(100*stats['core']/n,3)
    if 'base1' in stats:
        for k in (1,5):
            a,b = stats[f'base{k}'],stats[f'new{k}']
            data.update({f'net{k}': b-a, f'base{k}_pct':round(100*a/n,3),
                         f'new{k}_pct':round(100*b/n,3), f'delta{k}_pp':round(100*(b-a)/n,3)})
    return data


def planned(cases, limit):
    rows=[]
    counts=Counter()
    plan=sha256()
    for domain,case in cases:
        label=case[0]
        if limit and counts[label]>=limit:
            continue
        counts[label]+=1
        plan.update(json.dumps(case,ensure_ascii=False).encode()+b'\n')
        rows.append((domain,case))
    if not rows:
        raise RuntimeError('Empty benchmark')
    return rows,plan.hexdigest()


def compare(pipes,cases,kind,args,*,observations=None):
    typing=kind!='quality'
    mode='backspace' if kind=='backspace' else typing
    rows,checksum=planned(cases,args.limit)
    counts=defaultdict(Counter)
    clocks=defaultdict(lambda:defaultdict(list))
    changes,regressions=[],[]
    for cycle in range(args.repeats+1 if typing else 1):
        for i,(domain,case) in enumerate(rows):
            label,code,_,_,gold=case
            suite=label.split('/')[0]
            results={}
            for name in old.ENGINES[::1 if (cycle+i)%2 else -1]:
                pipes[name].send(('replay',case,mode,args.offsets if not cycle else 0))
                results[name]=pipes[name].recv()
            if not results['base'] or len(results['base'])!=len(results['new']):
                raise RuntimeError('Inconsistent replay')
            for base,new in zip(results['base'],results['new']):
                _,_,_,_,route,length,method=new[:7]
                groups={'all',label,suite,'route/'+route,suite+'/route/'+route,'method/'+method}
                if observations:
                    observations.groups(groups,base,new)
                if domain:
                    groups.add('domain/'+domain)
                    groups.add(suite+'/domain/'+domain)
                if cycle or not typing:
                    for group in groups:
                        clocks[group]['base'].append(base[0])
                        clocks[group]['new'].append(new[0])
                if cycle:
                    continue
                stats={}
                add_metrics(stats,base[:7],new[:7],gold)
                if observations:
                    observations.add(stats,base,new)
                for group in groups:counts[group].update(stats)
                fields=[k for k in ('first','top5','reorder_only','different_words',
                                    'hints','selection','shared_offset_change','shared_hint_change',
                                    'new_invalid','lost1','lost5','fixed1','fixed5') if stats.get(k)]
                if fields:
                    sample=dict(case=i+1,group=label,step=length,route=route,fields=fields)
                    if len(changes)<MAX_EXAMPLES:changes.append(sample)
                    if (stats.get('lost1') or stats.get('lost5') or stats['new_invalid']) and len(regressions)<MAX_EXAMPLES:
                        regressions.append(sample)
    return dict(cases=len(rows),sha256=checksum,counts={g:totals(c) for g,c in counts.items()},
                timing={g:{k:old.timings(samples) for k,samples in v.items()} for g,v in clocks.items()},
                differences=changes,regressions=regressions)


def edit_checks(pipe,args):
    counts=Counter()
    errors=[]
    rows,checksum=planned(((None,x) for x in old.typing_cases()),args.limit)
    for i,(_,case) in enumerate(rows,1):
        pipe.send(('audit',case,args.audit_width))
        stats,bad=pipe.recv()
        counts.update(stats)
        errors.extend(dict(case=i,**e) for e in bad[:MAX_EXAMPLES-len(errors)])
    return dict(cases=len(rows),sha256=checksum,width=args.audit_width,
                counts=dict(counts),errors=errors)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',type=Path,default=BUILD/'baseline')
    parser.add_argument('--new',type=Path,default=ROOT)
    parser.add_argument('--repeats',type=int,default=3)
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument('--quality-only',action='store_true')
    modes.add_argument('--quality',action='store_true')
    modes.add_argument('--edits-only',action='store_true')
    parser.add_argument('--backspace',action='store_true')
    parser.add_argument('--audit-edits',action='store_true')
    parser.add_argument('--audit-width',type=int,choices=range(1,101),default=10,metavar='N')
    parser.add_argument('--suites',default=','.join(old.SUITES))
    parser.add_argument('--limit',type=int,default=0,help='first N cases of each subgroup')
    parser.add_argument('--offsets',type=int,choices=range(1,11),default=1)
    parser.add_argument('--strict',action='store_true',help='fail on lost correct top-1/top-5 or invalid selections and edit replay errors')
    parser.add_argument('--require-identical',action='store_true',help='additionally fail on changed lists, hints or selected offsets')
    parser.add_argument('--require-core',action='store_true',help='fail if the new path was never used')
    parser.add_argument('--json',type=Path)
    args=parser.parse_args()
    suites=args.suites.split(',')
    if set(suites)-set(old.SUITES) or len(set(suites))!=len(suites) or args.limit<0 or args.repeats<1:
        parser.error('Invalid group, sample limit or repeats')
    report=dict(repeats=args.repeats,limit=args.limit,offsets=args.offsets)
    failed=False
    hit=False
    with ExitStack() as stack:
        tmp=stack.enter_context(tempfile.TemporaryDirectory(prefix='perf20-'))
        os.environ.update(HOME=tmp,XDG_RUNTIME_DIR=tmp,XDG_CACHE_HOME=tmp,XDG_DATA_HOME=tmp)
        for key in ('DBUS_SESSION_BUS_ADDRESS','IBUS_ADDRESS','DISPLAY','WAYLAND_DISPLAY'):
            os.environ.pop(key,None)
        pipes={k:stack.enter_context(old.engine(path,dispatch))
               for k,path in zip(old.ENGINES,(args.baseline,args.new))}
        runs=[]
        if not args.quality_only and not args.edits_only:runs.append('typing')
        if args.backspace:runs.append('backspace')
        if args.quality or args.quality_only:runs.append('quality')
        for name in runs:
            cases=(old.holdouts(suites,domains=True) if name=='quality'
                   else ((None,x) for x in old.typing_cases()))
            result=report[name]=compare(pipes,cases,name,args)
            print(name,result['counts']['all'],flush=True)
            print('timing',result['timing']['all'],flush=True)
            hit |= bool(result['counts']['all']['core'])
            failed |= bool((args.strict or args.require_identical) and result['regressions'])
            failed |= bool(args.require_identical and result['differences'])
        if args.audit_edits or args.edits_only:
            result=report['edits']=edit_checks(pipes['new'],args)
            print('edits', result['counts'],flush=True)
            hit |= bool(result['counts'].get('core_steps'))
            failed |= bool((args.strict or args.require_identical) and result['errors'])
        report['resources']={}
        for key,pipe in pipes.items():
            pipe.send('rss')
            report['resources'][key]=dict(init_ms=pipe.load_ms,peak_kib=pipe.recv())
    print('resources',report['resources'])
    if args.json:
        args.json.parent.mkdir(exist_ok=True,parents=True)
        args.json.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    if failed or (args.require_core and not hit):
        sys.exit(1)


if __name__=='__main__':
    main()
