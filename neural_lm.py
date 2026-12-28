"""Offline conditional neural sentence model. The shared model never stores user input."""
from ctypes import CDLL, POINTER, c_char_p, c_int, c_void_p, c_float, c_uint16
from hashlib import sha256
import json
import math
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
T = c_uint16
MAX_BEAM = 7
LIMIT = 32
MIN_SENTENCE = 5


class _BeamOwner:
    def __init__(self, model):
        self.model = model
        self.ptr = model.native.hs_beam_new()

    def __del__(self):
        if getattr(self, 'ptr', None):
            self.model.native.hs_beam_free(self.ptr)


class BeamSession:
    """One composition and one decoding thread. Drop on reset or context change."""
    def __init__(self):
        self.owner = None

    def clear(self):
        # A concurrent clear cannot reclaim a running call's local owner.
        self.owner = None

    def acquire(self, model):
        owner = self.owner
        if owner is None or owner.model is not model:
            owner = self.owner = _BeamOwner(model)
        return owner


class NeuralLM:
    def __init__(self, root=ROOT):
        info = json.loads((root/'neural.json').read_text(encoding='utf-8'))
        for filename in ('forward.nn','reverse.nn','syllables.json'):
            if sha256((root/filename).read_bytes()).hexdigest()!=info['parameters'][filename]:
                raise ValueError('Damaged or inconsistent neural weights')
        groups = json.loads((root/'syllables.json').read_text(encoding='utf-8'))
        self.letters = ['']
        self.syllable = {}
        self.by_hanzi = {}
        self.outputs = {}
        for code, (sound, letters) in enumerate(groups, 1):
            if not (sound.isascii() and sound.isalpha() and sound.islower() and
                    sound not in self.syllable and 0 < len(letters) <= 512):
                raise ValueError('Unexpected syllable inventory')
            self.syllable[sound] = code
            for letter in letters:
                n = len(self.letters)
                self.letters.append(letter)
                self.by_hanzi.setdefault(letter, {})[sound] = n
                self.outputs[letter,sound] = n
        self.native = CDLL(os.fspath(root/'hunshi_neural.so'))
        self.native.hs_open.argtypes = (c_char_p,c_char_p,c_int,POINTER(T))
        self.native.hs_open.restype = c_void_p
        self.native.hs_close.argtypes = (c_void_p,)
        self.native.hs_close.restype = None
        self.native.hs_decode.argtypes = (c_void_p,POINTER(T),c_int,POINTER(T),c_int,
                                           POINTER(T),c_int,POINTER(T),POINTER(c_float))
        self.native.hs_decode.restype = c_int
        self.fast = getattr(self.native, 'hs_decode_ex', None)
        if self.fast:
            self.fast.argtypes = (*self.native.hs_decode.argtypes, c_void_p, c_int)
            self.fast.restype = c_int
            self.native.hs_beam_new.argtypes = ()
            self.native.hs_beam_new.restype = c_void_p
            self.native.hs_beam_free.argtypes = (c_void_p,)
            self.native.hs_beam_free.restype = None
        sizes = (T*len(groups))(*(len(s) for _,s in groups))
        self.handle = self.native.hs_open(os.fsencode(root/'forward.nn'),os.fsencode(root/'reverse.nn'),
                                          len(groups),sizes)
        if not self.handle:
            raise ValueError('Incompatible neural weights or syllable groups')

    def close(self):
        if self.handle:
            self.native.hs_close(self.handle)
            self.handle = None

    def align(self, raw, spelling, incumbent, minimum=MIN_SENTENCE):
        # Never replace a known word with a partial spelling. Explicit
        # apostrophes are boundaries, even when another split is more likely.
        if not minimum <= len(incumbent) <= LIMIT:
            return None
        code = raw.replace("'",'')
        if len(code)<len(incumbent)*2 or not code.isascii() or not code.isalpha():
            return None
        sounds = spelling.split()
        if ("'" not in raw and len(incumbent)==len(sounds) and ''.join(sounds)==code
                and all((c,s) in self.outputs for c,s in zip(incumbent,sounds))):
            return sounds
        cuts = {len(raw[:k].replace("'",'')) for k,c in enumerate(raw) if c=="'"}
        # Some native candidates use a different split from the auxiliary
        # spelling. Reconstruct a verified reading for that exact candidate.
        paths = {0: []}
        for char in incumbent:
            nxt = {}
            for i, parts in paths.items():
                for sound in self.by_hanzi.get(char, ()):
                    end = i+len(sound)
                    if code.startswith(sound, i) and not any(i<c<end for c in cuts):
                        nxt.setdefault(end, parts+[sound])
            if not nxt:
                return None
            paths=nxt
        return paths.get(len(code))

    def search(self, sounds, prefix, seeds, *, session=None, top_only=False, score_only=False):
        n = len(sounds)
        if not 2 <= n <= LIMIT:
            return []
        history = [0]*5
        for i,ch in enumerate(reversed(prefix[-5:])):
            possible = self.by_hanzi.get(ch,{})
            if len(possible)==1:
                history[-1-i]=next(iter(possible.values()))
        pys = (T*n)(*(self.syllable[s] for s in sounds))
        tokens=[]
        for seq in seeds[:5]:
            if len(seq)!=n:
                continue
            row=[self.outputs.get(pair) for pair in zip(seq,sounds)]
            if all(row):
                tokens.extend(row)
        count=len(tokens)//n
        slots=count+2*MAX_BEAM
        result=(T*(slots*n))()
        logits=(c_float*(2*slots))()
        args = (self.handle,(T*5)(*history),n,pys,count,
                (T*max(len(tokens),1))(*tokens),slots,result,logits)
        if self.fast:
            owner = session.acquire(self) if session is not None else None
            mode = 2 if score_only else int(top_only)
            size = self.fast(*args, owner.ptr if owner else None, mode)
        else:
            size = self.native.hs_decode(*args)
        if not 0<=size<=slots:
            return []
        out=[]
        for j in range(size):
            seq=''.join(self.letters[x] for x in result[j*n:(j+1)*n])
            score=(logits[j*2]+logits[j*2+1])*.5
            if math.isfinite(score):
                out.append((seq,score))
        out.sort(key=lambda item:-item[1])
        return out[:1] if top_only else out

    def other_cuts(self, sounds):
        """Allow at most two local boundary alternatives, preserving every letter."""
        if len(sounds) > 18:
            return
        options=[]
        for i, sound in enumerate(sounds):
            # A final conversational particle may share the preceding syllable.
            if i==len(sounds)-1 and sound.endswith('a') and sound[:-1] in self.syllable:
                options.append((0,sounds[:-1]+[sound[:-1],'a']))
            # An ambiguous 'n' or 'g' may belong to the previous final.
            if i and sound[0] in ('g','n') and sound[1:] in self.syllable:
                prev=sounds[i-1]+sound[0]
                if prev in self.syllable:
                    priority=0 if i==len(sounds)-1 and sound[1:]=='a' else 2
                    options.append((priority,sounds[:i-1]+[prev,sound[1:]]+sounds[i+1:]))
            for final in ('an','ang','ao','en','ou','er'):
                stem=sound[:-len(final)]
                if sound.endswith(final) and stem in self.syllable and final in self.syllable:
                    options.append((1,sounds[:i]+[stem,final]+sounds[i+1:]))
        for _,candidate in sorted(reversed(options),key=lambda o:o[0])[:2]:
            yield candidate

    def propose(self, raw, spelling, prefix, seeds, stats, *, refine=False, session=None):
        if not seeds or not self.handle:
            return []
        original=seeds[0]
        sounds=self.align(raw,spelling,original)
        if not sounds:
            return []
        paths=self.search(sounds,prefix,seeds,session=session)
        if len(paths)<2:
            return []
        # Keep the incumbent even if both neural beams omitted it.
        shortlist=dict(paths[:5])
        likelihood=dict(paths)
        if original not in likelihood:
            return []
        shortlist[original]=likelihood[original]
        spoken_cut=(sounds[-1].endswith('a') and sounds[-1][:-1] in self.syllable)
        if "'" not in raw and (paths[0][1] < -.75 or spoken_cut):
            for readings in self.other_cuts(sounds):
                alternative=self.search(readings,prefix,[],session=session,top_only=True)
                if alternative:
                    phrase,score=alternative[0]
                    if phrase not in shortlist:
                        # Final 啊 is especially common in a spoken question.
                        # Retain the larger penalty for interior boundary edits.
                        spoken=readings[-1]=='a' and phrase.endswith('啊')
                        penalty=.50 if spoken else 1.25
                        if (spoken and refine and score>=-.55 and score>paths[0][1]
                                and readings[:-2]==sounds[:-1] and readings[-2]==sounds[-1][:-1]):
                            # Re-splitting the final vowel preserves every key.
                            # Require independent evidence for conversational 啊.
                            first=paths[0][0]
                            cache=stats.prefetch((first,phrase),prefix)
                            if (stats._sentence(phrase,prefix,cache)/len(phrase) >
                                    stats._sentence(first,prefix,cache)/len(first)+.55):
                                return [phrase,original]
                        shortlist[phrase]=score-penalty
        cache=stats.prefetch(shortlist,prefix)
        old_lm=stats._sentence(original,prefix,cache)
        combined=[]
        for phrase, nn_score in shortlist.items():
            lm=stats._sentence(phrase,prefix,cache)
            # Backoff evidence is capped: unknown names should not create
            # arbitrarily large penalties. A prior protects the 1.2 leader.
            if len(phrase)>len(original):
                # The extra syllable already paid a boundary penalty above.
                # Count only substitutions after aligning the inserted character.
                change=min(sum(a!=b for a,b in zip(phrase[:j]+phrase[j+1:],original))
                           for j in range(len(phrase)))
            else:
                change=sum(a!=b for a,b in zip(phrase,original))
            delta=lm*len(original)/len(phrase)-old_lm
            fusion=nn_score+.18*min(12,max(-12,delta))
            if phrase!=original:
                fusion-=1.7+.42*change
            combined.append((fusion,phrase))
        combined.sort(reverse=True)
        # A second neural proposal can be selected explicitly. Don't use more
        # slots on the first page; keep access to partial-word selections.
        best=combined[0][1]
        # Allow one high-confidence alternative on the same verified
        # syllables. Retain 1.4's boundary selection and the old reading.
        if (refine and best==original and paths[0][0]!=original
                and paths[0][1]>=-1.0 and paths[0][1]-paths[1][1]>=1.5):
            return [paths[0][0],original]
        if best==original:
            return [original,combined[1][1]] if combined[0][0]-combined[1][0] <= 5 else []
        return [best,original]
