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
        for name in ("ranker", "neural", "speller", "robust", "phrases", "disambiguator", "discourse"):
            if getattr(model, name) is None:
                raise RuntimeError(f"未能加载组件 {name}")
        if not model.core or not model.core.priors:
            raise RuntimeError('共享解码器或词库没有加载')
        if model.ranker.native is None or not model.neural.fast:
            raise RuntimeError('缺少 1.8 的只读统计索引或原生增量推断库')
        if not model.phrases.usage:
            raise RuntimeError("缺少同音字判别模型")
        if model.ranker.db.execute('PRAGMA quick_check').fetchone() != ('ok',):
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
        parts = 'qing bang wo gai yi xia zhe duan dai ma'.split()
        if not model.disambiguator.search(parts, '', ['请帮我改一下这段代码']):
            raise RuntimeError('整句网络推断失败')
        if not model.robust.search('nimingtainyoukognma', ''):
            raise RuntimeError('纠错网络推断失败')
        logits = model.discourse.predict(('换了一辆车','跑了一趟高速就没油了'))
        if model.discourse.choose(logits, ('油耗', '友好')) != '油耗':
            raise RuntimeError('跨句语义模型推断失败')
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
