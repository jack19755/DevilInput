#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Isolated, offline comparison against an installed 2.0 snapshot.

The default is the fixed synthetic typing replay. Add --quality-only for
labelled accuracy, --dev for its development partition, and --audit-edits
for the segmented selection checks. --no-legacy requests the standalone
backend in the new process. --require-no-legacy additionally fails if the
new process loads libpinyin or calls one of its adapter functions.

Per-step counters refer to one refresh and first ten candidates. Process
totals include setup, backspace priming, retries for selecting different
slots and any requested edit audit. Neither report contains user input.
"""
import argparse
from collections import Counter
from contextlib import ExitStack
from functools import partial
import json
import os
from pathlib import Path
import resource
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import perf18 as old
import perf20 as paired

ROOT = old.ROOT
BUILD = old.BUILD / 'perf21'
# These are the Python adapter's direct bindings for the libpinyin C ABI.
CALLS = ('guess', 'guess_with_prefix', 'candidates', 'parse',
         'init', 'allocate', 'candidate', 'choose')


class Probe:
    def __init__(self, module):
        self.total = Counter()
        self.module = module
        self.available = []
        for name in CALLS:
            fn = getattr(module, name, None)
            if callable(fn):
                self.available.append(name)
                setattr(module, name, self.wrap(fn, name))

    def wrap(self, fn, name):
        def counted(*args, **kw):
            self.total[name] += 1
            return fn(*args, **kw)
        return counted

    def sample(self):
        c = self.total
        return c['guess'] + c['guess_with_prefix'], c['candidates'], c['parse']

    def begin_step(self):
        self.before = self.sample()

    def end_step(self):
        return tuple(a - b for a, b in zip(self.sample(), self.before))

    def usage(self):
        # Read only this test process. Never inspect the running desktop IME.
        mem = {}
        for line in Path('/proc/self/smaps_rollup').read_text().splitlines():
            key, _, rest = line.partition(':')
            if key in ('Rss', 'Pss', 'Private_Clean', 'Private_Dirty', 'Private_Hugetlb'):
                mem[key] = int(rest.split()[0])
        mapped = any('/libpinyin.so' in line for line in Path('/proc/self/maps').read_text().splitlines())
        return dict(peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                    rss_kib=mem['Rss'], pss_kib=mem['Pss'],
                    private_kib=sum(v for key,v in mem.items() if key.startswith('Private_')),
                    mapped=bool(mapped), legacy_calls=dict(self.total), observed=self.available)


def initialize(module, standalone, probe_type=Probe):
    global probe
    probe = probe_type(module)
    model = module.Dictionary(backend='core' if standalone else 'auto')
    if getattr(model,'core',None) is None:
        raise RuntimeError('Shared core unavailable in test worker')
    probe.features = getattr(model.core, "features", None)
    return model


def dispatch(d, task, *args):
    if task=='resources':
        return probe.usage()
    if task=='audit':
        return paired.audit(d,*args)
    return old.replay(d,*args,routing=True,probe=probe)


class Observations:
    @staticmethod
    def groups(groups,base,new):
        groups.update(('base_route/'+base[4], 'base_method/'+base[6],
                       'transition/'+base[4]+'-'+new[4],
                       'system/'+('guess' if new[7][0] else 'no_guess')))

    @staticmethod
    def add(stats,base,new):
        for name, step in (('base',base), ('new',new)):
            route = step[4]
            guesses, candidates, parses = step[7]
            stats.update({
                name+'_core': int(route=='core'),
                name+'_legacy': int(route=='legacy'),
                name+'_guess_steps': int(guesses>0),
                name+'_guess_calls': guesses,
                name+'_candidate_calls': candidates,
                name+'_parse_calls': parses,
                name+'_system_steps': int(bool(guesses or candidates or parses)),
                name+'_core_with_system': int(route=='core' and bool(guesses or candidates or parses)),
            })

    @staticmethod
    def percentages(result):
        for stats in result['counts'].values():
            for name in old.ENGINES:
                n = stats['n']
                stats[name+'_core_pct'] = round(100*stats[name+'_core']/n, 3)
                stats[name+'_guess_pct'] = round(100*stats[name+'_guess_steps']/n, 3)
                stats[name+'_no_system_pct'] = round(100*(1-stats[name+'_system_steps']/n),3)
            stats['core_delta_pp'] = round(100*(stats['new_core']-stats['base_core'])/n,3)


def capture(pipes):
    for pipe in pipes.values():
        pipe.send(('resources',))
    return {name:dict(pipe.recv(),init_ms=pipe.load_ms) for name,pipe in pipes.items()}


def main(*,build=BUILD,description=__doc__,probe_type=Probe,audit=None):
    parser=argparse.ArgumentParser(description=description)
    parser.add_argument('--baseline',type=Path,default=build/'baseline')
    parser.add_argument('--new',type=Path,default=ROOT)
    parser.add_argument('--repeats',type=int,default=3)
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument('--quality-only',action='store_true')
    modes.add_argument('--quality',action='store_true')
    modes.add_argument('--edits-only',action='store_true')
    parser.add_argument('--dev',action='store_true', help='use development cases only, implies --quality-only unless --quality')
    parser.add_argument('--no-legacy','--standalone',action='store_true',help='force the new decoder to use its core backend')
    parser.add_argument('--require-no-legacy',action='store_true',help='fail if the new worker loads or uses libpinyin')
    parser.add_argument('--backspace',action='store_true')
    parser.add_argument('--audit-edits',action='store_true')
    parser.add_argument('--audit-width',type=int,choices=range(1,101),default=10,metavar='N')
    parser.add_argument('--suites',default=','.join(old.SUITES))
    parser.add_argument('--limit',type=int,default=0,help='first N cases of each subgroup')
    parser.add_argument('--offsets',type=int,choices=range(1,11),default=1)
    parser.add_argument('--strict',action='store_true',help='fail on any newly lost correct top-1/top-5 or invalid selection')
    parser.add_argument('--check-rates',action='store_true',
                        help='require nondecreasing top-1 and top-5 counts in each labelled suite')
    parser.add_argument('--require-identical',action='store_true')
    parser.add_argument('--require-core',action='store_true')
    parser.add_argument('--json',type=Path)
    args=parser.parse_args()
    suites=args.suites.split(',')
    if set(suites)-set(old.SUITES) or len(set(suites))!=len(suites) or args.limit<0 or args.repeats<1:
        parser.error('Invalid group, sample limit or repeats')
    if args.dev:
        if args.edits_only:
            parser.error('No development partition is defined for edit-only replay')
        if not args.quality:
            args.quality_only=True
        suites=[s for s in suites if s!='public']
        if not suites:
            parser.error('No development partition is defined for the public suite')
    if args.check_rates and (args.edits_only or not (args.quality or args.quality_only)):
        parser.error('--check-rates needs a labelled quality run')
    split='dev' if args.dev else 'test'
    report=dict(repeats=args.repeats,limit=args.limit,offsets=args.offsets,split=split,
                suites=suites,standalone=args.no_legacy,
                dev_excludes=['public','history/authored'] if args.dev else [])
    failed=hit=False
    with ExitStack() as stack:
        tmp=stack.enter_context(tempfile.TemporaryDirectory(prefix=build.name+'-'))
        os.environ.update(HOME=tmp,XDG_RUNTIME_DIR=tmp,XDG_CACHE_HOME=tmp,XDG_DATA_HOME=tmp,
                          GSETTINGS_BACKEND='memory')
        for key in ('DBUS_SESSION_BUS_ADDRESS','IBUS_ADDRESS','DISPLAY','WAYLAND_DISPLAY'):
            os.environ.pop(key,None)
        pipes={}
        for name,path in zip(old.ENGINES,(args.baseline,args.new)):
            factory=partial(initialize,standalone=(name=='new' and args.no_legacy),probe_type=probe_type)
            pipes[name]=stack.enter_context(old.engine(path,dispatch,factory=factory))
        report['snapshots']={'initialized':capture(pipes)}
        runs=[]
        if not args.quality_only and not args.edits_only:runs.append('typing')
        if args.backspace:runs.append('backspace')
        if args.quality or args.quality_only:runs.append('quality')
        for name in runs:
            cases=(old.holdouts(suites,domains=True,split=split) if name=='quality'
                   else ((None,c) for c in old.typing_cases()))
            result=report[name]=paired.compare(pipes,cases,name,args,observations=Observations)
            Observations.percentages(result)
            report['snapshots'][name]=capture(pipes)
            print(name,result['counts']['all'],flush=True)
            print('timing',result['timing']['all'],flush=True)
            if name=='quality':
                # Track individual losses separately. --strict rejects even
                # one such loss, whereas rates count both gains and losses.
                passing={}
                for key in ['all',*suites]:
                    row=result['counts'].get(key,{})
                    passing[key]=bool(row and row['n'] and not row['new_invalid']
                                      and row['net1']>=0 and row['net5']>=0)
                result['rates_preserved']=passing
                print('rates_preserved',passing,flush=True)
                failed |= bool(args.check_rates and not all(passing.values()))
            hit |= bool(result['counts']['all']['new_core'])
            failed |= bool((args.strict or args.require_identical) and result['regressions'])
            failed |= bool(args.require_identical and result['differences'])
        if args.audit_edits or args.edits_only:
            result=report['edits']=paired.edit_checks(pipes['new'],args)
            print('edits',result['counts'],flush=True)
            report['snapshots']['edits']=capture(pipes)
            hit |= bool(result['counts'].get('core_steps'))
            failed |= bool((args.strict or args.require_identical) and result['errors'])
        report['resources']=next(reversed(report['snapshots'].values()))
    report['no_legacy_verified']=all(not s['new']['mapped'] and not s['new']['legacy_calls']
                                     for s in report['snapshots'].values())
    print('resources',report['resources'])
    print('no_legacy_verified',report['no_legacy_verified'])
    if audit is not None:
        failed |= not audit(report)
    if args.json:
        args.json.parent.mkdir(exist_ok=True,parents=True)
        args.json.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    if failed or (args.require_core and not hit) or (args.require_no_legacy and not report['no_legacy_verified']):
        sys.exit(1)


if __name__=='__main__':
    main()
