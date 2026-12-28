"""GNOME presentation adapter. All ranking and corrections live in core/."""
import ctypes as C
from pathlib import Path
from weakref import finalize
from desktop_core import SharedCore, METHODS, EDITS, ROOT

P, S, I, Z = C.c_void_p, C.c_char_p, C.c_int, C.c_size_t


def bind(library, name, result, *params):
    f = getattr(library, name)
    f.restype, f.argtypes = result, params
    return f


class OpenCC:
    """Use the system converter only when traditional output is requested."""
    def __init__(self):
        so = C.CDLL('libopencc.so.1.1')
        self.ctx = bind(so, 'opencc_open', P, S)(b'/usr/share/opencc/s2t.json')
        if self.ctx in (None, P(-1).value):
            raise OSError('OpenCC s2t unavailable')
        self.convert = bind(so, 'opencc_convert_utf8', P, P, S, Z)
        self.free = bind(so, 'opencc_convert_utf8_free', None, P)
        self.close = bind(so, 'opencc_close', I, P)

    def __call__(self, text):
        data = text.encode()
        out = self.convert(self.ctx, data, len(data))
        if not out:
            return text
        try:
            return C.string_at(out).decode()
        finally:
            self.free(out)


class Dictionary:
    """Share read-only weights but never share an incremental input session."""
    def __init__(self, backend='auto', *, root=ROOT):
        if backend not in ('auto', 'core'):
            raise ValueError('Unknown backend')
        self.root = Path(root)
        self.traditional = None
        self.closed = False
        try:
            self.core = SharedCore(self.root)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            if backend == 'core':
                raise
            self.core = None
        flags = self.core.features if self.core else 0
        self.ranker = bool(flags & 1)
        self.phrases = self.ranker and (self.root/'phrase_prior.bin').is_file()
        self.neural = bool(flags & 2)
        self.disambiguator = bool(flags & 4)
        self.robust = bool(flags & 8)
        self.discourse = bool(flags & 16)
        self.speller = bool(self.core)

    def literal(self, raw):
        return bool(self.core and self.core.lib.devil_english(self.core.handle, raw.encode('ascii')))

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.traditional:
            self.traditional.close(self.traditional.ctx)
        if self.core:
            self.core.close()


class Decoder:
    """Bind native results to IBus indices, including three backspace snapshots."""
    _undo_limit = 3

    def __init__(self, model):
        self.model = model
        self.traditional = False
        self._undo = []
        self.session = model.core.session() if model.core else None
        if self.session:
            self._release = finalize(self,model.core.lib.devil_close,self.session)
        self._live = False
        self.route = 'core' if self.session else 'emergency'
        self.clear()

    @property
    def active(self):
        return bool(self.session and self.model.core.lib.devil_active(self.session))

    def _reset_beam(self):
        # Consecutive backspaces restore immutable pages without starting
        # another native beam. Release any discarded branch exactly once.
        if self._live:
            self.model.core.lib.devil_reset(self.session)
            self._live = False

    def _discard(self):
        self._reset_beam()
        self._settings = None
        self._undo.clear()

    def clear(self):
        self._discard()
        self._reset_page()

    def _reset_page(self):
        self.raw = ''
        self.parsed = self.total = self.scanned = 0
        self.has_prefix = self.complete = self.strong_fix = False
        self.items = []
        self.originals = {}
        self.corrections = {}
        self.multi = set()
        self.page = None
        self.method = 'empty'

    def close(self):
        self.clear()
        if self.session:
            self._release()
            self.session = None

    def toggle_traditional(self):
        if not self.model.traditional:
            try:
                self.model.traditional = OpenCC()
            except OSError:
                return
        self.traditional = not self.traditional

    def display(self, word):
        return self.model.traditional(word) if word and self.traditional else word

    def _emergency(self, raw):
        # A damaged library should not lock the user out. Return only the
        # read-only dictionary's stored order, with no scoring or prediction.
        import json
        import sqlite3
        from contextlib import closing
        path = self.model.root/'language.sqlite'
        if not raw.isalpha() or not path.is_file():
            return
        try:
            with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',
                                         uri=True, cached_statements=0)) as db:
                row = db.execute('SELECT payload FROM words WHERE code=?', (raw,)).fetchone()
            for word, *_ in json.loads(row[0]) if row else ():
                shown = self.display(word)
                if shown not in self.originals:
                    self.originals[shown] = word
                    self.items.append((shown, None))
            self.total = len(self.items)
            self.parsed = len(raw) if self.total else 0
        except (OSError,sqlite3.Error,ValueError,TypeError):
            return

    def refresh(self, raw, prefix='', *, earlier=(), discourse=True, enhanced=True, context=True,
                neural=True, correction=True, edit_hint=None, robust=True, refine=True,
                disambiguate=True, parallel=True):
        if not raw:
            self.clear()
            return
        if not context:
            prefix, earlier, edit_hint = '', (), None
        flags = (enhanced | context<<1 | neural<<2 | correction<<3 | robust<<4 |
                 refine<<5 | disambiguate<<6 | discourse<<7 | parallel<<8)
        settings = (prefix, earlier, flags, edit_hint, self.traditional)
        if self.raw and settings == self._settings and raw.startswith(self.raw) and len(raw)==len(self.raw)+1:
            if len(self._undo)==self._undo_limit:
                self._undo.pop(0)
            self._undo.append((self.raw,self.has_prefix,self.parsed,self.total,self.items,
                               self.scanned,self.originals,self.corrections,self.multi,
                               self.complete,self.strong_fix,self.page,self.method))
        elif self._undo and settings==self._settings and raw==self._undo[-1][0]:
            self._reset_beam()
            (self.raw,self.has_prefix,self.parsed,self.total,self.items,
             self.scanned,self.originals,self.corrections,self.multi,
             self.complete,self.strong_fix,self.page,self.method) = self._undo.pop()
            return
        else:
            self._discard()
        self._settings = settings
        self._reset_page()
        self.raw = raw
        if not self.model.core:
            self._emergency(raw)
            return
        try:
            self._live = True
            self.page = self.model.core.query(self.session,raw,prefix,earlier,flags,edit_hint)
            info = self.page.info
            self.method = METHODS[info.method]
            self.total = info.base
            self.complete = bool(info.flags & 1)
            self.strong_fix = bool(info.flags & 2)
            if self.total:
                self.parsed = len(raw)
                self.has_prefix = bool(prefix)
            self.ensure(max(info.initial, min(10,info.base)))
        except Exception:
            self.clear()
            raise

    def ensure(self, amount):
        if not self.page:
            return
        info = self.page.info
        if len(self.items)>=amount:
            return
        if amount>10 and amount>info.count and not self.page.extended:
            self.page.extend(self.session,self.raw)
        while self.scanned < info.count and len(self.items)<amount:
            idx = self.scanned
            self.scanned += 1
            row = info.rows[idx]
            word, flags = row.text, row.flags
            shown = self.display(word)
            if flags & 2:
                shown += '〔分段〕'
            if shown in self.originals:
                continue
            self.originals[shown] = word
            self.items.append((shown,idx))
            if row.hint:
                self.corrections[shown] = row.hint
            if flags & 1:
                self.multi.add(shown)
        # Several simplified choices can share a traditional presentation.
        if amount>10 and len(self.items)<amount and not self.page.extended:
            self.page.extend(self.session,self.raw)
            self.ensure(amount)

    def edit(self, idx):
        if self.page and 0<=idx<len(self.items):
            return EDITS[self.page.info.rows[self.items[idx][1]].flags >> 4]
        return None

    def select(self, idx):
        if not 0<=idx<len(self.items):
            return '', 0
        self._discard()
        word, source = self.items[idx]
        used = self.page.info.rows[source].used if self.page else len(self.raw)
        return self.originals[word], used

    def spelling(self):
        return self.page.spelling if self.page else self.raw
