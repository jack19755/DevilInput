"""Offline typo cases. No desktop or history is used."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from lexicon import Dictionary,Decoder
from spelling import Speller, edit_kind


class Spelling(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model=Dictionary()
        cls.d=Decoder(cls.model)

    @classmethod
    def tearDownClass(cls):
        cls.d.close()
        cls.model.close()

    def check_choice(self,raw,target,first=False):
        self.d.refresh(raw)
        words=[w for w,_ in self.d.items]
        self.assertEqual(len(set(words)),len(words))
        self.assertIn(target,words[:1 if first else 5],raw)
        self.assertEqual(self.d.select(words.index(target)),(target,len(raw)))

    def test_typo_recovery(self):
        for raw,target in [('haoed','好的'),('zhengliyixa','整理一下'),
                           ('zhengliiyixia','整理一下'),('zhengliyixoa','整理一下'),
                           ('zhengliyixai','整理一下'),('nihoa','你好'),('nihap','你好'),
                           ('mingtain','明天'),('xiabanyiqichifnba','下班一起吃饭吧')]:
            with self.subTest(raw=raw):
                self.check_choice(raw,target,True)
                self.assertIn(target,self.d.corrections)

    def test_legal_code_and_repeated_final(self):
        for raw,target in [('nihaoo','你好'),('niha','你好'),('zhonggu','中国'),
                           ('xiexiee','谢谢'),('nigao','你好'),('haodee','好的')]:
            self.d.refresh(raw,correction=False)
            exact=self.d.items[0]
            self.check_choice(raw,target)
            self.assertEqual(self.d.items[0],exact)

    def test_preserve_partial_match(self):
        for raw in ('nihaom','nihaoma','nihaoshijie'):
            self.d.refresh(raw)
            index=next(i for i,(w,_) in enumerate(self.d.items) if w=='你好')
            self.assertEqual(self.d.select(index),('你好',5))
        for raw in ('shurfa','shuruf'):
            self.check_choice(raw,'输入法',True)
        self.check_choice("xi'an",'西安',True)
        self.assertFalse(self.d.corrections)
        self.check_choice('nh','你好',True)

    def test_off_and_clear(self):
        self.d.refresh('nihoa')
        self.assertTrue(self.d.corrections)
        self.d.refresh('nihoa',correction=False)
        self.assertFalse(self.d.corrections)
        self.assertNotEqual(self.d.items[0][0],'你好')
        self.d.clear()
        self.assertFalse(self.d.corrections)
        self.assertEqual(self.d.raw,'')

    def test_native_edit_hints_match_reference(self):
        for raw,word,kind in [('haoed','好的','swap'),('niho','你好','omission'),
                              ('nihap','你好','neighbor'),('nihaoo','你好','extra')]:
            with self.subTest(raw=raw):
                self.d.refresh(raw)
                index=[label for label,_ in self.d.items].index(word)
                corrected=self.d.corrections[word].replace(' ','')
                self.assertEqual(edit_kind(raw,corrected),kind)
                self.assertEqual(self.d.edit(index),kind)
                self.assertEqual(self.d.select(index),(word,len(raw)))
        self.d.refresh('nimingtainyoukognma')
        self.assertIn(self.d.items[0][0],self.d.multi)
        self.assertIsNone(self.d.edit(0))
        self.d.clear()
        self.assertIsNone(self.d.edit(0))

    def test_single_error_boundaries(self):
        speller=Speller()
        self.addCleanup(speller.close)
        for value in ('', 'abc', 'a'*65, 'x1yi', "xi'an"):
            self.assertEqual(speller.paths(value),[])
        for bad,good,kind in [('nihoa','nihao','swap'),('niho','nihao','omission'),
                              ('nihaoo','nihao','extra'),('nihap','nihao','neighbor')]:
            self.assertEqual(edit_kind(bad,good),kind)
            self.assertIn(good,[''.join(seq) for _,seq in speller.paths(bad)[1:]])


if __name__=='__main__':
    unittest.main()
