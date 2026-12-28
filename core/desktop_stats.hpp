// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
// Portable equivalents of the statistical gates in ranker.py and short_rank.py.
// The mapped data is immutable. All context and candidates belong to the caller.
#include "blob.hpp"
#include "decoder.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <memory>
#include <stdexcept>
#include <string_view>
#include <tuple>
#include <unordered_set>
#include <utility>

extern "C" {
void* ngram_open(const char*,size_t);
void ngram_close(void*);
double ngram_sentence(const void*,const wchar_t*,const wchar_t*);
double ngram_boundary(const void*,const wchar_t*,const wchar_t*,const wchar_t*);
}

namespace devil {
class DesktopStats {
    static void check(bool ok) {
        if(!ok)throw std::runtime_error("Incompatible static language index");
    }
    // The compact tables contain unaligned numbers and 16-bit characters.
    // wchar_t has a different size on Linux and Windows.
    struct Cursor {
        const unsigned char* p=nullptr;
        size_t remaining=0;
        const unsigned char* take(size_t n){
            check(n<=remaining);
            auto pos=p;
            p+=n;
            remaining-=n;
            return pos;
        }
        template<typename T> T read(){
            T v;
            std::memcpy(&v,take(sizeof(v)),sizeof(v));
            return v;
        }
        unsigned byte(){return read<uint8_t>();}
        std::string_view latin(){
            size_t n=byte();
            return {reinterpret_cast<const char*>(take(n)),n};
        }
        std::wstring wide(size_t n){
            check(n<=remaining/2);
            std::wstring result;
            result.reserve(n);
            for(size_t i=0;i<n;i++){
                auto ch=read<uint16_t>();
                check(ch && (ch<0xd800 || ch>0xdfff));
                result+=wchar_t(ch);
            }
            return result;
        }
        std::wstring wide(){return wide(byte());}
        double number(){
            double v=read<double>();
            check(std::isfinite(v));
            return v;
        }
    };
    struct Table {
        const unsigned char* offsets=nullptr;
        const unsigned char* data=nullptr;
        size_t n=0;
        size_t pos(size_t i) const {
            uint32_t v;
            std::memcpy(&v,offsets+4*i,4);
            return v;
        }
        void load(Cursor& cursor){
            n=cursor.read<uint32_t>();
            check(n && n<=1000000);
            offsets=cursor.take(4*(n+1));
            check(!pos(0));
            for(size_t i=0;i<n;i++)check(pos(i)<pos(i+1));
            data=cursor.take(pos(n));
        }
        Cursor row(size_t index) const {
            return {data+pos(index),pos(index+1)-pos(index)};
        }
        template<class Key,class Decode> Cursor find(Key key,Decode decode) const {
            size_t lo=0,hi=n;
            while(lo<hi){
                size_t mid=lo+(hi-lo)/2;
                Cursor c=row(mid);
                auto k=decode(c);
                if(k==key)return c;
                if(k<key)lo=mid+1;
                else hi=mid;
            }
            return {};
        }
        Cursor find(std::string_view code) const {
            return find(code,[](Cursor& c){return c.latin();});
        }
    };
    Blob index,priors;
    Table literals,characters,features,lexicon;
    std::unique_ptr<void,decltype(&ngram_close)> counts{nullptr,&ngram_close};

    static uint64_t phraseKey(std::wstring_view text){
        if(text.size()<2||text.size()>4)return 0;
        uint64_t value=0;
        for(auto ch:text){
            if(ch<0x4e00||ch>0x9fff)return 0;
            value=(value<<15)|(ch-0x4dff);
        }
        return value<<4;
    }
    uint64_t prior(size_t i) const {
        uint64_t bits;
        std::memcpy(&bits,priors.data+40+8*i,8);
        return bits;
    }
public:
    explicit DesktopStats(const std::filesystem::path& folder){
        index.open(folder/"desktop.bin");
        priors.open(folder/"phrase_prior.bin");
        Blob ngram;
        ngram.open(folder/"ngram.bin");
        check(index.size>=136 && !std::memcmp(index.data,"DEVSTA21",8));
        check(ngram.size>72 && !std::memcmp(ngram.data,"HSMWNG18",8) &&
              !std::memcmp(index.data+40,ngram.data+8,64));
        check((priors.size-40)%8==0 && !std::memcmp(priors.data,"HSMWpri1",8) &&
              !std::memcmp(index.data+104,priors.data+8,32));
        Cursor c{index.data+136,index.size-136};
        literals.load(c);
        characters.load(c);
        features.load(c);
        lexicon.load(c);
        check(!c.remaining);
        counts.reset(ngram_open(reinterpret_cast<const char*>(ngram.data+72),ngram.size-72));
        check(counts!=nullptr);
    }
    bool english(std::string_view raw) const {
        return raw.size()>=3 && literals.find(raw).p;
    }
    int weight(std::wstring_view word) const {
        uint64_t k=phraseKey(word);
        if(!k)return 0;
        size_t n=(priors.size-40)/8,lo=0,hi=n;
        while(lo<hi){
            size_t mid=lo+(hi-lo)/2;
            if(prior(mid)<k)lo=mid+1;
            else hi=mid;
        }
        return lo<n && (prior(lo)>>4)==(k>>4)?int(prior(lo)&15):0;
    }
    double sentence(const std::wstring& word,const std::wstring& left) const {
        return ngram_sentence(counts.get(),left.c_str(),word.c_str());
    }
    void appendTail(std::string_view raw,Page& page) const {
        auto& rows=page.choices;
        if(english(raw)){
            std::wstring literal(raw.begin(),raw.end());
            if(std::none_of(rows.begin(),rows.end(),[&](const Choice& c){return c.text==literal;}))
                rows.insert(rows.begin()+std::min<size_t>(3,rows.size()),{std::move(literal),raw.size(),{}});
        }
        auto py=std::string_view(page.spelling).substr(0,page.spelling.find_first_of(" '"));
        if(py.empty()||raw.substr(0,py.size())!=py)return;
        auto c=characters.find(py);
        if(!c.p)return;
        size_t used=py.size();
        if(used<raw.size()&&raw[used]=='\'')++used;
        auto chars=c.wide(c.read<uint16_t>());
        std::unordered_set<wchar_t> seen;
        for(const auto& item:rows)if(item.text.size()==1)seen.insert(item.text.front());
        for(auto ch:chars)if(seen.insert(ch).second)rows.push_back({std::wstring(1,ch),used,{}});
    }
private:
    // ranker.py: word frequency, contiguous cues on either side, up to
    // two distant associations and the strongest explicit topic anchor.
    struct Term {
        std::wstring text;
        unsigned count,role;
        double score=0,signal=0;
    };
    using Terms=std::vector<Term>;
    Terms terms(std::string_view code,std::string_view sounds,
                std::wstring_view left,std::wstring_view right) const {
        Cursor c=lexicon.find(code);
        if(!c.p)return {};
        Terms rows;
        for(unsigned n=c.byte();n;n--){
            auto text=c.wide();
            size_t used=0;
            bool aligned=true;
            for(size_t j=0;j<text.size();j++){
                size_t width=c.byte();
                check(width&&width<=code.size()-used);
                size_t start=used+j;
                if(start>sounds.size()||sounds.substr(start,width)!=code.substr(used,width)||
                   (j && sounds[start-1]!=' '))aligned=false;
                used+=width;
            }
            check(used==code.size());
            Term t{std::move(text),c.read<uint16_t>(),c.byte()};
            unsigned nearby=c.byte(),following=c.byte(),skips=c.byte(),anchors=c.byte();
            double prior=std::min(2.65,.41*std::log1p(t.count));
            if(t.role==3)prior+=t.text.size()==2?1.35:2.1;
            else if(t.role==1)prior+=.4;
            double before=0,after=0,high=0,second=0,hint=0;
            for(unsigned j=0;j<nearby;j++){
                auto cue=c.wide();
                auto count=c.read<uint16_t>();
                if(left.size()<cue.size()||left.substr(left.size()-cue.size())!=cue)continue;
                double strength=.56+.34*cue.size();
                if(cue.size()==1&&left.size()>1&&
                   std::wstring_view(L"好我的有和是了也这在要不").find(left.back())!=std::wstring_view::npos)
                    strength*=.32;
                before=std::max(before,strength*std::log1p(count));
            }
            for(unsigned j=0;j<following;j++){
                auto cue=c.wide();
                auto count=c.read<uint16_t>();
                if(right.substr(0,cue.size())==cue)
                    after=std::max(after,(.45+.3*cue.size())*std::log1p(count));
            }
            for(unsigned j=0;j<skips;j++){
                auto cue=c.wide();
                double value=c.number();
                if(left.size()<4)continue;
                size_t pos=left.rfind(cue,left.size()-4);
                if(pos==std::wstring_view::npos)continue;
                value*=1.-.32*(left.size()-pos)/32.;
                if(value>high)std::swap(value,high);
                second=std::max(second,value);
            }
            for(unsigned j=0;j<anchors;j++){
                auto cue=c.wide();
                size_t pos=left.rfind(cue);
                if(pos!=std::wstring_view::npos)
                    hint=std::max(hint,3.7-.032*(left.size()-pos-cue.size()));
                if(right.substr(0,6).find(cue)!=std::wstring_view::npos)hint=std::max(hint,2.6);
            }
            double skip=std::min(2.5,high+second);
            t.score=prior+std::min(4.,before)+std::min(3.,after)+skip+hint;
            t.signal=before+after+skip+hint;
            if(aligned&&sounds.size()==used+t.text.size()-1)rows.push_back(std::move(t));
        }
        return rows;
    }
    std::pair<double,std::wstring> winner(const Terms& rows,const std::wstring& old,
                                          const std::wstring& left,const std::wstring& right,
                                          bool internal) const {
        if(rows.empty())return {};
        bool current=std::any_of(rows.begin(),rows.end(),[&](const Term& t){return t.text==old;});
        if(current&&rows.size()==1)return {};
        const Term* best=nullptr;
        double top=0,second=0,base=0;
        for(const auto& term:rows){
            if(term.text.size()!=old.size())continue;
            double value=term.score;
            if((!left.empty()||!right.empty())&&(current||term.signal||term.count>=6))
                value+=.5*ngram_boundary(counts.get(),left.c_str(),term.text.c_str(),right.c_str());
            if(term.text==old)base=value;
            if(value>top){second=top;top=value;best=&term;}
            else second=std::max(second,value);
        }
        if(!best||best->text==old)return {};
        double gap=top-std::max(base,second);
        if(current){
            if(best->signal<.85||gap<(internal?1.85:1.12))return {};
        }else{
            if(internal){
                if((best->signal<1.5&&!(best->role==3&&old.size()>=3))||top<2.25)return {};
            }else if(best->signal<.85&&!(best->role==3||best->count>=8||
                                        (best->role==1&&best->count>=3)))return {};
            if(gap<.6||(top<1.42&&best->role!=3))return {};
        }
        return {top-base,best->text};
    }
    // Use the same bounded, masked usage.json features as short_rank.py.
    // Score only the current composition; never edit committed text.
    double odds(std::wstring_view before,std::wstring_view after) const {
        auto left=L"^^^"+std::wstring(before);
        left.erase(0,left.size()-3);
        auto right=std::wstring(after.substr(0,4))+L"$$$$";
        auto l=left.substr(2),ll=left.substr(1),r=right.substr(0,1),rr=right.substr(0,2);
        std::array<std::wstring,16> keys={
            L"bias",L"L"+l,L"LL"+ll,L"LLL"+left,L"R"+r,L"RR"+rr,L"RRR"+right.substr(0,3),
            L"LR"+l+r,L"LRR"+l+rr,L"LLR"+ll+r,L"B"+left.substr(1,1),L"N"+right.substr(1,1),
            L"N2"+right.substr(2,1),L"N3"+right.substr(3,1),
            L"end"+std::to_wstring(std::min<size_t>(4,after.size())),
            after.size()>1&&right[0]==right[1]?L"double":L"single"};
        double sum=0;
        for(const auto& key:keys){
            auto c=features.find(std::wstring_view(key),[](Cursor& v){return v.wide();});
            if(c.p)sum+=c.number();
        }
        return sum;
    }
    static void promote(Page& page,const std::wstring& word,size_t used,size_t pos){
        auto& rows=page.choices;
        auto it=std::find_if(rows.begin(),rows.end(),[&](const Choice& x){return x.text==word;});
        if(it!=rows.end()){
            if(pos||it==rows.begin()||it->used!=used)return;
            std::rotate(rows.begin(),it,it+1);
        }else rows.insert(rows.begin()+std::min(pos,rows.size()),{word,used,{},true});
    }
public:
    void rerank(std::string_view raw,std::wstring_view left,Page& page) const {
        auto& rows=page.choices;
        if(rows.empty()||raw.size()<4||raw.size()>96||rows.front().used!=raw.size()||
           !rows.front().hint.empty())return;
        auto base=rows.front().text;
        if(base.size()<2||base.size()>32)return;
        // A boundary is legal only at a syllable end. Check all raw letters
        // and separators before considering any word or span replacement.
        std::string_view py=page.spelling;
        std::string code;
        std::vector<size_t> cuts{0};
        size_t pos=0;
        for(char ch:py){
            if(ch==' '){
                if(pos<raw.size()&&raw[pos]=='\'')pos++;
                cuts.push_back(code.size());
            }else{
                if(pos>=raw.size()||ch!=raw[pos++]||ch<'a'||ch>'z')return;
                code+=ch;
            }
        }
        if(pos<raw.size()&&raw[pos]=='\'')pos++;
        if(pos!=raw.size()||cuts.size()!=base.size())return;
        cuts.push_back(code.size());
        if(left.size()>32)left.remove_prefix(left.size()-32);
        std::wstring prefix(left);
        auto all=terms(code,py,left,{});
        auto direct=winner(all,base,prefix,{},false);
        if(direct.first>0)base=std::move(direct.second);
        else if(base.size()>=4){
            // Compare up to three complete paths with an explicit head prior.
            double best=sentence(base,prefix);
            for(size_t i=1;i<std::min<size_t>(3,rows.size());i++){
                const auto& c=rows[i];
                if(!c.sentence||c.used!=raw.size()||c.text.size()!=base.size()||!c.hint.empty())continue;
                double v=sentence(c.text,prefix)-1.8-.4*(i-1);
                if(v>best && weight(c.text)+4>=weight(base)){best=v;base=c.text;}
            }
            using Edit=std::tuple<double,size_t,size_t,std::wstring>;
            std::vector<Edit> edits;
            for(size_t i=0;i+1<base.size();i++){
                for(size_t j=i+2;j<=base.size()&&j<=i+5;j++){
                    if((i==0&&j==base.size())||cuts[j]-cuts[i]<4)continue;
                    std::string_view key=std::string_view(code).substr(cuts[i],cuts[j]-cuts[i]);
                    auto sounds=py.substr(cuts[i]+i,key.size()+j-i-1);
                    auto old=base.substr(i,j-i);
                    auto before=prefix+base.substr(0,i);
                    if(before.size()>32)before.erase(0,before.size()-32);
                    auto after=base.substr(j);
                    auto group=terms(key,sounds,before,after);
                    if(std::none_of(group.begin(),group.end(),[&](const Term& t){
                        return t.text==old||(t.role==3&&j-i>=3);
                    }))continue;
                    auto pick=winner(group,old,before,after,true);
                    if(pick.first>0)edits.emplace_back(pick.first,i,j,std::move(pick.second));
                }
            }
            std::sort(edits.rbegin(),edits.rend());
            uint64_t chosen=0;
            for(const auto& edit:edits){
                const auto& [gain,i,j,replacement]=edit;
                uint64_t mask=(uint64_t(1)<<j)-(uint64_t(1)<<i);
                if(chosen&mask)continue;
                auto changed=base;
                changed.replace(i,j-i,replacement);
                if(sentence(changed,prefix)+gain<sentence(base,prefix))continue;
                base=std::move(changed);
                if(chosen)break;
                chosen=mask;
            }
        }
        for(size_t i=0;i+2<base.size();i++){
            if(base[i]!=L'在'||py.substr(cuts[i]+i,cuts[i+1]-cuts[i])!="zai")continue;
            auto before=prefix+base.substr(0,i);
            auto after=base.substr(i+1);
            auto ends=[&](std::wstring_view word){
                return before.size()>=word.size()&&before.compare(before.size()-word.size(),word.size(),word)==0;
            };
            bool protect=false;
            for(auto w:{L"正",L"现",L"所",L"存",L"还",L"一直",L"仍",L"就",L"都",L"总",L"常",L"刚才",L"好像"})
                protect|=ends(w);
            for(auto w:{L"多大",L"多久",L"多少",L"多伦多",L"多家",L"多个",L"多发区",L"多发地"})
                protect|=after.find(w)==0;
            if((ends(L"你")||ends(L"他")||ends(L"她")||ends(L"我"))&&
                (after.back()==L'吗'||after.back()==L'呢'))protect=true;
            if(!protect&&odds(before,after)>=.8)base[i]=L'再';
        }
        if(base!=rows.front().text)promote(page,base,raw.size(),0);
        std::stable_sort(all.begin(),all.end(),[](const Term& a,const Term& b){
            return a.count+100*(a.role==3)>b.count+100*(b.role==3);
        });
        size_t added=0;
        for(size_t i=0;i<std::min<size_t>(all.size(),3)&&added<2;i++){
            if(all[i].role||all[i].count>=4)promote(page,all[i].text,raw.size(),3+added++);
        }
    }
};
}
