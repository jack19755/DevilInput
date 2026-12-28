// SPDX-License-Identifier: GPL-3.0-or-later
// Included in devil::Model. All scoring state is local to a single call or
// the caller's composition beam. The two networks share the same token IDs.

    T neuralId(string_view syllable)const{
        const auto& trie=r.spelling->trie;
        int node=0;
        for(char ch:syllable){
            if(ch<'a'||ch>'z')return 0;
            node=trie[node].next[ch-'a'];
            if(!node)return 0;
        }
        return T(trie[node].id);
    }
    bool neuralLetter(wchar_t ch,T py)const{
        auto first=r.letters.begin()+r.first[py],last=first+r.sizes[py-1];
        return find(first,last,ch)!=last;
    }

    // Only a verified full reading can replace the incumbent. A phrase
    // can have a different syllabification than the graph's best path.
    Tokens align(const string& raw,const string& spelling,const wstring& word,size_t minimum=5)const{
        if(word.size()<minimum||word.size()>32||raw.size()<2*word.size()||raw.size()>96)return {};
        auto separators=count(raw.begin(),raw.end(),'\'');
        if(raw.size()-separators<2*word.size())return {};
        if(!separators){
            Tokens py;
            py.reserve(word.size());
            size_t i=0,pos=0;
            while(i<spelling.size()&&py.size()<word.size()){
                size_t end=spelling.find(' ',i);
                if(end==string::npos)end=spelling.size();
                auto sound=string_view(spelling).substr(i,end-i);
                T id=neuralId(sound);
                if(!id||raw.compare(pos,sound.size(),sound)||!neuralLetter(word[py.size()],id))break;
                py.push_back(id);
                pos+=sound.size();
                i=end+1;
            }
            if(i>=spelling.size()&&py.size()==word.size()&&pos==raw.size())return py;
        }

        // Keep only the first path reaching each end position at each
        // depth. For a common prefix, shorter sounds occur first in the
        // sorted vocabulary. The trie cannot cross a separator.
        const auto& trie=r.spelling->trie;
        struct Path { size_t end; array<T,32> py; };
        vector<Path> paths(1),next;
        for(size_t i=0;i<word.size();++i){
            bool seen[97]{};
            next.clear();
            for(const auto& path:paths){
                size_t at=path.end;
                while(at<raw.size()&&raw[at]=='\'')++at;
                int node=0;
                for(;at<raw.size();++at){
                    char ch=raw[at];
                    if(ch<'a'||ch>'z')break;
                    node=trie[node].next[ch-'a'];
                    if(!node)break;
                    T id=T(trie[node].id);
                    if(!id||seen[at+1]||!neuralLetter(word[i],id))continue;
                    seen[at+1]=true;
                    next.push_back(path);
                    next.back().end=at+1;
                    next.back().py[i]=id;
                }
            }
            if(next.empty())return {};
            paths.swap(next);
        }
        for(const auto& path:paths)
            if(raw.find_first_not_of('\'',path.end)==string::npos)
                return Tokens(path.py.begin(),path.py.begin()+word.size());
        return {};
    }

    int neuralSeeds(const Tokens& py,const Labels& seeds,size_t limit,T* out)const{
        int count=0;
        for(size_t i=0;i<min(limit,seeds.size());++i){
            auto row=encode(seeds[i],py);
            if(row.empty())continue;
            out=copy(row.begin(),row.end(),out);
            ++count;
        }
        return count;
    }
    wstring neuralText(const T* data,size_t n)const{
        wstring text;
        text.reserve(n);
        for(size_t i=0;i<n;++i)text+=r.letters.at(data[i]);
        return text;
    }
    // Mode 0 generates both beams, 1 asks only for the winner and 2
    // scores existing paths. Equal scores keep their generation order.
    vector<Scored> searchNN(const Tokens& py,const wstring& left,const Labels& seeds,
                            void* session=nullptr,int mode=0)const{
        if(py.size()<2||py.size()>32||!r.pair)return {};
        int n=int(py.size());
        T in[5*32],out[19*32];
        float scores[2*19];
        int k=neuralSeeds(py,seeds,5,in);
        auto history=previous(left);
        int count=hs_decode_ex(r.pair.get(),history.data()+5,n,py.data(),k,in,k+14,out,scores,session,mode);
        if(count<=0||count>k+14)return {};
        vector<Scored> paths;
        paths.reserve(count);
        for(int i=0;i<count;++i){
            // Python promoted each float to double before averaging.
            double value=(double(scores[2*i])+scores[2*i+1])*.5;
            if(isfinite(value))paths.push_back({neuralText(out+i*n,n),value});
        }
        stable_sort(paths.begin(),paths.end(),[](const Scored& a,const Scored& b){return a.value>b.value;});
        return paths;
    }

    vector<Tokens> otherCuts(const Tokens& py)const{
        if(py.size()>18)return {};
        vector<pair<int,Tokens>> options;
        for(size_t i=0;i<py.size();++i){
            string_view sound=r.sounds[py[i]];
            bool last=i+1==py.size();
            auto split=[&](int priority,T stem,T tail){
                if(!stem||!tail)return;
                Tokens copy=py;
                copy[i]=stem;
                copy.insert(copy.begin()+i+1,tail);
                options.emplace_back(priority,move(copy));
            };
            if(last&&sound.back()=='a')
                split(0,neuralId(sound.substr(0,sound.size()-1)),neuralId("a"));
            if(i&&(sound[0]=='g'||sound[0]=='n')){
                T tail=neuralId(sound.substr(1));
                T prev=neuralId(r.sounds[py[i-1]]+sound.front());
                if(prev&&tail){
                    Tokens copy=py;
                    copy[i-1]=prev;
                    copy[i]=tail;
                    options.emplace_back(last&&sound.substr(1)=="a"?0:2,move(copy));
                }
            }
            for(string_view final:{"an","ang","ao","en","ou","er"}){
                if(sound.size()<=final.size())continue;
                size_t cut=sound.size()-final.size();
                if(sound.substr(cut)==final)split(1,neuralId(sound.substr(0,cut)),neuralId(final));
            }
        }
        // Prefer at most two alternatives, rightmost first on tied priority.
        vector<Tokens> result;
        for(int p=0;p<=2;++p){
            for(auto it=options.rbegin();it!=options.rend();++it)if(it->first==p){
                result.push_back(move(it->second));
                if(result.size()==2)return result;
            }
        }
        return result;
    }

    static int substitutions(wstring_view text,wstring_view old){
        // Alternatives with a new syllable already pay a split penalty.
        // Align the extra character before counting substitutions.
        int best=int(old.size());
        bool inserted=text.size()>old.size();
        for(size_t skip=0;skip<(inserted?text.size():1);++skip){
            int diff=0;
            for(size_t j=0;j<old.size();++j)diff+=text[j+(inserted&&j>=skip)]!=old[j];
            best=min(best,diff);
        }
        return best;
    }
    Labels neuralPropose(const string& raw,const string& spelling,const wstring& left,
                         const Labels& seeds,bool refine,void* session){
        if(seeds.empty()||!stats)return {};
        const auto& original=seeds[0];
        auto py=align(raw,spelling,original);
        if(py.empty())return {};
        auto paths=searchNN(py,left,seeds,session);
        if(paths.size()<2)return {};
        const auto& head=paths[0];
        auto incumbent=find_if(paths.begin(),paths.end(),[&](const Scored& s){return s.text==original;});
        if(incumbent==paths.end())return {};
        // hs_decode_ex returns unique paths; retain the incumbent even if
        // it did not make the top five.
        auto stop=paths.begin()+min<size_t>(paths.size(),5);
        vector<Scored> pool(paths.begin(),stop);
        if(incumbent>=stop)pool.push_back(*incumbent);
        string_view last=r.sounds[py.back()];
        bool spokenCut=last.back()=='a'&&neuralId(last.substr(0,last.size()-1));
        if(raw.find('\'')==raw.npos&&(head.value<-.75||spokenCut)){
            for(const auto& parts:otherCuts(py)){
                auto alternative=searchNN(parts,left,{},session,1);
                if(alternative.empty())continue;
                auto& alt=alternative.front();
                if(any_of(pool.begin(),pool.end(),[&](const Scored& x){return x.text==alt.text;}))continue;
                bool spoken=r.sounds[parts.back()]=="a"&&alt.text.back()==L'啊';
                if(spoken&&refine&&alt.value>=-.55&&alt.value>head.value&&parts.size()==py.size()+1&&
                   equal(py.begin(),py.end()-1,parts.begin())&&r.sounds[parts[parts.size()-2]]==last.substr(0,last.size()-1)&&
                   stats->sentence(alt.text,left)/alt.text.size()>stats->sentence(head.text,left)/head.text.size()+.55)
                    return {alt.text,original};
                alt.value-=spoken?.50:1.25;
                pool.push_back(move(alt));
            }
        }
        double base=stats->sentence(original,left);
        for(auto& option:pool){
            if(option.text==original)continue;
            double delta=stats->sentence(option.text,left)*original.size()/option.text.size()-base;
            option.value+=.18*clamp(delta,-12.,12.);
            option.value-=1.7+.42*substitutions(option.text,original);
        }
        partial_sort(pool.begin(),pool.begin()+2,pool.end(),[](const Scored& a,const Scored& b){
            return a.value==b.value?a.text>b.text:a.value>b.value;
        });
        if(pool[0].text!=original)return {pool[0].text,original};
        if(refine&&head.text!=original&&head.value>=-1.0&&head.value-paths[1].value>=1.5)
            return {head.text,original};
        if(pool[0].value-pool[1].value<=5.)return {original,pool[1].text};
        return {};
    }

    double maskedLexical(const wstring& text)const{
        // Maximum non-overlapping coverage by known two- to four-character
        // words. Longer lexical units are stronger than incidental pairs.
        constexpr double scale[]={0.,0.,1.,1.77,2.46};
        double best[33]{};
        for(size_t end=1;end<=text.size();++end){
            best[end]=best[end-1];
            for(size_t width=2;width<=min<size_t>(end,4);++width){
                int weight=stats->weight(wstring_view(text).substr(end-width,width));
                if(weight)best[end]=max(best[end],best[end-width]+(weight+2)*scale[width]);
            }
        }
        return best[text.size()];
    }

    optional<Scored> maskedRank(const Tokens& py,const wstring& left,const Labels& seeds)const{
        if(!r.masked||!stats||seeds.empty()||py.size()<2||py.size()>32)return {};
        T in[6*32],out[16*32];
        float scores[2*16];
        int k=neuralSeeds(py,seeds,6,in);
        if(!k)return {};
        auto history=previous(left);
        int n=int(py.size());
        int count=context_search(r.masked.get(),history.data(),py.data(),n,in,k,16,out,scores);
        const auto& incumbent=seeds.front();
        if(count<2||count>16||neuralText(out,n)!=incumbent)return {};
        double penalty=n>=5?.32:.42,lexical=n>=5?.10:.075;
        double base=.90*scores[0]+.10*scores[1];
        vector<Scored> pool;
        pool.reserve(count-1);
        for(int i=1;i<count;++i){
            auto text=neuralText(out+n*i,n);
            int changes=0;
            for(int j=0;j<n;++j)changes+=incumbent[j]!=text[j];
            double score=.90*scores[2*i]+.10*scores[2*i+1]-penalty*changes;
            if(!isfinite(score))return {};
            pool.push_back({move(text),score});
        }
        auto better=[](const Scored& a,const Scored& b){
            return a.value==b.value?a.text>b.text:a.value>b.value;
        };
        size_t limit=min<size_t>(pool.size(),4);
        partial_sort(pool.begin(),pool.begin()+limit,pool.end(),better);
        if(pool[0].value<base-2.)return {};
        pool.resize(limit);

        // Score just the incumbent and the four strongest alternatives.
        // Bound each secondary vote so a single source cannot dominate.
        Labels candidates{incumbent};
        for(const auto& item:pool)candidates.push_back(item.text);
        auto previousScores=searchNN(py,left,candidates,nullptr,2);
        if(previousScores.size()!=candidates.size())return {};
        auto scoreOf=[&](const wstring& word){
            auto it=find_if(previousScores.begin(),previousScores.end(),
                            [&](const Scored& e){return e.text==word;});
            return it==previousScores.end()?0.:it->value;
        };
        double ref=scoreOf(incumbent),old=maskedLexical(incumbent);
        for(auto& item:pool){
            double gap=item.value-base;
            gap+=.27*clamp(scoreOf(item.text)-ref,-8.,8.);
            gap+=lexical*clamp(maskedLexical(item.text)-old,-12.,12.);
            item.value=gap;
        }
        return *min_element(pool.begin(),pool.end(),better);
    }
    pair<wstring,int> maskedPropose(const string& raw,const string& spelling,const wstring& left,
                                    const Labels& seeds,bool shortStats){
        if(!stats||!r.masked||seeds.empty())return {};
        const auto& old=seeds[0];
        bool brief=old.size()<5;
        if(brief&&(!shortStats||old.size()<3))return {};
        auto py=align(raw,spelling,old,3);
        if(py.empty())return {};
        if(brief){
            if(isTerm(py)||old.find(L'号')!=wstring::npos)return {};
            for(const auto& term:stats->terms(r.code(py),"",left,L""))
                if(term.text==old&&(term.role||term.signal>=.85))return {};
        }
        auto pick=maskedRank(py,left,seeds);
        if(!pick||pick->value<-.45)return {};
        if(brief&&(pick->value<2.5||stats->weight(pick->text)<stats->weight(old)))return {};
        auto word=technical(py,pick->text,left,seeds);
        word=contextual(py,move(word),left);
        word=dialogue(py,move(word),left);
        if(word==old||encode(word,py).empty())return {};
        return {move(word),pick->value>=1.5?0:2};
    }
