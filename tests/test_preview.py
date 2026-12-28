# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline preview tests using synthetic inputs. No window or desktop required."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from preview import Trial, Dictionary, Decoder, console


class TestPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = Dictionary(backend='core')

    @classmethod
    def tearDownClass(cls):
        cls.model.close()

    def setUp(self):
        self.now = 100
        self.d = Decoder(self.model)
        self.addCleanup(self.d.close)
        self.t = Trial(self.d, lambda: self.now)

    def type(self, keys):
        for key in keys:
            self.t.key(key)

    def test_correction_and_literal(self):
        self.type('haoed')
        self.assertEqual(self.t.page()[0], ('好的', 'hao de'))
        self.type('1')
        self.assertEqual(self.t.output, '好的')
        self.assertEqual(self.t.edit, 'swap')
        self.type('nihao')
        self.t.key('Return')
        self.assertEqual(self.t.output, '好的nihao')
        self.assertFalse(self.t.recent or self.t.edit)
        self.type('ipv4')
        self.assertEqual(self.t.output, '好的nihaoipv4')
        self.t.key('clear')
        self.assertFalse(self.t.raw or self.t.output or self.d.active)

    def test_select_partial_and_undo(self):
        self.type('nihaoshijie4')
        self.assertEqual((self.t.prefix(),self.t.raw),('你好','shijie'))
        self.t.key('BackSpace')
        self.assertEqual(self.t.raw,'nihaoshijie')
        self.type('4 ')
        self.assertEqual(self.t.output,'你好世界')
        self.t.key('BackSpace')
        self.assertEqual(self.t.output,'你好世')
        self.assertFalse(self.t.recent)

    def test_page_and_cancel(self):
        self.type('shi')
        page = self.t.page()
        self.assertEqual(len(page), 5)
        self.type('=')
        self.assertNotEqual(self.t.page(),page)
        self.t.key('Page_Up')
        self.assertEqual(self.t.page(),page)
        self.t.key('Page_Down')
        expected = self.t.page()[2][0]
        self.type('3')
        self.assertEqual(self.t.output,expected)
        self.type('nihao')
        self.t.key('Escape')
        self.assertFalse(self.d.active or self.t.raw or self.t.recent)
        self.assertEqual(self.t.output,expected)

    def test_context_and_expiry(self):
        self.type('qiche.')
        self.assertEqual(self.t.output,'汽车。')
        self.now += 10
        self.type('.youxiang')
        self.assertEqual(self.t.page()[0][0],'油箱')
        self.now += 10
        self.assertTrue(self.t.expire())
        self.assertEqual(self.t.page()[0][0],'邮箱')
        self.assertFalse(self.t.recent or self.t.breaks or self.d._undo)
        self.t.blur()
        self.assertFalse(self.d.active or self.t.raw or self.t.recent)
        self.type('nihao '*18)
        self.assertEqual(self.t.recent, '你好'*16)
        self.t.blur()
        self.assertFalse(self.t.deadline or self.t.recent or self.t.edit)

    def test_console_lines_are_independent(self):
        out = io.StringIO()
        with patch('sys.stdin',io.StringIO('qiche\nyouxiang\nhaoed\n')),redirect_stdout(out):
            console(self.t)
        rows = out.getvalue().splitlines()
        self.assertTrue(rows[0].startswith('1 汽车'))
        self.assertTrue(rows[1].startswith('1 邮箱'))
        self.assertIn('纠错 hao de', rows[2])
        self.assertFalse(self.d.active or self.d.page or self.t.output or self.t.recent)


if __name__ == '__main__':
    unittest.main()
