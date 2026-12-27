"""Synthetic, offline end-to-end checks. No live input context."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import lexicon
from context_lm import ContextLM,WINDOW


class MaskedContext(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model=lexicon.Dictionary()
        cls.d=lexicon.Decoder(cls.model)
        assert cls.model.disambiguator

    @classmethod
    def tearDownClass(cls):
        cls.d.close()
        cls.model.close()

    def page(self,raw,left='',**opts):
        self.d.refresh(raw,left,**opts)
        rows=[w for w,_ in self.d.items]
        self.assertEqual(len(rows),len(set(rows)))
        self.assertIsNotNone(self.model.disambiguator)
        return rows

    def test_long_improvements(self):
        for raw,goal in [('qingbangwogaiyixiazheduandaima','请帮我改一下这段代码'),
                         ('xianquchifanbaxiawuzailiao','先去吃饭吧下午再聊')]:
            old=self.page(raw,disambiguate=False)[0]
            self.assertNotEqual(old,goal)
            self.assertEqual(self.page(raw)[:2],[goal,old])
            self.assertEqual(self.d.select(0),(goal,len(raw)))
            self.page(raw)
            self.assertEqual(self.d.select(1),(old,len(raw)))
            self.assertFalse(self.d.corrections)
        self.d.clear()
        self.assertFalse(self.d.items or self.d.raw)

    def test_modes_and_protected(self):
        for raw in ('xian',"xi'an",'haode','nizaima','ipv','bjyydx','hsmw',
                    'nimingtainyoukognma','xbyiqichifnba','dacuozile','nhaoma'):
            self.assertEqual(self.page(raw),self.page(raw,disambiguate=False),raw)
        raw='qingbangwogaiyixiazheduandaima'
        for option in ('context','refine','neural','enhanced'):
            disabled={option:False}
            self.assertEqual(self.page(raw,**disabled),
                             self.page(raw,disambiguate=False,**disabled))

    def test_full_alignment_and_prefix(self):
        model=self.model.disambiguator
        p='qing bang wo gai yi xia zhe duan dai ma'.split()
        text='请帮我该一下这段代码'
        self.assertEqual(model.search(p,'',[text[1:]]),[])
        self.assertEqual(model.search(p*4,'',[text*4]),[])
        rows=model.search(p,'请确认',[text])
        self.assertTrue(rows)
        for word,a,b in rows:
            self.assertEqual(len(word),len(p))
            self.assertTrue(all((ch,py) in self.model.neural.outputs for ch,py in zip(word,p)))
            self.assertLessEqual(max(a,b),.001)
        suffix='我'*WINDOW
        self.assertEqual(model.search(p,'甲'+suffix,[text]),model.search(p,'乙'+suffix,[text]))
        self.assertNotEqual(model.search(p,'甲',[text]),model.search(p,'乙',[text]))
        self.assertIsNone(model.propose('qingbangwo','qing bang wo','',[text],self.model.phrases))

    def test_missing_or_invalid(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)
            with self.assertRaises(OSError):
                ContextLM(self.model.neural,path)
            (path/'context.json').write_bytes((ROOT/'context.json').read_bytes())
            (path/'context.nn').write_bytes(b'truncated')
            with self.assertRaises(ValueError):
                ContextLM(self.model.neural,path)
        with patch.object(lexicon,'ContextLM',side_effect=OSError('unavailable')):
            model=lexicon.Dictionary()
            d=lexicon.Decoder(model)
            try:
                self.assertIsNone(model.disambiguator)
                raw='qingbangwogaiyixiazheduandaima'
                d.refresh(raw)
                self.assertEqual(d.items[0][0],self.page(raw,disambiguate=False)[0])
                d.refresh('nizaima')
                self.assertEqual(d.items[0][0],'你在吗')
            finally:
                d.close()
                model.close()

    def test_training_manifest(self):
        data=json.loads((ROOT/'context.json').read_bytes())
        train=data['corpus']['counts']['train']
        self.assertEqual(sum(r['hanzi'] for r in train.values()),data['corpus']['total'])
        self.assertGreaterEqual(data['corpus']['total'],10_000_000)
        self.assertGreater(train['chat']['hanzi'],4_000_000)
        self.assertGreater(train['prompt']['hanzi']+train['extra']['hanzi'],2_000_000)
        hist=data['history']
        self.assertEqual(data['checkpoint'],min(hist,key=lambda r:r['nll']+r['syllable_only_nll'])['epoch'])
        self.assertLess(hist[-1]['nll'],hist[0]['nll'])


if __name__=='__main__':
    unittest.main()
