#!/usr/bin/python3
"""Extract short turns from a pinned, public synthetic Mandarin dialogue set."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import argparse
import json
import os
import re
import tempfile
import unicodedata
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
REV = 'cece0fa1b87a8c3fdb08a7c45852863fea7ddfab'
URL = f'https://huggingface.co/datasets/Jax-dan/HundredCV-Chat/resolve/{REV}/synthesized_.jsonl'
DIGEST = '92fd8acd957e6701e39aff20734253bc7159b7f39945959f4f732a87ff4b5e40'
SIZE = 36_310_754
HOSTS = {'huggingface.co','cas-bridge.xethub.hf.co','cdn-lfs.hf.co',
         'cdn-lfs-us-1.hf.co','us.aws.cdn.hf.co','eu.aws.cdn.hf.co'}
HAN = re.compile('[一-鿿]')
PREFIX = re.compile(r'^user[12]\s*[:：]\s*',re.I)
EXCLUDE = re.compile(
    r'[^一-鿿,.:;!? 、。〈〉《》“”‘’～~…—]|'
    r'我叫|姓名|名字|大学|学院|中学|小学|学校|公司|集团|有限公司|简历|出生|毕业|家住|'
    r'手机号|学号|工号|身份|地址|邮箱|联系方式|联络方式|邮编|微信号|账号|号码|加我|找我吧|'
    r'老师好|同学好|教授|导师|[市县镇区村街路巷栋室号]的|[零〇一二三四五六七八九幺]{4,}|'
    r'听起来|真是太|你说得对|相互学习|获益匪浅|受益匪浅|共同进步|互相鼓励|一起加油|'
    r'听你这么说|你有没有什么|没问题,|谢谢你的建议|期待我们的|希望有机会|以后有机会|'
    r'(^|[,!?。])(?:小|阿)[一-鿿]{1,2}[,!?。]|(.)\1\1'
)
# Prefer leisure/everyday topics over the source's many career questions.
LEISURE = re.compile(
    r'旅游|旅行|兴趣|爱好|课外|体育|放松|自然|社交|周末|烹饪|聊天|休息|假期|娱乐|电影|书籍|读书|阅读|'
    r'美食|美景|日常|生活|恋爱|亲情|家庭|节日|友情|朋友|运动|健身|宠物|减压|猫|狗|家乡|饮食|摄影|'
    r'游戏|音乐|春天|天气|足球|篮球|购物|穿搭|消费|杂谈|食堂|校园|家人|亲子|穿衣|休闲|交通|出行|'
    r'作息|睡眠|习惯|宿舍|室友|同学|人际|美术|绘画|舞蹈|动漫|书法|游泳|跑步|滑雪|骑行|徒步|户外'
)
LIMITS = {'train':44000,'dev':2300,'test':2300}


class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        uri=urllib.parse.urlsplit(newurl)
        if (uri.scheme!='https' or uri.hostname not in HOSTS or uri.username is not None
                or uri.password is not None or uri.port not in (None,443)):
            raise ValueError("Unexpected download redirect")
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def get(path):
    if path is None:
        with urllib.request.build_opener(Redirect()).open(URL,timeout=80) as source:
            data=source.read(SIZE+1)
    else:
        with path.open('rb') as src:
            data=src.read(SIZE+1)
    if len(data)!=SIZE or sha256(data).hexdigest()!=DIGEST:
        raise ValueError("Dataset snapshot differs from pinned archive")
    return [json.loads(s) for s in data.splitlines() if s]


def extract(rows):
    participants={r[k] for r in rows for k in ('user1','user2')}
    assert len(participants)==100
    aliases=participants | {n[-2:] for n in participants if len(n)>2}
    names=re.compile('|'.join(map(re.escape,sorted(aliases))))
    seen=set()
    pairs={}
    buckets={key:[] for key in LIMITS}
    for row in rows:
        pair=tuple(sorted((row['user1'],row['user2'])))
        # Never emit the pair or the topic. Keep every turn of a pair together.
        key=sha256(('pair1/'+'|'.join(pair)).encode()).digest()[0]
        split='test' if key<14 else 'dev' if key<28 else 'train'
        pairs[pair]=split
        choices=[]
        daily=bool(LEISURE.search(row['topic']))
        # Discard conversational openings and closings, rich in names and formulas.
        for raw in row['dialog'][1:-1]:
            if not isinstance(raw,str) or not PREFIX.match(raw):continue
            line=unicodedata.normalize('NFKC',PREFIX.sub('',raw)).strip()
            if not (5<=len(line)<=43) or names.search(line) or EXCLUDE.search(line):
                continue
            skeleton=''.join(HAN.findall(line))
            if not 5<=len(skeleton)<=31 or skeleton in seen:
                continue
            seen.add(skeleton)
            choices.append((not daily,sha256(skeleton.encode()).digest(),skeleton,line))
        buckets[split].extend(sorted(choices)[:11 if daily else 2])
    assert len(pairs)==4950
    print('source dialogues',len(rows),'pair groups',dict(Counter(pairs.values())))
    # Deterministically limit repeated frames, and amount of synthetic training data.
    starts,ends,short=Counter(),Counter(),Counter()
    result={}
    for key in ('test','dev','train'):
        take=[]
        from_leisure=0
        for other,_,skeleton,line in sorted(buckets[key]):
            head,tail=skeleton[:5],skeleton[-5:]
            if starts[head]>=5 or ends[tail]>=5 or short[line[:3]]>=180:continue
            short[line[:3]]+=1
            from_leisure+=int(not other)
            starts[head]+=1
            ends[tail]+=1
            take.append(line)
            if len(take)>=LIMITS[key]:break
        result[key]=take
        print(key, 'leisure topics', from_leisure)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    src=p.add_mutually_exclusive_group(required=True)
    src.add_argument('--fetch',action='store_true')
    src.add_argument('--input',type=Path)
    p.add_argument('--output',type=Path,default=ROOT/'build/corpus')
    args=p.parse_args()
    results=extract(get(args.input))
    args.output.mkdir(parents=True,exist_ok=True)
    for split, lines in results.items():
        out=args.output/f'daily.{split}.txt'
        data=('\n'.join(lines)+'\n').encode()
        print(out.name,len(lines),sum(len(HAN.findall(line)) for line in lines),sha256(data).hexdigest())
        with tempfile.NamedTemporaryFile(dir=args.output,delete=False) as f:
            f.write(data)
        os.replace(f.name,out)


if __name__=='__main__':
    main()
