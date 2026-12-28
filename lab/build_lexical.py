#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile Ubuntu pronunciation priors from the stock, unpersonalized dictionary.

Only public static lexical keys are probed. No trial prompts, app context,
evaluation cases, corrections, or user-ranked predictions are inputs.
"""
import ctypes as C
import hashlib
import json
import multiprocessing as mp
from pathlib import Path
import sqlite3
import struct
import sys
from collections import Counter
import tempfile
import os

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from lab import stock as lib

def vocabulary():
    codes=Counter()
    db=sqlite3.connect((ROOT/'language.sqlite').as_uri()+'?mode=ro&immutable=1',uri=True)
    for code,entries in db.execute("SELECT code,payload FROM words"):
        freq=sum(e[2]+(200 if e[3] else 1) for e in json.loads(entries))
        if len(code)<=16:
            codes[code]+=freq
            for i in range(1,len(code)):
                codes[code[:i]]+=min(20,freq)*.4
    db.close()
    for w,py,_ in json.loads((ROOT/'noisy.json').read_bytes())['terms']:
        code=py.replace(' ','')
        for i in range(1,len(code)+1):codes[code[:i]]+=50
    for line in (ROOT/'core/replies.tsv').read_text().splitlines():
        if line and not line.startswith('#'):
            code=line.split('\t')[1].replace(' ','')
            for i in range(1,len(code)+1):codes[code[:i]]+=50
    for code,_ in json.loads((ROOT/'syllables.json').read_bytes()):
        for i in range(1,len(code)+1):codes[code[:i]]+=10000
    return sorted(k for k,v in codes.items() if v>=2 and k.isascii() and k.isalpha() and k.islower())

def worker(keys):
    with tempfile.TemporaryDirectory() as tmp:
        # Reproduce only public system and network dictionary import.
        fields=('binary format version:', 'model data version:', 'database format:')
        header=[line for line in lib.TABLE_HEADER if line.startswith(fields)]
        (Path(tmp)/'user.conf').write_text('\n'.join(header)+'\n')
        ctx=lib.init(os.fsencode(lib.SYSTEM),os.fsencode(tmp))
        if not ctx:raise RuntimeError('No system tables')
        obj=object.__new__(lib.Dictionary)
        obj.context=ctx
        obj._load_local_words()
        lib.options(ctx,lib.INCOMPLETE|lib.DIVIDE|lib.RESPLIT|lib.ADJUST|lib.CORRECT)
        inst=lib.allocate(ctx)
        out=[]
        try:
            for key in keys:
                lib.reset(inst)
                if lib.parse(inst,key.encode())!=len(key):continue
                if not lib.guess(inst):continue
                lib.candidates(inst,0,lib.SORT)
                count=lib.U()
                lib.count(inst,C.byref(count))
                if not count.value:continue
                aux=lib.P()
                spelling=key
                if lib.aux(inst,len(key),C.byref(aux)) and aux:
                    candidate=C.string_at(aux).decode().replace('|','').strip()
                    if candidate.replace(' ','')==key:spelling=candidate
                if aux:lib.free(aux)
                entries=[]
                # Unigram and short-phrase priors only, no enhanced model or
                # completed prediction. The core adds its own alternatives.
                for i in range(min(count.value,12)):
                    ptr=lib.P();kind=lib.I();s=lib.S()
                    if not lib.candidate(inst,i,C.byref(ptr)) or not ptr:break
                    if not lib.value(inst,ptr,C.byref(s)) or not s.value:break
                    if not lib.candidate_type(inst,ptr,C.byref(kind)):break
                    word=s.value.decode()
                    used=lib.choose(inst,0,ptr)
                    if (not 0<used<=len(key) or not 0<len(word)<=8
                        or any(not 0x3400<=ord(c)<=0xffff for c in word)):break
                    entries.append(struct.pack('<BBB',used,kind.value==1,len(word))+word.encode('utf-16le'))
                if len(entries)<min(10,count.value):continue
                out.append(struct.pack('<BBB',len(key),len(spelling),len(entries))+
                           key.encode()+spelling.encode()+b''.join(entries))
        finally:
            lib.release(inst)
            lib.fini(ctx)
    return b''.join(out)

def main():
    codes=vocabulary()
    print('Static public reading keys',len(codes),flush=True)
    blocks=[codes[i:i+256] for i in range(0,len(codes),256)]
    data=bytearray()
    with mp.Pool(2) as pool:
        for i,result in enumerate(pool.imap(worker,blocks)):
            data.extend(result)
            if i%30==0:print(i+1,'of',len(blocks),len(data),flush=True)
    dest=ROOT/'lexical.bin'
    dest.write_bytes(b'DEVLEX01'+hashlib.sha256((ROOT/'dictionary.bin').read_bytes()).digest()+data)
    print('Lexicon bytes',dest.stat().st_size,hashlib.sha256(dest.read_bytes()).hexdigest())

if __name__=='__main__':main()
