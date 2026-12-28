// SPDX-License-Identifier: GPL-3.0-or-later
// Included inside Model. The static index contains only compiled vocabulary;
// inferred readings and clause scores live for one call.
struct PhraseTerm {
    wstring word;
    Tokens py;
    Labels cues;
};
static const vector<PhraseTerm>& phraseTerms(){
    static const vector<PhraseTerm> items={
#include "phrase.inc"
    };
    return items;
}
struct PhraseIndex {
    map<Tokens,const PhraseTerm*> exact;
    map<T,vector<const PhraseTerm*>> starts;
    set<Tokens> cueReadings;
    map<string_view,vector<size_t>> topicsByFirst;
};
static const PhraseIndex& phraseIndex(){
    static const PhraseIndex index=[]{
        PhraseIndex data;
        for(const auto& term:phraseTerms()){
            if(!term.cues.empty()){
                data.cueReadings.insert(term.py);
                continue;
            }
            data.exact[term.py]=&term;
            if(term.py.size()>=3)data.starts[term.py.front()].push_back(&term);
        }
        for(auto& entry:data.starts){
            auto& rows=entry.second;
            stable_sort(rows.begin(),rows.end(),[](auto a,auto b){return a->py.size()>b->py.size();});
        }
        for(size_t i=0;i<std::size(topics);++i)data.topicsByFirst[*topics[i].sounds.begin()].push_back(i);
        for(auto& entry:data.topicsByFirst){
            auto& rows=entry.second;
            stable_sort(rows.begin(),rows.end(),[](auto a,auto b){return topics[a].sounds.size()>topics[b].sounds.size();});
        }
        return data;
    }();
    return index;
}
static bool isTerm(const Tokens& py){
    return phraseIndex().exact.count(py)!=0;
}
using PhraseList=initializer_list<wstring_view>;
static bool phraseStarts(wstring_view s,PhraseList words){
    return any_of(words.begin(),words.end(),[s](auto w){return s.substr(0,w.size())==w;});
}
static bool phraseEnds(wstring_view s,PhraseList words){
    return any_of(words.begin(),words.end(),[s](auto w){
        return s.size()>=w.size()&&s.substr(s.size()-w.size())==w;
    });
}
static bool phraseIn(wstring_view s,PhraseList words){
    return find(words.begin(),words.end(),s)!=words.end();
}

bool compatiblePhrase(wstring_view before,wstring_view segment,wstring_view after,wstring_view word)const{
    if(word==L"本地部署"&&segment==L"本地不熟"&&
       phraseEnds(before,{L"对",L"在",L"我",L"他",L"她",L"你",L"我们",L"自己",L"这里"}))return false;
    if(word==L"分布式"&&phraseStarts(after,{L"意图",L"十分",L"分均",L"分广",L"分散",
          L"什么",L"怎样",L"如何",L"均匀",L"否",L"指",L"多",L"不",L"哪"}))return false;
    if(!after.empty()&&segment.back()!=word.back()&&!phraseStarts(after,{L"怎么用",L"怎么安装"})){
        // A legitimate word can start on the last syllable, e.g. 输入发票.
        for(size_t n=1;n<=3&&n<=after.size();++n)
            if(stats->weight(wstring(1,segment.back())+wstring(after.substr(0,n)))>=8)return false;
    }
    return true;
}
wstring technical(const Tokens& py,const wstring& old,const wstring& left,const Labels& seeds)const{
    if(old.size()!=py.size())return old;
    const auto& index=phraseIndex();
    auto exact=index.exact.find(py);
    if(exact!=index.exact.end()){
        const auto& word=exact->second->word;
        return compatiblePhrase(left,old,{},word)?word:old;
    }
    wstring text=old;
    for(size_t i=0;i<py.size();++i){
        auto list=index.starts.find(py[i]);
        if(list==index.starts.end())continue;
        for(auto item:list->second){
            size_t n=item->py.size(),end=i+n;
            if(end>py.size()||!equal(item->py.begin(),item->py.end(),py.begin()+i))continue;
            const auto& word=item->word;
            if(word==L"微服务"&&end<text.size()&&text[end]==L'员')continue;
            if(text.compare(i,n,word)){
                // Embedded terms must already occur in an aligned seed.
                if(none_of(seeds.begin(),seeds.end(),[&](const auto& s){
                    return s.size()==py.size()&&!s.compare(i,n,word);
                }))continue;
                if(!compatiblePhrase(left+text.substr(0,i),wstring_view(text).substr(i,n),
                                     wstring_view(text).substr(end),word))continue;
                text.replace(i,n,word);
            }
            i=end-1;
            break;
        }
    }
    return text;
}

// Local topic cues never cross a clause boundary. A cue useful next to the
// word (e.g. 重大) can be too broad to serve as a topic in an earlier clause.
static bool phraseCue(const TopicWord& item,wstring_view before,wstring_view after,bool past){
    auto hit=[&](wstring_view cue){
        if(past&&phraseIn(cue,{L"重大",L"具体",L"未来",L"还有",L"直接",L"已有",L"可能",L"最终",
                 L"一定",L"请你",L"形成",L"取得",L"逐渐",L"改变"}))return false;
        return before.find(cue)!=wstring_view::npos||after.find(cue)!=wstring_view::npos;
    };
    if(any_of(item.cues.begin(),item.cues.end(),hit))return true;
    if(item.word==L"视力")return hit(L"孩子")||hit(L"学生")||hit(L"验光");
    if(item.word==L"不熟")return hit(L"对本地")||hit(L"对当地")||hit(L"人生地");
    return false;
}
bool phraseMatch(const TopicGroup& group,const Tokens& py,size_t pos,wstring_view original)const{
    return group.sounds.size()==original.size()&&pos+original.size()<=py.size()&&
        equal(group.sounds.begin(),group.sounds.end(),py.begin()+pos,
              [&](string_view s,T id){return s==r.sounds[id];})&&
        any_of(group.members.begin(),group.members.end(),
               [&](const auto& member){return member.word==original;});
}
wstring contextual(const Tokens& py,wstring text,const wstring& left)const{
    if(text.size()!=py.size())return text;
    const auto& index=phraseIndex().topicsByFirst;
    for(size_t i=0;i+1<py.size();++i){
        auto at=index.find(r.sounds[py[i]]);
        if(at==index.end())continue;
        for(auto idx:at->second){
            const auto* g=&topics[idx];
            if(!phraseMatch(*g,py,i,wstring_view(text).substr(i,2)))continue;
            auto before=left+text.substr(0,i);
            if(before.size()>8)before.erase(0,before.size()-8);
            auto after=wstring_view(text).substr(i+2,4);
            wstring_view choice;
            for(const auto& item:g->members)if(phraseCue(item,before,after,false)){
                if(!choice.empty()){choice={};break;}
                choice=item.word;
            }
            if(!choice.empty())text.replace(i,2,choice);
            break;
        }
    }
    return text;
}

wstring shortPhrase(const Tokens& py,const wstring& old,const wstring& left,const Labels& seeds){
    string spelling=r.code(py,true);
    if(left.empty()){
        static constexpr pair<string_view,wstring_view> replies[]={
            {"shou dao",L"收到"},{"mei shi",L"没事"},{"mei shi de",L"没事的"},
            {"xiang yi xia",L"想一下"},{"zao shui ba",L"早睡吧"},{"zai hui",L"再会"},
            {"zai shuo",L"再说"},{"qu na",L"去哪"},{"wan an",L"晚安"}
        };
        for(const auto& row:replies)if(spelling==row.first)return wstring(row.second);
    }
    auto hao=old.find(L'号');
    if(hao!=wstring::npos){
        auto stem=left+old.substr(0,hao);
        if(phraseEnds(stem,{L"手机",L"电话",L"微信",L"车牌",L"证件",L"身份证",L"订单",L"座位",
              L"车次",L"门牌",L"房间",L"编",L"账",L"帐",L"序",L"工",L"学",L"卡",L"符",
              L"病历",L"挂",L"取",L"牌",L"房",L"的"})||
           (!stem.empty()&&wstring_view(L"零〇一二两三四五六七八九十百千万亿").find(stem.back())!=wstring_view::npos))
            return old;
    }
    const auto group=stats->terms(r.code(py),spelling,left,{});
    auto current=find_if(group.begin(),group.end(),[&](const auto& term){return term.text==old;});
    if(current!=group.end()&&(current->role||current->signal>=.85))return old;
    const int prior=stats->weight(old);
    if(left.empty()&&current==group.end()&&prior<8){
        const wstring* only=nullptr;
        for(const auto& item:group)if(item.count>=3&&stats->weight(item.text)>=prior+6){
            if(only){only=nullptr;break;}
            only=&item.text;
        }
        if(only)return *only;
    }
    auto paths=searchNN(py,left,seeds);
    if(paths.size()<2||paths.front().text==old)return old;
    const auto& word=paths.front().text;
    double confidence=paths.front().value,lead=confidence-paths[1].value;
    auto previous=find_if(paths.rbegin(),paths.rend(),[&](const auto& p){return p.text==old;});
    if(previous==paths.rend()||confidence< -1.5)return old;
    double advantage=confidence-previous->value;
    // For two equally common homophones preserve the desktop dictionary
    // tie-break only when both independent language scores also agree.
    if(left.empty()&&py.size()==2&&prior==15&&stats->weight(word)==prior&&
       lead>0&&advantage<1.&&stats->sentence(word,left)>stats->sentence(old,left)){
        auto entries=r.words(r.code(py),false,2);
        if(entries.size()==2&&entries[0].score==entries[1].score&&
           r.text(entries[0].tokens)==word&&r.text(entries[1].tokens)==old)return word;
    }
    if(advantage<1.)return old;
    auto candidate=find_if(group.begin(),group.end(),[&](const auto& term){return term.text==word;});
    unsigned oldCount=current==group.end()?0:current->count;
    unsigned newCount=candidate==group.end()?0:candidate->count;
    if(prior>=7&&stats->weight(word)+4<prior&&newCount<4)return old;
    double gain=stats->sentence(word,left)-stats->sentence(old,left);
    if(newCount>=max(4u,2*oldCount)&&lead>=.15&&gain>=-.25)return word;
    if(oldCount||old[0]==old[1])return old;
    if(confidence>=-.7&&lead>=1.5&&wstring_view(L"吗呢吧啊呀啦嘛呗哦哇哈").find(word.back())!=wstring_view::npos)
        return word;
    if(left.empty()&&!prior&&lead>=1.4&&confidence>=-.8&&advantage>=1.5)return word;
    if(gain>=3.&&lead>=1.&&confidence>=-.8)return word;
    return old;
}

// The prefix is only borrowed evidence. Every edit below preserves both
// the syllable count and the length of the pending composition.
wstring dialogue(const Tokens& py,wstring text,const wstring& left)const{
    if(text.size()!=py.size())return text;
    for(size_t i=0;i<py.size();++i){
        if(text[i]!=L'在'||r.sounds[py[i]]!="zai")continue;
        auto before=left+text.substr(0,i);
        auto after=wstring_view(text).substr(i+1);
        if(phraseEnds(before,{L"正",L"现",L"所",L"存",L"还",L"一直",L"仍",L"就",L"都",L"总",L"常",L"刚才",L"好像"})||
           phraseStarts(after,{L"多大",L"多久",L"多少",L"多伦多",L"多家",L"多个",L"多发区",L"多发地"}))continue;
        bool repeat=phraseStarts(after,{L"多找",L"多看",L"多加",L"多买",L"多说",L"多写",L"多试",L"多给",
             L"多发",L"多等",L"多拍",L"多问",L"多做",L"多拿",L"多想",L"多搜",L"少放",L"少加",L"多放",
             L"多跑",L"多读",L"多练",L"多学",L"多喝",L"快一点",L"慢一点",L"大一点",L"小一点",L"便宜点",L"短一点"});
        if(!repeat&&phraseEnds(before,{L"你",L"他",L"她",L"我"})&&phraseEnds(after,{L"吗",L"呢"}))continue;
        bool request=phraseStarts(after,{L"帮我看看",L"帮我查",L"帮我找",L"帮我确认",L"帮我检查",
                                         L"给我一次",L"给我一点",L"给我几",L"给我半",L"给我两"});
        bool measured=false;
        for(wstring_view verb:{L"检查",L"确认",L"核对",L"试",L"说",L"看",L"查",L"帮",L"问",
                       L"发",L"买",L"来",L"找",L"拍",L"写",L"想",L"读",L"听",L"走",L"改",L"等",L"算"}){
            if(after.substr(0,verb.size())!=verb)continue;
            auto tail=after.substr(verb.size());
            measured=phraseStarts(tail,{L"一次",L"一遍",L"一下",L"几次",L"几个",L"两次",L"两遍",L"一点",
                             L"一会",L"一份",L"一个",L"一张",L"一条",L"一些"})||
                    (verb.size()==1&&tail.substr(0,1)==verb);
            if(phraseStarts(tail,{L"一个",L"一份",L"一张",L"一条",L"一些",L"几个"})&&
               !phraseEnds(before,{L"请",L"可以",L"可不可以",L"麻烦",L"能不能",L"还想",L"帮我",L"能",L"要不",L"咱们"}))
                measured=false;
            if(tail.substr(0,2)==L"一边"&&phraseIn(verb,{L"检查",L"确认",L"核对",L"说",L"来",L"读",L"听",L"试"})){
                text[i+verb.size()+2]=L'遍';
                measured=true;
            }
            break;
        }
        bool sequential=phraseEnds(before,{L"以后",L"之后",L"好了",L"完成后",L"结束后",L"明天",L"下次",L"然后"})||
            before.find(L'先',before.size()>7?before.size()-7:0)!=wstring::npos;
        if(repeat||measured||(sequential&&phraseStarts(after,{L"继续",L"升级",L"决定",L"处理",L"告诉",L"走",
                   L"聊",L"定",L"说",L"试",L"发",L"看",L"联系"}))){
            text[i]=L'再';
        }else if(after.size()>=2){
            double odds=stats->odds(before,after);
            if(odds>=.8||(request&&odds>=-1.3))text[i]=L'再';
        }
    }

    for(size_t i=0;i+1<py.size();++i){
        if(r.sounds[py[i]]!="yong"||r.sounds[py[i+1]]!="yu"||
           !phraseIn(wstring_view(text).substr(i,2),{L"用于",L"用语",L"用雨",L"用鱼"}))continue;
        auto after=wstring_view(text).substr(i+2);
        if(!after.empty()&&!phraseStarts(after,{L"的",L"是",L"有点",L"不太",L"和",L"都",L"很",L"要",
              L"列表",L"词库",L"大全",L"样本",L"规范",L"怎么",L"有哪些",L"换成",L"是否",L"太",L"比较"}))continue;
        auto before=left+text.substr(0,i);
        bool noun=phraseEnds(before,{L"日常",L"常见",L"网络",L"专业",L"客服",L"礼貌",L"文明",L"书面",L"口头",
              L"生活",L"商务",L"工作",L"行业",L"服务",L"旅游",L"规范",L"常",L"英语",L"中文",L"汉语",
              L"聊天",L"交流",L"办公",L"社交",L"学术",L"法律",L"正式",L"口语"})&&
              !phraseEnds(before,{L"经常",L"通常",L"时常",L"平常",L"正常"});
        if(noun||phraseEnds(before,{L"里的",L"中的",L"他的",L"你的",L"这里的",L"这类",L"这种",L"几句"})){
            text.replace(i,2,L"用语");
        }else if(i>=2){
            static constexpr pair<string_view,wstring_view> names[]={
                {"ke fu",L"客服"},{"lv you",L"旅游"},{"li mao",L"礼貌"},{"kou tou",L"口头"},
                {"ri chang",L"日常"},{"zhuan ye",L"专业"},{"wang luo",L"网络"}
            };
            auto modifier=r.sounds[py[i-2]]+" "+r.sounds[py[i-1]];
            for(const auto& row:names)if(row.first==modifier){
                text.replace(i-2,2,row.second);
                text.replace(i,2,L"用语");
                break;
            }
        }
    }

    for(size_t i=0;i<py.size();++i){
        const auto& sound=r.sounds[py[i]];
        if(sound=="da"&&i+1<py.size()&&r.sounds[py[i+1]]=="cuo"&&
           phraseIn(wstring_view(text).substr(i,2),{L"大错",L"打错",L"搭错"})){
            auto before=left+text.substr(0,i);
            if(phraseEnds(before,{L"犯",L"犯了",L"犯下",L"铸成",L"酿成",L"犯下了",L"铸成了"}))continue;
            auto rest=wstring_view(text).substr(i+2);
            bool typing=i+2<py.size()&&r.sounds[py[i+2]]=="zi"&&
                !phraseStarts(rest,{L"自己",L"自然",L"自动",L"自行"});
            if(typing||phraseStarts(rest,{L"号码",L"电话",L"拼音",L"名字",L"地址",L"密码",L"了一个字"})||
               (rest==L"了"&&phraseEnds(before,{L"我",L"你",L"他",L"她",L"是不是",L"刚才",L"又",L"好像"}))){
                text.replace(i,2,L"打错");
                if(typing)text[i+2]=L'字';
            }
        }else if(sound=="zi"&&(text[i]==L'子'||text[i]==L'自')&&
                 phraseEnds(left+text.substr(0,i),{L"打错",L"写错",L"输错",L"敲错",L"拼错",L"错别"})&&
                 !phraseStarts(wstring_view(text).substr(i),{L"自己",L"自动",L"自然",L"自行"})){
            text[i]=L'字';
        }
    }
    return text;
}
wstring refine(const string& raw,const string& spelling,const wstring& left,const Labels& seeds){
    if(seeds.empty()||seeds.front().size()<2||seeds.front().size()>32||!stats)return {};
    const auto& old=seeds.front();
    auto py=align(raw,spelling,old,2);
    if(py.empty())return {};
    auto word=technical(py,old,left,seeds);
    if(word==old&&old.size()<=4&&!isTerm(py))word=shortPhrase(py,old,left,seeds);
    word=contextual(py,move(word),left);
    word=dialogue(py,move(word),left);
    return word!=old&&!encode(word,py).empty()?word:wstring();
}

vector<float> earlierScores(const Labels& earlier){
    size_t n=0;
    for(const auto& clause:earlier){
        n+=clause.size();
        if(n>32||any_of(clause.begin(),clause.end(),[](wchar_t ch){
            return (ch<0x4e00||ch>0x9fff)&&ch!=L'。';
        }))return {};
    }
    if(n<3||earlier.size()>n)return {};
    wstring joined;
    joined.reserve(n+earlier.size()-1);
    for(size_t i=0;i<earlier.size();++i){
        if(i)joined+=L'。';
        joined+=earlier[i];
    }
    return r.predictDiscourse(joined);
}
bool phraseCompound(wstring_view before,wstring_view old,wstring_view after)const{
    if(old.size()>=4)return false;
    size_t extra=4-old.size();
    for(size_t a=0;a<=min(before.size(),extra);++a){
        for(size_t b=0;b<=min(after.size(),extra-a);++b){
            if(!a&&!b)continue;
            wstring piece(before.substr(before.size()-a));
            piece+=old;
            piece+=after.substr(0,b);
            if(stats->weight(piece)>=9)return true;
        }
    }
    return false;
}
wstring across(const string& raw,const string& spelling,const wstring& left,
               const Labels& seeds,const Labels& earlier,bool useDiscourse){
    if(seeds.empty()||earlier.empty()||!stats)return {};
    const auto& text=seeds.front();
    auto py=align(raw,spelling,text,2);
    if(py.empty())return {};
    const auto& index=phraseIndex();
    if(left.empty()&&py.size()<=4&&!index.cueReadings.count(py)){
        // A previously confirmed reading can recur, but a prefix match
        // must never consume the rest of the current spelling.
        vector<const wstring*> alternatives;
        for(const auto& s:seeds)if(s.size()==py.size()&&stats->weight(s)>=9&&!encode(s,py).empty())
            alternatives.push_back(&s);
        for(auto c=earlier.rbegin();c!=earlier.rend();++c){
            size_t hits=0;
            const wstring* choice=nullptr;
            for(auto s:alternatives)if(c->find(*s)!=wstring::npos){++hits;choice=s;}
            if(hits==1&&*choice!=text)return *choice;
            if(hits)break;
        }
    }
    wstring result=text;
    optional<vector<float>> scores;
    for(size_t start=0;start+1<py.size();++start){
        auto at=index.topicsByFirst.find(r.sounds[py[start]]);
        if(at==index.topicsByFirst.end())continue;
        for(auto idx:at->second){
            const auto* g=&topics[idx];
            size_t width=g->sounds.size();
            auto old=wstring_view(text).substr(start,width);
            if(!phraseMatch(*g,py,start,old))continue;
            // A network-only label has no hand-written hints. In that
            // case the local opt-out also disables matching by name.
            bool lexical=any_of(g->members.begin(),g->members.end(),[](const auto& item){
                return item.cues.size()!=0;
            });
            if(!lexical&&!useDiscourse)continue;
            auto before=left+text.substr(0,start);
            auto after=wstring_view(text).substr(start+width);
            if(any_of(g->members.begin(),g->members.end(),[&](const auto& item){
                return phraseCue(item,before,after,false);
            })||phraseCompound(before,old,after))break;
            wstring_view replacement;
            bool matched=false;
            if(lexical)for(auto c=earlier.rbegin();c!=earlier.rend();++c){
                for(const auto& item:g->members){
                    if(c->find(item.word)==wstring::npos&&!phraseCue(item,*c,{},true))continue;
                    if(matched){replacement={};break;}
                    matched=true;
                    replacement=item.word;
                }
                // A tie in the newest relevant clause blocks older evidence.
                if(matched)break;
            }
            if(!matched&&useDiscourse){
                if(old==L"时间"){
                    auto end=before.size()>8?before.size()-8:0;
                    bool protectedTime=false;
                    for(auto cue:{L"规划",L"安排",L"预留",L"抽出",L"节省",L"空闲",L"耗时",L"时长"})
                        protectedTime|=before.find(cue,end)!=wstring::npos;
                    if(protectedTime)break;
                }
                if(!scores)scores=earlierScores(earlier);
                replacement=r.predictedWord(*g,*scores);
            }
            if(!replacement.empty()&&replacement!=old&&
               stats->boundary(before,old,after)-stats->boundary(before,replacement,after)<1.)
                result.replace(start,width,replacement);
            break;
        }
    }
    return result!=text&&!encode(result,py).empty()?result:wstring();
}
