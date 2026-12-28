// SPDX-License-Identifier: GPL-3.0-or-later
// Included inside Model. Preparation reads only immutable model data and
// owns its neural beam. No candidate, edit or text is retained after commit.

    static string_view editKind(string_view raw,string_view corrected){
        if(raw.size()>corrected.size())return "extra";
        if(raw.size()<corrected.size())return "omission";
        unsigned changes=0;
        for(size_t i=0;i<raw.size();++i)changes+=raw[i]!=corrected[i];
        return changes==1?"neighbor":"swap";
    }
    static bool repairSuffix(wstring_view value,wstring_view ending){
        return value.size()>=ending.size()&&value.substr(value.size()-ending.size())==ending;
    }
    static bool explicitList(wstring_view next){
        for(wstring_view word:{L"内容",L"事项",L"条款",L"各项"})
            if(next.substr(0,word.size())==word)return true;
        size_t n=0;
        while(n<4&&n<next.size()&&wstring_view(L"几零一二两三四五六七八九十").find(next[n])!=wstring_view::npos)
            ++n;
        return n&&n<next.size()&&wstring_view(L"个项条点份种件类").find(next[n])!=wstring_view::npos;
    }
    static Labels preferences(const string& raw,const wstring& left,const wstring& leader={}){
        string_view code=raw;
        string normalized;
        if(raw.find('\'')!=raw.npos){
            for(char c:raw)if(c!='\'')normalized+=c;
            code=normalized;
        }
        static constexpr wstring_view numerals=L"零〇一二两三四五六七八九十百千万亿";
        static constexpr wstring_view units[]={L"岁",L"分钟",L"小时",L"公里",L"厘米",L"元",L"万元",L"米",
            L"公斤",L"千克",L"个月",L"天",L"人",L"个",L"次",L"级"};
        auto action=[](wstring_view text){
            for(auto verb:{L"整理",L"梳理",L"检查",L"确认",L"处理",L"了解",L"看",L"看下",L"等",L"稍等",L"尝试",
                           L"想",L"问",L"说",L"找",L"试",L"改",L"查",L"调整",L"分析",L"解释",L"准备",L"核对",
                           L"测试",L"优化",L"帮忙",L"研究",L"总结",L"讨论",L"联系",L"更新",L"分享",L"修改",
                           L"考虑",L"咨询",L"说说",L"帮我"})
                if(repairSuffix(text,verb))return true;
            return false;
        };
        if(code=="hao"||code=="haode"||code=="zhengliyixia"||code=="yixia"){
            // An explicit apostrophe must fall on a legal syllable boundary.
            if(!normalized.empty()){
                size_t n=0;
                for(char c:raw){
                    if(c!='\''){++n;continue;}
                    if(n==code.size()||(code=="haode"&&n==3)||(code=="yixia"&&n==2)||
                       (code=="zhengliyixia"&&(n==5||n==7||n==9)))continue;
                    return {};
                }
            }
            if(code=="hao"||code=="haode"){
                bool number=!left.empty()&&numerals.find(left.back())!=numerals.npos;
                for(auto stem:{L"手机",L"电话",L"微信",L"车牌",L"证件",L"身份证",L"订单",L"座位",L"车次",
                              L"门牌",L"房间",L"编",L"账",L"帐",L"序",L"工",L"学",L"卡",L"符",L"病历",L"挂",
                              L"取",L"牌",L"房"})
                    if(repairSuffix(left,stem)){number=true;break;}
                Labels choices=code=="hao"?Labels{L"好",L"号"}:Labels{L"好的",L"号的"};
                if(number)swap(choices[0],choices[1]);
                return choices;
            }
            if(code=="zhengliyixia")return {L"整理一下",L"整理以下"};
            if(left.empty()||action(left))return {L"一下",L"以下"};
            for(auto unit:units)if(repairSuffix(left,unit))return {L"以下",L"一下"};
            for(auto word:{L"包括",L"列出",L"分为",L"根据",L"请阅读",L"具有",L"包含"})
                if(repairSuffix(left,word))return {L"以下",L"一下"};
        }
        if(leader.empty()||code.find("yixia")==code.npos)return {};
        if(code.substr(code.size()-5)=="yixia"&&leader.size()>2&&
           (repairSuffix(leader,L"一下")||repairSuffix(leader,L"以下"))){
            auto before=leader.substr(0,leader.size()-2);
            if(action(before))return {before+L"一下",before+L"以下"};
            for(auto unit:units){
                if(before.size()>unit.size()&&repairSuffix(before,unit)&&
                   numerals.find(before[before.size()-unit.size()-1])!=numerals.npos)
                    return {before+L"以下",before+L"一下"};
            }
        }
        wstring result=leader;
        for(size_t i=0;(i=result.find(L"一下",i))!=result.npos;i+=2)
            if(explicitList(wstring_view(result).substr(i+2)))result[i]=L'以';
        if(result!=leader)return {move(result),leader};
        return {};
    }

    struct SingleFix {
        double score;
        wstring word;
        string spelling,code;
        bool reliable;
    };
    struct MultiFix {
        double score;
        wstring word;
        string spelling;
        bool forced;
    };
    struct RepairPlan {
        bool complete=false;
        vector<SingleFix> single;
        vector<MultiFix> multi;
        // A legal short spelling may still have a familiar near neighbour.
        // Only the first one that is absent from the page can be appended.
        vector<pair<wstring,string>> weak;
    };

    // Match a mixture of complete sounds and single initials. Keep ALL
    // possible input offsets at each boundary; a greedy split loses matches.
    bool mixedReading(string_view raw,const Tokens& py)const{
        if(raw.size()<py.size()||raw.size()>channel::LETTERS)return false;
        array<bool,channel::LETTERS+1> possible{};
        possible[0]=true;
        size_t end=0;
        for(T id:py){
            const auto& sound=r.sounds[id];
            bool matched=false;
            for(size_t i=end+1;i--;){
                if(!possible[i])continue;
                possible[i]=false;
                if(i==raw.size()||raw[i]!=sound.front())continue;
                possible[i+1]=matched=true;
                if(raw.substr(i,sound.size())==sound)possible[i+sound.size()]=true;
            }
            if(!matched)return false;
            end=min(raw.size(),end+sound.size());
        }
        return possible[raw.size()];
    }
    static bool droppedLast(const string& raw,const string& code){
        return code.size()+1==raw.size()&&raw.back()!=raw[raw.size()-2]&&
               raw.compare(0,code.size(),code)==0;
    }
    static bool droppedRepeat(const string& raw,const string& code){
        if(code.size()+1!=raw.size())return false;
        for(size_t j=1;j<raw.size();++j)
            if(raw[j-1]==raw[j]&&raw.compare(0,j,code,0,j)==0&&
               raw.compare(j+1,raw.npos,code,j,code.npos)==0)return true;
        return false;
    }
    void singleRepairs(RepairPlan& plan,const string& raw,const wstring& left,
                       const Options& opts,void* session){
        constexpr int limit=9,width=channel::SYLLABLES;
        float scores[limit]{};
        T ids[limit*width]{};
        const int count=r.spelling->suggest(raw,limit,scores,ids);
        auto tokens=[&](int i){
            auto first=ids+i*width;
            return Tokens(first,find(first,first+width,T(0)));
        };
        auto exact=tokens(0);
        plan.complete=!exact.empty();
        if(count<2)return;
        double base=scores[0],peak=scores[1];
        if(plan.complete&&peak<base+3.5){
            if(exact.size()>3||peak<base-2.)return;
            for(const auto& term:stats->terms(raw,{},left,{}))
                if(term.count>=20||term.role==3)return;
            // The Python spelling map keeps the last split but first insertion order.
            vector<pair<string,string>> nearby;
            for(int i=1;i<count&&scores[i]>=base-2.;++i){
                auto py=tokens(i);
                string code=r.code(py);
                auto it=find_if(nearby.begin(),nearby.end(),[&](const auto& p){return p.first==code;});
                if(it!=nearby.end())it->second=r.code(py,true);
                else nearby.emplace_back(move(code),r.code(py,true));
            }
            static constexpr wstring_view common[]={L"你好",L"好的",L"谢谢",L"再见",L"明天",L"今天",L"知道",
                L"收到",L"可以",L"我们",L"你们",L"什么",L"为什么",L"怎么",L"中国",L"现在",L"已经",L"时间",L"整理",L"输入法"};
            for(auto& [code,spelling]:nearby)
                for(const auto& row:stats->terms(code,spelling,left,{}))
                    if(find(begin(common),end(common),row.text)!=end(common))
                        plan.weak.emplace_back(row.text,spelling);
            return;
        }
        for(int i=1;i<count&&plan.single.size()<3;++i){
            double score=scores[i];
            if(score<peak-5.||(plan.complete&&score<base+1.))break;
            auto py=tokens(i);
            string code=r.code(py);
            if(droppedLast(raw,code))continue;
            string spelling=r.code(py,true);
            wstring word;
            auto pref=preferences(code,left);
            if(!pref.empty())word=move(pref[0]);
            else{
                auto terms=stats->terms(code,spelling,left,{});
                auto winner=max_element(terms.begin(),terms.end(),[](const auto& a,const auto& b){
                    return a.score<b.score;
                });
                if(winner!=terms.end())word=move(winner->text);
            }
            bool reliable=false;
            if(opts.neural&&opts.context&&r.pair&&(word.empty()||py.size()>=5)){
                auto paths=searchNN(py,left,{},session,1);
                if(!paths.empty()){
                    double value=paths[0].value;
                    if(value<-max(5.,py.size()*.9)&&word.empty())continue;
                    word=move(paths[0].text);
                    bool swap=editKind(raw,code)=="swap";
                    reliable=py.size()>=5&&(code.size()>=raw.size()||droppedRepeat(raw,code))
                             &&value>=-(swap?.4:.2)*py.size();
                    score+=.45*value;
                }
            }
            if(word.empty())continue;
            if(opts.context&&!opts.editHint.empty()&&editKind(raw,code)==opts.editHint)score+=.85;
            plan.single.push_back({score,move(word),move(spelling),move(code),reliable});
        }
        sort(plan.single.begin(),plan.single.end(),[](const auto& a,const auto& b){
            return tie(a.score,a.word,a.spelling,a.code)>tie(b.score,b.word,b.spelling,b.code);
        });
    }

    void multipleRepairs(RepairPlan& plan,const string& raw,const wstring& left,void* session){
        // Keep native return order for seeds, independent of the ranking
        // of the readings. A tie on a score uses the full phrase, then the
        // syllables (the inventory is lexicographically ordered).
        auto context=previous(left);
        T ids[32*32]{};
        float values[32*6]{};
        int count=noisy_search(r.noisy.get(),r.spelling.get(),raw.c_str(),context.data()+2,ids,values);
        if(count<=0||count>32)return;
        struct Reading {
            Tokens py;
            string code;
            Labels labels;
            vector<double> scores;
            pair<double,wstring> best;
        };
        vector<Reading> groups;
        groups.reserve(count);
        for(int i=0;i<count;++i){
            const auto* x=values+6*i;
            if(!all_of(x,x+6,[](float v){return isfinite(v);}))continue;
            auto begin=ids+32*i;
            Tokens seq(begin,find(begin,begin+32,T(0)));
            auto py=r.reading(seq);
            auto g=find_if(groups.begin(),groups.end(),[&](const auto& obj){return obj.py==py;});
            if(g==groups.end()){
                auto code=r.code(py);
                if(droppedLast(raw,code))continue;
                groups.push_back({move(py),move(code),{},{},{}});
                g=groups.end()-1;
            }
            double score=.65*x[0]+(x[5]>=2?.33:.45)*x[2]+.89*x[3];
            auto word=r.text(seq);
            if(g->labels.empty()||score>g->best.first||(score==g->best.first&&word>g->best.second))
                g->best={score,word};
            g->labels.push_back(move(word));
            g->scores.push_back(score);
        }
        if(groups.empty())return;
        sort(groups.begin(),groups.end(),[](const auto& a,const auto& b){
            return a.best!=b.best?a.best>b.best:a.py>b.py;
        });
        // Keep insertion order on equal scores before truncation to eight.
        auto& out=plan.multi;
        out.reserve(count+8);
        auto offer=[&](double score,const wstring& word,const string& spelling,bool forced=false){
            auto it=find_if(out.begin(),out.end(),[&](const auto& old){return old.word==word;});
            if(it==out.end())out.push_back({score,word,spelling,forced});
            else if(score>it->score)*it={score,word,spelling,forced};
        };
        for(size_t k=0;k<groups.size();++k){
            const auto& group=groups[k];
            auto spelling=r.code(group.py,true);
            const auto& [best,word]=group.best;
            for(size_t i=0;i<group.labels.size();++i)offer(group.scores[i],group.labels[i],spelling);
            if(k<3&&group.py.size()>=4){
                auto votes=searchNN(group.py,left,group.labels,session,1);
                if(!votes.empty())offer(best+.8+.44*votes[0].value,votes[0].text,spelling);
            }
            if(any_of(groups.begin(),groups.end(),[&](const auto& g){
                return g.py.size()<=4&&group.code==g.code;
            })){
                for(const auto& t:stats->terms(group.code,spelling,left,{})){
                    double bonus=.48*t.prior+min(4.,.95*t.signal);
                    offer(best+bonus-(t.text==word?0.:1.),t.text,spelling);
                }
            }
            auto pref=preferences(group.code,left,word);
            if(!pref.empty())offer(best+1.8,pref.front(),spelling);
        }
        // A mixed spelling must consume every key as either a full
        // syllable or its initial. Topic-only matches require a reading
        // actually returned by the transducer.
        double peak=groups[0].best.first;
        auto cue=[&](const auto& term){
            return any_of(term.cues.begin(),term.cues.end(),[&](const auto& w){return left.find(w)!=left.npos;});
        };
        for(const auto& term:phraseTerms()){
            if(term.py.size()>=raw.size()||r.sounds[term.py.front()].front()!=raw.front())continue;
            if(!term.cues.empty()&&!cue(term))continue;
            if(mixedReading(raw,term.py)&&raw.size()<r.code(term.py).size())
                offer(peak+5.,term.word,r.code(term.py,true),true);
        }
        if(!left.empty()){
            for(const auto& term:phraseTerms()){
                if(term.cues.empty()||!cue(term))continue;
                if(any_of(groups.begin(),groups.end(),[&](const auto& g){return g.py==term.py;}))
                    offer(peak+4.4,term.word,r.code(term.py,true),true);
            }
        }
        stable_sort(out.begin(),out.end(),[](const auto& a,const auto& b){return a.score>b.score;});
        if(out.size()>8)out.resize(8);
        for(auto& fix:out)fix.score+=.28*(stats->sentence(fix.word,left)+4.6*fix.word.size());
        sort(out.begin(),out.end(),[](const auto& a,const auto& b){
            return tie(a.score,a.word,a.spelling,a.forced)>tie(b.score,b.word,b.spelling,b.forced);
        });
    }

    RepairPlan prepareRepair(const string& raw,const wstring& left,const Options& opts,void* repairBeam){
        RepairPlan plan;
        if(!opts.enhanced||!opts.correction||!stats||raw.size()<4||raw.size()>channel::LETTERS||
           raw.find_first_not_of("abcdefghijklmnopqrstuvwxyz")!=raw.npos)return plan;
        singleRepairs(plan,raw,left,opts,repairBeam);
        if(!plan.complete&&opts.context&&opts.neural&&opts.robust&&r.noisy&&r.pair&&
           raw.find_first_of("aeiouv")!=raw.npos)
            multipleRepairs(plan,raw,left,repairBeam);
        return plan;
    }

    static size_t repairPosition(const Page& page,const wstring& word){
        const auto& rows=page.choices;
        auto it=find_if(rows.begin(),rows.end(),[&](const Choice& c){return !c.segment&&c.text==word;});
        return size_t(it-rows.begin());
    }
    static void repairHint(Choice& row,const string& spelling,bool multi){
        row.hint.assign(spelling.begin(),spelling.end());
        row.multi=multi;
    }
    void applySingle(Page& page,const string& raw,const RepairPlan& plan){
        auto& rows=page.choices;
        for(const auto& [word,spelling]:plan.weak){
            if(repairPosition(page,word)!=rows.size())continue;
            promote(page,raw,word,4);
            repairHint(rows[min<size_t>(4,rows.size()-1)],spelling,false);
            return;
        }
        if(plan.single.empty())return;
        wstring first=rows.empty()?L"":rows[0].text;
        bool incumbent=any_of(plan.single.begin(),plan.single.end(),[&](const auto& f){return f.word==first;});
        const SingleFix* seen=nullptr;
        for(const auto& fix:plan.single){
            if(seen&&seen->word==fix.word)continue;
            size_t pos=page.complete?2+size_t(seen!=nullptr):
                !incumbent&&!seen&&fix.code.compare(0,raw.size(),raw)?0:1+size_t(seen!=nullptr);
            size_t i=repairPosition(page,fix.word);
            // An extra repeated final key belongs to the corrected phrase,
            // even when a selectable native prefix has the same label.
            if(i<rows.size()&&i<=pos&&fix.code.size()+1==raw.size()&&raw.compare(0,fix.code.size(),fix.code)==0){
                rows[i].used=raw.size();
                rows[i].promoted=true;
                repairHint(rows[i],fix.spelling,false);
            }
            if(fix.word!=first&&(i==rows.size()||i>pos)){
                promote(page,raw,fix.word,pos);
                repairHint(rows[min(pos,rows.size()-1)],fix.spelling,false);
                if(!pos)page.strongFix=fix.reliable;
            }
            if(seen)break;
            seen=&fix;
        }
    }

    void applyMulti(Page& page,const string& raw,const wstring& left,const vector<MultiFix>& proposals){
        if(proposals.empty())return;
        auto& rows=page.choices;
        wstring first=rows.empty()?L"":rows.front().text;
        wstring previousHint=rows.empty()?L"":rows.front().hint;
        double top=proposals[0].score;
        for(size_t i=0;i<min<size_t>(3,proposals.size());++i){
            const auto& fix=proposals[i];
            if(fix.score<top-5.5)continue;
            string code;
            for(char c:fix.spelling)if(c!=' ')code+=c;
            size_t pos=i?1+i:0;
            if(!i&&!fix.forced){
                bool close=any_of(proposals.begin(),proposals.end(),[&](const auto& item){
                    return item.word==first&&item.score>=fix.score-3.8;
                });
                // Don't silently turn a deliberately abbreviated 你好吗 into 好吗.
                bool trimmed=previousHint.empty()&&first.size()>fix.word.size()&&
                    (repairSuffix(first,fix.word)||first.compare(0,fix.word.size(),fix.word)==0);
                if(trimmed||page.strongFix||raw.size()<5||code.compare(0,raw.size(),raw)==0||
                   (!previousHint.empty()&&(close||(fix.word.size()<=3&&left.empty())||
                       equal(previousHint.begin(),previousHint.end(),fix.spelling.begin(),fix.spelling.end()))))
                    pos=1;
            }
            size_t index=repairPosition(page,fix.word);
            if(index<rows.size()){
                // Existing exact prefixes keep their original consumption.
                if(index<=pos||raw.compare(0,code.size(),code)==0){
                    if(!i&&!index&&previousHint.empty()&&page.baseCount&&code!=raw&&
                       (rows[0].promoted||rows[0].used==raw.size()))
                        repairHint(rows[0],fix.spelling,true);
                    continue;
                }
                if(!rows[index].hint.empty()){
                    rotate(rows.begin()+pos,rows.begin()+index,rows.begin()+index+1);
                    continue;
                }
                Tokens py;
                for(size_t start=0;start<fix.spelling.size();){
                    size_t end=fix.spelling.find(' ',start);
                    auto id=neuralId(string_view(fix.spelling).substr(start,end-start));
                    if(!id){py.clear();break;}
                    py.push_back(id);
                    if(end==string::npos)break;
                    start=end+1;
                }
                if(!mixedReading(raw,py)){
                    if(i||rows[index].promoted||!fix.forced)continue;
                    rows[index].segment=true;
                }
            }
            promote(page,raw,fix.word,pos);
            repairHint(rows[min(pos,rows.size()-1)],fix.spelling,true);
        }
    }
    void finishRepair(Page& page,const string& raw,const wstring& left,const Options& opts,
                      RepairPlan& plan,void* /*beam*/){
        const auto& rows=page.choices;
        wstring leader;
        if(page.baseCount&&!rows.empty()&&(rows[0].promoted||rows[0].sentence))leader=rows[0].text;
        auto pref=preferences(raw,left,leader);
        if(!pref.empty()){
            for(size_t i=0;i<pref.size();++i)promote(page,raw,pref[i],i);
            return;
        }
        if(!opts.correction||!stats||raw.size()<4||raw.size()>channel::LETTERS||
           raw.find_first_not_of("abcdefghijklmnopqrstuvwxyz")!=raw.npos)return;
        if(any_of(rows.begin(),rows.end(),[&](const auto& row){
            return equal(raw.begin(),raw.end(),row.text.begin(),row.text.end());
        }))return;
        page.complete=plan.complete||neuralId(raw)!=0;
        applySingle(page,raw,plan);
        if(!plan.multi.empty()&&(page.baseCount||string_view("iuv").find(raw.front())==string_view::npos||
            any_of(rows.begin(),rows.end(),[](const auto& row){return !row.hint.empty();})))
            applyMulti(page,raw,left,plan.multi);
    }
