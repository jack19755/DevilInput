# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline semantic evidence from confirmed, completed clauses only."""
import ctypes as C
from hashlib import sha256
import json
import math
import os
from pathlib import Path

ROOT=Path(__file__).resolve().parent
T=C.c_uint16
WINDOW=32

class DiscourseLM:
    def __init__(self, nn, root=ROOT):
        self.handle=None
        info=json.loads((root/'discourse.json').read_bytes())
        if (info['architecture']!='clause_cbow_tanh_v1' or info['window']!=WINDOW
                or info['hidden']!=48):
            raise ValueError('Incompatible discourse model')
        for name in ('discourse.nn','syllables.json'):
            if sha256((root/name).read_bytes()).hexdigest()!=info['parameters'][name]:
                raise ValueError('Mismatched discourse model')
        self.words=tuple(info['words'])
        if not 3<=len(self.words)<=512 or self.words[0]!='':
            raise ValueError('Unexpected vocabulary')
        self.groups={tuple(py.split()):tuple(group) for py,group in info['groups'].items()}
        valid=[]
        for reading,group in self.groups.items():
            if len(group)<2 or not 2<=len(reading)<=4:raise ValueError('Bad group')
            for word in group:
                if len(word)!=len(reading) or any(pair not in nn.outputs for pair in zip(word,reading)):
                    raise ValueError('Unverified reading')
                valid.append(word)
        if sorted(valid)!=list(self.words[1:]) or len(valid)!=len(set(valid)):
            raise ValueError('Inconsistent output labels')
        self.lib=lib=nn.native
        lib.discourse_open.argtypes=(C.c_char_p,C.POINTER(T),C.c_int,C.c_int)
        lib.discourse_open.restype=C.c_void_p
        lib.discourse_close.argtypes=(C.c_void_p,)
        lib.discourse_close.restype=None
        lib.discourse_predict.argtypes=(C.c_void_p,C.POINTER(T),C.c_int,C.POINTER(C.c_float),C.c_int)
        lib.discourse_predict.restype=C.c_int
        labels=''.join(w+'\0' for w in self.words)
        names=(T*len(labels))(*map(ord,labels))
        self.handle=lib.discourse_open(os.fsencode(root/'discourse.nn'),names,len(names),len(self.words))
        if not self.handle:raise ValueError('Unreadable discourse weights')

    def close(self):
        if self.handle:
            self.lib.discourse_close(self.handle)
            self.handle=None

    def predict(self, earlier):
        # No query caches. A delimiter never becomes an embedding or an
        # artificial two-character word between separate sentences.
        n=sum(map(len,earlier))
        if not self.handle or not 3<=n<=WINDOW or len(earlier)>n:return {}
        s='。'.join(earlier)
        if any(not ('一'<=c<='鿿' or c=='。') for c in s):return {}
        past=(T*len(s))(*map(ord,s))
        values=(C.c_float*len(self.words))()
        if self.lib.discourse_predict(self.handle,past,len(s),values,len(values))!=len(values):
            return {}
        if not all(map(math.isfinite,values)):return {}
        return dict(zip(self.words,values))

    @staticmethod
    def choose(scores, options):
        if not scores:return None
        ranked=sorted(options,key=scores.get,reverse=True)
        best=scores[ranked[0]]
        if best<2.6 or best<scores[ranked[1]]+2.4 or best<max(scores.values())-3.0:
            return None
        return ranked[0]
