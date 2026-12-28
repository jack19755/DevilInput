#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Construct word-disambiguation examples from the training partition alone."""
from collections import Counter, defaultdict
from pathlib import Path
from hashlib import sha256
import random
import re
import json

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/discourse'
LESSONS=ROOT/'corpus/local/discourse_train.tsv'
EXTRA={
 '美食':'餐馆 菜谱 风味 味道 吃饭 火锅 小吃 美味 食材',
 '没事':'抱歉 对不起 放心 担心 道歉 不好意思 打扰 谅解',
 '编程':'算法 代码 工程师 脚本 函数 语言 程序员 软件 开发',
 '变成':'变化 逐渐 开始 原来 后来 改变 完全 结果 最后',
 '纪录':'打破 冠军 比赛 奥运会 第一名 运动员 百米 突破 夺冠',
 '记录':'日志 备忘 笔记 保存 查询 信息 统计 轨迹 清单',
 '右键':'鼠标 菜单 单击 点击 桌面 文件夹 图标 快捷',
 '邮件':'收件 附件 工作邮箱 公司邮箱 发件 回复 通知 电子信箱',
 '油耗':'加油 汽车 公里 里程 驾驶 车主 汽油 发动机 百公里',
 '友好':'礼貌 态度 相处 热情 和善 邻居 合作 友谊 亲切',
}

def read_lessons():
    groups=defaultdict(dict)
    vocab=dict(json.loads((ROOT/'syllables.json').read_bytes()))
    for w,py,cues in json.loads((ROOT/'noisy.json').read_bytes())['terms']:
        if cues:groups[py][w]=cues
    lessons=defaultdict(list)
    for line in LESSONS.read_text().splitlines():
        if not line or line.startswith('#'):continue
        w,py,history=line.split('\t')
        assert len(w)==len(py.split()) and all(c in vocab[x] for c,x in zip(w,py.split())),w
        history=history.strip('。')
        assert 0<len(history.replace('。',''))<=32 and w not in history
        lessons[w].append(history)
        if w in EXTRA:groups[py][w]=EXTRA[w].split()
    return {py:g for py,g in groups.items() if len(g)>=2},lessons

def tail(s,n=32):
    buf=[]
    for c in reversed(s):
        if n==0:break
        buf.append(c)
        if c!='。':n-=1
    return ''.join(reversed(buf)).strip('。')

def main():
    rng=random.Random(17021)
    groups,lessons=read_lessons()
    words=sorted(w for g in groups.values() for w in g)
    assert len(set(words))==len(words)
    labels={w:i+1 for i,w in enumerate(words)}
    topics=defaultdict(list)
    for py,g in groups.items():
        for word,hints in g.items():
            for cue in set(hints):topics[cue].append(word)
    patterns=re.compile('|'.join(sorted(set(words)|topics.keys(),key=lambda x:(-len(x),x))))
    counts=Counter()
    bank=defaultdict(list)
    def add(w,k,s,cap):
        i=counts[w,k]
        counts[w,k]+=1
        values=bank[w,k]
        if i<cap:values.append(s)
        else:
            pos=rng.randrange(i+1)
            if pos<cap:values[pos]=s
    for row in (OUT/'train.txt').open():
        s=row.strip()
        features=list(patterns.finditer(s))
        if not features and rng.randrange(8)==0:
            add('',0,tail(s),14000)
        for match in features:
            a,b=match.span()
            word=match.group()
            if word in labels:
                # The actual target must be absent. Real earlier clauses and
                # masked contexts have separate reservoirs and sampling rates.
                prev=s[:a].rpartition('。')[0]
                if len(prev)>=4 and word not in prev:
                    add(word,1,tail(prev),650)
                masked=tail(s[:a],16)+'。'+s[b:b+16]
                masked=masked.strip('。')
                if len(masked)>=5 and word not in masked:
                    add(word,2,masked,400)
            cues=topics.get(word)
            if cues and len(s)>6 and len(cues)<=3:
                text=tail(s[:a],14)+'。'+s[b:b+15]
                if len(text)>=6:
                    for w in cues:
                        if w not in text:add(w,3,text.strip('。'),320)
                for w in cues:
                    fragment=s[max(0,a-12):b+13].strip('。')
                    if w not in fragment:add(w,4,fragment,240)
    # Class-balanced prompts, negatives and sparse supervision. No evaluation
    # set is read in this step. Hiding a cue forces the encoder to use its context.
    samples=[]
    def draw(word,src,n):
        if not src:return
        for _ in range(n):
            samples.append((labels.get(word,0),rng.choice(src)))
    for py,group in groups.items():
        for w,hints in group.items():
            draw(w,bank[w,1],min(180,2*len(bank[w,1])))
            draw(w,bank[w,2],min(100,2*len(bank[w,2])))
            draw(w,bank[w,3],105)
            draw(w,bank[w,4],180)
            for _ in range(150):
                pieces=rng.sample(hints,min(len(hints),rng.randint(1,4)))
                samples.append((labels[w],'。'.join(pieces)))
            for line in lessons[w]:
                for part in [line]+line.split('。'):
                    if len(part)<3:continue
                    samples.extend([(labels[w],part)]*10)
                    for _ in range(6):
                        noise=tail(rng.choice(bank['',0]),8)
                        samples.append((labels[w],tail(noise+'。'+part)))
    samples.extend((0,x) for x in bank['',0])
    with (OUT/'labels.txt').open('w') as f:
        for w in words:print(w,file=f)
    with (OUT/'fit.tsv').open('w') as f:
        for index,context in samples:print(index,context,sep='\t',file=f)
    meta={'groups':{py:list(g) for py,g in groups.items()},'words':['']+words,
          'rows':len(samples),'lessons':sum(map(len,lessons.values())),
          'lesson_sha256':sha256(LESSONS.read_bytes()).hexdigest(),
          'rows_sha256':sha256((OUT/'fit.tsv').read_bytes()).hexdigest(),
          'retained_real_contexts':sum(len(bank[w,1]) for w in words)}
    (OUT/'labels.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2)+'\n')
    print(len(groups),len(words),len(samples),meta['retained_real_contexts'])
if __name__=='__main__':main()
