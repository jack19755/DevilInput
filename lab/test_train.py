"""Run with /usr/bin/python3 -B lab/test_train.py. No external text required."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

if __package__:
    from . import train
else:
    import train


class TrainTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='hunshi-train-')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = self.root / 'test.db'

    def source(self, name, text):
        path = self.root / name
        path.write_text(text, encoding='utf-8')
        return path

    def select(self, sql):
        with closing(sqlite3.connect(self.db)) as db:
            return db.execute(sql).fetchall()

    def test_demo_reranking_and_prediction(self):
        stats = train.build(self.db, [train.SAMPLE], sorted(train.SAMPLE.parent.glob('*.txt')))
        self.assertEqual((stats['documents'], stats['words'], stats['readings']), (3, 17, 18))
        self.assertEqual((stats['bigrams'], stats['trigrams']), (11, 5))
        self.assertEqual(train.query(self.db, ['打开'], 'wen jian')[0], ('文件', 4, 2, 3, 0))
        self.assertEqual(train.query(self.db, ['保持'], 'wen jian')[0], ('稳健', 4, 2, 4, 0))
        self.assertEqual(train.query(self.db, ['请', '打开'])[0][0], '文件')
        self.assertEqual(train.query(self.db, ['首先', '打开'])[0][0], '项目')
        self.assertEqual(train.query(self.db, ['不存在']), [])

    def test_polyphones_and_duplicate_files(self):
        lex = self.source('demo.dict.yaml',
                          '# demonstration\n---\nname: test\n...\n'
                          '行\txing\t30\n行\txing\t20\n行\thang\t10\n')
        first = self.source('a.txt', '行行，行。')
        duplicate = self.source('b.txt', '\ufeff行行,行。\n')
        second = self.source('c.txt', '行！')
        stats = train.build(self.db, [lex], [first, duplicate, second])
        self.assertEqual((stats['duplicates'], stats['documents']), (1, 2))
        self.assertEqual(self.select('SELECT * FROM words'), [('行', 4, 2)])
        self.assertEqual(self.select('SELECT * FROM readings ORDER BY pinyin'),
                         [('行', 'hang', 10), ('行', 'xing', 30)])
        self.assertEqual(self.select('SELECT * FROM bigrams'), [('行', '行', 1, 1)])
        self.assertEqual(self.select('SELECT * FROM trigrams'), [])

    def test_boundaries(self):
        first = self.source('a.txt', '请打开文件。行？项目！目录\n操作 保持，检查９复制ABC操作')
        second = self.source('b.txt', '稳健')
        train.build(self.db, [train.SAMPLE], [first, second])
        self.assertEqual(set(self.select('SELECT prev_word, next_word FROM bigrams')),
                         {('请', '打开'), ('打开', '文件')})
        self.assertEqual(self.select('SELECT * FROM trigrams'), [('请', '打开', '文件', 1, 1)])
        # SQLite may serialize the three fields of an n-gram contiguously.
        # Check logical values, not byte substrings of those three fields.
        for table in (*train.TABLES, 'readings', 'metadata'):
            fields = {value for row in self.select(f'SELECT * FROM {table}') for value in row}
            for raw in (str(first), first.read_text(encoding='utf-8'), '请打开文件'):
                self.assertNotIn(raw, fields)

    def test_document_threshold_and_no_guessed_readings(self):
        a = self.source('a.txt', '请打开文件。操作操作。鲸。')
        b = self.source('b.txt', '请打开项目。鲸。')
        stats = train.build(self.db, [train.SAMPLE], [a, b], min_docs=2)
        self.assertEqual(stats['unannotated'], 1)
        self.assertEqual(self.select('SELECT * FROM bigrams'), [('请', '打开', 2, 2)])
        self.assertEqual(self.select('SELECT * FROM trigrams'), [])
        self.assertEqual({r[0] for r in self.select('SELECT word FROM words')}, {'请', '打开', '鲸'})
        self.assertEqual({r[0] for r in self.select('SELECT word FROM readings')}, {'请', '打开'})

    def test_protect_inputs_and_cleanup(self):
        source = self.source('a.txt', '保护原文件')
        with self.assertRaises(FileExistsError):
            train.build(source, [train.SAMPLE], [source])
        self.assertEqual(source.read_text(encoding='utf-8'), '保护原文件')
        bad = self.source('bad.tsv', '词条缺少拼音\n')
        with self.assertRaises(ValueError):
            train.build(self.db, [bad], [source])
        self.assertFalse(self.db.exists())


if __name__ == '__main__':
    unittest.main()
