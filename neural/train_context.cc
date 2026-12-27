// SPDX-License-Identifier: GPL-3.0-or-later
#include "context.hpp"
#include <iostream>
#include <chrono>
#include <numeric>
#include <random>
using namespace contextual;

struct Corpus {
    std::vector<Token> chars,py;
    std::vector<std::pair<int,int>> rows;
    int targets=0;
    Corpus(const std::string& path,const Disambiguator& m){
        std::ifstream in(path,std::ios::binary);
        if(!in)throw std::runtime_error("Missing tokenized corpus");
        chars.resize(WINDOW);
        Token length;
        while(in.peek()!=EOF){
            if(!in.read((char*)&length,2)||length<2||length>96)
                throw std::runtime_error("Invalid span length");
            int start=chars.size();
            rows.push_back({start,length});
            chars.resize(start+length+WINDOW);
            if(!in.read((char*)&chars[start],length*2))throw std::runtime_error("Truncated span");
            targets+=length;
        }
        if(!targets)throw std::runtime_error("Empty corpus");
        py.reserve(chars.size());
        for(int c:chars){
            if(c>=m.vocab)throw std::runtime_error("Unknown token");
            py.push_back(m.group[c]);
        }
    }
};

struct Trainer{
    Disambiguator net;
    std::vector<Row> gx,gy;
    std::vector<float> gb;
    std::mt19937 rng{1601};
    float rate=.047f;

    void setup(const std::string& folder){
        std::ifstream in(folder+"/groups.txt");
        std::vector<int> counts;
        for(int n;in>>n;)counts.push_back(n);
        net.create(counts,EXTRA);
        gx.resize(net.input.size());
        gy.resize(net.vocab);gb.resize(net.vocab);
        std::normal_distribution<float> init(0,.059f);
        for(auto layer:{&net.input,&net.output})
            for(auto& r:*layer)for(float& x:r.v)x=init(rng);
    }
    inline void adagrad(Row& w,Row& acc,const Row& grad,float scale){
        for(int k=0;k<H;k++){
            float delta=grad.v[k]*scale;
            acc.v[k]+=delta*delta;
            w.v[k]+=rate*delta/std::sqrt(.06f+acc.v[k]);
        }
    }
    void learn(int t,const Evidence& e){
        int p=net.group[t],lo=net.start[p],hi=net.start[p+1];
        if(hi-lo<=1)return;
        Row h{},grad{};
        float scores[MAXGROUP];
        net.activate(e,h);
        float z=net.logits(p,h,scores);
        for(int k=lo;k<hi;k++){
            float d=(k==t?1.f:0.f)-std::exp(scores[k-lo]-z);
            if(std::abs(d)<.00008f)continue;
            auto& w=net.output[k];
            for(int i=0;i<H;i++)grad.v[i]+=d*w.v[i];
            adagrad(w,gy[k],h,d);
            gb[k]+=d*d;
            net.bias[k]+=rate*d/std::sqrt(.06f+gb[k]);
        }
        for(int i=0;i<H;i++)grad.v[i]*=1-h.v[i]*h.v[i];
        for(int j=0;j<e.n;j++){
            int a=e.rows[j];
            adagrad(net.input[a],gx[a],grad,e.weights[j]);
        }
    }
    double check(const Corpus& data,uint32_t mask)const{
        int hit=0;
        double loss=0;
        for(auto [start,n]:data.rows){
            for(int j=start;j<start+n;j++){
                int t=data.chars[j],p=data.py[j],lo=net.start[p],hi=net.start[p+1];
                auto e=net.evidence(&data.chars[j],&data.py[j],mask);
                Row h{};
                float scores[MAXGROUP];
                net.activate(e,h);
                float z=net.logits(p,h,scores);loss+=z-scores[t-lo];
                hit+=std::max_element(scores,scores+(hi-lo))-scores==t-lo;
            }
        }
        std::cout<<" acc="<<double(hit)/data.targets<<" nll="<<loss/data.targets;
        return loss/data.targets;
    }
};
int main(int argc,char** argv){
    if(argc!=4)return 2;
    auto start=std::chrono::steady_clock::now();
    auto seconds=[&](){return std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count();};
    Trainer t;
    std::string folder=argv[1],path=argv[3];
    t.setup(folder);
    Corpus train(folder+"/train.ids",t.net),dev(folder+"/dev.ids",t.net);
    for(Token x:train.chars)if(x)t.net.bias[x]++;
    for(float& b:t.net.bias)b=.7f*std::log(.15f+b);
    std::cout<<"targets="<<train.targets<<" spans="<<train.rows.size()<<" dev="<<dev.targets<<" rows="<<t.net.input.size()<<std::endl;
    std::vector<int> order(train.rows.size());
    std::iota(order.begin(),order.end(),0);
    double best=1e20;
    for(int epoch=1;epoch<=std::atoi(argv[2]);epoch++){
        std::shuffle(order.begin(),order.end(),t.rng);
        t.rate=.047f/std::sqrt(1.f+.12f*(epoch-1));
        int progress=0;
        for(int i:order){
            auto [a,n]=train.rows[i];
            for(int j=a;j<a+n;j++){
                // Randomly erase every contextual Hanzi in 1/5 of examples,
                // otherwise erase individual neighbours with probability 1/4.
                uint32_t mask=t.rng()%5==0?~0u:(t.rng()&t.rng());
                t.learn(train.chars[j],t.net.evidence(&train.chars[j],&train.py[j],mask));
            }
            if(++progress%300000==0)std::cerr<<"epoch="<<epoch<<" rows="<<progress<<" elapsed="<<seconds()<<std::endl;
        }
        std::cout<<"epoch="<<epoch<<" hanzi";
        double loss=t.check(dev,0);
        std::cout<<" pinyin";
        loss+=t.check(dev,~0u);
        if(loss<best){
            best=loss;
            t.net.save(path+".new",FORMAT);
            if(std::rename((path+".new").c_str(),path.c_str()))return 3;
            std::cout<<" saved";
        }
        std::cout<<" elapsed="<<seconds()<<std::endl;
    }
}
