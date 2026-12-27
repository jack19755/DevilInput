#!/usr/bin/python3
"""Offline extraction of synthetic Chinese prompts. Raw responses never exported."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tarfile
import tempfile
import unicodedata
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, build_opener

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'build/expand/assistant17'
COIG='BAAI/COIG/resolve/9f25758ec94f82762fb9c09a5c60e908cfb83632/'
SOURCES={
    'rounds':(COIG+'counterfactural_correction_multi_round_chat.tar.gz',154211474,'f70e41f68675a2bd8764039f3f00c99e7ff026cb3c1e9d75ce1ce95af60be690'),
    'translated':(COIG+'translated_instructions.jsonl',56888574,'3c013e188bdb2233d1f4fb7913f9476b18d34346bf1cae0d352945b9d1c6b28b'),
}
HOSTS={'huggingface.co','cas-bridge.xethub.hf.co','cdn-lfs.hf.co','cdn-lfs-us-1.hf.co','us.aws.cdn.hf.co','eu.aws.cdn.hf.co'}
HAN=re.compile('[一-鿿]')
DROP=re.compile(
    r'@|://|www\.|[{}\[\]<>=|\\^*_#~$]|[0-9]{3}|[a-zA-Z]{6}|[〇零一二两三四五六七八九幺]{5}|'
    r'我叫|姓名|家庭住址|身份证|手机号|电话号码|家住|联系我|账号|银行卡|信用卡|地址|邮箱|邮编|微信号|密码|帐户|'
    r'生于|出生|简介|履历|毕业于|住在|学号|工号|我的名字|个人信息|隐私|色情|自杀|赌博|毒品|炸弹|炸药|黑客|'
    r'枪支|杀人|强奸|走私|恐怖主义|诈骗|病毒|虐待|恶意软件|新冠|患者|肿瘤|癌症|疾病|未成年|裸照|性交|'
    r'(?i:claude|openai|chatgpt)|([一-鿿])\1\1|[①②③④⑤⑥]|单选题|正确答案是|难道不是吗'
)
def digest(path):
    with path.open('rb') as f:
        h=sha256()
        for chunk in iter(lambda:f.read(1048576),b''):
            h.update(chunk)
    return h.hexdigest()

class Redirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        url=urlparse(newurl)
        if url.scheme!='https' or url.hostname not in HOSTS:
            raise ValueError('Unexpected redirect')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def source(name,folder,fetch):
    ref,size,checksum=SOURCES[name]
    path=folder/ref.split('/')[-1]
    if fetch:
        with build_opener(Redirect).open('https://huggingface.co/datasets/'+ref,timeout=180) as r,path.open('wb') as f:
            while chunk:=r.read(1048576):
                if f.tell()+len(chunk)>size:raise ValueError('Unexpected size')
                f.write(chunk)
    if path.stat().st_size!=size or digest(path)!=checksum:raise ValueError('Bad archive: '+path.name)
    return path

def groups(tag,path):
    if tag=='rounds':
        with tarfile.open(path,'r|gz') as archive:
            for member in archive:
                if not member.isfile() or member.size>2000000 or not member.name.endswith('.json'):continue
                with archive.extractfile(member) as f:
                    row=json.load(f)
                prompts=[]
                for k,v in row.items():
                    if not k.startswith('round_') or not isinstance(v,dict):continue
                    try:
                        q=json.loads(v['response'])['Q']
                    except (KeyError,TypeError,ValueError):continue
                    if isinstance(q,str):prompts.append(q)
                yield str(row['entity']),prompts
        return
    with path.open(encoding='utf-8') as f:
        if tag=='translated':
            for line in f:
                q=json.loads(line).get('trans_instruction')
                if isinstance(q,str):yield q,[q]

def normalize(s):
    return unicodedata.normalize('NFKC',s).strip()
def key(s):
    return ''.join(HAN.findall(s))
def split(group):
    slot=int.from_bytes(sha256(('ime17/'+key(normalize(group))).encode()).digest()[:4],'big')%1000
    return 'test' if slot<15 else 'dev' if slot<30 else 'train'

def prepare(folder,out,fetch):
    out.mkdir(exist_ok=True,parents=True)
    seen=set()
    heads=Counter()
    tails=Counter()
    items={'test':[],'dev':[],'train':[]}
    meta={'sources':{},'outputs':{}}
    for tag in SOURCES:
        path=source(tag,folder,fetch)
        counts=Counter()
        for group,turns in groups(tag,path):
            counts['groups']+=1
            part=split(group)
            for turn in turns:
                counts['prompts']+=1
                line=normalize(turn)
                if not 5<=len(line)<=165 or DROP.search(line) or '\n' in line:continue
                text=key(line)
                n=len(text)
                if not 5<=n<=112 or n<.72*len(line) or text in seen:continue
                if heads[text[:7]]>=350 or tails[text[-7:]]>=200:continue
                seen.add(text)
                heads[text[:7]]+=1
                tails[text[-7:]]+=1
                items[part].append(line)
                counts[part+'_rows']+=1
                counts[part+'_han']+=n
        meta['sources'][tag]={'file':SOURCES[tag][0],'sha256':SOURCES[tag][2],'counts':dict(counts)}
        print(tag,dict(counts),flush=True)
    for part,lines in items.items():
        name='prompt.txt' if part=='train' else 'prompt.'+part+'.txt'
        with tempfile.NamedTemporaryFile(dir=out,mode='w',encoding='utf8',delete=False) as f:
            f.writelines(s+'\n' for s in lines)
        path=out/name
        os.replace(f.name,path)
        meta['outputs'][name]={'sha256':digest(path),'rows':len(lines),'han':sum(len(key(s)) for s in lines)}
        print(name,meta['outputs'][name],flush=True)
    (out/'prompt.meta.json').write_text(json.dumps(meta,indent=2,ensure_ascii=False)+'\n',encoding='utf8')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    src=p.add_mutually_exclusive_group(required=True)
    src.add_argument('--archives',type=Path)
    src.add_argument('--fetch',action='store_true')
    p.add_argument('--output',type=Path,default=OUT)
    args=p.parse_args()
    if args.fetch:
        with tempfile.TemporaryDirectory() as tmp:
            prepare(Path(tmp),args.output,True)
    else:
        prepare(args.archives,args.output,False)
