"""Offline short-phrase regressions. No IBus session or existing user data."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lexicon import Decoder, Dictionary


class ShortPhrases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = Dictionary()
        cls.decoder = Decoder(cls.model)

    @classmethod
    def tearDownClass(cls):
        cls.decoder.close()
        cls.model.close()

    def candidates(self, raw, left='', **modes):
        self.decoder.refresh(raw, left, **modes)
        words = [word for word, _ in self.decoder.items]
        self.assertTrue(words, (left, raw, modes))
        self.assertEqual(len(words), len(set(words)), (raw, words))
        return words

    def first(self, raw, expected, left='', **modes):
        words = self.candidates(raw, left, **modes)
        self.assertEqual(words[0], expected, (left, raw, modes, words[:5]))
        self.assertEqual(self.decoder.select(0), (expected, len(raw)))

    def test_plain_acknowledgment(self):
        for left in ('', '收到', '嗯', '代码', '我知道了'):
            for raw, expected in [('hao', '好'), ('haode', '好的'), ("hao'de", '好的')]:
                with self.subTest(left=left, raw=raw):
                    self.first(raw, expected, left)
        self.first('de', '的', '好')

    def test_identifiers_are_not_acknowledgments(self):
        for raw, expected in [('shoujihaode', '手机号的'), ('bianhaode', '编号的'),
                              ('zhanghaode', '账号的'), ('zhanghaodemima', '账号的密码')]:
            with self.subTest(raw=raw):
                self.first(raw, expected)
        for left in ('手机', '编', '账'):
            with self.subTest(left=left):
                self.first('hao', '号', left)
                self.first('haode', '号的', left)

    def test_organize_separators_and_modes(self):
        for raw in ('zhengliyixia', "zhengli'yixia", "zhengli'yi'xia",
                    "zheng'li'yi'xia", "zhengliyixia'"):
            for left in ('', '代码'):
                for context in (True, False):
                    for neural in (True, False):
                        with self.subTest(raw=raw, left=left, context=context, neural=neural):
                            self.first(raw, '整理一下', left, context=context, neural=neural)
        self.first('haode', '好的', '代码', context=False, neural=False)

    def test_organize_then_continue(self):
        self.first('zhengli', '整理')
        for left in ('整理', '先整理', '请帮我整理', '代码整理'):
            for raw in ('yixia', "yi'xia"):
                with self.subTest(left=left, raw=raw):
                    self.first(raw, '一下', left)
        # Reordering must not change how much input a partial selection consumes.
        for raw in ('zhengliyixia', "zhengli'yixia"):
            with self.subTest(raw=raw):
                words = self.candidates(raw)
                self.assertIn('整理', words[:5])
                word, used = self.decoder.select(words.index('整理'))
                self.assertEqual((word, raw[used:]), ('整理', 'yixia'))
                self.first(raw[used:], '一下', word)

    def test_explicit_alternative_is_still_selectable(self):
        for left, raw, expected, alternative in [
                ('', 'hao', '好', '号'),
                ('', 'haode', '好的', '号的'),
                ('', 'zhengliyixia', '整理一下', '整理以下'),
                ('整理', 'yixia', '一下', '以下')]:
            with self.subTest(raw=raw):
                self.assertEqual(self.candidates(raw, left)[:2], [expected, alternative])
                self.assertEqual(self.decoder.select(1), (alternative, len(raw)))

    def test_lists_and_limits(self):
        for left in ('十二岁', '五十元', '三十分钟', '十公里'):
            with self.subTest(left=left):
                self.first('yixia', '以下', left)
        for raw, expected in [
                ('shiersuiyixia', '十二岁以下'),
                ('yixiajidian', '以下几点'),
                ('yixiasanxiang', '以下三项'),
                ('yixianeirong', '以下内容'),
                ('zhengliyixianeirong', '整理以下内容')]:
            with self.subTest(raw=raw):
                self.first(raw, expected)


if __name__ == '__main__':
    unittest.main()
