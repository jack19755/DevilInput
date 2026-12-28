"""On-device pinyin repair. Candidate strings are suggestions, never editor mutations."""
import ctypes as C
from hashlib import sha256
from pathlib import Path
import os
import json
import re

ROOT = Path(__file__).resolve().parent
T=C.c_uint16
WIDTH=32
MAX_SPELLINGS=9
# Only weak hints at the end of the first page when a nearby spelling is
# also valid. These are phrases, not a map of specific mistakes.
COMMON=('你好','好的','谢谢','再见','明天','今天','知道','收到','可以','我们',
        '你们','什么','为什么','怎么','中国','现在','已经','时间','整理','输入法')


class Speller:
    def __init__(self, root=ROOT, *, core=None):
        data=(root/'syllables.json').read_bytes()
        self.sounds=['']+[item[0] for item in json.loads(data)]
        self.lib=C.CDLL(os.fspath(root/'hunshi_neural.so'))
        self.lib.spell_open.argtypes=[C.c_char_p,C.c_char_p]
        self.lib.spell_open.restype=C.c_void_p
        self.lib.spell_close.argtypes=[C.c_void_p]
        self.lib.spell_close.restype=None
        self.lib.spell_suggest.argtypes=[C.c_void_p,C.c_char_p,C.c_int,C.POINTER(C.c_float),C.POINTER(T)]
        self.lib.spell_suggest.restype=C.c_int
        # The shared decoder has already verified the same syllable digest.
        self._owner=core
        self._handle=(core.lib.devil_speller(core.handle) if core else
                      self.lib.spell_open(os.fsencode(root/'spelling.bin'),sha256(data).digest()))
        if not self.handle:
            raise ValueError('Cannot load the spelling model')

    @property
    def handle(self):
        return self._handle if not self._owner or self._owner.handle else None

    def close(self):
        if self._handle and not self._owner:
            self.lib.spell_close(self._handle)
        self._handle=self._owner=None

    def paths(self, raw):
        scores=(C.c_float*MAX_SPELLINGS)()
        ids=(T*(MAX_SPELLINGS*WIDTH))()
        size=self.lib.spell_suggest(self.handle,raw.encode('ascii'),MAX_SPELLINGS,scores,ids)
        return [(scores[i],[self.sounds[t] for t in ids[i*WIDTH:(i+1)*WIDTH] if t])
                for i in range(size)]


# Keep preferences local to a verified spelling. Never substitute in committed text.
NUMBER_STEMS=('手机','电话','微信','车牌','证件','身份证','订单','座位','车次','门牌',
              '房间','编','账','帐','序','工','学','卡','符','病历','挂','取','牌','房')
NUMERALS='零〇一二两三四五六七八九十百千万亿'
ACTIONS=('整理','梳理','检查','确认','处理','了解','看','看下','等','稍等','尝试','想','问',
         '说','找','试','改','查','调整','分析','解释','准备','核对','测试','优化','帮忙','研究',
         '总结','讨论','联系','更新','分享','修改','考虑','咨询','说说','帮我')
UNITS=('岁','分钟','小时','公里','厘米','元','万元','米','公斤','千克','个月','天','人','个','次','级')
LIST=re.compile(r'一下(?=(?:[几零一二两三四五六七八九十]{1,4}[个项条点份种件类]|内容|事项|条款|各项))')


def edit_kind(raw,corrected):
    """Classify a one-key edit; no characters are stored in the adaptive hint."""
    if len(raw)>len(corrected):
        return 'extra'
    if len(raw)<len(corrected):
        return 'omission'
    return 'neighbor' if sum(a!=b for a,b in zip(raw,corrected))==1 else 'swap'


def preferences(raw, prefix, leader=''):
    """Full-input alternatives in preference order, otherwise leave scoring alone."""
    code=raw.replace("'",'')
    if code in ('hao','haode','zhengliyixia','yixia'):
        syllables={'hao':('hao',),'haode':('hao','de'),'zhengliyixia':('zheng','li','yi','xia'),
                   'yixia':('yi','xia')}[code]
        cuts=set()
        n=0
        for sound in syllables:
            n+=len(sound)
            cuts.add(n)
        n=0
        for c in raw:
            if c=="'" and n not in cuts:
                return ()
            n+=int(c!="'")
        if code in ('hao','haode'):
            ending='的' if code=='haode' else ''
            number=prefix.endswith(NUMBER_STEMS) or bool(prefix and prefix[-1] in NUMERALS)
            return tuple(ch+ending for ch in ('号好' if number else '好号'))
        if code=='zhengliyixia':
            return ('整理一下','整理以下')
        if not prefix or prefix.endswith(ACTIONS):
            return ('一下','以下')
        if prefix.endswith(UNITS) or prefix.endswith(('包括','列出','分为','根据','请阅读','具有','包含')):
            return ('以下','一下')
    # Only adjust a fully decoded final pair. A following list or noun is not
    # part of this rule (e.g. 整理以下内容). Keep both alternatives selectable.
    if code.endswith('yixia') and leader.endswith(('以下','一下')) and len(leader)>2:
        before=leader[:-2]
        if before.endswith(ACTIONS):
            return (before+'一下',before+'以下')
        for unit in UNITS:
            if before.endswith(unit) and len(before)>len(unit) and before[-len(unit)-1] in NUMERALS:
                return (before+'以下',before+'一下')
    if 'yixia' in code and LIST.search(leader):
        return (LIST.sub('以下',leader),leader)
    return ()
