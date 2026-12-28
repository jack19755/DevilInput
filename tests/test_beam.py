"""Synthetic exactness checks for per-composition forward beam reuse."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from neural_lm import BeamSession, NeuralLM


class TestBeamSession(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.net = NeuralLM()
        cls.parts = "qing bang wo gai yi xia zhe duan dai ma".split()
        cls.words = ["请帮我改一下这段代码", "请帮我改以下这段代码"]

    @classmethod
    def tearDownClass(cls):
        cls.net.close()

    def test_append_change_and_clear(self):
        session = BeamSession()
        other = BeamSession()
        for length in range(2, len(self.parts) + 1):
            parts = self.parts[:length]
            for left in ('昨天', '今天'):
                for sounds in (parts, parts[:-1] + ['shi'], parts):
                    seeds = [word[:length] for word in self.words]
                    full = self.net.search(sounds, left, seeds)
                    self.assertTrue(full)
                    self.assertEqual(full, self.net.search(sounds, left, seeds, session=session))
                    self.assertEqual(full[:1], self.net.search(sounds, left, seeds,
                                     session=other, top_only=True))
        self.assertIsNotNone(session.owner)
        self.assertIsNot(session.owner, other.owner)
        session.clear()
        self.assertIsNone(session.owner)
        self.assertIsNotNone(other.owner)
        other.clear()

    def test_fixed_scores_and_different_seeds(self):
        session = BeamSession()
        for seeds in (self.words, [], self.words[::-1], self.words * 2):
            full = self.net.search(self.parts, '确认', seeds)
            warm = self.net.search(self.parts, '确认', seeds, session=session)
            self.assertEqual(warm, full)
            fixed = self.net.search(self.parts, '确认', [w for w, _ in full[:5]], score_only=True)
            self.assertEqual(fixed, full[:5])

    def test_limits_and_parallel_readers(self):
        def run(left):
            session = BeamSession()
            for n in (32, 32, 5, 18, 31, 33):
                parts = ['shi'] * n
                full = self.net.search(parts, left, [])
                self.assertEqual(bool(full), n <= 32)
                self.assertEqual(full, self.net.search(parts, left, [], session=session))
            session.clear()
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(run, ('甲', '乙')))


if __name__ == '__main__':
    unittest.main()
