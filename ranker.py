"""CPU-only Chinese IME rescoring. The model is read-only and has no user cache."""
import ctypes as C
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3

DB = Path(__file__).with_name("language.sqlite")
WINDOW = 32
VERSION = 12


class NativeScores:
    """Precompiled, read-only character counts. Only the packaged data is retained."""
    def __init__(self, db):
        data=db.with_name('ngram.bin').read_bytes()
        if data[:8]!=b'HSMWNG18' or len(data)<72:
            raise ValueError('Invalid language index header')
        digest=sha256()
        with db.open('rb') as stream:
            for block in iter(lambda:stream.read(256*1024),b''):
                digest.update(block)
        if (digest.digest()!=data[8:40]
                or sha256(memoryview(data)[72:]).digest()!=data[40:72]):
            raise ValueError('Mismatched static language index')
        dll=C.CDLL(str(db.with_name('hunshi_neural.so')))
        dll.ngram_open.argtypes=(C.c_char_p,C.c_size_t)
        dll.ngram_open.restype=C.c_void_p
        dll.ngram_close.argtypes=(C.c_void_p,)
        dll.ngram_close.restype=None
        self.lib=dll
        for func,n in ((dll.ngram_sentence,2),(dll.ngram_boundary,3)):
            func.argtypes=(C.c_void_p,)+(C.c_wchar_p,)*n
            func.restype=C.c_double
        self.handle=dll.ngram_open(data[72:],len(data)-72)
        if not self.handle:raise ValueError('Invalid static language index')

    def close(self):
        if self.handle:
            self.lib.ngram_close(self.handle)
            self.handle=None


class LanguageModel:
    """Pruned char backoff LM + lexical context and topical skip-bigrams.

    Only static training data is retained. All lookup results involving the
    current composition live for one call, including the sqlite bindings.
    """
    def __init__(self, path=DB):
        self.db = sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',
                                  uri=True, cached_statements=0)
        try:
            self.db.execute('pragma query_only=on')
            self.db.execute('pragma trusted_schema=off')
            self.db.execute('pragma cache_size=-2048')
            self.db.execute('pragma mmap_size=16777216')
            if self.db.execute('pragma user_version').fetchone()[0] != VERSION:
                raise ValueError('Incompatible language model')
            self.native=None
            self.words=None
            self.total,self.unigram=self._read('lm','')
            self._read('words','nihao')
            try:
                self.native=NativeScores(path)
            except (AttributeError, ValueError, OSError):
                pass
            # Index all dictionary keys once, including codes that are never
            # typed. A miss must not create a new entry from a user's text.
            self.words=frozenset(row[0] for row in self.db.execute('SELECT code FROM words'))
        except Exception:
            if getattr(self,'native',None):self.native.close()
            self.db.close()
            raise

    def _read(self,table,key):
        if table=='words' and self.words is not None and key not in self.words:
            return None
        sql = ('SELECT payload FROM lm WHERE prefix=?' if table=='lm'
               else 'SELECT payload FROM words WHERE code=?')
        row=self.db.execute(sql,(key,)).fetchone()
        return json.loads(row[0]) if row else None

    def close(self):
        if self.native:
            self.native.close()
            self.native=None
        self.words=None
        self.db.close()

    def prefetch(self, words, left):
        if self.native:return {}
        histories=set()
        for word in words:
            buf=left[-4:]+word
            for end in range(len(buf)-len(word),len(buf)):
                for width in range(1,min(end,4)+1):
                    histories.add(buf[end-width:end])
        return self._batch('lm',histories)

    def _batch(self, table, keys):
        # All bindings are transient. One read for the windows of a sentence,
        # rather than one SQL statement per character and n-gram order.
        if not keys:
            return {}
        values=dict.fromkeys(keys)
        if table=='words' and self.words is not None:
            keys=self.words.intersection(keys)
            if not keys:return values
        column = 'prefix' if table == 'lm' else 'code'
        holes = ','.join('?' for _ in keys)
        sql = f'SELECT {column},payload FROM {table} WHERE {column} IN ({holes})'
        for key, payload in self.db.execute(sql, tuple(keys)):
            values[key] = json.loads(payload)
        return values

    def _logp(self,ch,history,cache):
        """Interpolate orders 1..5, backing off when a context is sparse."""
        p=(self.unigram.get(ch,0)+0.5)/(self.total+len(self.unigram))
        for size in range(1,min(4,len(history))+1):
            seq=history[-size:]
            if seq not in cache:
                cache[seq]=self._read('lm',seq)
            result=cache[seq]
            if result:
                support,continuations=result
                n=continuations.get(ch)
                if n:
                    # Pruned continuations back off to the shorter context.
                    backoff=12+math.sqrt(support)
                    p=(n+backoff*p)/(support+backoff)
        return math.log(p)

    def _boundary(self, left, word, right, cache):
        # Compare the candidate's transitions with/without either boundary.
        # Right evidence is available only inside the already typed pinyin.
        if self.native:
            return self.native.lib.ngram_boundary(self.native.handle,left[-4:],word,right[:1])
        delta=0.
        if left:
            for i,c in enumerate(word[:2]):
                delta+=self._logp(c,left+word[:i],cache)-self._logp(c,word[:i],cache)
        if right:
            delta+=self._logp(right[0],word,cache)-self._logp(right[0],'',cache)
        return min(2.7,max(0.,delta))

    @staticmethod
    def _score(item,left,right):
        word,_,n,role,near,following,skips,anchors=item
        prior=min(2.65,0.41*math.log1p(n))
        if role==3:
            prior+=1.35 if len(word)==2 else 2.1
        elif role==1:
            prior+=0.4
        best=0.
        for k in range(1,min(5,len(left))+1):
            count=near.get(left[-k:],0)
            if count:
                # A frequent one-character suffix can be the tail of a
                # different word. Avoid, for example, matching 良好实践
                # on just the last 好 of an unrelated longer prefix.
                strength=.56+.34*k
                if k==1 and len(left)>1 and left[-1] in '好我的有和是了也这在要不':
                    strength*=.32
                best=max(best,strength*math.log1p(count))
        after=0.
        for k in range(1,min(3,len(right))+1):
            count=following.get(right[:k],0)
            if count:
                after=max(after,(.45+.3*k)*math.log1p(count))
        # Distinctive bigram associations learnt from non-adjacent words.
        distant={}
        if skips:
            for d in range(4,len(left)+1):
                cue=left[-d:][:2]
                if cue in skips and cue not in distant:
                    distant[cue]=skips[cue] * (1-.32*d/WINDOW)
        skip=min(2.5,sum(sorted(distant.values(),reverse=True)[:2]))
        # A small, explicitly curated prior helps with low-count domain senses.
        hint=0.
        for cue in anchors:
            pos=left.rfind(cue)
            if pos>=0:
                hint=max(hint,3.7-.032*(len(left)-pos-len(cue)))
            if cue in right[:6]:
                hint=max(hint,2.6)
        return (prior+min(4.,best)+min(3.,after)+skip+hint,
                best+after+skip+hint, prior)

    def _winner(self, entries, old, left, right, cache, internal):
        if not entries:
            return None
        left=left[-WINDOW:]
        current=next((entry for entry in entries if entry[0]==old),None)
        if len(entries)==1 and current:
            return None
        ranked=[]
        for item in entries:
            word,py,count,role=item[:4]
            if len(word)!=len(old):
                continue
            score,evidence,prior=self._score(item,left,right)
            if (left or right) and (current or evidence or count>=6):
                score+=.5*self._boundary(left,word,right,cache)
            ranked.append((score,item,evidence,prior))
        if not ranked:
            return None
        ranked.sort(key=lambda v:-v[0])
        top,item,signal,prior=ranked[0]
        word,_,count,role=item[:4]
        if word==old:
            return None
        base=next((v[0] for v in ranked if v[1][0]==old),0.)
        gap=top-max(base, ranked[1][0] if len(ranked)>1 else 0.)
        # Never displace a known common word on frequency alone. Require
        # stronger evidence for changing a portion of a longer sentence.
        if current:
            if signal<.85 or gap<(1.85 if internal else 1.12):
                return None
        else:
            if internal:
                if (signal<1.5 and not (role==3 and len(word)>=3)) or top<2.25:
                    return None
            elif signal<.85 and not (role==3 or count>=8 or (role==1 and count>=3)):
                return None
            if gap<.6 or (top<1.42 and role!=3):
                return None
        return top-base,word

    def _sentence(self, text, left, cache):
        if self.native:
            return self.native.lib.ngram_sentence(self.native.handle,left[-4:],text)
        return sum(self._logp(char, left[-4:] + text[max(0,i-4):i], cache)
                   for i, char in enumerate(text))

    def propose(self,raw,spelling,base,prefix,context=True,alternatives=()):
        """Return optional full-consumption replacement and fallback lexicon choices."""
        if len(raw)<4 or len(raw)>96 or not base:
            return None,[]
        prefix=prefix[-WINDOW:] if context else ''
        clean=raw.replace("'",'')
        if not clean.isalpha() or not clean.isascii():
            return None,[]
        cache={}
        entries=self._read('words',clean) or []
        if "'" in raw:
            # An explicit separator must agree with every proposed reading.
            boundaries={len(raw[:i].replace("'",'')) for i,c in enumerate(raw) if c=="'"}
            def agrees(item):
                chars=0
                cuts=set()
                for syllable in item[1].split():
                    chars+=len(syllable)
                    cuts.add(chars)
                return boundaries<=cuts
            entries=[e for e in entries if agrees(e)]
        syllables=spelling.split()
        if not context:
            entries=[e for e in entries if e[3] or e[2]>=6]
        extra=sorted(entries,key=lambda x:-(x[2]+(100 if x[3]==3 else 0)))
        choices=[e[0] for e in extra[:3] if e[3] or e[2]>=4]
        if entries:
            best=self._winner(entries,base,prefix,'',cache,False)
            if best:
                return best[1],choices
            # A new multi-syllable expression can have a different segmentation
            # from the native engine, e.g. a complete word vs a partial prefix.
            if (len(extra)==1 and extra[0][3]==3 and len(extra[0][0])>=3
                    and len(base)!=len(extra[0][0])):
                return extra[0][0],choices
        if (not context or len(base)<4 or len(base)>32 or len(syllables)!=len(base)
                or ''.join(syllables)!=raw or not all('一'<=c<='鿿' for c in base)):
            return None,choices
        # Compare only complete native sentences with matching syllable counts.
        # Keep native rank as a prior. This also handles single-character
        # differences which the phrase lexicon intentionally does not target.
        original=base
        sentence_scores={}
        def fluency(s):
            if s not in sentence_scores:
                sentence_scores[s]=self._sentence(s,prefix,cache)
            return sentence_scores[s]
        if alternatives:
            cache.update(self.prefetch([base,*alternatives],prefix))
            best=fluency(base)
            for rank, option in enumerate(alternatives):
                if len(option)!=len(base):
                    continue
                score=fluency(option)-1.8-.4*rank
                if score>best:
                    best,base=score,option
        # Rescore spans of a single long composition. Keep the whole original
        # as a selectable fallback. Only replace complete, aligned syllables.
        proposals=[]
        spans={''.join(syllables[i:j]) for i in range(len(base)-1)
               for j in range(i+2,min(i+5,len(base))+1)}
        groups=self._batch('words',{key for key in spans if len(key)>=4 and key!=raw})
        for start in range(len(base)-1):
            for length in range(2,min(5,len(base)-start)+1):
                end=start+length
                if not start and end==len(base):
                    continue
                py=syllables[start:end]
                code=''.join(py)
                if len(code)<4:
                    continue
                group=groups.get(code)
                if not group:
                    continue
                group=[e for e in group if e[1].split()==py]
                old=base[start:end]
                # Unknown syllable sequences inside an n-best sentence often
                # cross word boundaries. Don't replace them on a weak prior.
                if not any(e[0]==old or (e[3]==3 and length>=3) for e in group):
                    continue
                pick=self._winner(group,old,prefix+base[:start],base[end:],cache,True)
                if pick:
                    gain,replacement=pick
                    proposals.append((gain,start,end,replacement))
        if proposals:
            # At most two high-confidence nonoverlapping edits per composition.
            chosen=[]
            for gain,start,end,w in sorted(proposals,reverse=True):
                if all(end<=i or start>=j for i,j in chosen):
                    edited=base[:start]+w+base[end:]
                    if fluency(edited) + gain < fluency(base):
                        continue
                    base=edited
                    chosen.append((start,end))
                    if len(chosen)==2:
                        break
        return (base if base!=original else None),choices
