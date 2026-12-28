# SPDX-License-Identifier: GPL-3.0-or-later
"""FFI for a native model, per-field sessions and immutable result pages."""
import ctypes as C
from hashlib import sha256
import json
import os
from pathlib import Path
from weakref import finalize

ROOT = Path(__file__).resolve().parent
METHODS = ('literal', 'lexical', 'consensus', 'lattice')
EDITS = (None, 'swap', 'omission', 'extra', 'neighbor')
P, S, W, U = C.c_void_p, C.c_char_p, C.c_wchar_p, C.c_uint32


class Entry(C.Structure):
    _fields_ = [('text', W), ('hint', W), ('used', U), ('flags', U)]


class Info(C.Structure):
    _fields_ = [('spelling', S), ('rows', C.POINTER(Entry)), ('count', U),
                ('base', U), ('initial', U), ('method', U), ('flags', U)]


class Page:
    """Own all strings returned by the decoder until the final view is gone."""
    __slots__ = ('handle', 'lib', 'info', 'spelling', 'extended')

    def __init__(self, lib, handle, info):
        self.lib, self.handle, self.info = lib, handle, info
        self.spelling = info.spelling.decode('ascii')
        self.extended = False

    def extend(self, session, raw):
        if not self.lib.devil_extend(session, self.handle, raw.encode('ascii'), C.byref(self.info)):
            raise RuntimeError('Native paging failed')
        self.extended = True

    def __del__(self):
        self.lib.devil_page_free(self.handle)


def digest(path, skip=0):
    h = sha256()
    with path.open('rb') as stream:
        stream.seek(skip)
        for block in iter(lambda: stream.read(256 * 1024), b''):
            h.update(block)
    return h.digest()


class SharedCore:
    def __init__(self, root=ROOT):
        root = Path(root)
        meta = json.loads((root/'core.json').read_bytes())
        def matches(name):
            return digest(root/name).hex() == meta['sha256'][name]
        if meta['format'] != 3 or not all(matches(n) for n in (
                'dictionary.bin', 'syllables.json', 'lattice.bin', 'characters.json', 'english.txt')):
            raise ValueError('Incompatible shared lexicon')
        self.priors = matches('lexical.bin')
        index = root/'desktop.bin'
        if index.exists():
            with index.open('rb') as stream:
                header = stream.read(40)
            if header != b'DEVSTA21' + digest(index, 40):
                raise ValueError('Invalid statistics index')
        lib = self.lib = C.CDLL(str(root/'hunshi_neural.so'))
        for name, result, args in (
                ('open', P, (S, C.c_int)), ('close', None, (P,)),
                ('session', P, (P,)), ('reset', None, (P,)), ('active', U, (P,)),
                ('features', U, (P,)), ('english', U, (P,S)),
                ('decode', P, (P, S, W, U, S, C.POINTER(Info))),
                ('extend', C.c_int, (P, P, S, C.POINTER(Info))),
                ('page_free', None, (P,))):
            fn = getattr(lib, 'devil_'+name)
            fn.restype, fn.argtypes = result, args
        self.handle = lib.devil_open(os.fsencode(root), self.priors)
        if not self.handle:
            raise ValueError('Unable to load shared decoder')
        self._release = finalize(self,lib.devil_close,self.handle)
        self.features = lib.devil_features(self.handle)

    def session(self):
        handle = self.lib.devil_session(self.handle)
        if not handle:
            raise RuntimeError('Cannot create input session')
        return handle

    def query(self, session, raw, prefix, earlier, flags, hint):
        if not session:
            raise RuntimeError('Session closed')
        info = Info()
        history = '。'.join((*earlier, prefix)) if earlier else prefix
        result = self.lib.devil_decode(session, raw.encode('ascii'), history, flags,
                                       hint.encode('ascii') if hint else None, C.byref(info))
        if not result:
            raise RuntimeError('Native decoder failed')
        return Page(self.lib, result, info)

    def close(self):
        if self.handle:
            self._release()
            self.handle = None
