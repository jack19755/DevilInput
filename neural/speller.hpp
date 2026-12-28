// SPDX-License-Identifier: GPL-3.0-or-later
// One-edit keyboard channel + local syllable trigram model.
#pragma once
#include <filesystem>
#include <algorithm>
#include <array>
#include <cstdint>
#include <cmath>
#include <cstring>
#include <fstream>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

namespace channel {
constexpr int LETTERS=64, SYLLABLES=32;
struct Node { int next[26]{}; int id=0; uint32_t edges=0; };
struct Path {
    float score=-1e6f;
    int count=0;
    std::array<uint16_t,SYLLABLES> ids{};
};
struct Step { float score; int prev, word, length; };
struct Speller {
    int n=0;
    std::vector<Node> trie{Node{}};
    std::vector<float> bigram;
    // Sparse (a,b) -> c table. Each live row has one mask per 32 possible
    // syllables. Its set bits index a compact stream of exact log scores.
    struct Group {uint32_t offset=0,mask=0;};
    std::vector<uint32_t> rows;
    std::vector<Group> groups;
    std::vector<float> trigram;
    std::array<std::string,26> neighbors;
    Speller(const char* filename,const unsigned char* digest){
        std::ifstream file(std::filesystem::u8path(filename),std::ios::binary);
        auto read=[&](auto& x){
            if(!file.read(reinterpret_cast<char*>(&x),sizeof(x)))
                throw std::runtime_error("Incomplete spelling model");
        };
        char magic[10];unsigned char sha[32];int cnt;
        read(magic);read(sha);read(n);read(cnt);
        if(std::memcmp(magic,"HSMWspell1",10) || std::memcmp(sha,digest,32) ||
           n<=1 || n>512 || cnt<0 || cnt>1000000) throw std::runtime_error("Invalid inventory");
        for(int i=1;i<n;++i){
            char word[8];read(word);
            int at=0;
            for(char c:word){
                if(!c)break;
                if(c<'a'||c>'z')throw std::runtime_error("Invalid syllable");
                if(!trie[at].next[c-'a']){
                    trie[at].next[c-'a']=int(trie.size());
                    trie[at].edges|=1u<<(c-'a');
                    trie.emplace_back();
                }
                at=trie[at].next[c-'a'];
            }
            trie[at].id=i;
        }
        auto prob=[&](){
            float x;read(x);
            if(!(x>=-50 && x<=.01f)) throw std::runtime_error("Invalid probability");
            return x;
        };
        bigram.reserve(n*n);
        for(int i=0;i<n*n;i++)bigram.push_back(prob());
        rows.resize(n*n);
        groups.emplace_back();
        trigram.reserve(cnt);
        uint32_t previous=0;
        while(cnt--){
            uint32_t key;read(key);
            int a=key>>18,b=(key>>9)&511,c=key&511;
            if(a>=n||b>=n||c>=n||(!trigram.empty()&&key<=previous))
                throw std::runtime_error("Invalid trigram index");
            previous=key;
            auto& row=rows[a*n+b];
            if(!row){row=groups.size();groups.resize(row+(n+31)/32);}
            auto& g=groups[row+c/32];
            if(!g.mask)g.offset=trigram.size();
            g.mask|=1u<<(c%32);
            trigram.push_back(prob());
        }
        if(file.peek()!=EOF) throw std::runtime_error("Trailing bytes");
        const std::string keys[]={"qwertyuiop","asdfghjkl","zxcvbnm"};
        const float inset[]={0,.25f,.75f};
        for(int r=0;r<3;r++)for(int i=0;i<int(keys[r].size());i++)
            for(int s=0;s<3;s++)for(int j=0;j<int(keys[s].size());j++)
                if(std::abs(r-s)<=1 && std::abs(i+inset[r]-j-inset[s])<=1.01f &&
                   keys[r][i]!=keys[s][j])neighbors[keys[r][i]-'a']+=keys[s][j];
    }
    inline float logp(int a,int b,int c) const{
        auto i=rows[a*n+b];
        if(i){
            auto& g=groups[i+c/32];
            uint32_t bit=1u<<(c%32);
            if(g.mask&bit)return trigram[g.offset+__builtin_popcount(g.mask&(bit-1))];
        }
        return bigram[b*n+c];
    }
    // Best complete syllabification. An unparseable suffix must never be dropped.
    Path parse(const std::string& code,int first=0,const Step *copy=nullptr,Step *exported=nullptr) const{
        const int len=code.size();
        Step work[LETTERS+2];
        Step* d=exported?exported:work;
        for(int i=0;i<=len;i++)d[i]={-1e6f,0,0,0};
        d[0].score=0;
        if(copy && first>0)std::copy_n(copy,first+1,d);
        for(int i=std::max(0,first-7);i<len;i++){
            if(d[i].score<-1e5f || d[i].length>=SYLLABLES) continue;
            int k=0;
            for(int j=i;j<len;j++){
                k=trie[k].next[code[j]-'a'];
                if(!k)break;
                int word=trie[k].id;
                if(!word || j<first)continue;
                float v=d[i].score+logp(d[d[i].prev].word,d[i].word,word)+.8f;
                if(v>d[j+1].score) d[j+1]={v,i,word,d[i].length+1};
            }
        }
        Path out;
        if(d[len].score<-1e5f || d[len].length<2) return out;
        out.score=d[len].score+.4f*logp(d[d[len].prev].word,d[len].word,0);
        out.count=d[len].length;
        for(int i=len;i>0;i=d[i].prev)out.ids[d[i].length-1]=d[i].word;
        return out;
    }
    int suggest(const std::string& raw,int cap,float* scores,uint16_t* ids) const{
        Step original[LETTERS+2];
        Path exact=parse(raw,0,nullptr,original);
        std::vector<Path> best;
        best.reserve(cap);
        auto check=[&](const std::string& alt,int pos,float cost){
            Path p=parse(alt,pos,original);
            if(!p.count)return;
            p.score-=cost;
            if(int(best.size())==cap-1 && p.score<=best.back().score)return;
            for(auto& old:best)if(old.ids==p.ids)return;
            auto it=std::upper_bound(best.begin(),best.end(),p,
                                     [](const Path& a,const Path& b){return a.score>b.score;});
            best.insert(it,p);
            if(int(best.size())>=cap)best.pop_back();
        };
        int len=raw.size();
        // Exact feasibility only. An inserted/replaced letter must belong to
        // a syllable starting at a reachable prefix and ending at a suffix
        // that splits into complete syllables. Do not change the score/order.
        bool suffix[LETTERS+1]{};
        suffix[len]=true;
        for(int i=len-1;i>=0;--i){
            int t=0;
            for(int j=i;j<len;++j){
                t=trie[t].next[raw[j]-'a'];
                if(!t)break;
                if(trie[t].id&&suffix[j+1]){suffix[i]=true;break;}
            }
        }
        auto letters=[&](int pos,int resume,uint32_t allowed){
            uint32_t possible=0;
            for(int start=pos;start>=std::max(0,pos-7)&&allowed;--start){
                if(original[start].score<-1e5f)continue;
                int t=0;
                for(int j=start;j<pos;j++){
                    t=trie[t].next[raw[j]-'a'];
                    if(!t)break;
                }
                if(!t&&start<pos)continue;
                for(uint32_t bits=trie[t].edges&allowed;bits;bits&=bits-1){
                    int ch=__builtin_ctz(bits);
                    int v=trie[t].next[ch];
                    for(int j=resume;;++j){
                        if(trie[v].id&&suffix[j]){
                            possible|=1u<<ch;
                            allowed&=~(1u<<ch);
                            break;
                        }
                        if(j==len)break;
                        v=trie[v].next[raw[j]-'a'];
                        if(!v)break;
                    }
                }
            }
            return possible;
        };
        std::string alt;
        alt.reserve(len+1);
        for(int i=0;i<=len;i++){
            if(i<len){
                if(!i || raw[i]!=raw[i-1]){
                    bool repeated=i+1<len && raw[i+1]==raw[i];
                    alt=raw;alt.erase(i,1);
                    check(alt,i,repeated?.35f:1.95f);
                }
                if(i+1<len && raw[i]!=raw[i+1]){
                    alt=raw;std::swap(alt[i],alt[i+1]);check(alt,i,.55f);
                }
                alt=raw;
                uint32_t nearby=0;
                for(char ch:neighbors[raw[i]-'a'])nearby|=1u<<(ch-'a');
                nearby=letters(i,i+1,nearby);
                for(char ch:neighbors[raw[i]-'a']){
                    if(!(nearby&(1u<<(ch-'a'))))continue;
                    alt[i]=ch;check(alt,i,1.35f);
                }
            }
            auto extra=letters(i,i,(1u<<26)-1);
            if(!extra)continue;
            alt=raw;alt.insert(i,1,'a');
            for(;extra;extra&=extra-1){
                char c=char('a'+__builtin_ctz(extra));
                if(i && raw[i-1]==c)continue;
                alt[i]=c;check(alt,i,2.0f);
            }
        }
        best.insert(best.begin(),exact);
        for(int i=0;i<int(best.size());i++){
            scores[i]=best[i].score;
            std::copy_n(best[i].ids.begin(),SYLLABLES,ids+i*SYLLABLES);
        }
        return int(best.size());
    }
};
} // namespace channel
