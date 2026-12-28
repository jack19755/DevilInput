"""Synthetic two-sentence examples, local-only native model and failure checks."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from lexicon import Decoder,Dictionary
from discourse_lm import DiscourseLM
from neural_lm import NeuralLM
from tests.reference import isolated_decoder


class TestDiscourse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m=Dictionary()
        cls.decoder=Decoder(cls.m)
        assert cls.m.core.features & 16
        cls.nn=NeuralLM()
        cls.addClassCleanup(cls.nn.close)
        cls.discourse=DiscourseLM(cls.nn)
        cls.addClassCleanup(cls.discourse.close)

    @classmethod
    def tearDownClass(cls):
        cls.decoder.close()
        cls.m.close()

    def page(self,raw,clauses,**opts):
        self.decoder.refresh(raw,earlier=clauses,**opts)
        words=[w for w,_ in self.decoder.items]
        self.assertTrue(words)
        self.assertEqual(len(words),len(set(words)))
        self.assertEqual(self.decoder.select(0),(words[0],len(raw)))
        return words

    def test_unlisted_senses(self):
        for history,raw,old,new in [
                (('换了一辆车','跑了一趟高速就没油了'),'youhao','友好','油耗'),
                (('最近我想学写程序','先从基础语法开始'),'biancheng','变成','编程'),
                (('午饭想吃点好的','附近新开了一家餐厅'),'meishi','没事','美食'),
                (('他在赛场上拿了金牌','跑出了历史最好成绩'),'jilu','记录','纪录'),
                (('今天又要开车','车跑不了多远就没油了'),'youxiang','邮箱','油箱')]:
            with self.subTest(code=raw):
                self.assertEqual(self.page(raw,history,discourse=False)[0],old)
                self.assertEqual(self.page(raw,history)[:2],[new,old])

    def test_same_final_clause_changes_with_prior_sentence(self):
        self.assertEqual(self.page('meishi',('你有什么推荐',))[0],'没事')
        self.assertEqual(self.page('meishi',('我想吃火锅','你有什么推荐'))[0],'美食')
        self.assertEqual(self.page('meishi',('你有什么推荐',))[0],'没事')

    def test_reject_low_confidence(self):
        one=self.discourse
        for history in [(), ('车',), ('甲'*33,), ('a','乙丙'), ('123',)]:
            self.assertEqual(one.predict(history),{})
        opts=('编程','变成')
        self.assertIsNone(one.choose({'编程':4,'变成':3},opts))
        self.assertIsNone(one.choose({'编程':4,'变成':0,'':8},opts))

    def test_no_context_is_never_inferred(self):
        # The reference API must never call its native predictor for empty
        # history, and the live decoder must ignore disabled context modes.
        with patch.object(self.discourse.lib,'discourse_predict',
                          side_effect=AssertionError('unexpected inference')):
            self.assertEqual(self.discourse.predict(()),{})
        self.assertEqual(self.page('youhao',())[0],'友好')
        for mode in ('context','disambiguate','discourse','refine','neural'):
            self.assertEqual(self.page('youhao',('停车','加油'),**{mode:False})[0],'友好')
        for damaged in (False,True):
            with self.subTest(damaged=damaged), isolated_decoder('discourse.nn',damaged=damaged) as (model,d):
                self.assertFalse(model.core.features & 16)
                d.refresh('youhao',earlier=('停车','加油'))
                self.assertEqual(d.select(0),('友好',6))
                d.refresh('youxiang',earlier=('汽车',))
                self.assertEqual(d.select(0),('油箱',8))

    def test_bad_weights_or_metadata(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)
            for f in ['syllables.json','discourse.json']:
                (path/f).write_bytes((ROOT/f).read_bytes())
            with self.assertRaises(OSError):
                DiscourseLM(self.nn,path)
            bad=(ROOT/'discourse.nn').read_bytes()[:256]
            (path/'discourse.nn').write_bytes(bad)
            with self.assertRaises(ValueError):
                DiscourseLM(self.nn,path)
            info=json.loads((path/'discourse.json').read_bytes())
            info['parameters']['discourse.nn']=sha256(bad).hexdigest()
            (path/'discourse.json').write_text(json.dumps(info))
            with self.assertRaises(ValueError):
                DiscourseLM(self.nn,path)

if __name__=='__main__':unittest.main()
