"""Confidence-gated reranking of complete, verified, correctly typed readings."""
from bisect import bisect_left
from hashlib import sha256
import json
import math
from pathlib import Path
from spelling import NUMBER_STEMS, NUMERALS
import sys

ROOT = Path(__file__).resolve().parent
MAGIC = b'HSMWpri1'
PARTICLES = '吗呢吧啊呀啦嘛呗哦哇哈'
# Common stand-alone replies. Do not force them in a longer composition.
REPLIES = {
    'shou dao':'收到', 'mei shi':'没事', 'mei shi de':'没事的',
    'xiang yi xia':'想一下', 'zao shui ba':'早睡吧', 'zai hui':'再会',
    'zai shuo':'再说', 'qu na':'去哪', 'wan an':'晚安',
}
# Good adjacent cues can be poor topic labels at a sentence boundary.
LOCAL_ONLY = frozenset('重大 具体 未来 还有 直接 已有 可能 最终 一定 请你 形成 取得 逐渐 改变'.split())


def pack(word):
    """A collision-free 60-bit key for two to four CJK characters."""
    if not 2 <= len(word) <= 4:
        return 0
    k = 0
    for ch in word:
        if not '一' <= ch <= '鿿':
            return 0
        k = (k << 15) | (ord(ch)-0x4dff)
    return k << 4


def usage_features(before, after):
    """Bounded context around a homophone. Hide the character being scored."""
    left = ('^^^'+before)[-3:]
    right = (after+'$$$$')[:4]
    return ['bias', 'L'+left[-1:], 'LL'+left[-2:], 'LLL'+left,
            'R'+right[0], 'RR'+right[:2], 'RRR'+right[:3],
            'LR'+left[-1]+right[0], 'LRR'+left[-1]+right[:2],
            'LLR'+left[-2:]+right[0], 'B'+left[-2], 'N'+right[1],
            'N2'+right[2], 'N3'+right[3], 'end'+str(min(4,len(after))),
            'double' if right[0]==right[1] and len(after)>1 else 'single']


class FullPinyin:
    """Share immutable word evidence. Never cache a query or its history."""

    def __init__(self, root=ROOT):
        blob = (root/'phrase_prior.bin').read_bytes()
        body = memoryview(blob)[40:]
        if (blob[:8] != MAGIC or not body or len(body)%8 or sys.byteorder != 'little'
                or sha256(body).digest() != blob[8:40]):
            raise ValueError('Invalid word prior')
        self.table = body.cast('Q')
        self.dialogue_enabled = True
        self.usage = {}
        try:
            usage = json.loads((root/'usage.json').read_bytes())
            if (usage.get('format') == 1 and 'bias' in usage['weights']
                    and all(isinstance(v,(int,float)) and math.isfinite(v) and abs(v)<50
                            for v in usage['weights'].values())):
                self.usage = usage['weights']
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        self.terms = {}
        self.starts = {}
        self.topics = {}
        for word, py, cues in json.loads((root/'noisy.json').read_bytes())['terms']:
            parts = tuple(py.split())
            if not 2 <= len(word) == len(parts) <= 8:
                continue
            if cues:
                self.topics.setdefault(parts,{})[word] = tuple(cues)
                continue
            self.terms[parts] = word
            if len(word) >= 3:
                self.starts.setdefault(parts[0], []).append(parts)
        self.topics['shi','li']['视力'] += ('孩子','学生','验光')
        self.topics['bu','shu']['不熟'] += ('对本地','对当地','人生地')
        self.topic_widths = sorted({len(k) for k,g in self.topics.items() if len(g)>1}, reverse=True)
        for rows in self.starts.values():
            rows.sort(key=len, reverse=True)

    def weight(self, word):
        k = pack(word)
        if not k:
            return 0
        i = bisect_left(self.table, k)
        if i >= len(self.table) or self.table[i] & ~15 != k:
            return 0
        return self.table[i] & 15

    def contextual(self, parts, text, left):
        # Recheck homophones even inside a long candidate. Only use cues
        # already typed near the word. Keep unresolved ties as they are.
        for i in range(len(parts)-1):
            group = self.topics.get(tuple(parts[i:i+2]))
            if not group or len(group)<2 or text[i:i+2] not in group:
                continue
            before=(left+text[:i])[-8:]
            after=text[i+2:i+6]
            matching=[w for w,cues in group.items() if
                      any(c in before or c in after for c in cues)]
            if len(matching)==1:
                text=text[:i]+matching[0]+text[i+2:]
        return text

    def across_clauses(self, nn, stats, raw, spelling, seeds, left, earlier, discourse=None):
        """Only compare verified homophones. Never feed a past clause to a
        model trained on directly adjacent characters as if it were a prefix.
        """
        text = seeds[0]
        parts = nn.align(raw, spelling, text, minimum=2)
        if not parts:
            return None
        # A confirmed term can recur even if we have no topic labels for it.
        # Only consider strong, full-length dictionary alternatives with the
        # same reading at the start of a clause, never a prefix completion.
        if not left and 2 <= len(parts) <= 4 and tuple(parts) not in self.topics:
            alternatives = [w for w in seeds if len(w)==len(parts) and self.weight(w)>=9
                            and all(pair in nn.outputs for pair in zip(w,parts))]
            for clause in reversed(earlier):
                matches = [w for w in alternatives if w in clause]
                if matches:
                    if len(matches)==1 and matches[0]!=text:
                        return matches[0]
                    break
        result = text
        scores = None
        for start in range(len(parts)-1):
            for width in self.topic_widths:
                end = start + width
                if end > len(parts):
                    continue
                reading = tuple(parts[start:end])
                group = self.topics.get(reading, {})
                old = text[start:end]
                options = discourse.groups.get(reading, ()) if discourse else ()
                if old not in options and (len(group)<2 or old not in group):
                    continue
                before, after = left + text[:start], text[end:]
                # The new sentence's own cues and established phrases (e.g.
                # 邮箱地址) take precedence over the previous topic.
                if any(c in before or c in after for cues in group.values() for c in cues):
                    break
                if any(self.weight(before[len(before)-a:]+old+after[:b]) >= 9
                       for a in range(min(len(before),4-width)+1)
                       for b in range(min(len(after),4-width-a)+1) if a+b):
                    break
                replacement = old
                for clause in reversed(earlier):
                    hits = [word for word,cues in group.items()
                            if word in clause or any(c in clause and c not in LOCAL_ONLY for c in cues)]
                    if not hits:
                        continue
                    # A tie in the latest relevant clause must not resurrect
                    # an older, conflicting topic.
                    if len(hits)==1:
                        replacement = hits[0]
                    break
                else:
                    # Reuse one inference across the composition, never across
                    # keystrokes, commits or fields. Explicit cues win ties.
                    if old in options:
                        if old=='时间' and any(x in before[-8:] for x in
                                ('规划','安排','预留','抽出','节省','空闲','耗时','时长')):
                            break
                        if scores is None:
                            scores = discourse.predict(earlier)
                        replacement = discourse.choose(scores, options) or old
                if replacement != old:
                    cache = {}
                    local = stats._boundary(before, old, after, cache)
                    other = stats._boundary(before, replacement, after, cache)
                    if local-other < 1.0:
                        result = result[:start] + replacement + result[end:]
                break
        if result != text and all(pair in nn.outputs for pair in zip(result,parts)):
            return result
        return None

    def technical(self, parts, old, left, seeds):
        """Only consider whole aligned syllables and non-overlapping terms."""
        # Frequent collisions with ordinary language. A token crossing the
        # proposed right boundary can be a real word (e.g. 输入 + 发票).
        def compatible(before, segment, after, word):
            if word == '本地部署' and segment == '本地不熟':
                if before.endswith(('对','在','我','他','她','你','我们','自己','这里')):
                    return False
            if word == '分布式':
                if after.startswith(('意图','十分','分均','分广','分散')):
                    return False
                if after.startswith(('什么','怎样','如何','均匀','否','指','指的','多','不','哪')):
                    return False
            if after and segment[-1] != word[-1]:
                boundary = max(self.weight(segment[-1]+after[:j]) for j in (1,2,3))
                if boundary >= 8 and not after.startswith(('怎么用','怎么安装')):
                    return False
            return True

        parts = tuple(parts)
        exact = self.terms.get(parts)
        if exact:
            return exact if compatible(left,old,'',exact) else old
        i = 0
        text = old
        while i < len(parts):
            for seq in self.starts.get(parts[i], ()):
                j = i+len(seq)
                if parts[i:j] != seq:
                    continue
                word = self.terms[seq]
                if word=='微服务' and text[j:].startswith('员'):
                    continue
                if text[i:j] == word:
                    i = j-1
                    break
                # Avoid synthesizing a term across a word boundary. Require
                # an existing full candidate which places the term here.
                if (any(len(s)==len(parts) and s[i:j]==word for s in seeds)
                        and compatible(left+text[:i],text[i:j],text[j:],word)):
                    text = text[:i]+word+text[j:]
                    i = j-1
                    break
            i += 1
        return text

    def short(self, nn, stats, parts, original, prefix, seeds):
        """2–4 characters. The incumbent must first match every letter."""
        code = ''.join(parts)
        py = ' '.join(parts)
        if not prefix and py in REPLIES:
            return REPLIES[py]
        if '号' in original:
            stem = prefix + original.partition('号')[0]
            if stem.endswith(NUMBER_STEMS+('的',)) or (stem and stem[-1] in NUMERALS):
                return original
        group = {r[0]:r for r in stats._read('words',code) or () if r[1] == py}
        current = group.get(original)
        if current and (current[3] or stats._score(current,prefix,'')[1] >= .85):
            return original
        # Avoid accepting a very rare reading of a standalone greeting in
        # preference to a much more common attested word (wan an vs wa nan).
        prior = self.weight(original)
        if not prefix and not current and prior < 8:
            other = [w for w,row in group.items() if row[2]>=3 and self.weight(w)>=prior+6]
            if len(other)==1:
                return other[0]
        paths = nn.search(parts,prefix,seeds)
        if len(paths)<2 or paths[0][0]==original:
            return original
        new,confidence = paths[0]
        lead = confidence-paths[1][1]
        advantage = confidence-dict(paths).get(original,confidence)
        if advantage < 1 or confidence < -1.5:
            return original
        candidate = group.get(new)
        old_count = current[2] if current else 0
        count = candidate[2] if candidate else 0
        lexical = self.weight(new)
        # A known idiom, name or word should not be displaced by a stray
        # sequence of common characters just because the latter is frequent.
        if prior>=7 and lexical+4 < prior and count<4:
            return original
        cache = {}
        gain = stats._sentence(new,prefix,cache)-stats._sentence(original,prefix,cache)
        if count >= max(4,2*old_count) and lead >= .15 and gain >= -.25:
            return new
        if old_count or original[0]==original[1]:
            return original
        if confidence>=-.7 and lead>=1.5 and new[-1] in PARTICLES:
            return new
        if not prefix and not prior and lead>=1.4 and confidence>=-.8 and advantage>=1.5:
            return new
        if gain>=3 and lead>=1 and confidence>=-.8:
            return new
        return original


    def dialogue(self, parts, text, left):
        """Resolve independent homophones on one verified reading.

        Only the current composition is writable. A fragment may begin in
        committed context but must end in the current composition.
        """
        # 再 + a repeated or measured action. A place, progressive marker
        # or measurement question (在多大范围) provides no such evidence.
        for i, char in enumerate(text):
            if char != '在' or parts[i] != 'zai':
                continue
            before = left + text[:i]
            after = text[i+1:]
            if before.endswith(('正','现','所','存','还','一直','仍','就','都','总','常','刚才','好像')):
                continue
            repeat = after.startswith(('多找','多看','多加','多买','多说','多写','多试','多给',
                                       '多发','多等','多拍','多问','多做','多拿','多想','多搜',
                                       '少放','少加','多放','多跑','多读','多练','多学','多喝',
                                       '快一点','慢一点','大一点','小一点','便宜点','短一点'))
            request = after.startswith(('帮我看看','帮我查','帮我找','帮我确认','帮我检查',
                                        '给我一次','给我一点','给我几','给我半','给我两'))
            verb = next((v for v in ('检查','确认','核对','试','说','看','查','帮','问','发',
                                     '买','来','找','拍','写','想','读','听','走','改','等','算')
                         if after.startswith(v)), '')
            measured = False
            if verb:
                tail = after[len(verb):]
                measured = (tail.startswith(('一次','一遍','一下','几次','几个','两次','两遍',
                                              '一点','一会','一份','一个','一张','一条','一些'))
                            or (len(verb)==1 and tail.startswith(verb)))
                if tail.startswith(('一个','一份','一张','一条','一些','几个')) and not before.endswith(
                        ('请','可以','可不可以','麻烦','能不能','还想','帮我','能','要不','咱们')):
                    measured = False
                if tail.startswith('一边') and verb in ('检查','确认','核对','说','来','读','听','试'):
                    after = verb+'一遍'+tail[2:]
                    measured = True
            sequential = (before.endswith(('以后','之后','好了','完成后','结束后','明天','下次','然后'))
                          or '先' in before[-7:])
            # Let independent corpus evidence rescue other high-confidence
            # cases. Stick with the existing reading for ambiguous prefixes.
            odds = sum(self.usage.get(k,0.) for k in usage_features(before,after))
            if after.startswith(('多大','多久','多少','多伦多','多家','多个','多发区','多发地')):
                continue
            if before.endswith(('你','他','她','我')) and after.endswith(('吗','呢')) and not repeat:
                continue
            learned = len(after)>=2 and odds>=.8
            request = request and odds>=-1.3
            if repeat or request or measured or learned or (sequential and after.startswith(
                    ('继续','升级','决定','处理','告诉','走','聊','定','说','试','发','看','联系'))):
                text = text[:i]+'再'+after

        # 用语 is a noun. A following action still allows 日常用于办公.
        # Keep 作用域, 适用于 and 用于测试 outside this preference.
        noun_context = ('日常','常见','网络','专业','客服','礼貌','文明','书面','口头',
                        '生活','商务','工作','行业','服务','旅游','规范','常','英语','中文',
                        '汉语','聊天','交流','办公','社交','学术','法律','正式','口语')
        for i in range(len(parts)-1):
            if parts[i:i+2] != ['yong','yu'] or text[i:i+2] not in ('用于','用语','用雨','用鱼'):
                continue
            before = left+text[:i]
            after = text[i+2:]
            noun = (before.endswith(noun_context) and not before.endswith(('经常','通常','时常','平常','正常')))
            if after and not after.startswith(('的','是','有点','不太','和','都','很','要','列表','词库',
                                                '大全','样本','规范','怎么','有哪些','换成','是否','太','比较')):
                continue
            if noun or before.endswith(('里的','中的','他的','你的','这里的','这类','这种','几句')):
                text = text[:i]+'用语'+after
            elif i>=2:
                # Recover a lost modifier from its syllables only within
                # an attested noun phrase. Never retouch previous commits.
                name = {('ke','fu'):'客服', ('lv','you'):'旅游', ('li','mao'):'礼貌',
                        ('kou','tou'):'口头', ('ri','chang'):'日常', ('zhuan','ye'):'专业',
                        ('wang','luo'):'网络'}.get(tuple(parts[i-2:i]))
                if name:
                    text = text[:i-2]+name+'用语'+after

        # 打错字 and 写错字 are lexical units. Do not treat 大错特错 or
        # 犯了大错 as typing errors. A complete syllable must match each
        # character, including the suffix after a partial manual selection.
        for i, sound in enumerate(parts):
            before = left+text[:i]
            if sound=='da' and parts[i:i+2]==['da','cuo'] and text[i:i+2] in ('大错','打错','搭错'):
                if before.endswith(('犯','犯了','犯下','铸成','酿成','犯下了','铸成了')):
                    continue
                rest = text[i+2:]
                typing = (parts[i+2:i+3]==['zi'] and not rest.startswith(('自己','自然','自动','自行')))
                if typing or rest.startswith(('号码','电话','拼音','名字','地址','密码','了一个字')) or (
                        rest=='了' and before.endswith(('我','你','他','她','是不是','刚才','又','好像'))):
                    text = text[:i]+'打错'+rest
                    if typing:
                        text = text[:i+2]+'字'+rest[1:]
            elif sound=='zi' and before.endswith(('打错','写错','输错','敲错','拼错','错别')):
                if text[i] in '子自' and not text[i:].startswith(('自己','自动','自然','自行')):
                    text = text[:i]+'字'+text[i+1:]
        return text

    def refine(self, nn, stats, raw, spelling, prefix, seeds):
        if not seeds or not 2 <= len(seeds[0]) <= 32:
            return None
        old = seeds[0]
        parts = nn.align(raw,spelling,old,minimum=2)
        if not parts:
            return None
        target = self.technical(parts,old,prefix,seeds)
        if target==old and len(old)<=4 and tuple(parts) not in self.terms:
            target = self.short(nn,stats,parts,old,prefix,seeds)
        target = self.contextual(parts,target,prefix)
        if self.dialogue_enabled:
            target = self.dialogue(parts,target,prefix)
        if target!=old and len(target)==len(parts) and all(pair in nn.outputs for pair in zip(target,parts)):
            return target
        return None
