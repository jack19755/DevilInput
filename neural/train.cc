// SPDX-License-Identifier: GPL-3.0-or-later
#include "net.hpp"
#include <chrono>
#include <iostream>
#include <numeric>
#include <random>
#include <sstream>

using namespace hsmw;
struct Sample {
    std::vector<Token> ids,syllables;
};
std::vector<Sample> corpus(const std::string& path,const Net& net,bool reverse){
    std::ifstream in(path);
    std::vector<Sample> all;
    std::string line;
    while(std::getline(in,line)){
        Sample s;
        s.ids.resize(5);
        std::istringstream input(line);
        int t;
        while(input>>t){
            if(t<1 || t>=net.vocab)throw std::runtime_error("Bad token");
            s.ids.push_back(t);
        }
        if(reverse)std::reverse(s.ids.begin()+5,s.ids.end());
        for(Token i:s.ids)s.syllables.push_back(net.group[i]);
        s.syllables.resize(s.ids.size()+3);
        if(s.ids.size()>5)all.push_back(std::move(s));
    }
    if(all.empty())throw std::runtime_error("Missing corpus");
    return all;
}

struct Trainer {
    Net net;
    std::vector<Row> gradIn,gradOut;
    std::vector<float> gradB;
    std::mt19937 rng{202612};
    float rate=.05f;

    void setup(const std::string &folder){
        std::ifstream in(folder+"/groups.txt");
        int x;
        std::vector<int> sizes;
        while(in>>x)sizes.push_back(x);
        net.create(sizes);
        gradIn.resize(net.input.size());gradOut.resize(net.vocab);gradB.resize(net.vocab);
        std::normal_distribution<float> init{0,.065f};
        for(auto *layer:{&net.input,&net.output})
            for(auto& r:*layer)for(float& value:r.v)value=init(rng);
    }
    static inline void update(Row& w, Row& acc, const Row& delta, float factor,float lr){
        for(int k=0;k<H;k++){
            float g=factor*delta.v[k];
            acc.v[k]+=g*g;
            w.v[k]+=lr*g/std::sqrt(.04f+acc.v[k]);
        }
    }
    // Cross-entropy within the input syllable. The normalization contains
    // every legal output for that syllable, without negative sampling.
    void learn(const Sample& s){
        for(int i=5;i<int(s.ids.size());i++){
            int correct=s.ids[i],p=net.group[correct];
            const auto f=net.features(&s.ids[i],&s.syllables[i]);
            int lo=net.start[p],hi=net.start[p+1];
            if(hi-lo<2)continue;
            Row h{},grad{};
            net.hidden(f,h);
            float z[MAXGROUP];
            float norm=net.logits(p,h,z);
            for(int j=lo;j<hi;j++){
                float d=(j==correct?1.f:0.f)-std::exp(z[j-lo]-norm);
                if(std::abs(d)<.000025f) continue;
                Row &w=net.output[j];
                for(int k=0;k<H;k++)grad.v[k]+=w.v[k]*d;
                update(w,gradOut[j],h,d,rate);
                gradB[j]+=d*d;
                net.bias[j]+=rate*d/std::sqrt(.04f+gradB[j]);
            }
            for(int k=0;k<H;k++)grad.v[k]*=1-h.v[k]*h.v[k];
            for(int j=0;j<9;j++){
                int r=f.rows[j];
                update(net.input[r],gradIn[r],grad,Net::scale(j),rate);
            }
        }
    }
    double check(const std::vector<Sample>& heldout){
        double total=0;
        int count=0,ok=0;
        for(const auto& s:heldout){
            for(int i=5;i<int(s.ids.size());i++){
                const auto f=net.features(&s.ids[i],&s.syllables[i]);
                int t=s.ids[i],p=net.group[t];
                Row h{};
                float z[MAXGROUP];
                net.hidden(f,h);
                float norm=net.logits(p,h,z);
                total+=norm-z[t-net.start[p]];
                ok+=std::max_element(z,z+net.start[p+1]-net.start[p])-z==t-net.start[p];
                ++count;
            }
        }
        std::cout<<" dev_tokens="<<count<<" nll="<<total/count<<" token_accuracy="<<double(ok)/count;
        return total/count;
    }
};
int main(int argc,char **argv){
    if(argc!=5){std::cerr<<"train DIR fwd|rev EPOCHS OUTPUT\n";return 2;}
    auto start=std::chrono::steady_clock::now();
    std::string folder=argv[1];
    bool reverse=std::string(argv[2])=="rev";
    Trainer t;
    t.setup(folder);
    auto data=corpus(folder+"/train.ids",t.net,reverse);
    auto dev=corpus(folder+"/dev.ids",t.net,reverse);
    std::vector<int> order(data.size());
    std::iota(order.begin(),order.end(),0);
    std::vector<float> counts(t.net.vocab,0);
    int tokens=0;
    for(auto& s:data)for(size_t i=5;i<s.ids.size();i++) {++counts[s.ids[i]]; ++tokens;}
    for(int j=1;j<t.net.vocab;j++)t.net.bias[j]=.65f*std::log(.2f+counts[j]);
    std::cout<<argv[2]<<" tokens="<<tokens<<" sequences="<<data.size()<<" vocab="<<t.net.vocab<<" groups="<<t.net.groups<<std::endl;
    double best=1e20;
    int stale=0;
    for(int epoch=1;epoch<=std::atoi(argv[3]);++epoch){
        std::shuffle(order.begin(),order.end(),t.rng);
        t.rate=.052f/std::sqrt(1+.12f*(epoch-1));
        for(int i:order)t.learn(data[i]);
        std::cout<<argv[2]<<" epoch="<<epoch;
        double nll=t.check(dev);
        if(nll<best-.0001){
            best=nll; stale=0;
            std::string path=argv[4];
            t.net.save(path+".new");
            if(std::rename((path+".new").c_str(),path.c_str())!=0)throw std::runtime_error("Rename failed");
            std::cout<<" saved";
        }else ++stale;
        std::cout<<" seconds="<<std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count()<<std::endl;
        if(stale>=2)break;
    }
}
