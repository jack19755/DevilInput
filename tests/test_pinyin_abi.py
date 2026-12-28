"""Offline libpinyin compatibility checks, without connecting to desktop IBus."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab import stock
import lexicon


class PinyinABI(unittest.TestCase):
    def test_table_abi_and_sort_convention(self):
        for version, abi, sort in [('6', 13, 2), ('7', 15, 30)]:
            header = ['model data version:14', 'binary format version: ' + version]
            self.assertEqual(stock.pinyin_abi(header), (abi, sort))

    def test_unrecognized_table_rejected(self):
        for header in ([], ['model data version:14'], ['binary format version:8']):
            with self.assertRaisesRegex(RuntimeError, 'binary format'):
                stock.pinyin_abi(header)

    def test_stock_adapter_if_installed(self):
        if not stock.PINYIN_ABI:self.skipTest('No optional stock tables installed')
        model=stock.Dictionary()
        try:
            instance=stock.allocate(model.context)
            self.assertTrue(instance)
            try:
                self.assertEqual(stock.parse(instance,b'nihao'),5)
                self.assertTrue(stock.guess(instance))
            finally:
                stock.release(instance)
        finally:
            model.close()

    def test_native_parser_without_enhancements(self):
        model = lexicon.Dictionary()
        try:
            decoder = lexicon.Decoder(model)
            try:
                # Exercise the actual native parser, not short codes or reranking.
                for prefix in ('', '朋友'):
                    decoder.refresh('nihao', prefix, enhanced=False)
                    page = [w for w, _ in decoder.items]
                    self.assertIn('你好', page)
                    self.assertEqual(decoder.select(page.index('你好')), ('你好', 5))
            finally:
                decoder.close()
        finally:
            model.close()


if __name__ == '__main__':
    unittest.main()
