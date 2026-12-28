// SPDX-License-Identifier: GPL-3.0-or-later
// Local leave-one-out homophone scoring. All composition state is call-local.
#include "context.hpp"
#include <memory>

namespace {
using namespace contextual;
constexpr int MAX_IN=6, CAP=16;
static_assert(MAX_IN<CAP); // Always retain the pinyin-only seed alongside all incumbents.
using Seq=std::array<Token,2*WINDOW+MAXLEN>;
struct Search {
    const Disambiguator& net;
    int n,count=0;
    Seq py{},history{};
    std::array<Seq,CAP> list{};
    std::array<bool,CAP> scored{};
    std::array<float,CAP> totals{};
    std::array<std::array<float,MAXGROUP>,MAXLEN> bare{};
    Search(const Disambiguator& model,int len):net(model),n(len){}
    int add(const Seq& s) {
        for(int i=0;i<count;i++)if(list[i]==s)return i;
        if(count>=CAP)return -1;
        list[count]=s;
        return count++;
    }
    Token predict(const Seq& s,int i,float* z)const{
        Row h{};
        int j=WINDOW+i,p=py[j],lo=net.start[p],k=net.start[p+1]-lo;
        net.activate(net.evidence(s.data()+j,py.data()+j),h);
        float norm=net.logits(p,h,z);
        for(int a=0;a<k;a++)z[a]-=norm;
        return Token(lo+(std::max_element(z,z+k)-z));
    }
    // Initial predictions conditioned on pinyin only, plus already committed
    // prefix characters. Then generate independent left and right sweeps.
    void generate(){
        Seq plain=history;
        for(int i=0;i<n;i++)plain[WINDOW+i]=predict(history,i,bare[i].data());
        int seed=add(plain);
        float z[MAXGROUP];
        for(int pass=0;pass<2;pass++){
            Seq seq=history;
            for(int j=0;j<n;j++){
                int i=pass?n-1-j:j;
                // The first prediction in either sweep still has only the prefix.
                seq[WINDOW+i]=j?predict(seq,i,z):plain[WINDOW+i];
            }
            add(seq);
        }
        // One parallel and one high-margin-only correction of the incumbent
        // and the pinyin-only seed. Keep the unmodified seeds selectable.
        for(int row:{0,seed}){
            if(scored[row])continue;
            auto seq=list[row];
            Seq all=seq,confident=seq;
            float gain=0;int where=-1;
            for(int i=0;i<n;i++){
                int j=i+WINDOW,lo=net.start[py[j]];
                Token best=predict(seq,i,z);
                // The same masked predictions also score this unmodified seed.
                totals[row]+=z[seq[j]-lo];
                all[j]=best;
                float gap=z[best-lo]-z[seq[j]-lo];
                if(gap>1.0f)confident[j]=best;
                if(gap>gain){gain=gap;where=j;}
            }
            scored[row]=true;
            add(all);add(confident);
            if(where>=0){seq[where]=all[where];add(seq);}
        }
    }
    void evaluate(Token* out,float* scores)const{
        for(int r=0;r<count;r++){
            const auto& s=list[r];
            float z[MAXGROUP],full=totals[r],pinyin=0;
            for(int i=0;i<n;i++){
                int j=WINDOW+i,idx=s[j]-net.start[py[j]];
                if(!scored[r]){
                    predict(s,i,z);
                    full+=z[idx];
                }
                pinyin+=bare[i][idx];
                out[r*n+i]=s[j];
            }
            scores[2*r]=full;scores[2*r+1]=pinyin;
        }
    }
};
} // namespace

extern "C" Disambiguator* context_open(const char* filename,int n,const Token* sizes){
    if(!filename||!sizes||n<1||n>1024)return nullptr;
    try{
        auto model=std::make_unique<Disambiguator>();
        model->load(filename,EXTRA,FORMAT,InputStorage::Packed);
        if(model->groups!=n+1)return nullptr;
        for(int i=1;i<=n;i++)
            if(model->start[i+1]-model->start[i]!=sizes[i-1])return nullptr;
        return model.release();
    }catch(...){return nullptr;}
}
extern "C" void context_close(Disambiguator* model){delete model;}
extern "C" int context_search(const Disambiguator* m,const Token* prev,const Token* syll,int n,
                                const Token* seeds,int k,int capacity,Token* out,float* scores){
    if(!m||!prev||!syll||!seeds||!out||!scores||n<2||n>MAXLEN||k<1||k>MAX_IN||capacity<CAP)return -1;
    try{
        Search search(*m,n);
        for(int j=0;j<WINDOW;j++){
            if(prev[j]>=m->vocab)return -1;
            search.history[j]=prev[j];
            search.py[j]=m->group[prev[j]];
        }
        for(int i=0;i<n;i++){
            if(!syll[i]||syll[i]>=m->groups)return -1;
            search.py[i+WINDOW]=syll[i];
        }
        for(int row=0;row<k;row++){
            Seq s=search.history;
            for(int i=0;i<n;i++){
                Token t=seeds[row*n+i];
                if(t>=m->vocab||m->group[t]!=syll[i])return -1;
                s[WINDOW+i]=t;
            }
            search.add(s);
        }
        search.generate();
        search.evaluate(out,scores);
        return search.count;
    }catch(...){return -1;}
}
