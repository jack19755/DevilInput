#!/usr/bin/python3
"""Extract public Chinese user turns without IDs, conversation metadata or private inputs."""
import argparse
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from zipfile import ZipFile

CW = 'https://raw.githubusercontent.com/thu-coai/CrossWOZ/df82c9fdff91b9b130f2d6b89110d3870ba6260e/data/crosswoz/'
OA = 'https://huggingface.co/datasets/OpenAssistant/oasst1/resolve/fdf72ae0827c1cda404aff25b6603abec9e3399b/'
FILES = {
    'train.json.zip': 'b81f6a0845011bb4593d21dd58e2d76af4dd5d52e300ecc68cb8dee17ccc3cf8',
    'val.json.zip': 'b2b717990f6f0a1c98daaf5dc465e61d42f7de69c0d31e88e674275b1f34c94c',
    'test.json.zip': 'e57703894995211bba8638f130dc7df81e8992b71f3c05c10022ad23d6ca5310',
    '2023-04-12_oasst_ready.messages.jsonl.gz': '286a6e9a5a413b3272ae9c0b5a20d327983dea1c24342ae28cb244a6da65185c',
    '2023-04-12_oasst_prompts.messages.jsonl.gz': '621ccd86a6ef320ca4e24c137121bd4b39bcc7a0df839f0897fcc965ef2076ed',
}
PARTS = ('train', 'dev', 'test')
ROOT = Path(__file__).resolve().parents[2]
# Reject entire turns rather than stitch the remaining text across a redaction.
SKIP = re.compile(r'[@#]|(?:https?://|www\.|\.com\b|\.cn\b|\w+://)|'
                  r'\d{4}|(?:\d[. \-()]*?){5}|[零〇一二三四五六七八九幺]{5}|'
                  r'身份证|身份证号|银行卡|验证码|账号|密码|手机号|联系方式|微信号|加我|'
                  r'我叫|我的名字|我姓|QQ号|电话是|邮箱是|地址是|我家在|我住在|'
                  r'[街道巷路弄]\s*[0-9一二三四五六七八九]|[0-9]+[号楼室栋]|'
                  r'[a-zA-Z0-9_]{15}|[{}<>]|[`]|(.)\1{5}', re.IGNORECASE)
HAN = re.compile('[\u3400-\u4dbf\u4e00-\u9fff]')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, hdrs, newurl):
        return None


def download(name, path):
    opener = urllib.request.build_opener(NoRedirect())
    url = (CW if name.endswith('.zip') else OA) + name
    for _ in range(3):
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != 'https' or parsed.netloc not in {
            'huggingface.co', 'us.aws.cdn.hf.co', 'raw.githubusercontent.com'
        }:
            raise RuntimeError('Unapproved redirect target. Stopping.')
        try:
            with opener.open(url, timeout=80) as resp:
                data = resp.read(40_000_001)
            if sha256(data).hexdigest() != FILES[name]:
                raise ValueError(f'Bad checksum for {name}')
            path.write_bytes(data)
            return
        except urllib.error.HTTPError as exc:
            if exc.code not in (301, 302, 303, 307, 308) or 'Location' not in exc.headers:
                raise
            url = urllib.parse.urljoin(url, exc.headers['Location'])
    raise RuntimeError('Too many redirects')


def clean(text):
    s = unicodedata.normalize('NFKC', text).strip()
    if not 2 <= len(s) <= 160 or len(HAN.findall(s)) < max(2, len(s) // 3):
        return ''
    if SKIP.search(s) or any(unicodedata.category(ch).startswith('C') for ch in s):
        return ''
    return ' '.join(s.split())


def cw_rows(path):
    # The pinned JSON is pretty printed. Decode one task at a time, even on
    # low-memory hosts. Never extract files from the compressed archive.
    with ZipFile(path) as z, z.open(path.stem) as stream:
        if stream.read(2) != b'{\n':
            raise ValueError('CrossWOZ schema mismatch')
        pending = b''
        while chunk := stream.read(1024 * 1024):
            *records, pending = (pending + chunk).split(b'\n    },\n')
            for body in records:
                record = json.loads(b'{' + body + b'}}')
                k, d = next(iter(record.items()))
                yield k, d['messages']
        final = json.loads(b'{' + pending)
        k, d = next(iter(final.items()))
        yield k, d['messages']


def oa_rows(path):
    with gzip.open(path) as f:
        for line in f:
            if b'"lang": "zh"' not in line:
                continue
            m = json.loads(line)
            if (m['lang'] != 'zh' or m['role'] != 'prompter' or m.get('synthetic') is not False
                    or m.get('deleted') is not False or m.get('review_result') is not True):
                continue
            labels = m.get('labels') or {}
            if any(labels.get(tag, {}).get('value', 1) != 0
                   for tag in ('pii', 'spam', 'not_appropriate', 'lang_mismatch', 'sexual_content', 'hate_speech')):
                continue
            if labels.get('quality', {}).get('value', 0) < 0.4:
                continue
            if path.name.endswith('prompts.messages.jsonl.gz') and m['tree_state'] != 'prompt_lottery_waiting':
                continue  # The ready release already includes other root prompts.
            yield m['message_tree_id'], m['text']


def extract(folder):
    buckets = defaultdict(list)
    dialogues = Counter()
    previous = set()
    for part, name in zip(PARTS, ('train', 'val', 'test')):
        seen = set()
        for task, messages in cw_rows(folder / (name + '.json.zip')):
            if task in seen or task in previous:
                raise ValueError('Duplicate dialogue ID')
            seen.add(task)
            for msg in messages:
                if msg['role'] != 'usr':
                    continue
                if any(act[2] in ('电话','地址') and act[3] not in ('','none','?','未知','不管')
                       for act in msg['dialog_act']):
                    continue
                buckets[part].append(('CrossWOZ', msg['content']))
        previous.update(seen)
        dialogues[part] = len(seen)
    if dialogues != {'train':5012, 'dev':500, 'test':500}:
        raise ValueError(f'Unexpected dialogue counts {dialogues}')
    for name in FILES:
        if not name.endswith('.gz'):
            continue
        for tree, utterance in oa_rows(folder / name):
            slot = int(sha256(tree.encode()).hexdigest(), 16) % 10
            part = 'test' if slot == 9 else 'dev' if slot == 8 else 'train'
            buckets[part].append(('OASST1',utterance))
    # Do not use holdout text to change training. Evaluate only unseen turns.
    keys = set()
    result = {}
    for part in PARTS:
        lines = []
        stats = Counter()
        for source, raw in buckets[part]:
            sentence = clean(raw)
            if not sentence:
                continue
            key = ''.join(HAN.findall(sentence))
            if key in keys:
                continue
            lines.append(sentence)
            keys.add(key)
            stats[source] += 1
        result[part] = '\n'.join(lines)+'\n'
        print(part, len(lines), dict(stats), 'characters', sum(map(len,lines)),
              'SHA-256',sha256(result[part].encode()).hexdigest(), flush=True)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archives', type=Path, help='directory of preverified public releases')
    p.add_argument('--fetch', action='store_true', help='allow fetching missing archive files')
    p.add_argument('--output', type=Path, default=ROOT/'build/corpus')
    args = p.parse_args()
    if not args.fetch and args.archives is None:
        p.error('Provide --archives or opt in with --fetch')
    with tempfile.TemporaryDirectory(prefix='hsmw-chat-') as temp:
        directory = args.archives or Path(temp)
        for name, expected in FILES.items():
            file = directory / name
            if not file.exists() and args.fetch:
                download(name,file)
            if sha256(file.read_bytes()).hexdigest() != expected:
                raise ValueError('Archive mismatch: ' + name)
        results = extract(directory)
        args.output.mkdir(exist_ok=True, parents=True)
        for part in PARTS:
            target = args.output / f'chat.{part}.txt'
            with tempfile.NamedTemporaryFile(dir=args.output, delete=False) as fp:
                fp.write(results[part].encode())
            Path(fp.name).replace(target)


if __name__ == '__main__':
    main()
