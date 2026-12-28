# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the public desktop adapter, including independent field lifetimes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lexicon import Decoder, Dictionary


class NativeDecoder(unittest.TestCase):
    def test_concurrent_fields_are_isolated(self):
        with closing(Dictionary('core')) as model:
            def replay(history, expected):
                with closing(Decoder(model)) as d:
                    for _ in range(5):
                        d.refresh('youxiang', earlier=(history,))
                        self.assertEqual(d.select(0), (expected,8))
                        self.assertFalse(d.active)
                        raw = 'nimingtainyoukognma'
                        for i in range(1,len(raw)+1):
                            d.refresh(raw[:i], history)
                        self.assertEqual(d.select(0), ('你明天有空吗',len(raw)))
                        self.assertFalse(d.active)
                        d.clear()
                        self.assertFalse(d._undo or d.page or d.corrections)
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs=[pool.submit(replay,*row) for row in [('汽车','油箱'),('电子邮件','邮箱')]]
                for job in jobs:
                    job.result()

    def test_lazy_pages_and_stable_slots(self):
        with closing(Dictionary('core')) as model, closing(Decoder(model)) as d:
            d.refresh('dei')
            self.assertFalse(d.page.extended)
            first=d.items[:]
            d.ensure(10)
            self.assertEqual(first,d.items)
            d.ensure(300)
            self.assertTrue(d.page.extended)
            self.assertEqual(d.items[:len(first)],first)
            d.refresh("shi'jie")
            d.ensure(300)
            d.refresh("shi'jiex")
            d.refresh("shi'jie")
            self.assertEqual(d.select([w for w,_ in d.items].index('䶡')),('䶡',4))

    def test_opaque_pages_and_edit_hints(self):
        with closing(Dictionary('core')) as model, closing(Decoder(model)) as d:
            d.refresh('haoed')
            old = d.page
            self.assertEqual(d.edit(0),'swap')
            d.refresh('nimingtainyoukognma')
            self.assertIsNone(d.edit(0))
            self.assertEqual(old.info.rows[0].text,'好的')
            self.assertEqual(old.info.rows[0].used,5)
            self.assertEqual(old.info.rows[0].hint,'hao de')
            d.clear()
            self.assertIsNone(d.edit(0))
            self.assertFalse(d.active)


if __name__=='__main__':unittest.main()
