#!/usr/bin/python3
"""Compile a memory-mappable UTF-16 pinyin index for the Windows text service."""
import argparse
from array import array
from collections import Counter
from hashlib import sha256
import json
from math import log2
from pathlib import Path
import sqlite3
import struct
import sys

ROOT=Path(__file__).resolve().parents[1]
HASH=1<<18
SOURCES={'base':'1de30492140ebe050d221f29af612f8ec3c1e8045487c8777c89c131c8e715cb',
         '8105':'1f9a42b91dea6982baee2551981780271aeffd78876662b9c9f324e56b37b120'}

def bucket(text):
    value=0
    for c in text:
        value=(value*31+ord(c))&(HASH-1)
    return value

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('--dictionary',type=Path,default=ROOT.parent/'MoyuIME'/'dictionary')
    cli.add_argument('--models',type=Path,default=ROOT)
    cli.add_argument('--output',type=Path,default=ROOT/'build/windows/payload')
    args=cli.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    if sys.byteorder!='little' or array('I').itemsize!=4:raise RuntimeError('Requires little endian')
    vocab=(ROOT/'syllables.json').read_bytes()
    ids={}
    sound=['']
    groups=json.loads(vocab)
    chars=array('H',[0])
    for py,letters in groups:
        for ch in letters:
            ids[ch,py]=len(chars)
            sound.append(py)
            chars.append(ord(ch))
    words={}
    def add(text,py,score):
        parts=py.split()
        if not 1<=len(text)<=8 or len(parts)!=len(text):return
        try:tokens=tuple(ids[k] for k in zip(text,parts))
        except KeyError:return
        words[tokens]=max(score,words.get(tokens,0))
    for name,digest in SOURCES.items():
        data=(args.dictionary/(name+'.dict.yaml')).read_bytes()
        if sha256(data).hexdigest()!=digest:raise ValueError('Unexpected Rime snapshot: '+name)
        lines=iter(data.decode('utf-8-sig').splitlines())
        for line in lines:
            if line.strip()=='...':break
        for line in lines:
            fields=line.split('\t')
            if line.startswith('#') or len(fields)!=3 or not fields[-1].isdecimal():continue
            add(fields[0],fields[1],int(log2(1+int(fields[2]))*100))
    db=sqlite3.connect((args.models/'language.sqlite').resolve().as_uri()+'?mode=ro&immutable=1',uri=True)
    _,uni=json.loads(db.execute("select payload from lm where prefix=''").fetchone()[0])
    for value, in db.execute('select payload from words'):
        for w,py,count,role,*_ in json.loads(value):
            add(w,py,round(850+115*log2(1+count))+(1900 if role==3 else 0))
    db.close()
    for w,py,cues in json.loads((ROOT/'noisy.json').read_bytes())['terms']:
        if not cues:add(w,py,3400)
    for k,t in ids.items():
        w,py=k
        add(w,py,int(630+103*log2(1+uni.get(w,0))))
    # A compact stand-alone reply preference, plus readings needed by the UI.
    for line in (ROOT/'windows/replies.tsv').read_text().splitlines():
        if line and not line.startswith('#'):
            w,py=line.split('\t')
            add(w,py,4200)
    # Entry offset points to the first UTF-16 token. Candidate order inside
    # a bucket is descending prior, shared by full and initial lookups.
    buckets=[[] for _ in range(HASH)]
    pool=array('H')
    counts=Counter()
    for seq,freq in sorted(words.items(),key=lambda row:(-row[1],row[0])):
        reading=[sound[t] for t in seq]
        code=''.join(reading)
        initial=''.join(x[0] for x in reading)
        rec=(len(pool),freq,len(seq))
        pool.extend(seq)
        a=bucket(code)
        buckets[a].append(rec)
        if len(seq)>1 and initial!=code and bucket(initial)!=a:buckets[bucket(initial)].append(rec)
        counts[len(seq)]+=1
    offsets=array('I',[0])
    rows=bytearray()
    for batch in buckets:
        for offset,score,size in batch:rows.extend(struct.pack('<IHBB',offset,score,size,0))
        offsets.append(len(rows)//8)
    out=args.output/'dictionary.bin'
    with out.open('wb') as f:
        f.write(b'DEVILPY1'+sha256(vocab).digest())
        f.write(struct.pack('<5I',len(groups),len(chars),HASH,len(rows)//8,len(pool)))
        for py,letters in groups:
            f.write(struct.pack('<8sHH',py.encode('ascii'),len(letters),0))
        f.write(chars.tobytes())
        if len(chars)%2:f.write(b'\0\0')
        f.write(offsets.tobytes())
        f.write(rows)
        f.write(pool.tobytes())
    print(dict(entries=len(words),lengths=dict(counts),bytes=out.stat().st_size,
               sha256=sha256(out.read_bytes()).hexdigest()))

if __name__=='__main__':main()
