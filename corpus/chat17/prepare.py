#!/usr/bin/python3
"""Prepare the LCCC-base sample, separately from the IME and model trainer."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile
import unicodedata
from urllib.parse import urlparse
from urllib.request import build_opener, HTTPRedirectHandler, Request
import zlib

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT / 'build/expand/chat17'
REV = '5bd582fa28cd7143f2f9c852e08e23089d677c44'
BASE = 'https://huggingface.co/datasets/silver/lccc/resolve/'
# Official test and validation files, then an exact compressed prefix of train.
FILES = {
    'test': (549124, 'cf8757587bdb8f360cc94fc38baadf9e185bad65a26155527a8430c048676016'),
    'valid': (1071594, '5cc27e7ac3447c5a31386178f82ff01cab56e27827445ef8d429809301491759'),
    'train': (50331648, '69ae56c57ac523acdfcb92bbe733b673600c3b71c8f9db9c898eb00c2c0d07c8'),
}
NAMES = {'train': 'chat.txt', 'valid': 'chat.dev.txt', 'test': 'chat.test.txt'}
ALLOW = {'huggingface.co', 'cdn-lfs.huggingface.co', 'cdn-lfs-us-1.huggingface.co',
         'cas-bridge.xethub.hf.co', 'us.aws.cdn.hf.co', 'cdn-lfs.hf.co', 'cdn-lfs-us-1.hf.co'}
BAD = re.compile('电话是|手机号码?|地址是|家庭地址|家庭住址|身份证|真实姓名|我叫|我住在|我家住|'
                 '住址|银行卡|开户行|加我|加微|微信号|私信|扣扣|企鹅号|密码是|联系我|发票抬头|'
                 '转发微博|网页链接|查看图片|回复你|求互粉|转发抽奖|粉丝团|互相关注|关注我|求关注|'
                 '傻逼|操你|你妈的|他妈的|滚蛋|去死|卖淫|色情|强奸|约炮|自杀|草泥马')
ALLOWED = re.compile('[一-鿿，。？！、：；…～]+')
REPEATED = re.compile(r'(.)\1{2,}|(.{2,4})\2{2,}')
PUNCT = re.compile('[，。？！、：；…～]+')
TABLE = str.maketrans(',.?!:;~', '，。？！：；～')


class Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, hdrs, newurl):
        dest = urlparse(newurl)
        if dest.scheme != 'https' or dest.hostname not in ALLOW:
            raise ValueError('Unexpected archive host')
        return super().redirect_request(req, fp, code, msg, hdrs, newurl)


def fetch(path, part):
    url = BASE + REV + '/lccc_base_' + part + '.jsonl.gz'
    size = FILES[part][0]
    headers = {'Range': f'bytes=0-{size-1}'} if part == 'train' else {}
    with build_opener(Redirect()).open(Request(url, headers=headers), timeout=70) as r:
        if part == 'train' and r.status == 206 and not r.headers.get('Content-Range','').startswith('bytes 0-'):
            raise ValueError('Unexpected training sample offset')
        with path.open('wb') as out:
            while out.tell() < size:
                data = r.read(min(size-out.tell(), 1<<20))
                if not data:
                    break
                out.write(data)


def digest(path):
    h = sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1<<20), b''):
            h.update(block)
    return h.hexdigest()


def conversations(path, part):
    if (path.stat().st_size, digest(path)) != FILES[part]:
        raise ValueError('Archive size or SHA-256 mismatch: '+part)
    reader = zlib.decompressobj(31)
    tail = b''
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1<<16), b''):
            lines = (tail + reader.decompress(block)).split(b'\n')
            tail = lines.pop()
            for line in lines:
                if line.strip():
                    yield json.loads(line)
    if part != 'train':
        if not reader.eof:
            raise ValueError('Truncated held-out archive')
        if tail.strip():
            yield json.loads(tail)
    # The train sample is intentionally partial. Never parse an incomplete row.


def normalize(s):
    if not isinstance(s, str) or len(s) > 300:
        return ''
    text = unicodedata.normalize('NFKC', ''.join(s.split())).translate(TABLE)
    if not 4 <= len(text) <= 88 or not ALLOWED.fullmatch(text) or BAD.search(text):
        return ''
    text = PUNCT.sub('，',text).strip('，')
    if REPEATED.search(text):
        return ''
    return text


def prepare(folder, out, online):
    out.mkdir(parents=True, exist_ok=True)
    seen = set()
    metadata = {}
    for part in FILES:
        path = folder / (part+'.gz')
        if online:
            fetch(path,part)
        output = out / NAMES[part]
        counts = Counter()
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=out,delete=False) as target:
            for turns in conversations(path,part):
                if not isinstance(turns,list):
                    raise ValueError('Unexpected dialogue schema')
                counts['dialogues_scanned'] += 1
                for utterance in turns:
                    counts['utterances_scanned'] += 1
                    text = normalize(utterance)
                    key = text.replace('，','')
                    if not text or len(key)<4 or len(key)>72:
                        counts['filtered'] += 1
                        continue
                    if key in seen:
                        counts['duplicate'] += 1
                        continue
                    seen.add(key)
                    if part != 'train' and counts['lines'] >= 8000:
                        counts['reserve'] += 1
                        continue
                    target.write(text+'\n')
                    counts['lines'] += 1
                    counts['hanzi'] += len(key)
                if part == 'train' and counts['hanzi'] >= 13000000:
                    break
        Path(target.name).replace(output)
        if part=='train' and counts['hanzi'] < 12000000:
            raise ValueError('Training corpus unexpectedly short')
        metadata[output.name] = dict(counts,sha256=digest(output),source_sha256=FILES[part][1])
        print(output.name,metadata[output.name],flush=True)
    (out/'source.json').write_text(json.dumps(metadata,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--input',type=Path,help='Folder with train.gz (first 48 MiB), valid.gz and test.gz')
    source.add_argument('--fetch',action='store_true',help='Download pinned public corpus to temporary files')
    parser.add_argument('--out',type=Path,default=DEFAULT)
    args = parser.parse_args()
    if args.fetch:
        args.out.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.out) as folder:
            prepare(Path(folder),args.out,True)
    else:
        prepare(args.input,args.out,False)
