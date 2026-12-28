#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Diagnostic slices. Run after discourse_eval.py test and authored."""
import json
from pathlib import Path
from collections import Counter
import sys
import statistics
from time import perf_counter_ns
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'lab'))
from discourse_eval import Dictionary, Decoder, OUT, score

def compare(records,d):
    multi=[r for r in records if '。' in r[1]]
    summary=score(multi)
    summary['last_only']=0
    for _,past,left,raw,gold,*other in multi:
        d.refresh(raw,left,earlier=(past.split('。')[-1],))
        summary['last_only']+=d.items[0][0]==gold
    return summary

def main():
    model=Dictionary()
    d=Decoder(model)
    data={s:json.loads((OUT/(s+'.eval.json')).read_bytes()) for s in ['authored','test']}
    try:
        report={}
        exposed={line.strip().split('\t')[1].replace('。','') for line in (OUT/'fit.tsv').open()}
        for name,rows in data.items():
            prior=[r for r in rows if r[1].replace('。','') not in exposed]
            report[name]={
                'all':score(rows), 'multiple':compare(rows,d), 'no_exact_fit_history':score(prior),
                'other_than_biancheng':score([r for r in rows if r[3]!='biancheng']),
                'fixed':Counter(r[4] for r in rows if r[6]!=r[4] and r[7]==r[4]),
                'lost':Counter(r[4] for r in rows if r[6]==r[4] and r[7]!=r[4]),
            }
        # Isolate raw network timing from the end-to-end native pipeline.
        from neural_lm import NeuralLM
        from discourse_lm import DiscourseLM
        from contextlib import closing
        elapsed=[]
        with closing(NeuralLM()) as nn, closing(DiscourseLM(nn)) as network:
            for _ in range(12):
                for r in data['authored']:
                    context=r[1].split('。')
                    start=perf_counter_ns()
                    network.predict(context)
                    elapsed.append((perf_counter_ns()-start)/1000)
        report['inference_us']={'n':len(elapsed),'median':statistics.median(elapsed),
                                'p95':sorted(elapsed)[int(len(elapsed)*.95)]}
        (OUT/'audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        for k,v in report.items():print(k,v,flush=True)
    finally:
        d.close();model.close()
if __name__=='__main__':main()
