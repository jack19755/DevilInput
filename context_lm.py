"""Read-only local scoring for a complete, unmodified pinyin composition."""
import ctypes as C
from hashlib import sha256
import json
import math
import os
from pathlib import Path

ROOT=Path(__file__).resolve().parent
T=C.c_uint16
MAX_SEEDS=6
SLOTS=16
WINDOW=10


class ContextLM:
    def __init__(self,nn,root=ROOT):
        meta=json.loads((root/'context.json').read_bytes())
        if meta['architecture']!='masked_hanzi_conditional_v1' or meta['window']!=WINDOW:
            raise ValueError('Incompatible model metadata')
        for name in ('context.nn','syllables.json'):
            if sha256((root/name).read_bytes()).hexdigest()!=meta['parameters'][name]:
                raise ValueError('Mismatched context model')
        self.nn=nn
        self.native=lib=nn.native
        lib.context_open.argtypes=(C.c_char_p,C.c_int,C.POINTER(T))
        lib.context_open.restype=C.c_void_p
        lib.context_close.argtypes=(C.c_void_p,)
        lib.context_close.restype=None
        lib.context_search.argtypes=(C.c_void_p,C.POINTER(T),C.POINTER(T),C.c_int,C.POINTER(T),
                                      C.c_int,C.c_int,C.POINTER(T),C.POINTER(C.c_float))
        lib.context_search.restype=C.c_int
        groups=json.loads((root/'syllables.json').read_bytes())
        sizes=(T*len(groups))(*(len(group) for _,group in groups))
        self.handle=lib.context_open(os.fsencode(root/'context.nn'),len(groups),sizes)
        if not self.handle:raise ValueError('Unreadable context model')

    def close(self):
        if self.handle:
            self.native.context_close(self.handle)
            self.handle=None

    def search(self,parts,prefix,seeds):
        n=len(parts)
        if not self.handle or not 2<=n<=32 or not seeds:return []
        prev=(T*WINDOW)()
        for i,ch in enumerate(reversed(prefix[-WINDOW:])):
            lookup=self.nn.by_hanzi.get(ch,{})
            if len(lookup)==1:prev[WINDOW-1-i]=next(iter(lookup.values()))
        pys=(T*n)(*(self.nn.syllable[x] for x in parts))
        data=[]
        for word in seeds[:MAX_SEEDS]:
            if len(word)!=n:continue
            tokens=[self.nn.outputs.get(pair) for pair in zip(word,parts)]
            if all(tokens):data.extend(tokens)
        if not data:return []
        out=(T*(SLOTS*n))()
        scores=(C.c_float*(2*SLOTS))()
        count=self.native.context_search(self.handle,prev,pys,n,(T*len(data))(*data),
                                         len(data)//n,SLOTS,out,scores)
        if not 1<=count<=SLOTS:raise ValueError('Context prediction failed')
        rows=[]
        for i in range(count):
            phrase=''.join(self.nn.letters[k] for k in out[i*n:(i+1)*n])
            a,b=scores[2*i:2*i+2]
            if (len(phrase)!=n or not all(pair in self.nn.outputs for pair in zip(phrase,parts))
                    or not math.isfinite(a+b)):
                raise ValueError('Invalid context hypothesis')
            rows.append((phrase,a,b))
        return rows

    @staticmethod
    def lexical(text,phrases,cache):
        # Best non-overlapping coverage, using only the static 1.5 prior.
        # Cache scope is this call, never a user dictionary.
        best=[0.]
        for end in range(1,len(text)+1):
            score=best[-1]
            for width,scale in ((2,1.),(3,1.77),(4,2.46)):
                if end<width:
                    break
                piece=text[end-width:end]
                if piece not in cache:
                    cache[piece]=phrases.weight(piece)
                if cache[piece]:
                    score=max(score,best[end-width]+(2+cache[piece])*scale)
            best.append(score)
        return best[-1]

    def rank(self,parts,prefix,rows,phrases):
        incumbent=rows[0][0]
        # A longer composition has more independent word evidence. Keep
        # changes costlier for short fragments with several common readings.
        penalty,lexical=(.32,.10) if len(parts)>=5 else (.42,.075)
        scores=[]
        for word,full,bare in rows:
            changes=sum(a!=b for a,b in zip(incumbent,word))
            value=.90*full+.10*bare-penalty*changes
            scores.append((value,word))
        base=scores[0][0]
        pool=sorted(scores[1:],reverse=True)[:4]
        if not pool or pool[0][0]<base-2.0:
            return None
        # Only these five scores are used. No need to generate a second beam.
        # Limit the contribution from any one corpus.
        previous=dict(self.nn.search(parts,prefix,[incumbent]+[w for _,w in pool],score_only=True))
        cache={}
        old=self.lexical(incumbent,phrases,cache)
        ranked=[]
        for value,word in pool:
            gap=value-base
            gap+=.27*min(8,max(-8,previous[word]-previous[incumbent]))
            coverage=self.lexical(word,phrases,cache)-old
            gap+=lexical*min(12,max(-12,coverage))
            ranked.append((gap,word))
        return max(ranked)

    def propose(self,raw,spelling,prefix,seeds,phrases,*,short_stats=None):
        if not seeds:return None
        short=len(seeds[0])<5
        if short and (not short_stats or len(seeds[0])<3):return None
        parts=self.nn.align(raw,spelling,seeds[0],minimum=3)
        if not parts:return None
        if short:
            # A short complete composition can be an established word.
            # Protect explicit terms and readings with local lexical cues.
            if tuple(parts) in phrases.terms or '号' in seeds[0]:return None
            for row in short_stats._read('words',''.join(parts)) or ():
                if row[0]==seeds[0] and (row[3] or short_stats._score(row,prefix,'')[1]>=.85):
                    return None
        rows=self.search(parts,prefix,seeds)
        if not rows or rows[0][0]!=seeds[0]:return None
        decision=self.rank(parts,prefix,rows,phrases)
        if not decision:return None
        gap,word=decision
        if short and (gap<2.5 or phrases.weight(word)<phrases.weight(seeds[0])):
            return None
        if gap<-.45:return None
        # Recheck protected terminology and requests on a new reading.
        if phrases:
            word=phrases.technical(parts,word,prefix,seeds)
            word=phrases.contextual(parts,word,prefix)
            if phrases.dialogue_enabled:
                word=phrases.dialogue(parts,word,prefix)
        if (word!=seeds[0] and len(word)==len(parts)
                and all(pair in self.nn.outputs for pair in zip(word,parts))):
            return word, (0 if gap>=1.5 else 2)
        return None
