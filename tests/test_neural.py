"""Native decoder smoke tests on synthetic inputs; never attaches to desktop IBus."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import lexicon
import neural_lm


class TestNeural(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model=lexicon.Dictionary()
        cls.d=lexicon.Decoder(cls.model)
        assert cls.model.neural

    @classmethod
    def tearDownClass(cls):
        cls.d.close()
        cls.model.close()

    def leader(self, raw, **kw):
        self.d.refresh(raw, **kw)
        self.assertEqual(len(self.d.items),len(set(w for w,_ in self.d.items)))
        return self.d.items[0][0]

    def test_examples_and_fallback_positions(self):
        for raw,expected in [('nihaimeishuima','你还没睡吗'),('nimingtianyoukongma','你明天有空吗'),
                             ('xiabanyiqichifanba','下班一起吃饭吧'),('xiabanyiqichifana','下班一起吃饭啊'),
                             ("womingtianxiangquxi'an",'我明天想去西安')]:
            before=self.leader(raw,neural=False)
            self.assertEqual(self.leader(raw),expected)
            self.assertEqual(self.d.select(0),(expected,len(raw)))
            self.d.refresh(raw)
            index=next(i for i,(w,_) in enumerate(self.d.items) if w==before)
            self.assertLessEqual(index,1)
            self.assertEqual(self.d.select(index),(before,len(raw)))

    def test_aligned_generation(self):
        nn=self.model.neural
        parts='ni ming tian you kong ma'.split()
        self.assertEqual(nn.align('nimingtianyoukongma',' '.join(parts),'你明天有空吗'),parts)
        self.assertIsNone(nn.align("nimingti' an".replace(' ',''),'','你明天有空吗'))
        self.assertIsNone(nn.align("nimingti'anyoukongma",' '.join(parts),'你明天有空吗'))
        outputs=nn.search(parts,'前文', ['你明天有空吗'])
        self.assertTrue(outputs)
        for phrase,score in outputs:
            self.assertEqual(len(phrase),len(parts))
            self.assertTrue(all((ch,py) in nn.outputs for ch,py in zip(phrase,parts)))
            self.assertLessEqual(score,1e-4)
        self.assertEqual(nn.search(parts*6,'',[]),[])

    def test_protected_modes_and_reset(self):
        for code in ('nihaome','nihaoshijie','nh','hsmw','xi','zho','ipv','nihaomei'):
            self.d.refresh(code,neural=False)
            before=list(self.d.items)
            self.d.refresh(code)
            self.assertEqual(self.d.items,before)
        self.assertEqual(self.leader('nihaimeishuima',context=False),
                         self.leader('nihaimeishuima',neural=False,context=False))
        self.d.clear()
        self.assertFalse(self.d.items)
        self.assertEqual(self.d.raw,'')
        self.assertEqual(self.d.originals,{})

    def test_missing_and_corrupt_model(self):
        with TemporaryDirectory() as name:
            p=Path(name)
            with self.assertRaises(OSError):
                neural_lm.NeuralLM(p)
            (p/'neural.json').write_bytes((ROOT/'neural.json').read_bytes())
            (p/'forward.nn').write_bytes(b'incomplete')
            with self.assertRaises(ValueError):
                neural_lm.NeuralLM(p)
        with patch.object(lexicon,'NeuralLM',side_effect=OSError('missing model')):
            model=lexicon.Dictionary()
            d=lexicon.Decoder(model)
            try:
                self.assertIsNone(model.neural)
                d.refresh('nihao')
                self.assertEqual(d.select(0),('你好',5))
                d.refresh('nihaimeishuima')
                self.assertEqual(d.items[0][0],self.leader('nihaimeishuima',neural=False))
            finally:
                d.close()
                model.close()

    def test_train_artifacts(self):
        meta=json.loads((ROOT/'neural.json').read_text())
        self.assertEqual(set(meta['history']),{'fwd','rev'})
        self.assertFalse(any('test' in name for name in meta['training']))
        for epochs in meta['history'].values():
            self.assertLess(float(epochs[-1]['nll']),float(epochs[0]['nll']))


if __name__=='__main__':
    unittest.main()
