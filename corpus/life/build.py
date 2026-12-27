"""Flatten original training-only utterances. Offline, Python standard library."""
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / 'build/corpus/life.train.txt'


def main():
    lines = [s.strip() for s in (HERE/'utterances.txt').read_text(encoding='utf8').splitlines()
             if s.strip() and not s.startswith('#')]
    assert len(lines) == len(set(lines)) == 680
    assert all(re.fullmatch('[一-鿿]{2,40}', s) for s in lines)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(''.join(x+'\n' for x in lines), encoding='utf8')
    print(len(lines), 'utterances', sum(map(len,lines)), 'characters')


if __name__ == '__main__':
    main()
