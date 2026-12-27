#!/usr/bin/python3
"""Train interpolated pinyin n-grams offline, reusing the 1.3 training partition only."""
from collections import Counter
from hashlib import sha256
import json
from math import log
from pathlib import Path
import struct
import tempfile

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'build/nn'


def main():
    vocab=(ROOT/'syllables.json').read_bytes()
    if vocab!=(DATA/'vocab.json').read_bytes():
        raise ValueError('Run lab/prepare13.py --encode-only with the matching vocabulary')
    groups=json.loads(vocab)
    token_to_group=[0]
    uni,bi,tri=Counter(),Counter(),Counter()
    for i,(_,letters) in enumerate(groups,1):
        token_to_group.extend([i]*len(letters))
    if len(groups)>511:
        raise ValueError('Too many phonetic groups')
    for line in (DATA/'train.ids').open():
        a=b=0
        for token in line.split():
            c=token_to_group[int(token)]
            uni[c]+=1
            bi[b,c]+=1
            tri[a,b,c]+=1
            a,b=b,c
        bi[b,0]+=1
        tri[a,b,0]+=1
    # Rows are indexed by 9-bit syllables. Back off through successively
    # shorter histories when a context is rare. Zero is the boundary token.
    uni[0]=sum(n for (a,b),n in bi.items() if b==0)
    u=[(uni[i]+1)/(sum(uni.values())+len(groups)+1) for i in range(len(groups)+1)]
    p2={(b,c):(n+50*u[c])/(uni[b]+50) for (b,c),n in bi.items() if n>=2}
    p3={}
    for (a,b,c),n in tri.items():
        if n<2 or b==0:
            continue
        shorter=p2.get((b,c),u[c])
        p3[(a<<18)|(b<<9)|c]=(n+10*shorter)/(bi[a,b]+10)
    with tempfile.NamedTemporaryFile(dir=ROOT,delete=False) as f:
        f.write(b'HSMWspell1')
        f.write(sha256(vocab).digest())
        f.write(struct.pack('<II',len(u),len(p3)))
        for sound,_ in groups:
            f.write(sound.encode('ascii').ljust(8,b'\0'))
        for b in range(len(u)):
            f.write(struct.pack('<%df'%len(u),*(log(p2.get((b,c),u[c])) for c in range(len(u)))))
        for key in sorted(p3):
            f.write(struct.pack('<If', key, log(p3[key])))
    target=ROOT/'spelling.bin'
    Path(f.name).replace(target)
    print('Tokens',sum(uni.values())-uni[0],'bigrams',len(p2),'trigrams',len(p3),'bytes',target.stat().st_size)
    print(sha256(target.read_bytes()).hexdigest())


if __name__=='__main__':
    main()
