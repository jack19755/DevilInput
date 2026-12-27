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

    model = lexicon.Dictionary()
    decoder = None
    try:
        for name in ("ranker", "neural", "speller", "robust", "phrases", "disambiguator"):
            if getattr(model, name) is None:
                raise RuntimeError(f"未能加载组件 {name}")
        if not model.phrases.usage:
            raise RuntimeError("缺少同音字判别模型")
        if model.ranker.db.execute('PRAGMA quick_check').fetchone() != ('ok',):
            raise RuntimeError('词库未通过 SQLite 检查')
        decoder = lexicon.Decoder(model)
        for raw, expected in [('haode', '好的'), ('hsmw', '混世魔王')]:
            decoder.refresh(raw)
            if decoder.select(0) != (expected, len(raw)):
                raise RuntimeError(f'拼音解码异常 {raw}')
        parts = 'qing bang wo gai yi xia zhe duan dai ma'.split()
        if not model.disambiguator.search(parts, '', ['请帮我改一下这段代码']):
            raise RuntimeError('整句网络推断失败')
        if not model.robust.search('nimingtainyoukognma', ''):
            raise RuntimeError('纠错网络推断失败')
        decoder.toggle_traditional()
        if decoder.display('中国') != '中國':
            raise RuntimeError('OpenCC 加载失败')
        print('拼音词库、神经网络、纠错模型、整句消歧和简繁转换均已就绪。')
    finally:
        if decoder is not None:
            decoder.close()
        model.close()


if __name__ == '__main__':
    try:
        verify()
    except Exception as exc:
        sys.exit(f'混世魔王自检失败，未更改桌面输入源。{exc}')
