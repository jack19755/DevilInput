#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Convert unpersonalized Debian/Ubuntu format-7 phrase data into a compact
read-only word graph. Requires Python 3, libpinyin-data (format 7) and
libdb-5.3 on the build machine. No IME APIs or user dictionaries are read.
Optionally add ibus-libpinyin network.txt (a static vocabulary file) and
the project's precomputed language.sqlite statistics with --daily.

The runtime only needs the generated binary. See also core/lattice.hpp.
The static upstream phrase data is GPL-3+ (see the package copyright file).
"""
from array import array
from collections import defaultdict
from pathlib import Path
import argparse
import ctypes as C
import math
import os
import struct
import sys
import sysconfig
from tempfile import NamedTemporaryFile

DEFAULT = Path('/usr/lib')/sysconfig.get_config_var('MULTIARCH')/'libpinyin/data'
EXTRA = Path('/usr/share/ibus-libpinyin/network.txt')
ROOT = Path(__file__).resolve().parents[1]
LIBRARIES = ('gb_char','gbk_char','opengram','merged')
# Lower five bits of the phonetic key identify the initial.
INITIALS = [''] + 'b c ch d f h g k j m n l r p q s sh t w x y z zh'.split()
FINALS = {1:'i',2:'u',3:'v',4:'a',5:'ia',6:'ua',8:'ai',10:'uai',12:'an',13:'ian',14:'uan',
          15:'uan',16:'ang',17:'iang',18:'uang',20:'ao',21:'iao',24:'e',25:'ie',27:'ve',32:'ei',
          34:'ui',36:'en',38:'un',39:'un',40:'eng',44:'er',48:'ng',52:'o',53:'o',54:'uo',
          56:'ong',57:'iong',60:'ou',61:'iu',64:'in',68:'ing'}

def spelling(code):
    initial, final = INITIALS[code&31], code>>5
    if initial=='y':
        return {1:'yi',3:'yu',5:'ya',13:'yan',15:'yuan',17:'yang',21:'yao',25:'ye',27:'yue',
                39:'yun',53:'yo',57:'yong',61:'you',64:'yin',68:'ying'}[final]
    if initial=='w':
        return {2:'wu',6:'wa',10:'wai',14:'wan',18:'wang',34:'wei',38:'wen',54:'wo',56:'weng'}[final]
    tail=FINALS[final]
    if initial in ('j','q','x'):tail=tail.replace('v','u')
    return initial+tail

def phrases(folder):
    for lib,name in enumerate(LIBRARIES,1):
        data=(folder/(name+'.bin')).read_bytes()
        size,_,freq,head,start,end=struct.unpack_from('<6I',data)
        if size+8!=len(data) or head!=17 or end!=size or data[24]!=35 or data[start+7]!=35:
            raise ValueError('Wrong static dictionary format: '+name)
        total=0
        for idx in range(1,(start-18)//4):
            off=struct.unpack_from('<I',data,25+idx*4)[0]
            if not off:continue
            pos=off+start+8
            length,n,count=struct.unpack_from('<BBI',data,pos)
            pos+=6
            if not (1<=length<=32 and n>0):raise ValueError('Invalid phrase')
            text=data[pos:pos+4*length].decode('utf-32le')
            pos+=4*length
            readings=[]
            for _ in range(n):
                keys=struct.unpack_from('<%dH'%length,data,pos)
                pos+=2*length
                prior=struct.unpack_from('<I',data,pos)[0]
                pos+=4
                readings.append((tuple(map(spelling,keys)),prior))
            total+=count
            yield lib<<24|idx,text,count,readings
        if total!=freq:raise ValueError('Unexpected unigram count: '+name)

def bigrams(path):
    # Berkeley DB 1.85 compatibility reader, read-only hash table.
    db=C.CDLL('libdb-5.3.so')
    p=C.c_void_p
    class Field(C.Structure):
        _fields_=[('ptr',p),('size',C.c_size_t)]
        def data(self):return C.string_at(self.ptr,self.size)
    field=C.POINTER(Field)
    class DB(C.Structure):
        _fields_=[('type',C.c_int),('close',C.CFUNCTYPE(C.c_int,p)),
                  ('delete',p),('get',p),('put',p),
                  ('seq',C.CFUNCTYPE(C.c_int,p,field,field,C.c_uint))]
    op=db.__db185_open
    op.argtypes=(C.c_char_p,C.c_int,C.c_int,C.c_int,p)
    op.restype=C.POINTER(DB)
    handle=op(os.fsencode(path),os.O_RDONLY,0,1,None)
    if not handle:raise ValueError('Cannot open public bigram data')
    k,v=Field(),Field()
    try:
        flag=3  # R_FIRST
        while True:
            result=handle.contents.seq(handle,C.byref(k),C.byref(v),flag)
            if result==1:break
            if result:raise ValueError('Cannot read bigram data')
            flag=7  # R_NEXT
            payload=v.data()
            if k.size!=4 or len(payload)<4 or len(payload)%8!=4:raise ValueError('Bad bigram record')
            yield int.from_bytes(k.data(),'little'),payload
    finally:
        handle.contents.close(handle)

def adapt(database,words,freq,add,pronunciation):
    """Interpolate public conversation counts with the static news vocabulary.
    'words' rows contain overlapping substrings, not pre-segmented tokens.
    Use shorter windows and the larger of forward/reverse counts for each
    adjacent pair. Low support edges stay on the original backoff model.
    """
    import json
    import sqlite3
    from contextlib import closing
    uri=database.resolve().as_uri()+'?mode=ro&immutable=1'
    token={s:i for i,s in enumerate(words)}
    valid={s for pattern in pronunciation for s in pattern}
    # ~2.8M overlapping character/word counts vs ~51M system tokens.
    # With this weight conversational usage supplies ~40% of the unigram mass.
    weight=12
    links=defaultdict(dict)
    def link(a,b,count):
        if count<3:return
        i,j=token.get(a),token.get(b)
        if i and j:links[i][j]=max(links[i].get(j,0),count*weight)
    with closing(sqlite3.connect(uri,uri=True)) as db:
        _,counts=json.loads(db.execute("SELECT payload FROM lm WHERE prefix=''").fetchone()[0])
        for s,c in counts.items():
            if s in token:freq[token[s]]+=c*weight
        def rows():
            for payload, in db.execute('SELECT payload FROM words ORDER BY code'):
                yield from json.loads(payload)
        for s,py,c,role,*_ in rows():
            if s in token:
                freq[token[s]]+=c*weight
            elif c>=3 or role==3:
                pattern=tuple(py.split())
                if len(s)!=len(pattern) or not 1<=len(s)<=16 or not all(k in valid for k in pattern):continue
                token[s]=len(words)
                add(s,c*weight,[(pattern,100)])
        for s,_,_,_,before,after,*_ in rows():
            if s not in token:continue
            for key,c in before.items():
                if len(key)<=2:link(key,s,c)
            for key,c in after.items():
                if len(key)<=2:link(s,key,c)
        for s,payload in db.execute('SELECT prefix,payload FROM lm WHERE length(prefix)=1'):
            for key,c in json.loads(payload)[1].items():
                link(s,key,c)
    return links

def build(folder,network,output,daily=None):
    if sys.byteorder!='little' or array('I').itemsize!=4:
        raise RuntimeError('Requires little endian 32-bit uint')
    cfg=dict(line.split(':',1) for line in (folder/'table.conf').read_text().splitlines() if ':' in line)
    if cfg.get('binary format version')!='7' or cfg.get('database format')!='BerkeleyDB':
        raise ValueError('Requires the unpersonalized version 7 Berkeley DB files')
    blend=float(cfg['lambda parameter'])
    words=['']
    freq=[0]
    ids={1:0}  # start-of-sentence pseudo token
    pronunciation=defaultdict(list)
    def add(text,count,pairs):
        idx=len(words)
        if idx>=1<<18:raise ValueError('Token vocabulary too large')
        words.append(text)
        freq.append(count)
        total=sum(n for _,n in pairs)
        for sounds,n in pairs:
            if n>0:pronunciation[sounds].append((idx,math.log(n/total)))
    for key,text,count,pairs in phrases(folder):
        ids[key]=len(words)
        add(text,count,pairs)
    if network and network.is_file():
        known=set(words)
        for line in network.read_text().splitlines():
            row=line.split()
            if line.startswith('#') or len(row)!=3 or row[0] in known or not row[2].isdigit():continue
            sounds=tuple(row[1].split("'"))
            if len(sounds)!=len(row[0]) or len(sounds)>16 or any(not s.isascii() or not s.isalpha() or len(s)>7 for s in sounds):continue
            add(row[0],max(int(row[2]),1),[(sounds,100)])
    links=adapt(daily,words,freq,add,pronunciation) if daily else {}
    syllables=sorted({s for pattern in pronunciation for s in pattern})
    syid={s:i+1 for i,s in enumerate(syllables)}
    children=defaultdict(dict)
    terminal=defaultdict(list)
    nextid=1
    for pattern,options in pronunciation.items():
        node=0
        for sound in pattern:
            p=syid[sound]
            if p not in children[node]:
                children[node][p]=nextid
                nextid+=1
            node=children[node][p]
        terminal[node].extend(sorted(options,key=lambda x:-freq[x[0]]))
    del pronunciation
    # Breadth-first order makes each parent's child list contiguous.
    nodes=bytearray();terms=bytearray()
    queue=[(0,0)]
    for p,src in queue:
        nodes.extend(struct.pack('<III',p,len(queue),len(terms)//8))
        queue.extend(sorted(children.get(src,{}).items()))
        for item in terminal.get(src,[]):terms.extend(struct.pack('<If',*item))
    nodes.extend(struct.pack('<III',0,len(queue),len(terms)//8))
    del terminal,children
    rows=[None]*len(words)
    for k,payload in bigrams(folder/'bigram.db'):
        if k in ids:rows[ids[k]]=payload
    big=array('I')
    high=array('I')
    token=bytearray()
    text=bytearray()
    # Each row uses 18 bits for its target ID and 14 bits for its count.
    # The lower 13 count bits are direct or an index into the sparse tail,
    # preserving large counts without floating-point rounding.
    for idx,(w,count,payload) in enumerate(zip(words,freq,rows)):
        support=int.from_bytes(payload[:4],'little') if payload else 0
        changes=links.get(idx,{})
        token.extend(struct.pack('<IIII',len(text)//4,len(big),count,support+sum(changes.values())))
        text.extend(w.encode('utf-32le'))
        if not payload and not changes:continue
        row=changes.copy()
        total=0
        if payload:
            for target,c in struct.iter_unpack('<II',memoryview(payload)[4:]):
                total+=c
                key=ids.get(target,0)
                if key:row[key]=row.get(key,0)+c
        for key,c in sorted(row.items()):
            if c>=8192:
                c0=c;c=8192+len(high);high.append(c0)
                if c>=16384:raise ValueError('Bigram overflow')
            big.append((key<<14)|c)
        if total!=support:raise ValueError('Invalid bigram count sum')
    token.extend(struct.pack('<IIII',len(text)//4,len(big),0,0))
    suffix=array('I',sorted(range(1,len(words)),key=words.__getitem__))
    header=struct.pack('<8s8If',b'DVLAT001',len(syllables),len(words),len(queue),len(terms)//8,len(text)//4,
                       len(big),len(high),sum(freq),blend)
    output.parent.mkdir(parents=True,exist_ok=True)
    # Existing decoders may still have an earlier copy mmap'ed. Replacing
    # the directory entry keeps those mappings valid until their last close.
    with NamedTemporaryFile(dir=output.parent,delete=False) as out:
        temp=Path(out.name)
        try:
            out.write(header)
            for s in syllables:
                out.write(struct.pack('<8s',s.encode('ascii')))
            for buf in (nodes,terms,token,text,big,high,suffix):
                out.write(buf)
            out.close()
            temp.replace(output)
        finally:
            temp.unlink(missing_ok=True)
    print(dict(syllables=len(syllables),tokens=len(words),nodes=len(queue),bigrams=len(big),large_counts=len(high),
               bytes=output.stat().st_size))

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--tables',type=Path,default=DEFAULT)
    ap.add_argument('--network',type=Path,default=EXTRA,help='Static slang vocabulary file')
    ap.add_argument('--no-network-words',dest='network',action='store_const',const=None)
    ap.add_argument('--output',type=Path,default=ROOT/'lattice.bin')
    ap.add_argument('--daily',type=Path,help='Optional project-trained language.sqlite')
    opt=ap.parse_args()
    build(opt.tables,opt.network,opt.output,opt.daily)
