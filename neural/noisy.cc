// SPDX-License-Identifier: GPL-3.0-or-later
// Latent alignment over the unsegmented key stream. Use the old trigram
// prior to bound the lattice, then predict and score Hanzi in both directions
// directly from noisy letters. No input-dependent state survives a query.
#include "transducer.hpp"
#include "speller.hpp"
#include <unordered_map>

namespace noisy {
constexpr int WIDTH=24, CAP=16, KEYS=64, LETTERS_PER_SPAN=7;
using Tokens=std::array<Token,MAXLEN>;
struct Span {
    Token p;
    uint8_t edits,abbr;
    float cost;
};
struct Alignment {
    Tokens py{};
    std::array<uint8_t,MAXLEN+1> cut{};
    int n=0,edits=0,abbr=0;
    float score=0,penalty=0;
    bool operator<(const Alignment& b)const{
        if(score!=b.score)return score>b.score;
        return py<b.py;
    }
};
using Bucket=std::vector<Alignment>;
struct Answer{
    Tokens ids{};
    float phone=0,text=0;
};

// A single search often revisits the same network input in both greedy
// prediction and forced rescoring. The direction and span offsets fix all
// letter features within that call. Always compare the exact history, too.
struct Predictions {
    static constexpr int BITS=7, SIZE=1<<BITS;
    struct Entry {
        uint32_t key;
        Token previous[HISTORY];
        float initial,final;
        int best;
    };
    std::array<Entry,SIZE> entries;
    std::array<bool,SIZE> valid{};
    std::unique_ptr<float[]> logits;
    // Histories differ across candidates but a letter span in one direction
    // always contributes the same initial 17 terms, in the same order.
    struct Prefix { int end=0;Row h; };
    std::array<Prefix,KEYS*2> spans;
    int width;
    explicit Predictions(int w):width(w){}
};
struct Decoder {
    Model f,r;
    int width=0;
    // Keyed by an injective, base-27 encoding of at most seven letters.
    std::unordered_map<uint64_t,std::vector<Span>> index;
    static uint64_t key(View letters){
        uint64_t k=0;
        for(char c:letters)k=k*27+alpha(c);
        return k;
    }
    Decoder(const char* fpath,const char* rpath,const channel::Speller& lm){
        f.load(fpath,0,InputStorage::Packed);r.load(rpath,1,InputStorage::Packed);
        if(f.py!=r.py||f.starts!=r.starts||lm.n!=f.groups)
            throw std::runtime_error("Unmatched model vocabularies");
        for(int i=1;i<f.groups;i++){
            width=std::max(width,f.starts[i+1]-f.starts[i]);
            const auto& s=f.py[i];
            int trie=0;
            for(char c:s)trie=lm.trie[trie].next[c-'a'];
            if(lm.trie[trie].id!=i)throw std::runtime_error("Unmatched pinyin");
            auto add=[&](const std::string& v,float cost,int edits=1,int abbr=0){
                if(v.empty())return;
                auto& spans=index[key(v)];
                Span arc{Token(i),uint8_t(edits),uint8_t(abbr),cost};
                if(!spans.empty()&&spans.back().p==i){
                    if(spans.back().cost>cost)spans.back()=arc;
                }else spans.push_back(arc);
            };
            add(s,0,0);
            if(s.size()>1)add(s.substr(0,1),2.55f,0,1);
            if(s.size()>2&&s[1]=='h')add(s.substr(0,2),2.6f,0,1);
            for(size_t j=0;j<s.size();++j){
                auto alt=s;
                add(alt.erase(j,1),3.95f);
                if(j+1<s.size()){
                    alt=s;add(alt.erase(j,2),5.65f,2);
                    alt=s;std::swap(alt[j],alt[j+1]);add(alt,2.65f);
                }
                for(char c:lm.neighbors[s[j]-'a']){
                    alt=s;alt[j]=c;add(alt,3.75f);
                }
                alt=s;add(alt.insert(j,1,s[j]),2.6f);
            }
            for(size_t j=0;j<=s.size();++j)for(char c='a';c<='z';c++){
                auto alt=s;add(alt.insert(j,1,c),5.3f);
            }
        }
    }
    Bucket align(const channel::Speller& lm,View raw)const{
        const int len=raw.size();
        std::array<Bucket,KEYS+1> states;
        for(int i=0;i<=len;i++)states[i].reserve(WIDTH+1);
        states[0].emplace_back();
        auto extend=[&](const Alignment& prev, const Span& edge,int end){
            if(prev.n>=MAXLEN||prev.edits+edge.edits>3||prev.abbr+edge.abbr>6)return;
            int a=prev.n>=2?prev.py[prev.n-2]:0,b=prev.n?prev.py[prev.n-1]:0;
            float score=prev.score+lm.logp(a,b,edge.p)+1.25f-edge.cost;
            if(end==len)score+=.38f*lm.logp(b,edge.p,0);
            auto& dst=states[end];
            if(dst.size()==WIDTH&&score<=dst.back().score)return;
            Alignment next=prev;
            next.py[next.n++]=edge.p;
            next.cut[next.n]=end;
            next.score=score;
            next.penalty+=edge.cost;
            next.edits+=edge.edits;
            next.abbr+=edge.abbr;
            for(auto it=dst.begin();it!=dst.end();++it)if(it->py==next.py){
                if(it->score>=score)return;
                dst.erase(it);
                break;
            }
            auto where=std::lower_bound(dst.begin(),dst.end(),next);
            dst.insert(where,next);
            if(dst.size()>WIDTH)dst.pop_back();
        };
        for(int i=0;i<len;i++){
            if(states[i].empty())continue;
            uint64_t k=0;
            for(int j=i;j<std::min(len,i+LETTERS_PER_SPAN);j++){
                k=k*27+alpha(raw[j]);
                auto it=index.find(k);
                if(it==index.end())continue;
                // Paths are sorted by decreasing score. Both backoff and
                // trigram values are <= .01, including the final .38-weight
                // stop. Round the 1.2638 bound up before skipping a suffix.
                auto& dst=states[j+1];
                for(const Span& edge:it->second){
                    float ceiling=1.27f-edge.cost;
                    for(const Alignment& prev:states[i]){
                        if(dst.size()==WIDTH && prev.score+ceiling<=dst.back().score)break;
                        extend(prev,edge,j+1);
                    }
                }
            }
            // A transposition spanning two otherwise exact syllables.
            for(int j=i+1;j<len&&j<=i+6;j++){
                if(raw[j]==raw[j-1])continue;
                auto left=std::string(raw.substr(i,j-i));left.back()=raw[j];
                auto l=index.find(key(left));if(l==index.end())continue;
                for(auto a:l->second)if(!a.cost){
                    auto right=uint64_t(alpha(raw[j-1]));
                    for(int end=j+1;end<=std::min(len,j+6);end++){
                        if(end>j+1)right=right*27+alpha(raw[end-1]);
                        auto ri=index.find(right);if(ri==index.end())continue;
                        for(auto b:ri->second)if(!b.cost){
                            for(auto path:states[i]){
                                if(path.n+2>MAXLEN||path.edits>=3)continue;
                                int x=path.n>=2?path.py[path.n-2]:0,y=path.n?path.py[path.n-1]:0;
                                path.score+=lm.logp(x,y,a.p)+1.25f-2.75f;
                                path.py[path.n++]=a.p;
                                path.cut[path.n]=j;
                                path.penalty+=2.75f;
                                path.edits++;
                                extend(path,b,end);
                            }
                        }
                    }
                }
            }
        }
        return std::move(states[len]);
    }
    // Joint token log probability = log p(initial) + log p(final | initial)
    // + log p(character | reading). The network input is shared by all three.
    Answer predict(Predictions& cache,const Model& net,View keys,const Alignment& a,const Token* left,
                   const Tokens* forced=nullptr)const{
        bool rev=&net==&r;
        Token history[HISTORY+MAXLEN]{};
        if(!rev)std::copy_n(left,HISTORY,history);
        Answer ans;
        for(int pos=0;pos<a.n;pos++){
            int i=rev?a.n-1-pos:pos;
            int start=rev?keys.size()-a.cut[i+1]:a.cut[i];
            int end=rev?keys.size()-a.cut[i]:a.cut[i+1];
            auto ptr=history+HISTORY+pos;
            int p=a.py[i],first=net.initial(p),lo=net.starts[p],hi=net.starts[p+1];
            const uint32_t key=(uint32_t(rev)<<23)|(start<<16)|(end<<9)|p;
            unsigned slot=((key+ptr[-1]*783u+ptr[-2])*2654435761u)>>(32-Predictions::BITS);
            auto& entry=cache.entries[slot];
            float* z=cache.logits.get()+slot*cache.width;
            if(!cache.valid[slot]||entry.key!=key||!std::equal(ptr-HISTORY,ptr,entry.previous)){
                auto& span=cache.spans[rev*KEYS+start];
                if(span.end!=end){
                    span.end=end;
                    span.h=Row{};
                    net.accumulate(spanFeatures(keys.substr(start,end-start),keys.substr(end)),span.h);
                }
                Row h=span.h;
                Features14 x;
                appendHistory(x,net.vocab,ptr);
                net.activate(x,h);
                float branch[MAXGROUP];
                net.logp(net.initials(),net.initials()+FIRST,h,branch);
                entry.initial=branch[first];
                net.logp(net.vocab+net.ranges[first],net.vocab+net.ranges[first+1],h,branch);
                entry.final=branch[p-net.ranges[first]];
                net.logp(lo,hi,h,z);
                entry.best=lo+(std::max_element(z,z+hi-lo)-z);
                std::copy_n(ptr-HISTORY,HISTORY,entry.previous);
                entry.key=key;
                cache.valid[slot]=true;
            }
            // Preserve the two sequential additions under -fassociative-math.
            volatile float phone=ans.phone+entry.initial;
            ans.phone=phone+entry.final;
            int t=forced?(*forced)[i]:entry.best;
            *ptr=ans.ids[i]=t;
            ans.text+=z[t-lo];
        }
        return ans;
    }
    int search(const channel::Speller& lm,const std::string& raw,const Token* left,
               Token* ids,float* info)const{
        if(raw.size()<4||raw.size()>KEYS||raw.find_first_not_of("abcdefghijklmnopqrstuvwxyz")!=raw.npos)return 0;
        for(int i=0;i<HISTORY;i++)if(left[i]>=f.vocab)return -1;
        const auto paths=align(lm,raw);
        const std::string rev(raw.rbegin(),raw.rend());
        Predictions cache(width);
        int count=0, evaluated=0;
        for(const auto& path:paths){
            if(path.n<2||path.n>MAXLEN||path.n<=path.abbr||(!path.edits&&!path.abbr))continue;
            if(count>=CAP*2||path.score<paths.front().score-11)break;
            if(!cache.logits)cache.logits.reset(new float[Predictions::SIZE*width]);
            auto a=predict(cache,f,raw,path,left),b=predict(cache,r,rev,path,left);
            auto emit=[&](const Answer& u,const Answer& v){
                std::copy(u.ids.begin(),u.ids.end(),ids+count*MAXLEN);
                float* out=info+count*6;
                out[0]=path.score;out[1]=path.penalty;
                out[2]=(u.phone+v.phone)*.5f;out[3]=(u.text+v.text)*.5f;
                out[4]=path.edits;out[5]=path.abbr;
                count++;
            };
            if(a.ids==b.ids)emit(a,b);
            else{
                emit(a,predict(cache,r,rev,path,left,&a.ids));
                emit(b,predict(cache,f,raw,path,left,&b.ids));
            }
            if(count>=CAP*2-1||++evaluated>=CAP)break;
        }
        return count;
    }
};
} // namespace noisy
extern "C" void* noisy_open(const char* f,const char* r,const channel::Speller* lm){
    try{if(f&&r&&lm)return new noisy::Decoder(f,r,*lm);}catch(...){}
    return nullptr;
}
extern "C" void noisy_close(noisy::Decoder* net){delete net;}
extern "C" int noisy_search(const noisy::Decoder* net,const channel::Speller* lm,const char* raw,
                            const hsmw::Token* left,hsmw::Token* ids,float* scores){
    if(!net||!lm||!raw||!left||!ids||!scores)return -1;
    try{return net->search(*lm,raw,left,ids,scores);}catch(...){return -1;}
}
