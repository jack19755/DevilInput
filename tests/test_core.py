"""Both adapters share the native decoder. Synthetic keystrokes only."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import lexicon
from desktop_core import SharedCore

class SharedEngine(unittest.TestCase):
    def engine(self, backend='auto'):
        m=lexicon.Dictionary(backend)
        self.addCleanup(m.close)
        d=lexicon.Decoder(m)
        self.addCleanup(d.close)
        return d

    def test_common_and_novel_without_system_session(self):
        d=self.engine()
        self.assertTrue(d.model.core.priors)
        with patch('ctypes.CDLL',side_effect=AssertionError('Unexpected library load')):
            for raw,expected,route in [('nihao','你好','lexical'),('haode','好的','lexical'),
                    ('zhengliyixia','整理一下','lexical'),('woxiangqubeijing','我想去北京','consensus')]:
                d.refresh(raw)
                self.assertEqual(d.method,route)
                self.assertEqual(d.select(0),(expected,len(raw)))
            d.refresh('nihaoshijie')
            self.assertEqual(d.select([w for w,_ in d.items].index('你好')),('你好',5))
        self.assertFalse(hasattr(d.model,'legacy_instance'))

    def test_live_adapter_without_legacy_library(self):
        original=lexicon.C.CDLL
        def open_local(name,*args,**kwargs):
            self.assertNotIn('libpinyin',str(name))
            return original(name,*args,**kwargs)
        with patch('ctypes.CDLL',side_effect=open_local):
            d=self.engine()
            for code,word in [('nihao','你好'),("xi'an",'西安'),('pysrf','拼音输入法'),
                              ('woxiangqubeijing','我想去北京'),('nihap','你好'),
                              ('nimingtainyoukognma','你明天有空吗')]:
                d.refresh(code)
                self.assertEqual(d.route,'core')
                self.assertEqual(d.select(0),(word,len(code)))
            self.assertFalse(hasattr(d.model,'legacy_instance'))

    def test_backspace_across_native_methods(self):
        d=self.engine()
        d.refresh('nihaoshijie')
        first=d.items[:10]
        self.assertEqual(d.method,'lexical')
        d.refresh('nihaoshijiex')
        d.refresh('nihaoshijie')
        self.assertEqual(d.items[:10],first)
        self.assertEqual(d.method,'lexical')
        self.assertEqual(d.select(0),('你好世界',11))
        d.clear()
        self.assertIsNone(d.page)
        self.assertFalse(d._undo)

    def test_lattice_and_deep_paging(self):
        d=self.engine()
        d.refresh('shi')
        self.assertEqual(d.route,'core')
        d.ensure(210)
        self.assertGreaterEqual(len(d.items),200)
        self.assertEqual(d.select(199)[1],3)
        d.refresh('nimingtainyoukognma')
        self.assertEqual(d.route,'core')
        self.assertEqual(d.select(0),('你明天有空吗',19))
        d.refresh('shijian','重大')
        self.assertEqual(d.select(0),('事件',7))
        d.refresh("xi'an")
        self.assertEqual(d.select(0),('西安',5))
        d.refresh('nihao',enhanced=False)
        self.assertEqual(d.route,'core')
        self.assertEqual(d.select(0),('你好',5))

    def test_partial_characters_and_separators(self):
        d=self.engine('core')
        for raw,word,used in [('shi','䶡',3),("shi'jie",'䶡',4),('nang','齉',4)]:
            d.refresh(raw)
            d.ensure(600)
            labels=[w for w,_ in d.items]
            self.assertEqual(len(labels),len(set(labels)))
            self.assertEqual(d.select(labels.index(word)),(word,used))

    def test_english_and_empty_paths(self):
        d=self.engine()
        self.assertTrue(d.model.literal('input'))
        for code in ('ipv','ibus','ubuntu','input'):
            d.refresh(code)
            self.assertFalse(d.total)
            self.assertFalse(d.items and d.items[0][0]!=code)
        for code in ('wmkyy','pinyinsrf','shjain','nimingtainyoukognma'):
            d.refresh(code)
            self.assertTrue(d.items)
            self.assertEqual(d.route,'core')
            self.assertTrue(d.active)
            d.clear()
            self.assertFalse(d.active)

    def test_word_graph_without_neural_network(self):
        d=self.engine()
        d.refresh('woxiangqubeijing',neural=False)
        self.assertEqual(d.method,'lattice')
        self.assertEqual(d.select(0),('我想去北京',16))
        d.refresh('shjain','重大',neural=False)
        self.assertEqual(d.select([w for w,_ in d.items].index('事件')),('事件',3))

    def test_context_preserves_partial_slots_and_edit_kind(self):
        d=self.engine()
        for raw,left,word,used in [('zhongguoren','你好世界','中国',8),
                                   ('zhongdashijian','','重大',7)]:
            d.refresh(raw,left)
            self.assertEqual(d.select(2),(word,used))
        d.refresh('haoed')
        self.assertEqual(d.corrections.get('好的'),'hao de')
        self.assertNotIn('好的',d.multi)
        for raw,goal in [('nimenqunalia','你们去哪里啊'),('ganxiekuajiang','感谢夸奖')]:
            d.refresh(raw)
            self.assertEqual(d.select(0),(goal,len(raw)))

    def test_broken_index_does_not_prevent_typing(self):
        with TemporaryDirectory() as folder:
            p=Path(folder)
            (p/'dictionary.bin').write_bytes(b'incomplete')
            (p/'core.json').write_bytes((ROOT/'core.json').read_bytes())
            with self.assertRaises(ValueError):SharedCore(p)
        with patch.object(lexicon,'SharedCore',side_effect=ValueError('broken index')):
            d=self.engine()
            d.refresh('nihao')
            self.assertEqual(d.route,'emergency')
            self.assertEqual(d.select(0),('你好',5))

if __name__=='__main__':unittest.main()
