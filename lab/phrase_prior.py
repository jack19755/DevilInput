#!/usr/bin/python3
"""Build a compact lexical prior from the local Rime-Ice snapshot used by 1.3."""
from hashlib import sha256
from pathlib import Path
import struct
import tempfile
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from short_rank import pack, MAGIC


def main():
    source = ROOT.parent/'MoyuIME/dictionary/base.dict.yaml'
    if sha256(source.read_bytes()).hexdigest() != '1de30492140ebe050d221f29af612f8ec3c1e8045487c8777c89c131c8e715cb':
        raise ValueError('Unexpected seed dictionary')
    weight = {}
    with source.open(encoding='utf-8-sig') as f:
        for line in f:
            if line.strip() == '...':
                break
        for line in f:
            cols = line.rstrip('\n').split('\t')
            if len(cols) != 3 or not cols[-1].isdecimal():
                continue
            k = pack(cols[0])
            if k:
                # Four-bit order-of-magnitude prior. Use the largest weight
                # of a polyphone, never add the different readings together.
                weight[k] = max(weight.get(k, 0), min(15, max(1, int(cols[-1]).bit_length()-2)))
    body = b''.join(struct.pack('<Q', k | weight[k]) for k in sorted(weight))
    with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as out:
        out.write(MAGIC+sha256(body).digest()+body)
    Path(out.name).replace(ROOT/'phrase_prior.bin')
    print(len(weight),sha256(body).hexdigest())


if __name__ == '__main__':
    main()
