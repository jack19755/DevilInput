#!/usr/bin/python3
"""Import only public Mandarin texts for an offline, utterance-level audit."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import unicodedata
import urllib.request

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'lab'))
import eval12
import eval14
from prepare12 import simplify

HERE=Path(__file__).resolve().parent
OUT=ROOT/'build/bench16'
SNAPSHOT='5c3af468d1480b984b585c29069efae1315c387c'
FILES={'cn.txt':'f2ff2dd62368539d1de60bc6f92c1bd2a55814817afee3772bd7264ffe253f00',
       'sentence-collector.txt':'c3431534ec4dc0a087546c6e9f254295babec6a42f70bce738da629d41c76ca8'}
MARKS=re.compile('[我你咱他她您们吗呢吧啊啦哦呀嘛]|一下|怎么|今天|明天|刚才|现在|晚上|吃饭|可以|谢谢|不好意思|好的|回家|时间|什么|还有|没事|已经|为什么|不行|知道|等会|哪[里儿]|真的|要不要|能不能|没问题')
RECIPE='mandarin-dialogue-audit-v1'

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None

def source(folder,name,fetch):
    if fetch:
        url=f'https://raw.githubusercontent.com/common-voice/common-voice/{SNAPSHOT}/server/data/zh-CN/{name}'
        with urllib.request.build_opener(NoRedirect).open(url,timeout=25) as response:
            data=response.read(200000)
    else:
        data=(folder/name).read_bytes()
    if sha256(data).hexdigest()!=FILES[name]:
        raise ValueError('Unexpected file: '+name)
    return data.decode('utf-8-sig').splitlines()

def challenge():
    rows=[]
    vocab=dict(json.loads((ROOT/'syllables.json').read_bytes()))
    for line in (HERE/'everyday.tsv').read_text().splitlines():
        if not line or line.startswith('#'):continue
        domain,txt,py=line.split('\t')
        if len(py.split())!=len(txt) or not all(c in vocab[s] for c,s in zip(txt,py.split())):
            raise ValueError('Inconsistent hand annotation')
        rows.append([domain,txt,py])
    if len(set(''.join(p.split()) for _,_,p in rows))!=len(rows):
        raise ValueError('Duplicate pinyin')
    return rows

def prepare(folder,fetch):
    OUT.mkdir(exist_ok=True,parents=True)
    vocab,_=eval12.vocabulary([ROOT.parent/'MoyuIME/dictionary'/f'{n}.dict.yaml' for n in ('8105','base')])
    used={p.replace(' ','') for _,_,p in challenge()}
    for split in ('dev','test'):
        used.update(code for _,_,_,code,_ in eval14.old.source(split))
    clean,close=simplify()
    rows=[]
    totals=Counter()
    try:
        for name in FILES:
            lines=source(folder,name,fetch)
            totals['source']+=len(lines)
            for text in lines:
                text=unicodedata.normalize('NFKC',text).strip().strip('。！？?!.，,、~…')
                if not 5<=len(text)<=16 or not re.fullmatch('[一-鿿]+',text):continue
                s=clean(text)
                if not MARKS.search(s):continue
                totals['style']+=1
                parts=eval12.segment(s,vocab)
                if not all(p for _,_,p in parts):continue
                py=' '.join(p for _,_,p in parts)
                code=py.replace(' ','')
                if code in used:continue
                used.add(code)
                rows.append((name,s,py))
    finally:
        close()
    # Exclude even substring matches in the original local training files.
    targets={w for _,w,_ in rows}
    stems={w[:5] for w in targets}
    overlap=set()
    for folder in (ROOT/'build/split',ROOT/'build/split13'):
        for file in folder.glob('*.train.txt'):
            for s in file.read_text().split():
                for i in range(len(s)-4):
                    if s[i:i+5] in stems:
                        for j in range(i+5,min(i+16,len(s))+1):
                            if s[i:j] in targets:overlap.add(s[i:j])
    totals['overlap']=len(overlap)
    rows=[r for r in rows if r[1] not in overlap]
    totals['kept']=len(rows)
    totals.update(r[0] for r in rows)
    path=OUT/'public.json'
    eval12.frozen_json(path,dict(recipe=RECIPE,counts=dict(totals),items=rows))
    print(dict(totals),sha256(path.read_bytes()).hexdigest())

def zai_cases():
    """Evaluate natural occurrences of 在 and 再 without picking by model output."""
    vocab,_=eval12.vocabulary([ROOT.parent/'MoyuIME/dictionary'/f'{n}.dict.yaml'
                               for n in ('8105','base')])
    used={p.replace(' ','') for _,_,p in challenge()}
    for split in ('dev','test'):
        used.update(code for _,_,_,code,_ in eval14.old.source(split))
    used.update(p.replace(' ','') for _,_,p in json.loads((OUT/'public.json').read_bytes())['items'])
    for split in ('dev','test'):
        selected=[]
        for category,limit in [('再',150),('在',300)]:
            pool=[]
            for folder in ('split','split13'):
                for path in sorted((ROOT/'build'/folder).glob('*.'+split+'.txt')):
                    if path.name.startswith('tech.'):continue
                    for i,line in enumerate(path.read_text().splitlines()):
                        for s in line.split():
                            if not 5<=len(s)<=15 or s.count('再')+s.count('在')!=1 or category not in s:continue
                            if '现在' in s or '存在' in s:continue
                            parts=eval12.segment(s,vocab)
                            if not all(p for _,_,p in parts):continue
                            py=' '.join(p for _,_,p in parts)
                            pool.append((eval12.digest('zai-set-v1/'+s),path.name,i,s,py))
            seen=set()
            for _,name,i,s,py in sorted(pool):
                code=py.replace(' ','')
                if (name,i) in seen or code in used:continue
                used.add(code)
                selected.append([name,s,py])
                seen.add((name,i))
                if len(seen)==limit:break
        eval12.frozen_json(OUT/f'{split}.zai.json',selected)
        print(split,len(selected))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--input',type=Path,default=OUT)
    parser.add_argument('--fetch',action='store_true',help='Fetch the two pinned public files once, without keeping the originals')
    args=parser.parse_args()
    prepare(args.input,args.fetch)
    zai_cases()
