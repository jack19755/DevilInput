#!/usr/bin/python3
"""Local text preparation for the 1.6 homophone model. No fetches or IME calls."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'lab'))
import prepare13
from prepare12 import simplify, HAN, BLOCK
from eval12 import frozen_json

B=ROOT/'build'
OUT=B/'disamb'
FOLDERS={'chat':'chat17','prompt':'assistant17','extra':'extra17','reply':'assistant17'}
MAX_SIZE=64
PII=re.compile(r'(?:电话号|手机号|身份证|银行卡号|真实姓名|家庭地址|住址|门牌号|我的微信|联系我|加微信|QQ|电邮|邮箱地址|用户名是|账号是|密钥是|密码是|加[微群]|扫码|转发微博|回复说|下载地址|[a-zA-Z0-9_./-]{14,}|[零〇一二三四五六七八九幺]{7,})',re.I)
NOISE=re.compile(r'(.)\1{3,}|(.{2,5})\1{2,}')

def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def vocabulary():
    lex,groups,ids=prepare13.build_vocab(ROOT.parent/'MoyuIME/dictionary')
    if groups != json.loads((ROOT/'syllables.json').read_bytes()):
        raise ValueError('The current model vocabulary is incompatible')
    with (OUT/'lex.tsv').open('w') as f:
        for w,(cost,py) in sorted(lex.items()):
            print(w,cost,*(ids[p] for p in zip(w,py.split())),file=f)
    (OUT/'groups.txt').write_text(' '.join(str(len(g)) for _,g in groups)+'\n')
    print('Offline pronunciation inventory:',len(lex),len(ids),flush=True)

def filter_source(source):
    folder=B/'expand'/FOLDERS[source]
    clean,close=simplify()
    try:
        metadata={}
        for split in ('dev','test','train'):
            path=folder/(source+('.'+split if split!='train' else '')+'.txt')
            if split!='train' and not path.exists():continue
            fn=OUT/f'{source}.{split}.txt'
            counts=Counter()
            with path.open() as inp,fn.open('w') as output:
                batch=[]
                def flush():
                    if not batch:return
                    for line in clean('\n'.join(batch)).split('\n'):
                        # Each punctuation break starts a new prediction segment.
                        for s in HAN.findall(line):
                            if len(s)<2 or len(s)>MAX_SIZE or NOISE.search(s):continue
                            output.write(s+'\n')
                            counts['spans']+=1
                            counts['chars']+=len(s)
                    batch.clear()
                for line in inp:
                    counts['lines']+=1
                    text=unicodedata.normalize('NFKC',line.strip())
                    if BLOCK.search(text) or PII.search(text):continue
                    batch.append(text)
                    if len(batch)>=256:flush()
                flush()
            metadata[split]=dict(counts,source=digest(path),clean=digest(fn))
            print(source,split,dict(counts),flush=True)
        frozen_json(OUT/f'{source}.json',metadata)
    finally:
        close()

if __name__=='__main__':
    OUT.mkdir(parents=True,exist_ok=True)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vocabulary',action='store_true')
    parser.add_argument('sources',nargs='*')
    a=parser.parse_args()
    if a.vocabulary:vocabulary()
    for source in a.sources:filter_source(source)
