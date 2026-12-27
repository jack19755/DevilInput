#!/usr/bin/python3
"""Read frozen public MOSS synthetic dialogue. Default mode never opens a network socket."""
import argparse
import codecs
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile
import unicodedata

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'build/expand/extra17'
REV='d530c921add4c7551b4e2309e0e7fe9468278311'
URL=f'https://huggingface.co/datasets/OpenMOSS-Team/moss-002-sft-data/resolve/{REV}/zh_helpfulness.json'
TOTAL=1040212294
BLOCK=128*1024*1024
CHUNKS=['be4dd04618ba34c0d7576c5281b15cbd30724e42500022600e073893199dc729']
TURN=re.compile(r'\[(Human|MOSS)\]:\s*(.*?)<eo[ha]>',re.S)
HAN=re.compile('[一-鿿]')
EXCLUDE=re.compile(
    r'https?[:/]|www\.|@|claude\.(?:com|ai)\b|\d{5}|[<>{}\[\]#|\x00-\x1f]|'
    r'我叫|我的名字|我的姓名|我的地址|联系[方式电话]|邮[件箱]地址|微信[号是]|身份证|手机号码?|银行卡|'
    r'密码是|我住|我家住|验证码|私信我|邮编|个人信息|真实姓名|'
    r'作为.{0,6}(?:模型|人工智能)|人工智能助手|MOSS|OpenAI|复旦大学|训练数据|语言模型|'
    r'我是.{0,8}(?:机器人|助手|AI)|色情|赌博|自杀|强奸|毒品|性行为|炸弹|谋杀|杀人|'
    r'\S{0,10}[_`\\]|.{0,4}[a-zA-Z]{12}|(.)\1{4}',re.I)
SPLITS=('train','dev','test')
ROLES={'Human':'extra'}
def files():
    for role in ROLES.values():
        for split in SPLITS:
            yield role,split,role+('' if split=='train' else '.'+split)+'.txt'

def obtain(dest):
    import urllib.parse
    import urllib.request
    class Checked(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, new):
            p=urllib.parse.urlsplit(new)
            if not (p.scheme=='https' and p.hostname and
                    (p.hostname=='huggingface.co' or p.hostname.endswith(('.hf.co','.huggingface.co')))):
                raise RuntimeError('Unexpected redirect')
            return super().redirect_request(req,fp,code,msg,headers,new)
    client=urllib.request.build_opener(Checked)
    with dest.open('wb') as out:
        for i,want in enumerate(CHUNKS):
            start=i*BLOCK
            end=min(TOTAL,start+BLOCK)-1
            req=urllib.request.Request(URL,headers={'Range':f'bytes={start}-{end}'})
            with client.open(req,timeout=90) as inp:
                if inp.status!=206 or inp.headers.get('content-range')!=f'bytes {start}-{end}/{TOTAL}':
                    raise RuntimeError('Unexpected download range')
                h=sha256()
                for block in iter(lambda:inp.read(1<<20),b''):
                    out.write(block)
                    h.update(block)
                if h.hexdigest()!=want:
                    raise RuntimeError('Unexpected download checksum')

def fragments(paths):
    digest=sha256()
    decoder=codecs.getincrementaldecoder('utf8')()
    i=0
    n=0
    for path in paths:
        with path.open('rb') as f:
            while i<len(CHUNKS):
                size=min(BLOCK,TOTAL-i*BLOCK)
                x=f.read(min(1<<20,size-n))
                if not x:break
                digest.update(x)
                n+=len(x)
                if n==size:
                    if digest.hexdigest()!=CHUNKS[i]:
                        raise RuntimeError(f'Invalid source block {i}')
                    digest=sha256()
                    i+=1
                    n=0
                yield decoder.decode(x)
    if i!=len(CHUNKS) or n:
        raise RuntimeError('Incomplete input')

def dialogues(paths):
    reader=json.JSONDecoder()
    tail=''
    for text in fragments(paths):
        text=tail+text
        pos=0
        while pos<len(text):
            while pos<len(text) and text[pos] in ' \r\n\t[,':pos+=1
            if pos>=len(text) or text[pos]==']':break
            try:
                item,pos=reader.raw_decode(text,pos)
            except json.JSONDecodeError:
                break
            yield item
        tail=text[pos:]
        if len(tail)>4<<20:
            raise RuntimeError('Malformed MOSS record')
    # The fixed byte range may end in a partial dialogue. Do not decode
    # or assign any turn of that final, incomplete object.

def cleaned(text,role):
    text=unicodedata.normalize('NFKC',text).strip()
    if not 4<=len(text)<=(136 if role=='Human' else 100):
        return None
    if EXCLUDE.search(text):
        return None
    chars=''.join(HAN.findall(text))
    if len(chars)<max(4,len(text)*.74):return None
    if role=='MOSS' and (len(chars)<8 or re.match(r'^(?:抱歉|很抱歉|对不起|不客气|没关系|不用谢|感谢您|感谢你|当然可以|好的[，,]|我是|我很乐意|请问您|请问你|您好|你好|是的[，,])',text)):
        return None
    return text,chars

def build(paths,temp,output):
    counts=Counter()
    seen=set()
    actual={}
    with ExitStack() as stack:
        streams={(role,split):stack.enter_context((temp/name).open('w',encoding='utf8'))
                 for role,split,name in files()}
        for item in dialogues(paths):
            counts['dialogues']+=1
            turns=TURN.findall(item['plain_text'])
            if not turns or len(turns)!=2*item['num_turns'] or turns[0][0]!='Human':
                counts['malformed']+=1
                continue
            # All turns from one conversation stay together. Reused initial
            # prompts are also grouped, even when the reply text differs.
            seed=''.join(HAN.findall(unicodedata.normalize('NFKC',turns[0][1])))
            if len(seed)<4:
                counts['short_seed']+=1
                continue
            group=int.from_bytes(sha256(('moss-human-1/'+seed).encode()).digest()[:8],'big')%50
            split='dev' if group==48 else 'test' if group==49 else 'train'
            for i,(role,turn) in enumerate(turns):
                pair=cleaned(turn,role)
                if not pair:
                    counts['excluded_'+role]+=1
                    continue
                line,chars=pair
                digest=sha256(chars.encode()).digest()[:16]
                if digest in seen:
                    counts['duplicate_'+role]+=1
                    continue
                seen.add(digest)
                # If a reply appeared before a later identical user turn,
                # exclude that later duplicate. Never write any MOSS reply.
                if role!='Human':
                    continue
                key=ROLES[role]
                streams[key,split].write(line+'\n')
                counts[key+'_'+split+'_lines']+=1
                counts[key+'_'+split+'_han']+=len(chars)
                counts[split+('_followup' if i else '_initial')]+=1
    for _,_,name in files():
        with (temp/name).open('rb') as f:
            actual[name]=sha256(f.read()).hexdigest()
        (temp/name).replace(output/name)
    report=dict(revision=REV,source=URL,blocks=CHUNKS,counts=counts,checksums=actual)
    (output/'summary.json').write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    print(json.dumps(report,sort_keys=True))

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    src=ap.add_mutually_exclusive_group(required=True)
    src.add_argument('--input',nargs='+',type=Path,help='Full local zh_helpfulness.json, or required ranges in order')
    src.add_argument('--fetch',action='store_true',help='Explicit developer-only download of the pinned public input')
    ap.add_argument('--output',type=Path,default=OUT)
    args=ap.parse_args()
    args.output.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=args.output) as folder:
        temp=Path(folder)
        if args.fetch:
            args.input=[temp/'zh_helpfulness.json']
            obtain(args.input[0])
        build(args.input,temp,args.output)
if __name__=='__main__':main()
