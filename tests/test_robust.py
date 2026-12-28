"""Regression cases for multi-error and mixed-initial input. No desktop needed."""
import json
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import lexicon
from tests.reference import isolated_decoder
from robust import Robust
from neural_lm import NeuralLM
from spelling import Speller


class NoisyInput(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model=lexicon.Dictionary()
        cls.d=lexicon.Decoder(cls.model)
        assert cls.model.core.features & 8

    @classmethod
    def tearDownClass(cls):
        cls.d.close()
        cls.model.close()

    def choices(self,raw,left='',**opts):
        self.d.refresh(raw,left,**opts)
        items=[x for x,_ in self.d.items]
        self.assertEqual(len(items),len(set(items)))
        return items

    def check_first(self,raw,phrase,left=''):
        page=self.choices(raw,left)
        self.assertEqual(page[0],phrase,(raw,page[:5]))
        self.assertIn(phrase,self.d.multi)
        self.assertEqual(self.d.select(0),(phrase,len(raw)))

    def test_multi(self):
        for raw,phrase in [
            ('nimingtainyoukognma','你明天有空吗'),('nihaimieshiuma','你还没睡吗'),
            ('zhnegliyixai','整理一下'),('xiabnayiqichifnba','下班一起吃饭吧'),
            ('nimingtnyoukongma','你明天有空吗')]:
            with self.subTest(raw=raw):
                self.check_first(raw,phrase)

    def test_mixed(self):
        for raw,phrase in [
            ('pinyinsrf','拼音输入法'),('nimingtianykma','你明天有空吗'),
            ('qingjcyixiadaima','请检查一下代码'),('xbyiqichifanba','下班一起吃饭吧'),
            ('xbyiqichifnba','下班一起吃饭吧'),('qingbwozhengliyixa','请帮我整理一下')]:
            with self.subTest(raw=raw):
                self.check_first(raw,phrase)

    def test_history(self):
        for context,w in [('给我发电子邮件请告诉我你的','邮箱'),('新买的汽车请告诉我你的','油箱')]:
            self.check_first('yxiang',w,context)
        self.assertEqual(self.choices('yxiang','汽车'+'一'*32),
                         self.choices('yxiang','邮件'+'一'*32))
        self.check_first('shjain','事件','重大')
        words=self.choices('shjain','重大')
        self.assertEqual(self.d.select(words.index('事件〔分段〕')),('事件',3))
        self.d.clear()
        self.assertFalse(self.d.multi or self.d.corrections or self.d.raw)

    def test_existing_and_literal_input(self):
        for code in ("xi'an","zhengli'yixia",'haode','zhengliyixia','xian','nihaoo',
                     'wojintianmeishijian','nihaoshijie','ubuntu','ibus','input','ipv',
                     'hsmw','nh','srf','zhongguoren','bjyydx','pyshrf','wmkyy'):
            self.assertEqual(self.choices(code),self.choices(code,robust=False),code)
        for code in ('nihaom','nihaoshijie'):
            page=self.choices(code)
            self.assertEqual(self.d.select(page.index('你好')),('你好',5))

    def test_abbreviations_do_not_lose_a_word(self):
        for raw,target in [('nhaoma','你好吗'),('nhaoa','你好啊'),('xxixtong','信息系统'),
                           ('bjyydx','北京语言大学'),('wmkyy','我们可以用')]:
            self.assertEqual(self.choices(raw)[0],target)
            self.assertEqual(self.d.select(0),(target,len(raw)))

    def test_mode_and_fallback(self):
        raw='nimingtainyoukognma'
        old=self.choices(raw,robust=False)
        self.assertNotEqual(old[0],'你明天有空吗')
        for opt in ('neural','context','correction','enhanced'):
            self.choices(raw,**{opt:False})
            self.assertFalse(self.d.multi)
        with isolated_decoder('noisy_fwd.nn') as (model,d):
            self.assertFalse(model.core.features & 8)
            d.refresh(raw)
            self.assertEqual(old,[x for x,_ in d.items])
            d.refresh('haoed')
            self.assertEqual(d.select(0),('好的',5))

    def test_network(self):
        nn=NeuralLM()
        self.addCleanup(nn.close)
        speller=Speller()
        self.addCleanup(speller.close)
        transducer=Robust(nn,speller)
        self.addCleanup(transducer.close)
        for raw in ('abc','', '你hao', 'ipv4', 'aaaZ', 'a'*65,"xi'an"):
            self.assertFalse(transducer.search(raw,''))
        # Require an actual raw network prediction before lexical reranking.
        rows=transducer.search('nimingtainyoukognma','')
        self.assertTrue(any(word=='你明天有空吗' and edits==2 for
                            word,parts,prior,cost,phone,text,edits,abbr in rows))
        for sample in ('abcdefghijklmnop', 'n'*64, 'zhang'*12, 'a'*64, 'ying'*16):
            for word,parts,*_ in transducer.search(sample,''):
                self.assertEqual(len(word),len(parts))
                self.assertLessEqual(len(word),32)
        info=json.loads((ROOT/'noisy.json').read_bytes())
        for history in info['history'].values():
            self.assertLess(float(history[-1]['nll']),float(history[0]['nll']))
        with TemporaryDirectory() as folder:
            p=Path(folder)
            (p/'noisy.json').write_bytes((ROOT/'noisy.json').read_bytes())
            (p/'noisy_fwd.nn').write_bytes(b'corrupt')
            with self.assertRaises(ValueError):
                Robust(nn,speller,p)

if __name__=='__main__':
    unittest.main()
