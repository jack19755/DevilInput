#!/usr/bin/python3
"""纯离线词表和上下文计数实验。仅输入已获授权的中文 UTF-8 文档。

python3 lab/train.py build --lexicon lab/sample/words.tsv --output /tmp/demo.db lab/sample/*.txt
python3 lab/train.py query /tmp/demo.db --prev 打开 --pinyin wen jian
python3 lab/train.py query /tmp/demo.db --prev 请 打开
"""
import argparse
from collections import Counter
from contextlib import closing
import hashlib
import math
from pathlib import Path
import re
import sqlite3
import unicodedata

SAMPLE = Path(__file__).resolve().parent / 'sample' / 'words.tsv'
HAN = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U000323af]+')
SPELLING = re.compile('[a-z]+(?: [a-z]+)*')
TABLES = ('words', 'bigrams', 'trigrams')
SCHEMA = """
CREATE TABLE metadata (key TEXT PRIMARY KEY, value INTEGER NOT NULL) WITHOUT ROWID;
CREATE TABLE words (word TEXT PRIMARY KEY, freq INTEGER, doc_freq INTEGER) WITHOUT ROWID;
CREATE TABLE readings (
    word TEXT, pinyin TEXT, weight INTEGER, PRIMARY KEY(word, pinyin)
) WITHOUT ROWID;
CREATE INDEX by_pinyin ON readings (pinyin, word);
CREATE TABLE bigrams (
    prev_word TEXT, next_word TEXT, freq INTEGER, doc_freq INTEGER,
    PRIMARY KEY(prev_word, next_word)
) WITHOUT ROWID;
CREATE TABLE trigrams (
    prev2 TEXT, prev_word TEXT, next_word TEXT, freq INTEGER, doc_freq INTEGER,
    PRIMARY KEY(prev2, prev_word, next_word)
) WITHOUT ROWID;
"""


def normalize_spelling(raw):
    return ' '.join(raw.strip().lower().replace('ü', 'v').replace("'", ' ').split())


def rows(files):
    """Read three-column TSV or the table following ... in a Rime dictionary."""
    for path in files:
        rime = path.name.endswith('.dict.yaml')
        in_header = rime
        with path.open(encoding='utf-8-sig') as source:
            for number, line in enumerate(source, 1):
                if in_header:
                    in_header = line.strip() != '...'
                    continue
                if not line.strip() or line.lstrip().startswith('#'):
                    continue
                fields = line.rstrip('\r\n').split('\t')
                if len(fields) != 3:
                    raise ValueError(f'{path}:{number} 词表需用制表符分隔三列')
                word, py, weight = fields
                if rime and not HAN.fullmatch(word):
                    continue  # This experiment treats mixed-script terms as boundaries.
                py = normalize_spelling(py)
                if (not HAN.fullmatch(word) or not SPELLING.fullmatch(py)
                        or not weight.isdecimal() or int(weight) >= 2**63):
                    raise ValueError(f'{path}:{number} 请检查词条、无声调拼音和非负整数权重')
                yield word, py, int(weight)
        if in_header:
            raise ValueError(f'{path} 缺少 Rime 码表分隔行 ...')


def segment(chars, costs, widths):
    """Viterbi segmentation on one uninterrupted run of Han characters."""
    n = len(chars)
    best = [0.0] * (n + 1)
    step = [0] * n
    for i in range(n - 1, -1, -1):
        best[i], step[i] = best[i + 1] + 8, 1  # unknown single Han character
        for width in widths.get(chars[i], ()):
            if width > n - i:
                break
            cost = costs.get(chars[i:i + width])
            if cost is not None and cost + best[i + width] < best[i]:
                best[i], step[i] = cost + best[i + width], width
    i = 0
    while i < n:
        yield chars[i:i + step[i]]
        i += step[i]


def count_document(doc, costs, widths):
    counts = [Counter() for _ in TABLES]
    for match in HAN.finditer(doc):
        history = ()
        for word in segment(match.group(), costs, widths):
            history = history[-2:] + (word,)
            for size in range(1, len(history) + 1):
                counts[size - 1][history[-size:]] += 1
    return counts


def populate(db, lexicons, documents, min_docs):
    # Read the seed twice so the full pronunciation table need not stay in RAM.
    costs, widths = {}, {}
    for word, _, weight in rows(lexicons):
        # Charge per token, penalize very rare entries. Only the maximum
        # prior of a polyphone counts. A reading is not a corpus observation.
        cost = 1.0 + min(2.5, max(0.0, math.log10(500001 / (weight + 1))))
        costs[word] = min(costs.get(word, 8), cost)
        widths.setdefault(word[0], set()).add(len(word))
    if not costs:
        raise ValueError('词表为空')
    widths = {k: sorted(v) for k, v in widths.items()}
    db.execute('PRAGMA secure_delete=ON')
    db.executescript(SCHEMA)
    seen = set()
    stats = Counter(files=0, documents=0, duplicates=0, empty=0, min_docs=min_docs)
    for source in documents:
        stats['files'] += 1
        # The CLI passes Paths. Archive adapters may stream individual text
        # records instead, so no raw sentences have to be written to disk.
        body = source.read_text(encoding='utf-8-sig') if isinstance(source, Path) else source
        doc = unicodedata.normalize('NFKC', body).strip()
        if not HAN.search(doc):
            stats['empty'] += 1
            continue
        digest = hashlib.sha256(re.sub(r'\s+', ' ', doc).encode()).digest()
        if digest in seen:
            stats['duplicates'] += 1
            continue
        seen.add(digest)
        stats['documents'] += 1
        for size, (table, counts) in enumerate(zip(TABLES, count_document(doc, costs, widths)), 1):
            placeholders = '?, ' * size + '?, 1'
            db.executemany(
                f'INSERT INTO {table} VALUES ({placeholders}) '
                'ON CONFLICT DO UPDATE SET freq=freq+excluded.freq, doc_freq=doc_freq+1',
                ((*terms, freq) for terms, freq in counts.items()))
    if not seen:
        raise ValueError('没有包含汉字的文档')
    for table in TABLES:
        db.execute(f'DELETE FROM {table} WHERE doc_freq < ?', (min_docs,))
        stats[table] = db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
    attested = {w for w, in db.execute('SELECT word FROM words')}
    stats['unannotated'] = len(attested - costs.keys())
    del costs, widths
    db.executemany(
        'INSERT INTO readings VALUES (?, ?, ?) '
        'ON CONFLICT DO UPDATE SET weight=max(weight, excluded.weight)',
        (r for r in rows(lexicons) if r[0] in attested))
    stats['readings'] = db.execute('SELECT count(*) FROM readings').fetchone()[0]
    db.executemany('INSERT INTO metadata VALUES (?, ?)', stats.items())
    db.commit()
    return dict(stats)


def build(output, lexicons, documents, min_docs=1):
    if min_docs < 1:
        raise ValueError('--min-docs 必须大于零')
    output.touch(mode=0o600, exist_ok=False)  # never overwrite a corpus or an older model
    try:
        with closing(sqlite3.connect(output)) as db:
            return populate(db, lexicons, documents, min_docs)
    except BaseException:
        output.unlink(missing_ok=True)
        raise


def query(path, prev=(), pinyin='', limit=10):
    """Exact pinyin reranking, or next-word suggestions when pinyin is empty."""
    if len(prev) > 2 or not (1 <= limit <= 100):
        raise ValueError('请提供至多两个前词，返回条数在 1 到 100 之间')
    prev2, prev1 = (None,) * (2 - len(prev)) + tuple(prev)
    py = normalize_spelling(pinyin)
    # Exact pinyin is a candidate filter. Never sum over readings.
    # Without pinyin, suggest only actual continuations of the last word.
    if py:
        source = 'readings r JOIN words w ON r.word=w.word'
        condition = 'r.pinyin=:py'
    elif prev:
        source = 'bigrams b0 JOIN words w ON b0.next_word=w.word'
        condition = 'b0.prev_word=:p1'
    else:
        source, condition = 'words w', '1'
    sql = f"""
    SELECT w.word, w.freq, w.doc_freq, coalesce(b.freq,0) AS bi, coalesce(t.freq,0) AS tri
    FROM {source}
    LEFT JOIN bigrams b ON b.prev_word=:p1 AND b.next_word=w.word
    LEFT JOIN trigrams t ON t.prev2=:p2 AND t.prev_word=:p1 AND t.next_word=w.word
    WHERE {condition}
    ORDER BY tri DESC, bi DESC, w.freq DESC, w.doc_freq DESC, w.word LIMIT :n
    """
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        return list(db.execute(sql, dict(p1=prev1, p2=prev2, py=py, n=limit)))


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = cli.add_subparsers(dest='action', required=True)
    train = actions.add_parser('build', help='用已获授权的 UTF-8 中文文档生成计数库')
    train.add_argument('--output', type=Path, required=True, help='新建的 SQLite 文件，已存在则拒绝覆盖')
    train.add_argument('--lexicon', type=Path, action='append', help='可多次指定，默认只用 sample/words.tsv')
    train.add_argument('--min-docs', type=int, default=1, help='保留词和搭配所需的最少去重文档数')
    train.add_argument('documents', nargs='+', type=Path, help='一份 UTF-8 文件视作一个文档')
    rank = actions.add_parser('query', help='按前文预测下一词，或按已输入拼音排序')
    rank.add_argument('database', type=Path)
    rank.add_argument('--prev', nargs='+', default=[], help='一到两个前词，按先后顺序传入')
    rank.add_argument('--pinyin', nargs='+', default=[], help='拼音按音节分隔，例如 wen jian')
    rank.add_argument('--limit', type=int, default=10)
    args = cli.parse_args()
    try:
        if args.action == 'build':
            print(build(args.output, args.lexicon or [SAMPLE], args.documents, args.min_docs))
        else:
            print('词语\t词频\t文档频率\t前一词次数\t前两词次数')
            for row in query(args.database, args.prev, ' '.join(args.pinyin), args.limit):
                print(*row, sep='\t')
    except (ValueError, OSError, sqlite3.Error) as error:
        cli.error(str(error))


if __name__ == '__main__':
    main()
