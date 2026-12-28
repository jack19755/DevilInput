"""Offline Ubuntu front end for the shared C++ decoder."""
from bisect import bisect_left
import ctypes as C
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
import sqlite3
from ranker import LanguageModel
from neural_lm import NeuralLM, BeamSession
from desktop_core import SharedCore
from robust import Robust
from short_rank import FullPinyin
from context_lm import ContextLM
from discourse_lm import DiscourseLM
from spelling import Speller, preferences, edit_kind, COMMON

P, S, I, Z = C.c_void_p, C.c_char_p, C.c_int, C.c_size_t


def bind(library, name, result, *params):
    f = getattr(library, name)
    f.restype, f.argtypes = result, params
    return f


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
    def __init__(self,backend='auto'):
        if backend not in ('auto','core'):
            raise ValueError('Unknown backend')
        self.closed=False
        try:
            self.core=SharedCore()
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            if backend=='core':raise
            # An independently verified statistical lexicon can still give
            # exact words if a local native index was damaged after install.
            self.core=None
        # Only the read-only neural pass runs off-thread.
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='ime-typos')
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
            self.speller = Speller(core=self.core)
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
        try:
            self.discourse = DiscourseLM(self.neural) if self.phrases else None
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
            self.discourse = None
        try:
            self.english=Path(__file__).with_name('english.txt').read_text('ascii').splitlines()
        except (OSError,ValueError):
            self.english=[]

    def literal(self,raw):
        if len(raw)<3 or not raw.isalpha():return False
        i=bisect_left(self.english,raw)
        return i<len(self.english) and self.english[i]==raw

    def close(self):
        if not self.closed:
            self.closed=True
            if self.worker:
                self.worker.shutdown(wait=True)
            if self.discourse:
                self.discourse.close()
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
            if self.traditional:
                self.traditional.close(self.traditional.ctx)
            if self.core:self.core.close()


class Decoder:
    """Candidate indices live only until the next call to refresh or clear."""
    # Each snapshot owns the page containing its immutable raw offsets.
    _state = ('raw','has_prefix','parsed','total','items','scanned',
              'originals','corrections','multi','complete','strong_fix','page','route','_tail','method')
    _undo_limit = 3

    def __init__(self, model):
        self.model = model
        self.traditional = False
        self.has_prefix = False
        self.beam = BeamSession()
        self.repair_beam = BeamSession()
        self.pending = None
        self.single_job = None
        self._undo = []
        self.clear()

    def _join(self):
        if self.pending is not None or self.single_job is not None:
            wait([job for job in (self.single_job,self.pending) if job is not None])
            self.single_job=self.pending=None

    @staticmethod
    def _early_scores(nn,session,batch,prefix):
        # This runs on the one correction worker, before its multi-edit job.
        # Only immutable neural weights and the worker's own beam are touched.
        return {parts:nn.search(parts,prefix,[],session=session,top_only=True)
                for parts in batch}

    @staticmethod
    def _single_inputs(raw,paths):
        exact,sounds=paths[0]
        peak=paths[1][0]
        for score,parts in paths[1:]:
            if score<peak-5.0 or (sounds and score<exact+1):break
            code=''.join(parts)
            if code==raw[:-1] and raw[-1]!=raw[-2]:continue
            yield score,parts,code

    def _discard(self):
        self._join()
        self.beam.clear()
        self.repair_beam.clear()
        self._settings = None
        self._undo.clear()

    def _save_prefix(self):
        # Keep only strict prefixes of the active spelling. The discarded
        # tail on deletion is never put into a redo stack.
        if len(self._undo)==self._undo_limit:
            self._undo.pop(0)
        self._undo.append(tuple(getattr(self,k) for k in self._state))
        self.has_prefix=False

    def _restore_prefix(self):
        self.beam.clear()
        self.repair_beam.clear()
        for k,value in zip(self._state,self._undo.pop()):
            setattr(self,k,value)

    def clear(self):
        self._discard()
        self._reset_page()

    def _reset_page(self):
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
        self.page=None
        self.method='empty'
        self.route='core' if self.model.core else 'emergency'
        self._tail=None
        self.has_prefix=False

    def close(self):
        self.clear()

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

    def refresh(self, raw, prefix='', *, earlier=(), discourse=True, enhanced=True, context=True, neural=True,
                correction=True, edit_hint=None, robust=True, refine=True, disambiguate=True):
        if not raw:
            self.clear()
            return
        if not context:
            prefix, earlier, edit_hint = '', (), None
        settings=(prefix,earlier,enhanced,context,neural,correction,edit_hint,robust,
                  refine,disambiguate,discourse,self.traditional)
        if self.raw and settings==self._settings and raw.startswith(self.raw) and len(raw)==len(self.raw)+1:
            self._save_prefix()
        elif self._undo and settings==self._settings and raw==self._undo[-1][0]:
            self._restore_prefix()
            return
        else:
            self._discard()
        self._settings=settings
        self._reset_page()
        self.raw=raw
        english=self.model.literal(raw)
        paths=None
        if (enhanced and correction and self.model.speller and self.model.ranker
                and 4<=len(raw)<=64 and raw.isalpha() and raw not in SHORT
                and not english and raw not in self.model.speller.sounds
                and not preferences(raw,prefix)):
            try:
                paths=self.model.speller.paths(raw)
            except (ValueError,IndexError,KeyError,TypeError,OSError):
                # Preserve the normal synchronous fallback and error path.
                pass
        if paths and robust and self.model.worker and neural and context and self.model.neural:
            try:
                # For longer compatible readings, the first single-edit
                # hypotheses always need neural scores. Overlap that part
                # with word-graph search without touching the candidate UI.
                if (len(paths)>1 and
                        (not paths[0][1] or paths[1][0]>=paths[0][0]+3.5)):
                    batch=[]
                    for _,parts,_ in self._single_inputs(raw,paths):
                        if len(parts)<5:break
                        batch.append(tuple(parts))
                        if len(batch)==3:break
                    if batch:
                        self.single_job=self.model.worker.submit(
                            self._early_scores,self.model.neural,self.repair_beam,batch,prefix)
                if (not paths[0][1] and self.model.robust
                        and any(c in 'aeiouv' for c in raw)):
                    self.pending=self.model.worker.submit(
                        self.model.robust.prepare,raw,prefix[-32:],self.repair_beam)
            except RuntimeError:
                # submit can fail after enqueueing on thread-constrained hosts.
                self.model.worker.shutdown(wait=True,cancel_futures=True)
                self.model.worker=None
                self.single_job=self.pending=None
        try:
            self._decode(raw,prefix,earlier,discourse,enhanced,context,neural,
                         correction,edit_hint,robust,refine,disambiguate,english,paths)
        finally:
            # No late updates, stale candidates or in-flight inputs on blur.
            self._join()

    def _decode(self,raw,prefix,earlier,discourse,enhanced,context,neural,
                correction,edit_hint,robust,refine,disambiguate,english,paths):
        # The worker can score typos while the main thread searches the
        # word graph. The two threads never share mutable beam state.
        core=self.model.core
        if core:
            if not prefix:
                self.page=core.query(raw)
                if self.page:self.method='lexical'
            if (not self.page and enhanced and context and neural and refine and disambiguate
                    and self.model.neural and self.model.neural.fast and self.model.disambiguator
                    and 9<=len(raw)<=64 and raw.isalpha()):
                nn=self.model.neural
                owner=self.beam.acquire(nn)
                self.page=core.query(raw,prefix,networks=(
                    nn.handle,self.model.disambiguator.handle,owner.ptr))
                if self.page:self.method='consensus'
            if not self.page:
                self.page=core.query(raw,prefix,seeds=True)
                self.method='lattice' if self.page else 'literal'
            if self.page:
                self.parsed=len(raw)
                self.has_prefix=bool(prefix)
                self.total=self.page.count
        elif self.model.ranker and raw.isalpha():
            for row in self.model.ranker._read('words',raw) or ():
                self._add(row[0],None)
            self.total=len(self.items)
            if self.total:self.parsed=len(raw)
        if raw in SHORT:
            self._add(SHORT[raw], None)
        self.ensure(3)
        if english:
            self._add(raw,None)
        self.ensure(10)
        if (enhanced and self.model.ranker and self.total and self.items
                and raw not in SHORT and self.parsed == len(raw) and len(raw)>=4):
            try:
                self._rerank(prefix,context,neural,refine,disambiguate,earlier,discourse)
            except (sqlite3.Error, ValueError, IndexError, KeyError, TypeError, OSError):
                self.model.ranker.close()
                self.model.ranker = None
        if not enhanced or raw in SHORT:
            return
        left = prefix if context else ''
        leader = ''
        if self.items and self.parsed == len(raw) and 'yixia' in raw.replace("'",''):
            rendered,index = self.items[0]
            if index is None or self._sentence_candidate(index):
                leader = self.originals[rendered]
        preferred = preferences(raw, left, leader)
        if preferred:
            for i, word in enumerate(preferred):
                self._promote(word,i)
        elif (correction and self.model.speller and self.model.ranker
              and 4 <= len(raw) <= 64 and raw.isalpha() and raw not in self.originals):
            try:
                self._repair(left, neural and context, edit_hint if context else None, paths)
            except (ValueError, IndexError, KeyError, TypeError, OSError, sqlite3.Error):
                # One missing optional component must not break ordinary input.
                self._join()
                self.model.speller.close()
                self.model.speller = None

            # Pure initials belong to the existing abbreviation decoder.
            if (robust and neural and context and not self.complete and (self.total or self.corrections or raw[0] not in 'iuv')
                    and any(c in 'aeiouv' for c in raw) and self.model.neural
                    and self.model.speller and self.model.robust):
                try:
                    self._multi(left[-32:])
                except (ValueError, IndexError, KeyError, TypeError, OSError, sqlite3.Error):
                    self.model.robust.close()
                    self.model.robust = None

    def _multi(self, left):
        prepared=None
        if self.pending is not None:
            try:
                prepared=self.pending.result()
            finally:
                self.pending=None
        proposals=self.model.robust.propose(self.raw,left,self.model.ranker,
                                            prepared=prepared,session=self.repair_beam)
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
                    # The word graph can now resolve a mixed abbreviation
                    # before the correction network independently confirms it.
                    source=self.items[index][1]
                    if (not i and not index and not previous and self.page and code!=self.raw and
                            (source is None or self.page.rows[source].used==len(self.raw))):
                        self.corrections[shown]=py
                        self.multi.add(shown)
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

    def _repair(self, prefix, neural, edit_hint, paths=None):
        if self.raw in self.model.speller.sounds:
            self.complete=True
            return
        if paths is None:
            paths=self.model.speller.paths(self.raw)
        self.complete = bool(paths and paths[0][1])
        if len(paths)<2:
            return
        exact,sounds=paths[0]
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
        early=self.single_job.result() if self.single_job else {}
        for score,parts,code in self._single_inputs(self.raw,paths):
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
                predictions=early.get(tuple(parts))
                if predictions is None:
                    predictions=self.model.neural.search(parts,prefix,[],session=self.beam,top_only=True)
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
        # Protect a real abbreviation already resolved by the word graph, such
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

    def _rerank(self, prefix, context, neural, refine, disambiguate, earlier, discourse):
        native = self.originals[self.items[0][0]]
        full=[]
        if context and len(native)>=4:
            for rendered,index in self.items[:3]:
                if index is not None and self._sentence_candidate(index):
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
                    refine=refine and self.model.phrases is not None,session=self.beam)
            except (OSError, ValueError, IndexError, TypeError, KeyError, sqlite3.Error):
                self._join()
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
                    self.raw, spelling, prefix[-32:], seeds, self.model.phrases,
                    short_stats=self.model.ranker if self.method=='lattice' else None)
                if choice:
                    word,pos=choice
                    if not pos or self.display(word) not in self.originals:
                        self._promote(word,pos)
            except (ValueError, IndexError, TypeError, KeyError, OSError):
                self.model.disambiguator.close()
                self.model.disambiguator = None

        if (earlier and context and neural and refine and self.items
                and self.model.neural and self.model.phrases):
            seeds = [self.originals[w] for w,_ in self.items[:8]]
            winner = self.model.phrases.across_clauses(
                self.model.neural, self.model.ranker, self.raw, spelling, seeds, prefix, earlier,
                self.model.discourse if discourse and disambiguate else None)
            if winner:
                self._promote(winner,0)

    def _sentence_candidate(self,index):
        if self.page:
            return index>=0 and bool(self.page.rows[index].sentence)
        return False

    def _deep_page(self,amount):
        # Consult the static tail only after exhausting the normal page.
        # A rare character always consumes just its first syllable, including
        # an explicit separator if one was typed.
        if self._tail is None:
            py=self.page.spelling.split(' ',1)[0].split("'",1)[0]
            chars=self.model.core.characters.get(py,'') if self.raw.startswith(py) else ''
            used=len(py)+int(self.raw[len(py):].startswith("'"))
            self._tail=(chars,0,used)
        chars,i,used=self._tail
        while i<len(chars) and len(self.items)<amount:
            self._add(chars[i],-used)
            i+=1
        self._tail=(chars,i,used)

    def ensure(self, amount):
        if self.page:
            while self.scanned<self.page.count and len(self.items)<amount:
                idx=self.scanned
                self.scanned+=1
                self._add(self.page.rows[idx].text,idx)
            if len(self.items)<amount and amount>10:
                self._deep_page(amount)

    def select(self, idx):
        """Return the simplified source, so a later script switch covers all parts."""
        if not (0 <= idx < len(self.items)):
            return '', 0
        self._discard()
        word, source = self.items[idx]
        word = self.originals[word]
        if source is None:
            return word, len(self.raw)
        if source<0:
            return word,-source
        return word,self.page.rows[source].used

    def spelling(self):
        return self.page.spelling if self.page else self.raw
