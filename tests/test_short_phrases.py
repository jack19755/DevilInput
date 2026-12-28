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

    def test_topic_across_committed_clauses(self):
        for topic, code, expected in [
            ('我们在讨论汽车的油耗', 'youxiang', '油箱'),
            ('汽车需要加油', "you'xiang", '油箱'),
            ('我打算给你发邮件', 'youxiang', '邮箱'),
            ('我们说的是汽车', 'qingjianchayixiayouxiang', '请检查一下油箱'),
            ('家里换了路由器', 'wuxian', '无线'),
            ('眼睛有点近视', 'shili', '视力'),
            ('台风即将到达海岸', 'denglu', '登陆'),
            ('合同约定了最低年限', 'fuwuqi', '服务期'),
            ('打破了世界纪录', 'jilu', '纪录'),
            ('他在学习编程', 'biancheng', '编程'),
        ]:
            with self.subTest(topic=topic, code=code):
                self.first(code, expected, earlier=(topic,))
        self.assertEqual(self.candidates('youxiang', earlier=('汽车',))[:2], ['油箱','邮箱'])
        self.assertEqual(self.decoder.select(1), ('邮箱',8))

    def test_topic_does_not_override_local_meaning(self):
        for topic, current, code, expected in [
            (('手机',), '', 'haode', '好的'),
            (('重大',), '', 'shijian', '时间'),
            (('突发事故',), '', 'shijianguole', '时间过了'),
            (('汽车',), '电子邮件', 'youxiang', '邮箱'),
            (('汽车',), '', 'youxiangdizhi', '邮箱地址'),
            (('汽车',), '', 'youxiangzhongdeyoujian', '邮箱中的邮件'),
            (('台风',), '', 'denglujiemian', '登录界面'),
            (('台风',), '用户', 'denglu', '登录'),
            (('汽车', '邮件'), '', 'youxiang', '邮箱'),
            (('邮件', '汽车'), '', 'youxiang', '油箱'),
            (('汽', '车'), '', 'youxiang', '邮箱'),
            (('汽车', '邮件和汽车'), '', 'youxiang', '邮箱'),
        ]:
            with self.subTest(topic=topic, current=current, code=code):
                self.first(code, expected, current, earlier=topic)
        for modes in (dict(context=False), dict(neural=False), dict(refine=False)):
            self.assertEqual(self.candidates('youxiang', earlier=('汽车',), **modes),
                             self.candidates('youxiang', **modes))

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

    def test_preferences_are_independent_of_typo_model(self):
        for raw,left,first,second in [
                ('hao','电话','号','好'),("hao'de",'','好的','号的'),
                ('yixia','请列出','以下','一下'),
                ("zhengli'yi'xia",'','整理一下','整理以下')]:
            for mode in (dict(correction=False),dict(robust=False),dict(neural=False)):
                with self.subTest(raw=raw,left=left,mode=mode):
                    self.assertEqual(self.candidates(raw,left,**mode)[:2],[first,second])
                    self.assertEqual(self.decoder.select(1),(second,len(raw)))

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
