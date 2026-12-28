// SPDX-License-Identifier: GPL-3.0-or-later
// Syllable-constrained beam search. No input, prefix or score is kept on the model.
#include "net.hpp"
#include <memory>
#if defined(__GLIBC__)
#include <string.h>
#endif

using namespace hsmw;
namespace {
constexpr int BEAM=7, EXTERNAL=5;
using Sequence=std::array<Token,5+MAXLEN>;
struct Pair {Net forward,backward;};
constexpr int CAP=2*BEAM+EXTERNAL;
struct Path {
    Sequence ids{};
    float score=0, exact=0;
};
struct Arc {
    float score;
    Token parent,token;
    bool operator<(const Arc &b) const {
        if(score!=b.score)return score>b.score;
        return token!=b.token?token<b.token:parent<b.parent;
    }
};
struct Beam {
    Path paths[BEAM];
    int size=0;
};

// No mutable state on Pair. One independent, fixed-size session per active
// composition. Corrections may explore several alternative syllable splits.
struct Checkpoint {
    Token history[5]{},py[MAXLEN]{};
    int length=0;
    uint64_t stamp=0;
    Beam steps[MAXLEN],reverse;
};
struct Session {
    Checkpoint branches[4];
    uint64_t clock=0;
    Checkpoint* resume(const Token* left,const Token* py,int n,int& skip){
        Checkpoint* target=branches;
        const Checkpoint* source=nullptr;
        for(auto& c:branches){
            if(c.stamp<target->stamp)target=&c;
            if(!c.length || !std::equal(left,left+5,c.history))continue;
            int i=0;
            while(i<n && i<c.length && c.py[i]==py[i])++i;
            if(i==n && i==c.length){
                skip=n;
                c.stamp=++clock;
                return &c;
            }
            // Hidden state at t sees the next three syllables. Only reuse
            // steps t where the entire [t,t+3] window is identical.
            if(i-3>skip){skip=i-3;source=&c;}
        }
        if(skip && target!=source)std::copy_n(source->steps,skip,target->steps);
        target->length=n;
        target->stamp=++clock;
        std::copy_n(left,5,target->history);
        std::copy_n(py,n,target->py);
        return target;
    }
};

// GCC -fassociative-math evaluated the old per-path reduction as
// (sum + z) - norm. Preserve that rounding for ties even when several paths
// with different totals share one normalization.
inline float extend(float sum,float z,float norm){
#ifdef __ASSOCIATIVE_MATH__
    volatile float tmp=sum+z;
    return tmp-norm;
#else
    return sum+(z-norm);
#endif
}

void generate(const Net& net,const Token* prev,const Token* py,int n,
              int skip,Beam* steps,Beam& finalBeam){
    if(skip==n)return;
    Beam scratch[2];
    const Beam* beam;
    if(skip)beam=&steps[skip-1];
    else{
        scratch[0].size=1;
        std::copy_n(prev,5,scratch[0].paths[0].ids.begin());
        beam=&scratch[0];
    }
    Arc arcs[BEAM*MAXGROUP];
    float zs[BEAM][MAXGROUP],norms[BEAM];
    for(int pos=skip;pos<n;pos++){
        int p=py[pos],lo=net.start[p],hi=net.start[p+1],used=0;
        for(int k=0;k<beam->size;k++){
            Row h{};
            auto& z=zs[k];
            const auto& path=beam->paths[k];
            net.hidden(net.features(path.ids.data()+pos+5,py+pos),h);
            float norm=norms[k]=net.logits(p,h,z);
            for(int i=lo;i<hi;i++){
                // Keep the legacy beam ordering and the exact log probability
                // separately: the two additions have different rounding.
                arcs[used++]={path.score+z[i-lo]-norm,Token(k),Token(i)};
            }
        }
        int keep=std::min(BEAM,used);
        std::partial_sort(arcs,arcs+keep,arcs+used);
        Beam& next=pos==n-1?finalBeam:steps?steps[pos]:scratch[(pos+1)%2];
        next.size=keep;
        for(int k=0;k<keep;k++){
            const Arc &e=arcs[k];
            Path& q=next.paths[k];
            q=beam->paths[e.parent];
            q.ids[pos+5]=e.token;
            q.score=e.score;
            q.exact=extend(q.exact,zs[e.parent][e.token-lo],norms[e.parent]);
        }
        beam=&next;
    }
}

// Score only paths not already covered by this beam. At a given position
// all candidates with identical five-token history share the same logits.
void score(const Net& net,const Token* py,const Sequence* seq,int n,
           int count,float* scores,uint32_t have){
    uint32_t todo=((1u<<count)-1)&~have;
    if(!todo)return;
    for(int k=0;k<count;k++)if(todo&(1u<<k))scores[2*k]=0;
    for(int i=0;i<n;i++){
        int p=py[i],lo=net.start[p];
        uint32_t remaining=todo;
        while(remaining){
            int k=__builtin_ctz(remaining);
            remaining&=remaining-1;
            Row h{};
            float z[MAXGROUP];
            const Token* cur=seq[k].data()+5+i;
            net.hidden(net.features(cur,py+i),h);
            float norm=net.logits(p,h,z);
            scores[k*2]=extend(scores[k*2],z[*cur-lo],norm);
            for(uint32_t bits=remaining;bits;bits&=bits-1){
                int j=__builtin_ctz(bits);
                const Token* other=seq[j].data()+5+i;
                if(!std::equal(cur-5,cur,other-5))continue;
                scores[2*j]=extend(scores[2*j],z[*other-lo],norm);
                remaining&=~(1u<<j);
            }
        }
    }
}
} // namespace

extern "C" Pair* hs_open(const char* left,const char* right,int groupCount,const Token* sizes){
    try {
        if(!left || !right || !sizes || groupCount<=0 || groupCount>1024)return nullptr;
        auto m=std::make_unique<Pair>();
        m->forward.load(left,0,MAGIC,InputStorage::Packed);
        m->backward.load(right,0,MAGIC,InputStorage::Packed);
        const Net& f=m->forward;
        if(f.start!=m->backward.start || groupCount+1!=f.groups) return nullptr;
        for(int g=1;g<f.groups;g++)
            if(f.start[g+1]-f.start[g]!=sizes[g-1])return nullptr;
        return m.release();
    }catch(...){return nullptr;}
}

extern "C" void hs_close(Pair* m){delete m;}

extern "C" Session* hs_beam_new(){return new(std::nothrow) Session;}
extern "C" void hs_beam_free(Session* session){
    if(!session)return;
    // Destroy every checkpoint, including stale tails of shorter branches.
#if defined(__GLIBC__)
    explicit_bzero(session,sizeof(*session));
#else
    auto* bytes=reinterpret_cast<volatile unsigned char*>(session);
    for(size_t i=0;i<sizeof(*session);i++)bytes[i]=0;
#endif
    delete session;
}

// mode 0: all paths, 1: only the winner, 2: score supplied paths without generation.
extern "C" int hs_decode_ex(const Pair* m,const Token* left,int n,const Token* pys,
                            int k,const Token* seeds,int capacity,Token* result,float* scores,
                            Session* session,int mode){
    if(!m || !result || !scores || !pys || !left || !seeds || n<1 || n>MAXLEN ||
       k<0 || k>EXTERNAL || capacity<2*BEAM+k || mode<0 || mode>2)return -1;
    const Net& f=m->forward;
    Token forward[MAXLEN+3]{},reverse[MAXLEN+3]{},none[5]{};
    for(int i=0;i<5;i++)if(left[i]>=f.vocab)return -1;
    for(int i=0;i<n;i++){
        if(!pys[i] || pys[i]>=f.groups)return -1;
        reverse[n-1-i]=forward[i]=pys[i];
    }
    for(int i=0;i<3;i++)reverse[n+i]=f.group[left[4-i]];
    Sequence seq[CAP]{},rev[CAP]{};
    int used=0;
    auto consider=[&](const Token* t){
        for(int j=0;j<used;j++)
            if(std::equal(t,t+n,result+j*n))return j;
        std::copy_n(left,5,seq[used].begin());
        std::copy_n(t,n,seq[used].begin()+5);
        std::reverse_copy(t,t+n,rev[used].begin()+5);
        std::copy_n(t,n,result+used*n);
        return used++;
    };
    for(int j=0;j<k;j++){
        for(int i=0;i<n;i++){
            int id=seeds[j*n+i];
            if(id>=f.vocab || f.group[id]!=pys[i])return -1;
        }
        consider(seeds+j*n);
    }
    uint32_t direct=0,backward=0;
    if(mode!=2){
        int skip=0;
        auto* c=session?session->resume(left,forward,n,skip):nullptr;
        Beam local[2];
        Beam& a=c?c->steps[n-1]:local[0];
        Beam& b=c?c->reverse:local[1];
        generate(f,left,forward,n,skip,c?c->steps:nullptr,a);
        if(skip!=n)generate(m->backward,none,reverse,n,0,nullptr,b);
        for(int i=0;i<a.size;i++){
            const auto& path=a.paths[i];
            int j=consider(path.ids.data()+5);
            direct|=1u<<j;
            scores[j*2]=path.exact;
        }
        for(int i=0;i<b.size;i++){
            const auto& path=b.paths[i];
            Token ids[MAXLEN];
            std::reverse_copy(path.ids.data()+5,path.ids.data()+5+n,ids);
            int j=consider(ids);
            backward|=1u<<j;
            scores[j*2+1]=path.exact;
        }
    }
    score(f,forward,seq,n,used,scores,direct);
    score(m->backward,reverse,rev,n,used,scores+1,backward);
    if(mode==1 && used){
        // The Python adapter compares sums in double precision, stable on ties.
        int best=0;
        for(int j=1;j<used;j++)
            if(double(scores[2*j])+scores[2*j+1]>double(scores[2*best])+scores[2*best+1])best=j;
        if(best){
            std::copy_n(result+n*best,n,result);
            std::copy_n(scores+2*best,2,scores);
        }
        return 1;
    }
    return used;
}

// The Python adapter provides five context slots, n syllables and up to five
// optional incumbent paths. Output rows have n tokens and two log scores.
extern "C" int hs_decode(const Pair* m, const Token* left, int n,const Token* pys,
                         int k,const Token* seeds,int capacity,Token* result,float* scores){
    return hs_decode_ex(m,left,n,pys,k,seeds,capacity,result,scores,nullptr,0);
}
