"""Independent full-spelling contrasts, never recorded keystrokes."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from lexicon import Decoder, Dictionary
from short_rank import FullPinyin


class Usage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model=Dictionary()
        cls.decoder=Decoder(cls.model)
        assert cls.model.phrases.usage

    @classmethod
    def tearDownClass(cls):
        cls.decoder.close()
        cls.model.close()

    def choose(self, raw, expected, prefix='', **flags):
        d=self.decoder
        d.refresh(raw,prefix,**flags)
        page=[s for s,_ in d.items]
        self.assertEqual(page[0],expected,(raw,prefix,page[:5]))
        self.assertEqual(len(page),len(set(page)))
        self.assertEqual(d.select(0),(expected,len(raw)))

    def test_requests_locations_and_progressives(self):
        for raw,w in [('zaiduozhaojige','再多找几个'),('nizaiduodengyihui','你再多等一会'),
                      ('nizaiduolunduo','你在多伦多'),('wozaidengyigeren','我在等一个人'),
                      ('nizaiduodafanweinei','你在多大范围内'),('wozaiyiyuan','我在医院'),
                      ('nizai','你在')]:
            with self.subTest(raw=raw):
                self.choose(raw,w)

    def test_typing_vs_magnitude(self):
        self.choose('woshibushidacuozile','我是不是打错字了')
        self.choose('dacuozile','打错字了','我是不是')
        self.choose('dacuotecuo','大错特错')
        self.choose('fanledacuo','犯了大错')

    def test_noun_verb_and_boundaries(self):
        self.choose('richangyongyu','日常用语')
        self.choose("ri'chang'yong'yu",'日常用语')
        self.choose('yongyu','用语','日常')
        self.choose('yongyuceshi','用于测试','这些样本')
        self.choose('richangyongyubangong','日常用于办公')
        self.choose('yongyu','用于','日常',context=False)
        self.choose('yongyu','用于','日常',refine=False)
        self.choose('yongyu','用于')
        self.decoder.refresh('richangyongyu')
        page=[w for w,_ in self.decoder.items]
        self.assertEqual(self.decoder.select(page.index('日常用于')),('日常用于',len('richangyongyu')))

    def test_preserve_other_readings(self):
        d=self.decoder
        self.choose('nizaiduozhaoyixie','你再多找一些')
        d.refresh('nizaiduozhaoyixie')
        self.assertEqual(d.items[1][0],'你在多找一些')
        self.assertFalse(d.corrections)
        self.assertEqual(d.select(1),('你在多找一些',len('nizaiduozhaoyixie')))
        self.choose('nizaiduozhaoyixie','你在多找一些',refine=False)
        self.choose('nizaiduozhaoyixie','你再多找一些',correction=False)

    def test_incompatible_parameters(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            for name in ('phrase_prior.bin','noisy.json'):
                (folder/name).write_bytes((ROOT/name).read_bytes())
            for content in ('not a model',json.dumps({'format':1,'weights':{'bias':'bad'}})):
                (folder/'usage.json').write_text(content)
                self.assertEqual(FullPinyin(folder).usage,{})
        self.assertTrue(self.model.phrases.usage)


if __name__=='__main__':
    unittest.main()
