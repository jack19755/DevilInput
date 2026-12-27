// SPDX-License-Identifier: GPL-3.0-or-later
// Syllable-constrained beam search. No input, prefix or score is kept on the model.
#include "net.hpp"
#include <memory>

using namespace hsmw;
namespace {
constexpr int BEAM=7, EXTERNAL=5;
using Sequence=std::array<Token,5+MAXLEN>;
struct Pair {Net forward,backward;};
struct Path {
    Sequence ids{};
    float score=0;
};
struct Arc {
    float score;
    int parent;
    Token token;
    bool operator<(const Arc &b) const {
        if(score!=b.score)return score>b.score;
        return token!=b.token?token<b.token:parent<b.parent;
    }
};
using Paths=std::vector<Path>;

Paths generate(const Net& net, const Token* prev, const Token* py, int n){
    Paths beam(1);
    std::copy(prev,prev+5,beam[0].ids.begin());
    Arc arcs[BEAM*MAXGROUP];
    for(int pos=0;pos<n;pos++){
        int p=py[pos],lo=net.start[p],hi=net.start[p+1],used=0;
        for(int k=0;k<int(beam.size());k++){
            Row h{};
            float z[MAXGROUP];
            const auto& path=beam[k];
            net.hidden(net.features(path.ids.data()+pos+5,py+pos),h);
            float norm=net.logits(p,h,z);
            for(int i=lo;i<hi;i++)
                arcs[used++]={path.score+z[i-lo]-norm,k,static_cast<Token>(i)};
        }
        int keep=std::min(BEAM,used);
        std::partial_sort(arcs,arcs+keep,arcs+used);
        Paths next(keep);
        for(int k=0;k<keep;k++){
            const Arc &e=arcs[k];
            next[k]=beam[e.parent];
            next[k].ids[pos+5]=e.token;
            next[k].score=e.score;
        }
        beam.swap(next);
    }
    return beam;
}
float score(const Net& net, const Token* py, const Sequence& idx, int n){
    float sum=0;
    for(int i=0;i<n;i++){
        Row h{};
        float z[MAXGROUP];
        int p=py[i];
        net.hidden(net.features(idx.data()+5+i,py+i),h);
        float norm=net.logits(p,h,z);
        sum+=z[idx[5+i]-net.start[p]]-norm;
    }
    return sum;
}
} // namespace

extern "C" Pair* hs_open(const char* left,const char* right,int groupCount,const Token* sizes){
    try {
        if(!left || !right || !sizes || groupCount<=0 || groupCount>1024)return nullptr;
        auto m=std::make_unique<Pair>();
        m->forward.load(left);
        m->backward.load(right);
        const Net& f=m->forward;
        if(f.start!=m->backward.start || groupCount+1!=f.groups) return nullptr;
        for(int g=1;g<f.groups;g++)
            if(f.start[g+1]-f.start[g]!=sizes[g-1])return nullptr;
        return m.release();
    }catch(...){return nullptr;}
}

extern "C" void hs_close(Pair* m){delete m;}

// The Python adapter provides five context slots, n syllables and up to five
// optional incumbent paths. Output rows have n tokens and two log scores.
extern "C" int hs_decode(const Pair* m, const Token* left, int n,const Token* pys,
                         int k,const Token* seeds,int capacity,Token* result,float* scores){
    if(!m || !result || !scores || !pys || !left || !seeds || n<1 || n>MAXLEN ||
       k<0 || k>EXTERNAL || capacity<2*BEAM+k) return -1;
    try {
        const Net &f=m->forward;
        Token forward[MAXLEN+3]{},reverse[MAXLEN+3]{},none[5]{};
        for(int i=0;i<5;i++)if(left[i]>=f.vocab)return -1;
        for(int i=0;i<n;i++){
            if(!pys[i] || pys[i]>=f.groups)return -1;
            reverse[n-1-i]=forward[i]=pys[i];
        }
        // When moving backward, the previously committed topic is known.
        for(int i=0;i<3;i++)reverse[n+i]=f.group[left[4-i]];
        Paths a=generate(f,left,forward,n),b=generate(m->backward,none,reverse,n);
        int used=0;
        auto consider=[&](const Sequence& seq){
            for(int j=0;j<used;j++)
                if(std::equal(seq.begin()+5,seq.begin()+5+n,result+j*n)) return;
            Sequence rev{};
            std::reverse_copy(seq.begin()+5,seq.begin()+5+n,rev.begin()+5);
            std::copy_n(seq.data()+5,n,result+used*n);
            scores[used*2]=score(f,forward,seq,n);
            scores[used*2+1]=score(m->backward,reverse,rev,n);
            ++used;
        };
        for(int j=0;j<k;j++){
            Sequence seq{};
            std::copy_n(left,5,seq.begin());
            for(int i=0;i<n;i++){
                int id=seeds[j*n+i];
                if(id>=f.vocab || f.group[id]!=pys[i])return -1;
                seq[5+i]=id;
            }
            consider(seq);
        }
        for(const Path &p:a)consider(p.ids);
        for(const Path &p:b){
            Sequence seq{};
            std::copy_n(left,5,seq.begin());
            std::reverse_copy(p.ids.begin()+5,p.ids.begin()+5+n,seq.begin()+5);
            consider(seq);
        }
        return used;
    }catch(...){return -1;}
}
