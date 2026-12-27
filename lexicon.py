"""Ubuntu libpinyin ABIs 13 and 15. Only system tables and transient state."""
import ctypes as C
import os
from pathlib import Path
import sqlite3
import sysconfig
import tempfile
from ranker import LanguageModel
from neural_lm import NeuralLM
from robust import Robust
from short_rank import FullPinyin
from context_lm import ContextLM
from spelling import Speller, preferences, edit_kind, COMMON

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
except FileNotFoundError as error:
    raise FileNotFoundError('libpinyin-data is required') from error
PINYIN_ABI, SORT = pinyin_abi(TABLE_HEADER)
lib = C.CDLL(f'libpinyin.so.{PINYIN_ABI}')
glib = C.CDLL('libglib-2.0.so.0')


def bind(library, name, result, *params):
    f = getattr(library, name)
    f.restype, f.argtypes = result, params
    return f


def api(name, result, *params):
    return bind(lib, 'pinyin_' + name, result, *params)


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
SHORT = {'hsmw': '混世魔王', 'nh': '你好', 'zg': '中国', 'xiexie': '谢谢',
         'xx': '谢谢', 'zj': '再见', 'srf': '输入法', 'pysrf': '拼音输入法'}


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
    """One shared read-only model. No contact with the existing IME's userdir."""
    def __init__(self):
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
        self.english = None
        self.traditional = None
        try:
            self.ranker = LanguageModel()
        except (sqlite3.Error, OSError, ValueError, TypeError):
            # A missing or incompatible optional model must not disable the IME.
            self.ranker = None
        try:
            self.neural = NeuralLM() if self.ranker else None
        except (AttributeError, ValueError, TypeError, OSError, OverflowError):
            # Production falls back to the 1.2 path, never a remote service.
            self.neural = None
        try:
            self.speller = Speller()
        except (OSError, AttributeError, ValueError, TypeError):
            self.speller = None
        try:
            self.robust = Robust(self.neural,self.speller) if self.neural and self.speller else None
        except (OSError, AttributeError, KeyError, ValueError, TypeError, IndexError):
            self.robust = None
        try:
            self.phrases = FullPinyin() if self.neural else None
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError):
            self.phrases = None
        try:
            self.disambiguator = ContextLM(self.neural) if self.phrases else None
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
            self.disambiguator = None
        path = EXTRA / 'db/english.db'
        if path.is_file():
            self.english = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1',
                                           uri=True, cached_statements=0)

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
            if self.disambiguator:
                self.disambiguator.close()
            if self.robust:
                self.robust.close()
            if self.speller:
                self.speller.close()
            if self.neural:
                self.neural.close()
            if self.ranker:
                self.ranker.close()
            if self.english:
                self.english.close()
            if self.traditional:
                self.traditional.close(self.traditional.ctx)
            fini(self.context)
            self.context = None


class Decoder:
    """Candidate indices live only until the next call to refresh or clear."""
    def __init__(self, model):
        self.model = model
        self.instance = allocate(model.context)
        if not self.instance:
            raise RuntimeError('Unable to create pinyin session')
        self.traditional = False
        self.has_prefix = False
        self.clear()

    def clear(self):
        self.raw = ''
        self.parsed = 0
        self.total = 0
        self.items = []
        self.scanned = 0
        self.originals = {}
        self.corrections = {}
        self.multi = set()
        self.complete = False
        self.strong_fix = False
        # In libpinyin 2.8 pinyin_reset() clears the token list but retains the
        # last UTF-32 prefix. Release that instance on every context boundary.
        if self.has_prefix:
            self.close()
            self.instance = allocate(self.model.context)
            if not self.instance:
                raise RuntimeError('Cannot reset pinyin session')
        self.has_prefix = False
        reset(self.instance)

    def close(self):
        if self.instance:
            release(self.instance)
            self.instance = None

    def toggle_traditional(self):
        if not self.model.traditional:
            try:
                self.model.traditional = OpenCC()
            except OSError:
                return
        self.traditional = not self.traditional

    def display(self, word):
        return self.model.traditional(word) if word and self.traditional else word

    def _add(self, word, index):
        rendered = self.display(word)
        if rendered not in self.originals:
            self.items.append((rendered, index))
            self.originals[rendered] = word

    def refresh(self, raw, prefix='', *, enhanced=True, context=True, neural=True,
                correction=True, edit_hint=None, robust=True, refine=True, disambiguate=True):
        self.clear()
        if not raw:
            return
        self.raw = raw
        self.parsed = parse(self.instance, raw.encode('ascii'))
        if self.parsed:
            if prefix and context:
                self.has_prefix = True
                if not guess_with_prefix(self.instance, prefix[-6:].encode()):
                    guess(self.instance)
            else:
                guess(self.instance)
            candidates(self.instance, 0, SORT)
            n = U()
            count(self.instance, C.byref(n))
            self.total = n.value
        if raw in SHORT:
            self._add(SHORT[raw], None)
        self.ensure(3)
        if self.model.english and len(raw) >= 3 and raw.isalpha():
            # Only exact matches against the system English dictionary.
            if self.model.english.execute('select 1 from english where word=?', (raw,)).fetchone():
                self._add(raw, None)
        self.ensure(10)
        if (enhanced and self.model.ranker and self.total and self.items
                and raw not in SHORT and self.parsed == len(raw) and len(raw)>=4):
            try:
                self._rerank(prefix,context,neural,refine,disambiguate)
            except (sqlite3.Error, ValueError, IndexError, KeyError, TypeError, OSError):
                self.model.ranker.close()
                self.model.ranker = None
        if not enhanced or raw in SHORT:
            return
        left = prefix if context else ''
        leader = ''
        if self.items and self.parsed == len(raw) and 'yixia' in raw.replace("'",''):
            rendered,index = self.items[0]
            ptr,kind = P(),I()
            if index is None or (candidate(self.instance,index,C.byref(ptr)) and ptr
                    and candidate_type(self.instance,ptr,C.byref(kind)) and kind.value==1):
                leader = self.originals[rendered]
        preferred = preferences(raw, left, leader)
        if preferred:
            for i, word in enumerate(preferred):
                self._promote(word,i)
        elif (correction and self.model.speller and self.model.ranker
              and 4 <= len(raw) <= 64 and raw.isalpha() and raw not in self.originals):
            try:
                self._repair(left, neural and context, edit_hint if context else None)
            except (ValueError, IndexError, KeyError, TypeError, OSError, sqlite3.Error):
                # One missing optional component must not break ordinary input.
                self.model.speller.close()
                self.model.speller = None

            # Pure initials belong to the existing abbreviation decoder.
            if (robust and neural and context and not self.complete and (self.total or self.corrections)
                    and any(c in 'aeiouv' for c in raw) and self.model.neural
                    and self.model.speller and self.model.robust):
                try:
                    self._multi(left[-32:])
                except (ValueError, IndexError, KeyError, TypeError, OSError, sqlite3.Error):
                    self.model.robust.close()
                    self.model.robust = None

    def _multi(self, left):
        proposals=self.model.robust.propose(self.raw,left,self.model.ranker)
        if not proposals:
            return
        first=self.items[0][0] if self.items else ''
        top=proposals[0][0]
        previous=self.corrections.get(first)
        for i,(score,word,py,forced) in enumerate(proposals[:3]):
            shown=self.display(word)
            if score<top-5.5:
                continue
            code=py.replace(' ','')
            pos=0 if not i else 1+i
            if pos==0 and not forced:
                # Do not guess a final completion over an existing prefix.
                # Keep a strong single-key fix when the networks agree on
                # its reading, or the old candidate is nearly tied.
                close=any(self.display(w)==first and s>=score-3.8
                          for s,w,_,_ in proposals)
                # In n-hao-ma, the initial represents 你. Dropping it as an
                # extra keystroke would silently turn 你好吗 into 好吗.
                trimmed=(not previous and len(first)>len(shown)
                         and (first.endswith(shown) or first.startswith(shown)))
                if (trimmed or self.strong_fix or len(self.raw)<5 or code.startswith(self.raw) or
                        (previous and (previous==py or close or (len(word)<=3 and not left)))):
                    pos=1
            if shown in self.originals:
                # An exact prefix can be deliberately selected, e.g. 你好
                # from nihaom. A pure reorder must keep its native offset.
                index=next(j for j,(w,_) in enumerate(self.items) if w==shown)
                if index<=pos or self.raw.startswith(code):
                    continue
                if shown in self.corrections:
                    self.items.insert(pos,self.items.pop(index))
                    continue
                # A native label can also denote a shorter abbreviation.
                # Keep that selection separately if the readings differ.
                ends={0}
                for sound in py.split():
                    ends={j+len(s) for j in ends for s in (sound,sound[0])
                          if self.raw.startswith(s,j)}
                if len(self.raw) not in ends:
                    if i or self.items[index][1] is None or not forced:
                        continue
                    partial=shown+'〔分段〕'
                    self.items[index]=(partial,self.items[index][1])
                    self.originals[partial]=self.originals.pop(shown)
            self._promote(word,pos)
            self.corrections[shown]=py
            self.multi.add(shown)

    def _promote(self,word,at):
        # Full-spelling and corrected candidates consume this entire decoding
        # window. Leave partial candidates' native offsets and indices intact.
        displayed=self.display(word)
        if displayed in self.originals:
            for i,(candidate_text, _) in enumerate(self.items):
                if candidate_text == displayed:
                    if i <= at:
                        return
                    del self.items[i]
                    break
        self.originals[displayed]=word
        self.items.insert(at,(displayed,None))

    def _repair(self, prefix, neural, edit_hint):
        paths=self.model.speller.paths(self.raw)
        self.complete = bool(paths and paths[0][1]) or self.raw in self.model.speller.sounds
        if len(paths)<2:
            return
        exact,sounds=paths[0]
        # A single syllable such as xian is already complete. Protect both
        # intentional one-syllable input and explicit one-key abbreviations.
        if self.raw in self.model.speller.sounds:
            return
        peak=paths[1][0]
        if sounds and peak < exact + 3.5:
            # A missing final vowel may still leave legal pinyin. An
            # established exact phrase takes precedence over any completion.
            if len(sounds)<=3 and peak>=exact-2:
                terms=self.model.ranker
                exact_entries=terms._read('words',self.raw) or []
                if any(r[2]>=20 or r[3]==3 for r in exact_entries):
                    return
                nearby={''.join(p):p for score,p in paths[1:] if score>=exact-2}
                rows=terms._batch('words',nearby)
                for key,parts in nearby.items():
                    for row in rows[key] or []:
                        if (row[0] in COMMON and row[1].split()==parts
                                and self.display(row[0]) not in self.originals):
                            self._promote(row[0],4)
                            self.corrections[self.display(row[0])]=row[1]
                            return
            return
        stats=self.model.ranker
        choices=[]
        reliable=set()
        for score,parts in paths[1:]:
            if score<peak-5.0 or (sounds and score<exact+1):
                break
            code=''.join(parts)
            if code==self.raw[:-1] and self.raw[-1]!=self.raw[-2]:
                # A trailing initial often starts the next syllable. Never
                # eat that key by turning a partial selection into a repair.
                continue
            entries=[r for r in stats._read('words',code) or [] if r[1].split()==parts]
            usual=preferences(code,prefix)
            if usual:
                word=usual[0]
            elif entries:
                word=max(entries,key=lambda q:stats._score(q,prefix,'')[0])[0]
            else:
                word=None
            if neural and self.model.neural and (not word or len(parts)>=5):
                # Request character paths for the corrected syllables only.
                # No recursive lookup and no mutations of the live decoder.
                predictions=self.model.neural.search(parts,prefix,[])
                if predictions:
                    top,prob=predictions[0]
                    if prob < -max(5.,len(parts)*.9) and not word:
                        continue
                    word=top
                    # Protect a fluent complete sentence already explained by
                    # one edit. A second repair can still be selected manually.
                    # Replacing a key or reversing a swap keeps all the
                    # evidence. Deleting a non-repeated key can discard a
                    # deliberate initial, so do not lock that reading.
                    swap=edit_kind(self.raw,code)=='swap'
                    repeated=any(self.raw[j]==self.raw[j-1] and
                                 self.raw[:j]+self.raw[j+1:]==code
                                 for j in range(1,len(self.raw))) if len(code)<len(self.raw) else False
                    if (len(parts)>=5 and (len(code)>=len(self.raw) or repeated)
                            and prob>=-(.4 if swap else .2)*len(parts)):
                        reliable.add((word,code))
                    score+=.45*prob
            if not word:
                continue
            if edit_hint and edit_kind(self.raw,code)==edit_hint:
                score+=.85
            choices.append((score,word,' '.join(parts),code))
            if len(choices)==3:
                break
        if not choices:
            return
        seen=set()
        first=self.items[0][0] if self.items else ''
        # Protect a real abbreviation already resolved by libpinyin, such
        # as shu-r-fa → 输入法. Its raw length is not a typo signal.
        incumbent=any(self.display(word)==first for _,word,_,_ in choices)
        for score,word,spelling,code in sorted(choices,reverse=True):
            shown=self.display(word)
            if shown in seen:
                continue
            # A valid complete spelling always wins over a repair. If the
            # input is not parseable, retain the original leader alongside it.
            if sounds:
                pos=2+len(seen)
            elif not incumbent and not seen and not code.startswith(self.raw):
                pos=0
            else:
                pos=1+len(seen)
            if code==self.raw[:-1] and shown in self.originals:
                # Repeated final key: an existing native prefix has the same
                # visible label, but selecting the repair should consume both.
                for index,(label,_) in enumerate(self.items):
                    if label==shown and index<=pos:
                        self.items[index]=(shown,None)
                        self.corrections[shown]=spelling
                        break
            if shown!=first and shown not in {w for w,_ in self.items[:pos+1]}:
                self._promote(word,pos)
                if pos==0:
                    self.strong_fix=(word,code) in reliable
                self.corrections[shown]=spelling
            seen.add(shown)
            if len(seen)>=2:
                break

    def _rerank(self, prefix, context, neural, refine, disambiguate):
        native = self.originals[self.items[0][0]]
        full=[]
        if context and len(native)>=4:
            for rendered,index in self.items[:3]:
                ptr, kind = P(), I()
                if (index is not None and candidate(self.instance,index,C.byref(ptr))
                        and ptr and candidate_type(self.instance,ptr,C.byref(kind))
                        and kind.value==1):  # NBEST_MATCH_CANDIDATE
                    full.append(self.originals[rendered])
        spelling = self.spelling()
        winner, extra = self.model.ranker.propose(
            self.raw, spelling, native, prefix, context, full[1:])
        if winner:
            self._promote(winner,0)
        for i,word in enumerate(extra[:2]):
            if self.display(word) not in self.originals:
                self._promote(word, 3+i)
        if neural and context and full and self.model.neural:
            seeds = list(dict.fromkeys([winner or native, *full]))
            try:
                suggestions = self.model.neural.propose(
                    self.raw, spelling, prefix, seeds, self.model.ranker,
                    refine=refine and self.model.phrases is not None)
            except (OSError, ValueError, IndexError, TypeError, KeyError, sqlite3.Error):
                self.model.neural.close()
                self.model.neural = None
                return
            if suggestions:
                self._promote(suggestions[0], 0)
                if len(suggestions)>1 and self.display(suggestions[1]) not in self.originals:
                    self._promote(suggestions[1], 2)

        if refine and neural and context and self.model.neural and self.model.phrases:
            try:
                seeds = [self.originals[w] for w,_ in self.items[:5]]
                choice = self.model.phrases.refine(
                    self.model.neural, self.model.ranker, self.raw, spelling, prefix[-32:], seeds)
                if choice:
                    self._promote(choice,0)
            except (ValueError, IndexError, TypeError, KeyError, OSError, sqlite3.Error):
                self.model.phrases = None

        if (disambiguate and refine and neural and context and self.model.phrases
                and self.model.neural and self.model.disambiguator and self.items):
            try:
                seeds = [self.originals[w] for w,_ in self.items[:6]]
                choice = self.model.disambiguator.propose(
                    self.raw, spelling, prefix[-32:], seeds, self.model.phrases)
                if choice:
                    word,pos=choice
                    if not pos or self.display(word) not in self.originals:
                        self._promote(word,pos)
            except (ValueError, IndexError, TypeError, KeyError, OSError):
                self.model.disambiguator.close()
                self.model.disambiguator = None

    def ensure(self, amount):
        while self.scanned < self.total and len(self.items) < amount:
            idx = self.scanned
            self.scanned += 1
            ptr, s = P(), S()
            if candidate(self.instance, idx, C.byref(ptr)) and ptr and value(
                    self.instance, ptr, C.byref(s)) and s.value:
                self._add(s.value.decode(), idx)

    def select(self, idx):
        """Return the simplified source, so a later script switch covers all parts."""
        if not (0 <= idx < len(self.items)):
            return '', 0
        word, source = self.items[idx]
        word = self.originals[word]
        if source is None:
            return word, len(self.raw)
        ptr = P()
        if not candidate(self.instance, source, C.byref(ptr)) or not ptr:
            return '', 0
        used = choose(self.instance, 0, ptr)
        if used <= 0 or used > self.parsed:
            return '', 0
        while used < len(self.raw) and self.raw[used] == "'":
            used += 1
        return word, used

    def spelling(self):
        if not self.parsed or "'" in self.raw:
            return self.raw
        buf = P()
        try:
            if aux(self.instance, self.parsed, C.byref(buf)) and buf:
                result = C.string_at(buf).decode().replace('|', '').strip()
                if result.replace(' ', '') == self.raw[:self.parsed]:
                    return result + self.raw[self.parsed:]
        finally:
            if buf:
                free(buf)
        return self.raw
