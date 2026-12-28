"""Offline tests for new lexical, contextual and whole-sentence predictions."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from lexicon import Dictionary, Decoder
from ranker import DB, WINDOW, LanguageModel
from tests.reference import isolated_decoder


class TestLocalModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model=Dictionary()
        cls.decoder=Decoder(cls.model)

    @classmethod
    def tearDownClass(cls):
        cls.decoder.close()
        cls.model.close()

    def read(self, code, prefix='', enhanced=True, context=True):
        self.decoder.refresh(code, prefix[-WINDOW:], enhanced=enhanced, context=context)
        return [x[0] for x in self.decoder.items]

    def test_local_model_integrity(self):
        reference=LanguageModel()
        self.addCleanup(reference.close)
        db=reference.db
        self.assertEqual(db.execute('pragma query_only').fetchone()[0],1)
        self.assertEqual(db.execute('pragma integrity_check').fetchone()[0], 'ok')
        saved=json.loads(db.execute("select value from metadata where id='summary'").fetchone()[0])
        self.assertEqual(saved,json.loads(DB.with_suffix('.json').read_text()))
        for name, key in [('words','codes'), ('lm','char_contexts')]:
            n=db.execute(f'select count(*) from {name}').fetchone()[0]
            self.assertEqual(n, saved[key]+int(name=='lm'))
        model=ROOT/'MODEL.md'
        if model.exists():
            self.assertIn(hashlib.sha256(DB.read_bytes()).hexdigest(),model.read_text())

    def test_added_candidates(self):
        for code,expected in (('yijiansanlian','一键三连'),('yunyuansheng','云原生'),
                              ('shekong','社恐'),('tangping','躺平'),('dayuyanmoxing','大语言模型')):
            stock=self.read(code,enhanced=False)[0]
            top=self.read(code)
            self.assertEqual(top[0],expected)
            self.assertIn(stock,top[:2])
            self.assertEqual(self.decoder.select(0),(expected,len(code)))

    def test_partial_candidate_preserves_offset(self):
        code='yijiansanlian'
        words=self.read(code)
        self.decoder.ensure(35)
        self.assertEqual(self.decoder.select(words.index('意见')),('意见',6))
        self.assertEqual(len({x[0] for x in self.decoder.items}),len(self.decoder.items))

    def test_same_pinyin_different_context(self):
        for code, a,b in [
            ('shijian',('本周的会议','时间'),('突发重大','事件')),
            ('youxiang',('我想发一封邮件请告诉我你的','邮箱'),('刚买的新汽车请告诉我你的','油箱')),
            ('denglu',('用户还没有输入密码所以无法','登录'),('强台风即将在广东沿海地区','登陆')),
            ('wuxian',('家里的路由器已经开始发射','无线'),('他的未来充满了希望而且前途','无限'))]:
            for prefix,expect in (a,b):
                self.assertEqual(self.read(code,prefix)[0],expect,(prefix,code))
        self.assertEqual(self.read('youxiang','邮件请告诉我你的',context=False),
                         self.read('youxiang','汽车请告诉我你的',context=False))

    def test_regressions_and_conversion(self):
        for raw,expected in [('hunshimowang','混世魔王'),('hsmw','混世魔王'),('nh','你好'),
                             ('nihaoshijie','你好世界'),("xi'an",'西安'),('zhongguo','中国'),
                             ('qingshurunindemima','请输入您的密码')]:
            self.assertEqual(self.read(raw)[0],expected)
            self.assertEqual(self.decoder.select(0),(expected,len(raw)))

    def test_model_fallback(self):
        stock=self.read('youxiang','邮件',enhanced=False)
        self.assertTrue(self.model.core.features & 1)
        with isolated_decoder('desktop.bin') as (model,d):
            self.assertFalse(model.core.features & 1)
            d.refresh('youxiang','邮件')
            self.assertEqual(stock,[word for word,_ in d.items])


if __name__=='__main__':
    unittest.main()
