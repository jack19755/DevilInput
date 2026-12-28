"""Offline state, scheduling and accelerated scoring regressions."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from lexicon import Dictionary,Decoder
from ranker import LanguageModel,NativeScores


class Incremental(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model=Dictionary()
        cls.d=Decoder(cls.model)
        cls.other=Decoder(cls.model)

    @classmethod
    def tearDownClass(cls):
        cls.d.close()
        cls.other.close()
        cls.model.close()

    def setUp(self):
        self.d.clear()
        self.other.clear()

    @staticmethod
    def snapshot(d):
        d.ensure(15)
        return (d.spelling(),d.items[:15],d.corrections,d.multi,d.parsed,d.total)

    def test_restore_edit_clear(self):
        d=self.d
        word='nimingtainyoukognma'
        for end in range(1,len(word)+1):
            d.refresh(word[:end], '今天')
            self.assertLessEqual(len(d._undo),3)
            self.assertTrue(d.active)
        self.assertEqual(len(d._undo),3)
        for end in range(len(word)-1,len(word)-4,-1):
            raw=word[:end]
            with patch.object(self.model.core,'query',side_effect=AssertionError('recomputed prefix')):
                d.refresh(raw,'今天')
            self.other.clear()
            self.other.refresh(raw,'今天')
            self.assertEqual(self.snapshot(d),self.snapshot(self.other))
            self.assertFalse(d.active)
        d.refresh(raw+'a','今天')
        d.refresh(raw[:4]+'x'+raw[4:],'今天')
        self.assertEqual(d._undo,[])
        d.clear()
        self.assertFalse(d.raw or d.items or d.has_prefix or d._undo or d._settings)
        self.assertFalse(d.active)

    def test_context_switch_and_prefix_selection(self):
        d=self.d
        d.refresh('youxiang',earlier=('汽车',))
        d.refresh('youxiangd',earlier=('汽车',))
        d.refresh('youxiang',earlier=('邮件',))
        self.assertEqual(d.items[0][0],'邮箱')
        self.assertEqual(d._undo,[])
        d.refresh('nihaoshijie')
        d.refresh('nihaoshijiex')
        d.refresh('nihaoshijie')
        self.assertEqual(d.select([x[0] for x in d.items].index('你好')),('你好',5))
        self.assertIsNone(d._settings)
        d.refresh('youhao',earlier=('停车','加油'))
        d.refresh('youhaod',earlier=('停车','加油'))
        d.refresh('youhao',earlier=('停车','加油'),context=False)
        self.assertEqual(d.items[0][0],'友好')
        self.assertEqual(d._undo,[])

    def test_worker_gating_and_fallback(self):
        d=self.d
        for raw in ('nihao','haode','xian','shijian','nzh','xbyqcf','zhengliyixia'):
            d.refresh(raw)
            self.assertFalse(d.page.info.flags & 4)
        for flag in ('robust','neural','correction','context','enhanced'):
            d.refresh('nimingtainyoukognma',**{flag:False})
            self.assertFalse(d.page.info.flags & 4)
        for raw in ('nimingtainyoukognma','haoed','zhnegliyixai','xbyiqichifnba'):
            d.refresh(raw)
            self.assertTrue(d.page.info.flags & 4)
            self.other.refresh(raw,parallel=False)
            self.assertFalse(self.other.page.info.flags & 4)
            self.assertEqual(self.snapshot(d),self.snapshot(self.other))
            d.clear()
            self.assertFalse(d.active)
            self.assertTrue(self.other.active)

    def test_no_background_work_survives_failure(self):
        with patch.object(self.model.core,'query',side_effect=ValueError('test interruption')):
            with self.assertRaises(ValueError):
                self.d.refresh('nimingtainyoukognma')
        self.assertFalse(self.d.active or self.d.page or self.d._undo)
        self.d.clear()
        self.assertFalse(self.d.active)
        self.d.refresh('nihao')
        self.assertEqual(self.d.items[0][0],'你好')

    def test_static_index_agrees_with_database(self):
        fast=LanguageModel()
        self.addCleanup(fast.close)
        self.assertIsNotNone(fast.native)
        with patch('ranker.NativeScores',side_effect=ValueError('test fallback')):
            ref=LanguageModel()
        try:
            ref.words=None
            for code in ('nihao','shi','shijian','denglu','pinyinsrf','qingbangwo'):
                self.assertEqual(fast._read('words',code),ref._read('words',code))
            for phrase in ('我们在讨论汽车的油耗','你明天有空吗','混世魔王拼音输入法','重大事件','请帮我看一下','我'*32):
                for pos in range(len(phrase)):
                    left=phrase[:pos]
                    word=phrase[pos:pos+2]
                    right=phrase[pos+2:]
                    self.assertAlmostEqual(fast._boundary(left,word,right,{}),
                                           ref._boundary(left,word,right,{}),places=11)
                    self.assertAlmostEqual(fast._sentence(phrase[pos:],left,{}),
                                           ref._sentence(phrase[pos:],left,{}),places=11)
        finally:
            ref.close()
        with TemporaryDirectory() as tmp:
            path=Path(tmp)
            (path/'ngram.bin').write_bytes(b'bad index')
            with self.assertRaises(ValueError):
                NativeScores(path/'language.sqlite')


if __name__=='__main__':unittest.main()
