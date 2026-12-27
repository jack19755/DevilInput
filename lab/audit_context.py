#!/usr/bin/python3
"""Independent offline audit for the context-16 binary corpus.

Only aggregate statistics are written. Run before cleaning build/disamb.
"""
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import struct
import tempfile

ROOT=Path(__file__).resolve().parents[1]
BUILD=ROOT/'build'
OUT=BUILD/'disamb'
SOURCE={'assistant':'prompt','followup':'extra','casual':'chat'}


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open('rb') as stream:
        h=sha256()
        for block in iter(lambda:stream.read(1048576),b''):
            h.update(block)
        return h.hexdigest()


def require(ok,label):
    if not ok:
        raise ValueError(label)


def main():
    manifest=read(OUT/'manifest.json')
    for name,expected in manifest['files'].items():
        require(digest(OUT/name)==expected,'Manifest file mismatch: '+name)
    inventory=read(ROOT/'syllables.json')
    require([len(s) for _,s in inventory]==list(map(int,(OUT/'groups.txt').read_text().split())),
            'Vocabulary group sizes differ')
    chars=[''.join(s for _,s in inventory)]
    readings={}
    for sound,letters in inventory:
        for letter in letters:
            readings.setdefault(letter,set()).add(sound)
    def aligned(text,code):
        ends={0}
        for ch in text:
            ends={i+len(py) for i in ends for py in readings.get(ch,()) if code.startswith(py,i)}
        return len(code) in ends
    report={'manifest_sha256':digest(OUT/'manifest.json'),'checked_hashes':len(manifest['files']),
            'inventory_sha256':digest(ROOT/'syllables.json'),'inventory_tokens':len(chars[0]),
            'recipe':manifest['recipe'],'encoded':{},'heldout':{},'origin_sha256':{}}
    for source,meta in manifest['filtered'].items():
        if source.startswith('base_'):
            name=source[5:]+'.train.txt'
            path=next(p/name for p in [BUILD/'split',BUILD/'split13'] if (p/name).is_file())
        else:
            path=OUT/(source+'.train.txt')
        require(meta['sha256']==digest(path),'Source digest mismatch: '+source)
        report['origin_sha256'][source]=meta['sha256']
    queries=[]
    codes=set()
    texts=set()
    for split in ('test','dev'):
        split_cases=read(OUT/(split+'.cases.json'))
        rows=split_cases['items']
        require(split_cases['recipe']==manifest['recipe'],'Case recipe mismatch')
        require(len(rows)==480 and Counter(row[0] for row in rows)==Counter({k:160 for k in SOURCE}),
                'Unexpected test distribution')
        for domain,name in SOURCE.items():
            file=OUT/f'{name}.{split}.txt'
            require(digest(file)==manifest['provenance'][name][split]['clean'],'Holdout digest mismatch')
            originals=set(file.read_text().splitlines())
            for key,kind,left,code,expected in rows:
                if key!=domain:continue
                require(kind=='sentence' and left=='' and expected in originals,'Unexpected case format or source')
                require(6<=len(expected)<=16 and aligned(expected,code),'Unmappable test reading')
                require(expected not in texts and code not in codes,'Repeated dev/test target or code')
                texts.add(expected);codes.add(code)
                queries.append((split,domain,expected))
    old_codes=set()
    for split in ('test','dev'):
        for file in (BUILD/f'bench/{split}.cases.json',BUILD/f'bench13/{split}.daily.json'):
            for domain,kind,_,code,gold in read(file)['items']:
                old_codes.add(code)
                if kind=='sentence':
                    require(6<=len(gold)<=16,'Unexpected earlier test length')
                    queries.append(('prior_'+split,domain,gold))
    require(not codes.intersection(old_codes),'Overlapping historical case pinyin')
    report['new_case_uniques']=dict(hanzi_strings=len(texts),codes=len(codes),old_code_overlap=0)
    binary_input='\n'.join([str(len(chars[0])),*chars[0],str(len(queries)),*(w for _,_,w in queries)])+'\n'
    args=['g++','-O2','-std=c++17','-Wall','-Wextra',str(Path(__file__).with_suffix('.cc'))]
    with tempfile.TemporaryDirectory(dir=OUT) as temp:
        binary=str(Path(temp)/'check')
        subprocess.run(args+['-o',binary],check=True,env=dict(os.environ,TMPDIR=temp))
        rows=subprocess.run([binary,str(OUT)],input=binary_input,text=True,stdout=subprocess.PIPE,
                            check=True).stdout.splitlines()
    matches=[]
    for line in rows:
        part,*values=line.split()
        if part in ('train','dev'):
            domain=values[0]
            rec=dict(zip(('hanzi','sentences','unmapped','rejected_rows','min_length','max_length'),
                         map(int,values[1:])))
            expect=manifest['counts'][part][domain]
            require(all(rec[k]==v for k,v in expect.items()),'Encoded row count mismatch')
            if part=='train':
                require(rec['hanzi']+rec['unmapped']==manifest['filtered'][domain]['selected'],
                        'Selected and encoded totals disagree')
            report['encoded'].setdefault(part,{'by_domain':{}})['by_domain'][domain]=rec
        elif part=='match':
            matches.append(tuple(map(int,values)))
        elif part=='vocab':
            report['dictionary_entries']=int(values[0])
        else:
            report['encoded'][part.split('_')[0]]['unique_surfaces']=int(values[0])
    for split,summary in report['encoded'].items():
        domains=summary['by_domain']
        require(set(domains)==set(manifest['counts'][split]),'Domain mismatch')
        for field in ('sentences','hanzi','unmapped','rejected_rows'):
            summary[field]=sum(row[field] for row in domains.values())
        require(summary['sentences']==summary['unique_surfaces'],'Encoded surface duplicate')
        if split=='train':require(summary['hanzi']==manifest['total'],'Manifest total mismatch')
    require(len(matches)==len(queries),'Incomplete case audit')
    report['verified']=['all token IDs in range','exact surface reconstruction','exact weighted token segmentation',
                        'no duplicate surfaces within each encoded split','manifest hashes and per-domain totals']
    metrics=report['heldout']
    for (split,domain,gold),(same,inside,near,near_inside) in zip(queries,matches):
        for group in ('all',domain):
            counts=metrics.setdefault(split,{}).setdefault(group,Counter())
            counts.update(rows=1,hanzi=len(gold),same_span=same,in_longer_span=inside,
                          one_substitution_same_span=near,one_substitution_longer_span=near_inside,
                          one_substitution_either=int(bool(near or near_inside)))
    report['length_histograms']={s:dict(Counter(len(w) for split,k,w in queries if s==split))
                                 for s in metrics}
    report['overlap_unit']='Distinct evaluated cases with one or more matching training windows. A substitution changes exactly one Hanzi. The two near-match columns can overlap.'
    for s in metrics:
        r=metrics[s]['all']
        require(not (r['same_span'] or r['in_longer_span']),'Exact training leakage')
    with tempfile.NamedTemporaryFile(dir=OUT,mode='w',delete=False) as f:
        json.dump(report,f,sort_keys=True,indent=2)
        f.write('\n')
    Path(f.name).replace(OUT/'audit.json')
    for s in ('train','dev'):
        print(s,{k:v for k,v in report['encoded'][s].items() if k!='by_domain'})
    for s in metrics:print(s,dict(metrics[s]['all']))


def near_only():
    """List only target digests for an exact-Hamming-distance-1 subset.

    Independent Python check of the prior aggregate. The complete binary
    audit must already have verified every effective .ids row against .han.
    """
    audit=read(OUT/'audit.json')
    manifest=read(OUT/'manifest.json')
    require(audit['manifest_sha256']==digest(OUT/'manifest.json'),'Manifest changed')
    require(audit['inventory_sha256']==digest(ROOT/'syllables.json'),'Inventory changed')
    for file in ('train.ids','test.cases.json'):
        require(digest(OUT/file)==manifest['files'][file],'Changed audit input')
    original=read(BUILD/'bench/test.cases.json')['items']+read(BUILD/'bench13/test.daily.json')['items']
    targets={'test':{r[4] for r in read(OUT/'test.cases.json')['items']},
             'prior_test':{r[4] for r in original if r[1]=='sentence'}}
    all_words=set().union(*targets.values())
    # Anchoring on the outer two characters on each side suffices for
    # these >=6-character queries. Use three for fewer comparisons.
    anchors={}
    for w in all_words:
        for i in (0,len(w)-3):
            anchors.setdefault(w[i:i+3],[]).append((w,i))
    tokens=['']+[letter for _,chars in read(ROOT/'syllables.json') for letter in chars]
    streams={n:struct.Struct('<'+'H'*n) for n in range(2,65)}
    near=set()
    with (OUT/'train.ids').open('rb') as f:
        while True:
            length=f.read(2)
            if not length:break
            n=int.from_bytes(length,'little')
            data=f.read(2*n)
            if n<6:continue
            s=''.join(map(tokens.__getitem__,streams[n].unpack(data)))
            for j in range(n-2):
                key=s[j:j+3]
                if key not in anchors:continue
                for w,offset in anchors[key]:
                    start=j-offset
                    end=start+len(w)
                    if start<0 or end>n or w in near:continue
                    if sum(a!=b for a,b in zip(w,s[start:end]))==1:
                        near.add(w)
    result={'definition':'Target SHA-256 (UTF-8 hex), exactly one differing Hanzi in any equal-length effective training window.',
            'train_sha256':manifest['files']['train.ids'],
            'cases_sha256':manifest['files']['test.cases.json']}
    for split,words in targets.items():
        values=sorted(sha256(w.encode('utf8')).hexdigest() for w in words&near)
        expected=audit['heldout'][split]['all']
        require(len(words)==expected['rows'] and len(values)==expected['one_substitution_either'],
                'Independent Python near-match count differs from C++ audit')
        result[split]=values
        print(split,len(values))
    with tempfile.NamedTemporaryFile(dir=OUT,mode='w',delete=False) as f:
        json.dump(result,f,sort_keys=True,indent=2)
        f.write('\n')
    Path(f.name).replace(OUT/'near.json')


if __name__=='__main__':
    if sys.argv[1:]==['--near-only']:
        near_only()
    elif len(sys.argv)==1:
        main()
    else:
        raise SystemExit('Usage: audit_context.py [--near-only]')
