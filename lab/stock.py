# SPDX-License-Identifier: GPL-3.0-or-later
"""Stock library adapter for offline resource builds and historical evaluations.
Not installed with the input method.
"""
import ctypes as C
import os
from pathlib import Path
import sysconfig
import tempfile

SYSTEM = Path('/usr/lib') / sysconfig.get_config_var('MULTIARCH') / 'libpinyin/data'
EXTRA = Path('/usr/share/ibus-libpinyin')
P, S, U, I, Z, B = C.c_void_p, C.c_char_p, C.c_uint, C.c_int, C.c_size_t, C.c_bool


def pinyin_abi(header):
    """Select the library *and* sort convention matching the installed tables."""
    # Jammy 2.6 uses enum value 2 for length + spelling length + frequency.
    # Noble 2.8 and Resolute 2.10 use a bit mask and exclude longer completions.
    # The two table formats are incompatible even if both libraries exist.
    formats = {'6': (13, 2), '7': (15, 2 | 4 | 8 | 16)}
    version = next((line.partition(':')[2].strip() for line in header
                    if line.startswith('binary format version:')), None)
    if version not in formats:
        raise RuntimeError(f'Unsupported libpinyin-data binary format: {version!r}')
    return formats[version]


try:
    TABLE_HEADER = (SYSTEM / 'table.conf').read_text().splitlines()
    PINYIN_ABI,SORT=pinyin_abi(TABLE_HEADER)
except (FileNotFoundError, RuntimeError):
    TABLE_HEADER=[]
    PINYIN_ABI=SORT=None
lib=None
glib = C.CDLL('libglib-2.0.so.0')


def bind(library, name, result, *params):
    f = getattr(library, name)
    f.restype, f.argtypes = result, params
    return f


def api(name, result, *params):
    # A session that stays on the common core need not load libpinyin.
    fn=None
    def call(*args):
        nonlocal fn
        global lib
        if fn is None:
            if lib is None:lib=C.CDLL(f'libpinyin.so.{PINYIN_ABI}')
            fn=bind(lib,'pinyin_'+name,result,*params)
        return fn(*args)
    return call


init = api('init', P, S, S)
fini = api('fini', None, P)
options = api('set_options', B, P, U)
allocate = api('alloc_instance', P, P)
release = api('free_instance', None, P)
reset = api('reset', B, P)
parse = api('parse_more_full_pinyins', Z, P, S)
guess = api('guess_sentence', B, P)
guess_with_prefix = api('guess_sentence_with_prefix', B, P, S)
candidates = api('guess_candidates', B, P, Z, U)
count = api('get_n_candidate', B, P, C.POINTER(U))
candidate = api('get_candidate', B, P, U, C.POINTER(P))
candidate_type = api('get_candidate_type', B, P, P, C.POINTER(I))
value = api('get_candidate_string', B, P, P, C.POINTER(S))
choose = api('choose_candidate', I, P, Z, P)
aux = api('get_full_pinyin_auxiliary_text', B, P, Z, C.POINTER(P))
free = bind(glib, 'g_free', None, P)
begin = api('begin_add_phrases', P, P, C.c_uint8)
insert = api('iterator_add_phrase', B, P, S, S, I)
end = api('end_add_phrases', None, P)

INCOMPLETE, DIVIDE, RESPLIT, ADJUST = 8, 128, 256, 512
CORRECT = 0xff << 21

class Dictionary:
    def __init__(self):
        if not PINYIN_ABI:raise RuntimeError('Stock dictionary unavailable')
        self._init_legacy()

    def _init_legacy(self):
        # Seed only the format header expected by libpinyin's UserTableInfo.
        # Never point it at a persistent profile, even during error recovery.
        with tempfile.TemporaryDirectory(prefix='hsmw-', dir=os.getenv('XDG_RUNTIME_DIR')) as temp:
            fields = ('binary format version:', 'model data version:', 'database format:')
            metadata = [line for line in TABLE_HEADER if line.startswith(fields)]
            (Path(temp) / 'user.conf').write_text('\n'.join(metadata) + '\n')
            self.context = init(os.fsencode(SYSTEM), os.fsencode(temp))
            if not self.context:
                raise RuntimeError('Unable to open the system pinyin model')
            self._load_local_words()
            options(self.context, INCOMPLETE | DIVIDE | RESPLIT | ADJUST | CORRECT)

    def _load_local_words(self):
        # Despite the filename, this is a packaged list of slang, read offline.
        path = EXTRA / 'network.txt'
        if not path.is_file():
            return
        iterator = begin(self.context, 6)  # NETWORK_DICTIONARY
        if not iterator:
            return
        try:
            for line in path.read_bytes().splitlines():
                items = line.split()
                if line.startswith(b'#') or len(items) not in (2, 3):
                    continue
                freq = int(items[2]) if len(items) == 3 and items[2].isdigit() else -1
                insert(iterator, items[0], items[1], freq)
        finally:
            end(iterator)

    def close(self):
        if self.context:
            fini(self.context)
            self.context=None
