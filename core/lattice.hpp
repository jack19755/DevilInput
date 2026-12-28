// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
// Offline word lattice. lab/build_lattice.py documents the little-endian file
// layout. All dynamic programming state belongs to a single decode call.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>
#include "blob.hpp"

namespace devil {
struct Hypothesis {
    std::wstring text;
    std::string spelling;
    double score{};
    bool abbreviated{};
    std::vector<uint8_t> cuts;  // end offset in raw after each vocabulary token
};

class Lattice {
    using Id = uint32_t;
    struct Header {
        char magic[8];
        Id syllables, words, nodes, entries, letters, pairs, overflow, total;
        float blend;
    };
    struct Node { Id syllable, child, entry; };
    struct Entry { Id id; float logPrior; };
    struct Word { Id text, links, count, support; };
    static_assert(sizeof(Header)==44 && sizeof(Node)==12 && sizeof(Entry)==8 && sizeof(Word)==16);

    Blob file;
    Header h;
    const Node *nodes;
    const Entry *entries;
    const Word *words;
    const Id *letters, *pairs, *overflow, *sorted;
    double unigram;
    struct Spelling {
        uint16_t next[26]{};
        uint16_t exact{}, first{}, last{};
    };
    std::vector<Spelling> py{1};

    static void check(bool ok) {
        if (!ok) throw std::runtime_error("Invalid word graph");
    }

public:
    explicit Lattice(const std::filesystem::path &path) {
        file.open(path);
        std::memcpy(&h,file.data,sizeof(h));
        check(!std::memcmp(h.magic,"DVLAT001",8) && h.syllables>0 && h.syllables<=1024
              && h.words>1 && h.words<=262144 && h.nodes>0 && h.total>0 && h.blend>=0 && h.blend<1);
        check(file.size==44 + 8ull*h.syllables + 12ull*(1ull+h.nodes) + 8ull*h.entries
              + 16ull*(1ull+h.words) + 4ull*(uint64_t(h.letters)+h.pairs+h.overflow+h.words-1));
        auto p = file.data+sizeof(Header);
        for (Id i=1;i<=h.syllables;i++,p+=8) {
            check(*p && !p[7]);
            Id k=0;
            for (auto s=p;*s;++s) {
                unsigned c=*s-'a';
                check(c<26);
                if (!py[k].next[c]) {
                    py[k].next[c]=uint16_t(py.size());
                    py.emplace_back();
                }
                k=py[k].next[c];
                if (!py[k].first) py[k].first=uint16_t(i);
                py[k].last=uint16_t(i);
            }
            py[k].exact=uint16_t(i);
        }
        nodes=reinterpret_cast<const Node *>(p);
        entries=reinterpret_cast<const Entry *>(nodes+h.nodes+1);
        words=reinterpret_cast<const Word *>(entries+h.entries);
        letters=reinterpret_cast<const Id *>(words+h.words+1);
        pairs=letters+h.letters;
        overflow=pairs+h.pairs;
        sorted=overflow+h.overflow;
        unigram=(1.-h.blend)/h.total;
        check(nodes[h.nodes].child==h.nodes && nodes[h.nodes].entry==h.entries
              && words[h.words].links==h.pairs && words[h.words].text==h.letters);
    }
private:
    static constexpr size_t MaxInput=128, MaxToken=32, Width=16;
    struct Arc { uint16_t lo, hi; uint8_t end; };
    struct Step {
        Arc arcs[8];
        int cost=1000000;
        unsigned count=0, ways=0;
    };
    using Plan=std::array<Step, MaxInput+1>;

    // The minimum-cost subgraph keeps all ties, e.g. fang-an vs fan-gan.
    // Never use an initial in preference to a completely spelled path.
    bool plan(std::string_view raw, Plan &out, bool initials) const {
        if (raw.empty() || raw.size()>MaxInput) return false;
        out[raw.size()].cost=0;
        out[raw.size()].ways=1;
        for (size_t i=raw.size(); i--;) {
            auto &s=out[i];
            Id k=0;
            for (size_t j=i; j<raw.size(); ++j) {
                unsigned c=raw[j]-'a';
                if (c>=26 || !(k=py[k].next[c])) break;
                auto &b=py[k];
                bool brief = !b.exact && initials && (i==j ||
                    (j==i+1 && raw[j]=='h' && (raw[i]=='s'||raw[i]=='z'||raw[i]=='c')));
                if (!brief && !b.exact) continue;
                size_t end=j+1;
                if (end<raw.size() && raw[end]=='\'') ++end;
                auto &next=out[end];
                if (next.cost>=1000000) continue;
                if (!brief) s.ways=(std::min)(2u,s.ways+next.ways);
                int score=next.cost+1+(brief?256:0);
                if (score>s.cost) continue;
                if (score<s.cost) { s.cost=score; s.count=0; }
                s.arcs[s.count++]={brief?b.first:b.exact,brief?b.last:b.exact,uint8_t(end)};
            }
        }
        return out[0].count!=0;
    }

    std::pair<Id,Id> span(Id id) const {
        check(id<h.words && words[id].text<=words[id+1].text && words[id+1].text<=h.letters
              && words[id+1].text-words[id].text<=MaxToken);
        return {words[id].text,words[id+1].text};
    }

    int compare(Id id, std::wstring_view s) const {
        auto [a,b]=span(id);
        size_t i=0;
        for (;a<b && i<s.size();++a,++i) {
            if (letters[a]!=Id(s[i])) return letters[a]<Id(s[i])?-1:1;
        }
        return a<b?1:(i<s.size()?-1:0);
    }

    Id context(std::wstring_view s) const {
        size_t n=std::min<size_t>(s.size(),6);
        for (;n;--n) {
            auto key=s.substr(s.size()-n);
            auto end=sorted+h.words-1;
            auto it=std::lower_bound(sorted,end,key,[&](Id id,std::wstring_view k) {
                return compare(id,k)<0;
            });
            if (it!=end && !compare(*it,key) && words[*it].support) return *it;
        }
        return 0;
    }

    double conditional(Id from,Id to) const {
        const auto &w=words[from];
        if (!w.support) return 0;
        check(w.links<=words[from+1].links && words[from+1].links<=h.pairs);
        const Id *begin=pairs+w.links, *end=pairs+words[from+1].links;
        if (begin==end || (*begin>>14)>to || (end[-1]>>14)<to) return 0;
        auto it=std::lower_bound(begin,end,to<<14);
        if (it==end || (*it>>14)!=to) return 0;
        Id count=*it & 16383;
        if (count>=8192) {
            check(count-8192<h.overflow);
            count=overflow[count-8192];
        }
        return h.blend*count/w.support;
    }

    using Ends=std::array<uint8_t,MaxToken>;
    struct State {
        double score;
        Id token;
        uint8_t start, prev;
        Ends ends;
    };
    struct Beam {
        State states[Width];
        uint8_t source[Width];
        size_t count;
        Beam() noexcept : count(0) {}
        // Different paths may end at the very same word. The next bigram
        // probability only depends on that last token.
        void index() {
            for (size_t i=0;i<count;++i) {
                size_t j=0;
                while (j<i && states[j].token!=states[i].token) ++j;
                source[i]=uint8_t(j);
            }
        }
        void push(const State &s) {
            if (count==Width && s.score<=states[count-1].score) return;
            size_t j=count<Width?count++:Width-1;
            while (j && s.score>states[j-1].score) {
                states[j]=states[j-1];
                --j;
            }
            states[j]=s;
        }
    };

    // Walk the pronunciation trie and syllable graph together, sharing common
    // prefixes. A completed word links two input offsets in the Viterbi chart.
    void extend(const Plan &p, Beam *chart, size_t start, size_t at, Id parent,
                Ends &ends, size_t depth, bool brief, bool nbest, int &budget) const {
        if (depth>=MaxToken || !p[at].count || budget<=0) return;
        auto first=nodes[parent].child, last=nodes[parent+1].child;
        check(first<=last && last<=h.nodes);
        if (first==last) return;
        const auto &src=chart[start];
        for (unsigned i=0;i<p[at].count;++i) {
            auto arc=p[at].arcs[i];
            ends[depth]=arc.end;
            auto child=std::lower_bound(nodes+first,nodes+last,arc.lo,
                [](const Node &a,Id id) { return a.syllable<id; });
            bool shortWord=brief || arc.lo!=arc.hi;
            for (;child<nodes+last && child->syllable<=arc.hi;++child) {
                if (--budget<0) return;
                auto &out=chart[arc.end];
                Id a=child[0].entry, b=child[1].entry;
                check(a<=b && b<=h.entries);
                // Limit unusually dense homophone tails and abbreviated expansions.
                b=(std::min)(b,a+(shortWord?12u:48u));
                for (;a<b;++a) {
                    auto &t=entries[a];
                    check(t.id && t.id<h.words);
                    double base=words[t.id].count*unigram;
                    double best=-1e100;
                    uint8_t pos=0;
                    double history[Width];
                    const double prior=base>0?std::log(base):-1e100;
                    for (size_t j=0;j<src.count;++j) {
                        auto &s=src.states[j];
                        if (j==src.source[j]) {
                            double link=conditional(s.token,t.id);
                            history[j]=link>0?std::log(base+link):prior;
                        }
                        double term=history[src.source[j]];
                        if (term<=-1e100) continue;
                        double score=s.score+term+t.logPrior;
                        if (nbest) out.push({score,t.id,uint8_t(start),uint8_t(j),ends});
                        else if (score>best) { best=score; pos=uint8_t(j); }
                    }
                    if (!nbest && best>-1e100) out.push({best,t.id,uint8_t(start),pos,ends});
                }
                extend(p,chart,start,arc.end,Id(child-nodes),ends,depth+1,shortWord,nbest,budget);
            }
        }
    }

public:
    // Exact complete-spelling paths only: 0 none, 1 unique, 2 multiple.
    int segmentations(std::string_view raw) const {
        Plan p;
        return plan(raw,p,false)?int(p[0].ways):0;
    }

    std::vector<Hypothesis> decode(std::string_view raw,std::wstring_view prefix={},int nbest=3) const {
        Plan p;
        if (nbest<=0 || !plan(raw,p,true)) return {};
        std::vector<Beam> chart(raw.size()+1);
        chart.front().push({0,context(prefix),0,0,{}});
        for (size_t i=0;i<raw.size();++i) {
            if (!chart[i].count) continue;
            chart[i].index();
            Ends ends{};
            int budget=2048;
            extend(p,chart.data(),i,i,0,ends,0,false,nbest>1,budget);
        }
        std::vector<Hypothesis> results;
        for (size_t j=0;j<chart.back().count && int(results.size())<nbest;++j) {
            Hypothesis item;
            item.score=chart.back().states[j].score;
            item.abbreviated=p[0].cost>=256;
            std::vector<const State *> path;
            for (size_t end=raw.size(),k=j;end;) {
                const State &s=chart[end].states[k];
                path.push_back(&s);
                end=s.start;
                k=s.prev;
            }
            size_t start=0;
            for (auto it=path.rbegin();it!=path.rend();++it) {
                auto &s=**it;
                auto [a,b]=span(s.token);
                for (Id i=a;i<b;++i) {
                    auto cp=letters[i];
                    if (sizeof(wchar_t)==2 && cp>0xffff) {
                        cp-=0x10000;
                        item.text+=wchar_t(0xd800+(cp>>10));
                        cp=0xdc00+(cp&1023);
                    }
                    item.text+=wchar_t(cp);
                    size_t end=s.ends[i-a];
                    check(end>start && end<=raw.size());
                    if (start) item.spelling+=' ';
                    item.spelling+=raw.substr(start,end-start-(raw[end-1]=='\''));
                    start=end;
                }
                item.cuts.push_back(uint8_t(start));
            }
            if (std::none_of(results.begin(),results.end(),[&](auto &x) { return x.text==item.text; }))
                results.push_back(std::move(item));
        }
        return results;
    }
};
} // namespace devil
