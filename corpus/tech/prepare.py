#!/usr/bin/python3
"""Generate per-document technical prose splits and a separate IT terminology list."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from html import unescape
from pathlib import Path
import json
import re
import tempfile
from urllib.request import HTTPRedirectHandler, build_opener
from zipfile import ZipFile

BASE = Path(__file__).resolve().parent
K8S = '6328c9c8f33fb88f1aad816bc9e4911da9f3678b'
THU = 'a30ce79d895d01ab5132a5c74c29703ff7efb4cc'
PYTHON = 'https://docs.python.org/zh-cn/3.12/archives/python-3.12.6-docs-text.zip'
HAN = re.compile('[一-鿿]')
META = re.compile(r'(?i)(?:https?://|www\.|@|\d{5}|[\w-]+\.(?:com|cn|org|io|net)\b|【|\[图片|>>>|\{\{|\}\}|[|\\]|>>|\[[0-9]+\]|\.\./|[a-zA-Z0-9_]+/[a-zA-Z0-9_]+/|\w+=|(?:^|\s)PEP\s*[0-9]+|(?:^|\s)(?:def |class |import |kubectl ))')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(cache, name, url, digest, max_bytes, online):
    path = cache / name
    if path.is_file():
        data = path.read_bytes()
    else:
        if not online:
            raise SystemExit(f'No file at {path}. Supply a verified cache or specify --fetch.')
        with build_opener(NoRedirect()).open(url, timeout=35) as resp:
            data = resp.read(max_bytes+1)
    if len(data) > max_bytes or sha256(data).hexdigest() != digest:
        raise ValueError('Source size or SHA-256 differs from the pinned file: ' + name)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return path


def download(cache, online):
    docs = fetch(cache, 'py312.zip', PYTHON,
                 '37563580c3d64d9198c1091a25382614a39b716b8ea5616cd935c27f66853787', 4600000, online)
    terms = fetch(cache, 'thu.txt', f'https://raw.githubusercontent.com/thunlp/THUOCL/{THU}/data/THUOCL_IT.txt',
                  'e8cd42c9f5559735fa3bfb91515cbe051f991efd4a803038a1d5c0da85af3526', 340000, online)
    manifest = json.loads((BASE/'kubernetes.json').read_text())
    def page(row):
        path, blob, digest = row
        if not re.fullmatch(r'content/zh-cn/docs/concepts/[-a-z0-9/_A-Z]+\.md', path):
            raise ValueError(path)
        file = fetch(cache, 'md/' + blob, f'https://raw.githubusercontent.com/kubernetes/website/{K8S}/{path}',
                     digest, 300000, online)
        return 'k8s/' + path.split('/concepts/')[1], file.read_text(encoding='utf8')
    with ThreadPoolExecutor(max_workers=6) as workers:
        articles = list(workers.map(page, manifest))
    with ZipFile(docs) as archive:
        for file in sorted(archive.namelist()):
            if re.fullmatch(r'[^/]+/(?:(?:faq|tutorial|howto|library|using|reference|extending|c-api|installing|distributing)/[^/]+|glossary)\.txt', file):
                articles.append(('python/' + file.split('/', 1)[1], archive.read(file).decode()))
    return articles, terms.read_text(encoding='utf-8-sig')


def sentences(body, md):
    if md:
        body = re.sub(r'\A---\s*\n.*?\n---\s*\n', '', body, flags=re.S)
        body = re.sub(r'<!--.*?-->|(?ms:^\s*```.*?^\s*```\s*$)', '\n\n', body, flags=re.S)
        body = re.sub(r'\{\{[<%].*?[>%]\}\}', '\n\n', body, flags=re.S)
        body = re.sub(r'!?\[([^\]\n]*)\]\([^)]*\)', r'\1', body)
    for block in re.split(r'\n[ \t]*\n', body):
        if not HAN.search(block) or re.match(r'\s*(?:#|>>>|[|+]|\[图片|参见|另请参阅|\*\*源代码)', block):
            continue
        if re.search(r'(?m)^\s*[=~-]{3,}$', block):
            continue
        block = re.sub(r'(?m)^\s*(?:[-*+] |\d+\. )', '\n', block)
        block = re.sub(r'(?<=[一-鿿])\s*\n\s*(?=[一-鿿])', '', block)
        block = re.sub(r'\s+', ' ', unescape(block)).replace('*','').replace('`','')
        block = re.sub(r'(?<=[一-鿿]) +(?=[一-鿿，。！？；：])', '', block)
        block = re.sub(r'(?<=[，。！？；：]) +(?=[一-鿿])', '', block).replace(' --- ', '——')
        for part in re.split(r'(?<=[。！？；])', block):
            s = part.strip()
            if not (6 <= len(s) <= 150) or s[-1] not in '。！？' or META.search(s) or "http" in s.lower():
                continue
            if any(c in s for c in ('[',']','{','}','<','>','~~','----','___','“图片')):
                continue
            if s.startswith(('。','，','）','、','”','：','＃','::','*','---','链接：','例如：例如：','参见','另请参阅','另见','更多信息','请参见','请参阅','有关更多','警告:','注解:','备注:','注意:','..')):
                continue
            n = len(HAN.findall(s))
            if n < 6 or n*2 < len(s) or not re.search('[一-鿿]{3}', s):
                continue
            yield s


def split(doc):
    # Keep related module pages and k8s subtopics on a single side.
    group = doc.split('.')[0] if doc.startswith('python/') else doc.rsplit('/', 1)[0]
    salt = 'technical-k8s-9/' if doc.startswith('k8s/') else 'technical-v1/'
    score = int(sha256((salt + group).encode()).hexdigest()[:8], 16) % 100
    return 'test' if score < 10 else 'dev' if score < 20 else 'train'


def prepare(articles, terms, dest):
    output = {k:[] for k in ['test','dev','train']}
    seen = set()
    counts = Counter()
    for subset in output:
        for doc, body in articles:
            if split(doc) != subset:
                continue
            domain = doc.split('/')[0]
            for s in sentences(body, domain == 'k8s'):
                key = ''.join(HAN.findall(s))
                if key in seen:
                    continue
                seen.add(key)
                output[subset].append(s)
                counts[domain,subset] += 1
    entries = {}
    for line in terms.splitlines():
        pair = line.split('\t')
        if len(pair) != 2:
            continue
        term, count = [p.strip() for p in pair]
        if re.fullmatch('[一-鿿]{2,12}', term) and count.isdigit():
            entries[term] = max(entries.get(term,0), int(count))
    dest.mkdir(parents=True, exist_ok=True)
    for key, group in output.items():
        if not group:
            raise ValueError('No data for ' + key)
        (dest/f'tech.{key}.txt').write_text('\n'.join(group)+'\n',encoding='utf8')
    (dest/'tech.terms.tsv').write_text(''.join(f'{t}\t{n}\n' for t,n in sorted(entries.items(),key=lambda p:(-p[1],p[0]))),encoding='utf8')
    print('by-source sentences',sorted(counts.items()))
    print('all sentences',sum(counts.values()),'DF terms',len(entries))
    print('articles',Counter((name.split('/')[0],split(name)) for name,_ in articles))


if __name__ == '__main__':
    cli=ArgumentParser(description=__doc__)
    cli.add_argument('--fetch',action='store_true',help='Access only the pinned upstream URLs')
    cli.add_argument('--cache',type=Path,help='Optional local source snapshot directory')
    cli.add_argument('--output',type=Path,default=BASE.parents[1]/'build/corpus')
    args=cli.parse_args()
    with tempfile.TemporaryDirectory(prefix='hsmw-tech-') as tmp:
        prepare(*download(args.cache or Path(tmp),args.fetch),args.output)
