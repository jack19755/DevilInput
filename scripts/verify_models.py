#!/usr/bin/python3
"""Fail before modifying IBus if an optional component silently fell back."""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def verify():
    import gi
    gi.require_version("IBus", "1.0")
    from gi.repository import IBus
    import lexicon

    model = lexicon.Dictionary(backend='core')
    decoder = None
    try:
        if (not model.core.priors or model.core.features != 31 or not model.phrases):
            raise RuntimeError('未加载完整的本地词库和神经网络')
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect((ROOT/'language.sqlite').as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
            if db.execute('PRAGMA quick_check').fetchone() != ('ok',):
                raise RuntimeError('词库未通过 SQLite 检查')
        decoder = lexicon.Decoder(model)
        for raw, expected in [('haode', '好的'), ('hsmw', '混世魔王')]:
            decoder.refresh(raw)
            if decoder.select(0) != (expected, len(raw)):
                raise RuntimeError(f'拼音解码异常 {raw}')
        decoder.refresh('nihao')
        if decoder.route!='core' or decoder.select(0)!=('你好',5):
            raise RuntimeError('共享词库解码异常')
        decoder.refresh('shi')
        decoder.ensure(210)
        if decoder.select(199)[1]!=3 or not model.literal('input'):
            raise RuntimeError('翻页字表或英文词库不可用')
        decoder.refresh('woxiangqubeijing',neural=False)
        if decoder.method!='lattice' or decoder.select(0)!=('我想去北京',16):
            raise RuntimeError('自研词图解码失败')
        decoder.refresh('nimingtainyoukognma')
        if decoder.route!='core' or decoder.select(0)!=('你明天有空吗',19):
            raise RuntimeError('多错纠正失败')
        for raw,earlier,expected in (
                ('qingbangwogaiyixiazheduandaima', (), '请帮我改一下这段代码'),
                ('youhao', ('换了一辆车','跑了一趟高速就没油了'), '油耗'),
                ('xbyiqichifnba', (), '下班一起吃饭吧'),
                ('haoed', (), '好的')):
            decoder.refresh(raw,earlier=earlier)
            if decoder.select(0)!=(expected,len(raw)):
                raise RuntimeError(f'原生重排或纠错自检失败 {raw}')
        if decoder.edit(0)!='swap':
            raise RuntimeError('原生拼写类型判断异常')
        if set(sys.modules).intersection({'ranker','neural_lm','robust','context_lm',
                                         'short_rank','spelling','discourse_lm'}):
            raise RuntimeError('检测到旧版 Python 重排组件')
        decoder.toggle_traditional()
        if decoder.display('中国') != '中國':
            raise RuntimeError('OpenCC 加载失败')
        if '/libpinyin.so' in Path('/proc/self/maps').read_text():
            raise RuntimeError('检测到不应加载的系统拼音库')
        print('共享解码器、拼音词库、神经网络、纠错模型、整句消歧、跨句语义和简繁转换均已就绪。')
    finally:
        if decoder is not None:
            decoder.close()
        model.close()


if __name__ == '__main__':
    try:
        verify()
    except Exception as exc:
        sys.exit(f'混世魔王自检失败，未更改桌面输入源。{exc}')
