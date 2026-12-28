# SPDX-License-Identifier: GPL-3.0-or-later
"""Process-local bridge to the same C++ decoder used by Windows TSF."""
import ctypes as C
from hashlib import sha256
import json
import os
from pathlib import Path

ROOT=Path(__file__).resolve().parent
CAPACITY=192

class Entry(C.Structure):
    _fields_=[('text', C.c_wchar*33), ('used', C.c_uint32), ('sentence', C.c_uint32)]

class Page:
    __slots__=('spelling','rows','count')
    def __init__(self):
        self.rows=(Entry*CAPACITY)()
        self.spelling=''
        self.count=0

class SharedCore:
    """Only dictionary data lives on this object. Each lookup owns its page."""
    def __init__(self,root=ROOT,*,standalone=False):
        # An optional priority overlay preserves Ubuntu's existing vocabulary.
        info=json.loads((root/'core.json').read_bytes())
        def matches(name):
            digest=sha256()
            with (root/name).open('rb') as stream:
                for block in iter(lambda:stream.read(256*1024),b''):
                    digest.update(block)
            return digest.hexdigest()==info['sha256'][name]
        if info['format']!=3 or not all(matches(f) for f in (
                'dictionary.bin','syllables.json','lattice.bin','characters.json','english.txt')):
            raise ValueError('Incompatible shared lexicon')
        self.characters=json.loads((root/'characters.json').read_bytes())
        self.priors=not standalone and matches('lexical.bin')
        lib=self.lib=C.CDLL(str(root/'hunshi_neural.so'))
        lib.devil_open.argtypes=(C.c_char_p,C.c_int)
        lib.devil_open.restype=C.c_void_p
        lib.devil_speller.argtypes=(C.c_void_p,)
        lib.devil_speller.restype=C.c_void_p
        lib.devil_close.argtypes=(C.c_void_p,)
        lib.devil_close.restype=None
        lib.devil_query.argtypes=(C.c_void_p,C.c_char_p,C.c_wchar_p,C.c_int,
                                  C.POINTER(Entry),C.c_int,C.c_char_p,C.c_size_t,
                                  C.c_void_p,C.c_void_p,C.c_void_p)
        lib.devil_query.restype=C.c_int
        self.handle=lib.devil_open(os.fsencode(root),self.priors)
        if not self.handle:raise ValueError('Unable to load shared decoder')

    def query(self,raw,prefix='',*,standalone=False,networks=None,seeds=False):
        if not self.handle or not raw or len(raw)>96 or not raw.isascii():return None
        if not seeds and not standalone and not networks and (not self.priors or len(raw)>16 or "'" in raw):return None
        page=Page()
        buf=C.create_string_buffer(193)
        mode=3 if seeds else 2 if networks else int(standalone)
        pointers=networks or (None,None,None)
        n=self.lib.devil_query(self.handle,raw.encode(),prefix,mode,
                               page.rows,CAPACITY,buf,len(buf),*pointers)
        if n<=0:return None
        if n>CAPACITY:raise ValueError('Invalid candidate batch')
        page.count=n
        page.spelling=buf.value.decode('ascii')
        return page

    def close(self):
        if self.handle:
            self.lib.devil_close(self.handle)
            self.handle=None
