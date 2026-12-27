"""The public-corpus adapter must agree with the evaluation split, without network access."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_public
import tatoeba_eval

class PublicTests(unittest.TestCase):
    def test_partitions(self):
        lines = [f"{n}\tcmn\t{chr(0x4e00+n)}时间。" for n in range(140)]
        train = list(build_public.examples(lines))
        self.assertGreater(len(train), 0)
        self.assertLess(len(train), len(lines))
        _, heldout = tatoeba_eval.split(lines)
        self.assertEqual(len(train) + len(heldout), len(lines))
        for sentence in train:
            self.assertNotIn(('shijian',sentence[0],'时间'), heldout)

    def test_dedup_and_boundaries(self):
        lines = [f"{n}\tcmn\t{chr(0x4e00+n)}时间。" for n in range(5)]
        good = list(build_public.examples(lines))
        self.assertGreater(len(good),0)
        other = ['41\teng\t四时间。', '42\tcmn\t网址http://example.com', '43\tcmn\t电话1234567']
        self.assertEqual(list(build_public.examples(lines+lines+other)),good)

    def test_orthographic_holdout(self):
        # Under the pinned split, 漢語 is held out and 汉语 is on the
        # training side. Neither may reach training after normalization.
        corpus = ['1\tcmn\t汉语', '2\tcmn\t漢語', '3\tcmn\t時間', '4\tcmn\t时间']
        self.assertEqual(list(build_public.simplified_training(corpus)), ['时间'])

if __name__ == '__main__':
    unittest.main()
