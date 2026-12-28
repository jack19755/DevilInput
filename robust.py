"""Local raw-letter to Hanzi transducer, with a bounded alignment search."""
import ctypes as C
from hashlib import sha256
import json
import math
from itertools import product
import os
from pathlib import Path
from spelling import preferences

ROOT=Path(__file__).resolve().parent
T=C.c_uint16
ROWS=32
WIDTH=32
HISTORY=8


class Robust:
    def __init__(self, neural, speller, root=ROOT):
        info=json.loads((root/'noisy.json').read_bytes())
        for name in ('noisy_fwd.nn','noisy_rev.nn','syllables.json','spelling.bin'):
            if sha256((root/name).read_bytes()).hexdigest()!=info['parameters'][name]:
                raise ValueError('Inconsistent noisy model')
        self.mixed={}
        self.topics=[]
        for word,py,cues in info['terms']:
            parts=py.split()
            if not 2<=len(parts)<=8 or len(parts)!=len(word) or any(
                    (ch,s) not in neural.outputs for ch,s in zip(word,parts)):
                continue
            if cues:
                self.topics.append((word,py,cues))
            for seq in product(*[(s,s[0]) for s in parts]):
                code=''.join(seq)
                if len(parts)<len(code)<sum(map(len,parts)):
                    self.mixed.setdefault(code,[]).append((word,py,cues))
        self.nn=neural
        self.speller=speller
        self.sounds=['']+[p for p,chars in json.loads((root/'syllables.json').read_bytes())
                          for _ in chars]
        self.lib=neural.native
        self.lib.noisy_open.argtypes=(C.c_char_p,C.c_char_p,C.c_void_p)
        self.lib.noisy_open.restype=C.c_void_p
        self.lib.noisy_close.argtypes=(C.c_void_p,)
        self.lib.noisy_close.restype=None
        self.lib.noisy_search.argtypes=(C.c_void_p,C.c_void_p,C.c_char_p,C.POINTER(T),
                                        C.POINTER(T),C.POINTER(C.c_float))
        self.lib.noisy_search.restype=C.c_int
        self.handle=self.lib.noisy_open(os.fsencode(root/'noisy_fwd.nn'),
                                        os.fsencode(root/'noisy_rev.nn'),speller.handle)
        if not self.handle:
            raise ValueError('Incompatible noisy network')

    def close(self):
        if self.handle:
            self.lib.noisy_close(self.handle)
            self.handle=None

    def search(self,raw,left):
        if (not self.handle or not self.speller.handle or not 4<=len(raw)<=64
                or not raw.isascii() or not raw.isalpha() or not raw.islower()):
            return []
        history=(T*HISTORY)()
        for i,ch in enumerate(reversed(left[-HISTORY:])):
            entries=self.nn.by_hanzi.get(ch,{})
            if len(entries)==1:
                history[HISTORY-1-i]=next(iter(entries.values()))
        result=(T*(ROWS*WIDTH))()
        scores=(C.c_float*(ROWS*6))()
        count=self.lib.noisy_search(self.handle,self.speller.handle,raw.encode(),
                                    history,result,scores)
        if not 0<=count<=ROWS:
            raise ValueError('Invalid noisy search')
        rows=[]
        for i in range(count):
            ids=[t for t in result[i*WIDTH:(i+1)*WIDTH] if t]
            parts=tuple(self.sounds[t] for t in ids)
            phrase=''.join(self.nn.letters[t] for t in ids)
            values=scores[6*i:6*i+6]
            if all(map(math.isfinite,values)):
                rows.append((phrase,parts,*values))
        return rows

    def prepare(self,raw,left,session=None):
        """Combine the joint log probabilities with backoff and lexical evidence."""
        rows=self.search(raw,left)
        if not rows:
            return []
        # Keep multiple readings. Discount the syllable prior here because
        # it was also used to extract the bounded set of possible alignments.
        reading={}
        for word,parts,prior,cost,phone,text,edits,abbr in rows:
            code=''.join(parts)
            if code==raw[:-1] and raw[-1]!=raw[-2]:
                continue
            # A missing final exposes far less phonetic evidence. Give the
            # corpus prior more weight for mixtures of multiple initials.
            value=.65*prior+(.33 if abbr>=2 else .45)*phone+.89*text
            reading.setdefault(parts,[]).append((value,word,edits,abbr))
        grouped=sorted(((max(v),p) for p,v in reading.items()),reverse=True)
        if not grouped:
            return []
        short={''.join(p) for _,p in grouped if len(p)<=4}
        # This half uses the immutable networks only, so it can overlap
        # libpinyin without touching the caller's SQLite connection or UI.
        votes={}
        for k,(_,parts) in enumerate(grouped[:3]):
            if len(parts)>=4:
                paths=self.nn.search(parts,left,[w for _,w,_,_ in reading[parts]],
                                     session=session,top_only=True)
                if paths:votes[k]=paths[0]
        return reading,grouped,short,votes

    def propose(self,raw,left,stats,*,prepared=None,session=None):
        if prepared is None:
            prepared=self.prepare(raw,left,session)
        if not prepared:return []
        reading,grouped,short,votes=prepared
        entries=stats._batch('words',short)
        choices={}
        def offer(score,phrase,py,forced=False):
            if phrase not in choices or score>choices[phrase][0]:
                choices[phrase]=(score,py,forced)
        for k,((best,word,edits,abbr),parts) in enumerate(grouped):
            py=' '.join(parts)
            code=''.join(parts)
            for score,phrase,_,_ in reading[parts]:
                offer(score,phrase,py)
            if k in votes:
                other,logp=votes[k]
                offer(best+.8+.44*logp,other,py)
            for item in entries.get(code) or ():
                if item[1]!=py:
                    continue
                total,signal,prior=stats._score(item,left,'')
                bonus=.48*prior+min(4.,.95*signal)
                offer(best+bonus-(0 if item[0]==word else 1.0),item[0],py)
            prefs=preferences(code,left,word)
            if prefs:
                offer(best+1.8,prefs[0],py)
        # A compact, human-reviewed technical lexicon also protects uncommon
        # words with little training support. Require a matching mix of full
        # syllables and initials, or an explicit contextual cue.
        peak=grouped[0][0][0]
        for word,py,cues in self.mixed.get(raw,()):
            if not cues or any(cue in left for cue in cues):
                offer(peak+5,word,py,True)
        if left:
            for word,py,cues in self.topics:
                if not any(cue in left for cue in cues):
                    continue
                if tuple(py.split()) in reading:
                    offer(peak+4.4,word,py,True)
        # Score the fluency of the best complete phrases. Length centering
        # prevents shorter expressions winning just for using fewer letters.
        ranked=sorted(choices.items(),key=lambda row:-row[1][0])[:8]
        cache=stats.prefetch([w for w,_ in ranked],left)
        out=[]
        for word,(score,py,forced) in ranked:
            lm=stats._sentence(word,left,cache)
            score+=.28*(lm+4.6*len(word))
            out.append((score,word,py,forced))
        return sorted(out,reverse=True)
