#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Export only the lower-case literal words from Ubuntu's stock word list."""
from pathlib import Path
import sqlite3
from contextlib import closing

ROOT=Path(__file__).resolve().parents[1]
SOURCE=Path('/usr/share/ibus-libpinyin/db/english.db')


def build(source=SOURCE,output=ROOT/'english.txt'):
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        # No word weights, user dictionary or input history are needed.
        words=[w for (w,) in db.execute('SELECT word FROM english ORDER BY word')
               if len(w)>=3 and w.isascii() and w.isalpha() and w.islower()]
    if not words or words!=sorted(set(words)):raise ValueError('Invalid literal dictionary')
    output.write_text(''.join(w+'\n' for w in words),encoding='ascii')
    print(len(words),'literal words')


if __name__=='__main__':
    build()
