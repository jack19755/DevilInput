#!/usr/bin/python3
"""Timing for local decoder calls only. No access to IBus, text fields or real input."""
import json
from pathlib import Path
import resource
from statistics import median
import sys
from time import perf_counter_ns, process_time_ns

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from lexicon import Dictionary, Decoder

SAMPLES = [
    ('','nihaoshijie'),('','jingchang'),('在办公室编辑这份文档需要','yonghudenglu'),
    ('','qingshurunindemima'),('要接收公司的电子邮件请告诉我你的','youxiang'),
    ('','woxiangqubeijing'),('','yijiansanlian'),('','xianzaikaishibushufuwuqi'),
    ('这周五我们临时改了开会的','shijian'),('','yunyuansheng')]


def run(robust=False,refine=False,disambiguate=False):
    model=Dictionary()
    d=Decoder(model)
    assert model.ranker and model.neural
    versions=('v131','v14') if robust else ('v12','v13')
    if refine:
        versions=("v14","v15")
    if disambiguate:
        versions=("v151","v16")
    results={k:[] for k in versions}
    examples=SAMPLES+[
        ('','nimingtainyoukognma'),('','xbyiqichifnba'),('','zhnegliyixai'),
        ('重大','shjain'),('汽车请告诉我你的','yxiang'),('','nimingtnyoukongma')
    ] if robust else SAMPLES
    if refine:
        examples += [('',s) for s in ('nizaima','chilema','xingba','shoudaole',
                     'pinyinshurufa','shoujihaode','qingjianchaqicheyouxiang')]
    try:
        for cycle in range(3):
            for left, code in examples:
                for i in range(1,len(code)+1):
                    for new in ((True,False) if (i+cycle)%2 else (False,True)):
                        prefix=left[-32:]
                        start, cpu = perf_counter_ns(), process_time_ns()
                        d.refresh(code[:i],prefix,neural=new or robust,
                                  correction=robust,robust=refine or (new and robust),
                                  refine=disambiguate or (refine and new),
                                  disambiguate=disambiguate and new)
                        elapsed, used = perf_counter_ns()-start,process_time_ns()-cpu
                        if cycle:
                            results[versions[int(new)]].append((elapsed/1e6,used/1e6))
        if disambiguate:
            assert model.disambiguator
        if refine:
            assert model.phrases
        if robust:
            assert model.robust and model.speller and model.neural and model.ranker
    finally:
        d.close()
        model.close()
    report={}
    for name, samples in results.items():
        metrics={'count':len(samples)}
        for clock,series in zip(('wall','cpu'),zip(*samples)):
            metrics[clock+'_median_ms']=round(median(series),3)
            metrics[clock+'_p95_ms']=round(sorted(series)[(len(samples)*95-1)//100],3)
        report[name]=metrics
    report['process_peak_rss_KiB']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps(report,indent=2))

if __name__=='__main__':
    current="--disambiguate" in sys.argv[1:]
    audit=current or "--refine" in sys.argv[1:]
    run(robust=audit or "--robust" in sys.argv[1:],refine=audit,disambiguate=current)
