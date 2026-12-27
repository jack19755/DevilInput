"""Offline integration checks for the full-pinyin first-candidate pass."""
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import lexicon
from short_rank import FullPinyin,pack


class FullSpelling(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model=lexicon.Dictionary()
        cls.d=lexicon.Decoder(cls.model)
        assert cls.model.phrases

    @classmethod
    def tearDownClass(cls):
        cls.d.close()
        cls.model.close()

    def words(self,code,left='',**opts):
        self.d.refresh(code,left,**opts)
        items=[w for w,_ in self.d.items]
        self.assertEqual(len(items),len(set(items)))
        self.assertTrue(self.model.phrases)
        return items

    def first(self,code,word,left=''):
        page=self.words(code,left)
        self.assertEqual(page[0],word,(code,page[:5]))
        self.assertEqual(self.d.select(0),(word,len(code)))

    def test_chat_queries(self):
        for code,word in [('nizaima','你在吗'),('chilema','吃了吗'),('shoudaole','收到了'),
                          ('xiaciba','下次吧'),('xingba','行吧'),('wanan','晚安'),
                          ('xiabanle','下班了'),('zuijinhaoma','最近好吗'),('meishi','没事'),
                          ('nihaoya','你好呀'),('meiyouma','没有吗'),('xiangyixia','想一下')]:
            with self.subTest(code=code):
                old=self.words(code,refine=False)[0]
                self.first(code,word)
                self.assertIn(old,self.words(code)[:3])

    def test_precise_context(self):
        for code,word,left in [('meishi','美食','当地'),('meishi','美食','我想吃点'),
                               ('bendibushu','本地不熟','我对'),('denglu','登录','用户输入密码后'),
                               ('denglu','登陆','台风即将'),('hao','号','手机'),
                               ('haode','好的','谢谢')]:
            self.first(code,word,left)
        self.first('qingjianchaqicheyouxiang','请检查汽车油箱')
        self.first('womenkaichejincheng','我们开车进城')
        self.first('tongniandehuiyi','童年的回忆')

    def test_terms_and_meanings(self):
        for code,word in [('pinyinshurufa','拼音输入法'),('bendibushu','本地部署'),
                          ('siyouhuabushu','私有化部署'),('shoujihaode','手机号的'),
                          ('wodehaoma','我的号码'),('shurufa','输入法'),
                          ('qingjianchashurufa','请检查输入法'),
                          ('qingshurufapiao','请输入发票'),('woduibendibushu','我对本地不熟'),
                          ('tadefenbushishenme','他的分布是什么'),('hunshimowang','混世魔王')]:
            with self.subTest(code=code):
                self.first(code,word)

    def test_keep_modes_and_original(self):
        for mode in ('context','neural','enhanced','refine'):
            self.assertEqual(self.words('nizaima',**{mode:False})[0],'你在马')
        for code in ('hsmw','zhnegliyixai','nimingtainyoukognma','pinyinsrf',
                     'bjyydx','input','xian',"xi'an","wa'nan"):
            self.assertEqual(self.words(code),self.words(code,refine=False))
        items=self.words('nizaima')
        self.assertEqual(self.d.select(items.index('你在马')),('你在马',7))
        items=self.words('pinyinshurufa')
        self.assertEqual(self.d.select(items.index('拼音')),('拼音',6))

    def test_resource_and_fallback(self):
        self.assertNotEqual(pack('你好吗'),pack('好吗'))
        self.assertEqual(pack('ab'),0)
        self.assertGreater(self.model.phrases.weight('水浒传'),0)
        with TemporaryDirectory() as folder:
            path=Path(folder)
            (path/'phrase_prior.bin').write_bytes(b'incomplete')
            with self.assertRaises(ValueError):
                FullPinyin(path)
        with patch.object(lexicon,'FullPinyin',side_effect=OSError('missing')):
            model=lexicon.Dictionary()
            d=lexicon.Decoder(model)
            try:
                self.assertIsNone(model.phrases)
                d.refresh('nizaima')
                self.assertEqual(d.items[0][0],self.words('nizaima',refine=False)[0])
                d.refresh('haoed')
                self.assertEqual(d.select(0),('好的',5))
            finally:
                d.close()
                model.close()


if __name__=='__main__':
    unittest.main()
