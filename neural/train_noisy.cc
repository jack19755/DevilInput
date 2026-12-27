// SPDX-License-Identifier: GPL-3.0-or-later
#include "transducer.hpp"
#include <chrono>
#include <iostream>
#include <numeric>
#include <random>
#include <sstream>

using namespace noisy;
using Seq=std::vector<Token>;
struct Trainer{
    Model m;
    std::vector<Row> gin,gout;
    std::vector<float> gb;
    std::mt19937 rng{141226};
    float rate=.05f;
    bool backward;
    std::string near[26];
    explicit Trainer(const std::string& folder,bool rev):backward(rev){
        std::ifstream data(folder+"/noisy.tsv");
        std::vector<int> counts;
        std::vector<std::string> sounds;
        std::string sound;
        int count;
        while(data>>sound>>count){sounds.push_back(sound);counts.push_back(count);}
        m.setup(sounds,counts);
        gin.resize(m.in.size());gout.resize(m.out.size());gb.resize(m.out.size());
        std::normal_distribution<float> dist(0,.067f);
        for(auto layer:{&m.in,&m.out})for(auto& row:*layer)for(float& x:row.v)x=dist(rng);
        const std::string rows[]={"qwertyuiop","asdfghjkl","zxcvbnm"};
        int dx[]={0,1,3};
        for(int y=0;y<3;y++)for(int x=0;x<int(rows[y].size());x++)
            for(int j=0;j<3;j++)for(int i=0;i<int(rows[j].size());i++)
                if(std::abs(j-y)<=1&&std::abs(4*(x-i)+dx[y]-dx[j])<=4&&(x!=i||y!=j))
                    near[rows[y][x]-'a']+=rows[j][i];
    }
    std::vector<Seq> corpus(const std::string& path){
        std::ifstream data(path);
        std::vector<Seq> all;
        std::string line;
        while(std::getline(data,line)){
            std::istringstream row(line);
            int t;
            Seq seq(HISTORY,0);
            while(row>>t){
                if(t<1||t>=m.vocab)throw std::runtime_error("Bad token");
                seq.push_back(t);
            }
            if(backward)std::reverse(seq.begin()+HISTORY,seq.end());
            if(seq.size()>HISTORY)all.push_back(std::move(seq));
        }
        if(all.empty())throw std::runtime_error("No training data");
        return all;
    }
    // Synthetic channel. The network never receives the uncorrupted labels
    // as features. Sampling per span permits several errors per utterance.
    std::string corrupt(std::string s,std::mt19937& r){
        int op=r()%100;
        if(op<49||s.size()==1)return s;
        if(op<68){s.resize(1);return s;}
        int i=r()%s.size();
        if(op<78)s.erase(i,1);
        else if(op<83&&s.size()>2)s.erase(r()%(s.size()-1),2);
        else if(op<89)std::swap(s[i==0?1:i-1],s[i]);
        else if(op<94)s.insert(i,1,s[i]);
        else {
            const auto& keys=near[s[i]-'a'];
            char key=keys[r()%keys.size()];
            if(op<98)s[i]=key;else s.insert(i,1,key);
        }
        return s;
    }
    void update(Row& w,Row& acc,const Row& delta,float factor){
        for(int k=0;k<H;k++){
            float d=delta.v[k]*factor;
            acc.v[k]+=d*d;
            w.v[k]+=rate*d/std::sqrt(.06f+acc.v[k]);
        }
    }
    double branch(int lo,int hi,int target,const Row& h,Row& grad,bool train){
        if(hi-lo==1)return 0;
        float z[MAXGROUP];
        m.logp(lo,hi,h,z);
        if(train)for(int i=lo;i<hi;i++){
            float d=(i==target?1.f:0.f)-std::exp(z[i-lo]);
            if(std::abs(d)<.00005f)continue;
            for(int k=0;k<H;k++)grad.v[k]+=d*m.out[i].v[k];
            update(m.out[i],gout[i],h,d);
            gb[i]+=d*d;
            m.bias[i]+=rate*d/std::sqrt(.06f+gb[i]);
        }
        return -z[target-lo];
    }
    double run(const Seq& seq,std::mt19937& r,bool train){
        std::string raw;
        std::vector<size_t> cut{0};
        for(size_t i=HISTORY;i<seq.size();i++){
            auto letters=corrupt(m.py[m.group[seq[i]]],r);
            if(backward)std::reverse(letters.begin(),letters.end());
            raw+=letters;
            cut.push_back(raw.size());
        }
        const View v=raw;
        double loss=0;
        for(size_t j=1;j<cut.size();j++){
            auto ptr=&seq[HISTORY+j-1];
            int t=*ptr,p=m.group[t],a=m.initial(p);
            const auto f=features(m.vocab,ptr,v.substr(cut[j-1],cut[j]-cut[j-1]),v.substr(cut[j]));
            Row h{},grad{};
            m.activate(f,h);
            loss+=branch(m.initials(),m.initials()+FIRST,m.initials()+a,h,grad,train);
            loss+=branch(m.vocab+m.ranges[a],m.vocab+m.ranges[a+1],m.vocab+p,h,grad,train);
            loss+=branch(m.starts[p],m.starts[p+1],t,h,grad,train);
            if(train){
                for(int k=0;k<H;k++)grad.v[k]*=1-h.v[k]*h.v[k];
                for(int j=0;j<f.n;j++){
                    int i=f.rows[j];
                    update(m.in[i],gin[i],grad,f.weights[j]);
                }
            }
        }
        return loss;
    }
};
int main(int argc,char** argv){
    if(argc!=5)return 2;
    auto started=std::chrono::steady_clock::now();
    std::string folder=argv[1],output=argv[4];
    Trainer t(folder,std::string(argv[2])=="rev");
    auto train=t.corpus(folder+"/train.ids"),dev=t.corpus(folder+"/dev.ids");
    int total=0,n=0;
    auto& m=t.m;
    for(auto& seq:train)for(size_t i=HISTORY;i<seq.size();i++){
        int id=seq[i],p=m.group[id];
        m.bias[id]++;m.bias[m.vocab+p]++;m.bias[m.initials()+m.initial(p)]++;
        total++;
    }
    for(float& b:m.bias)b=.68f*std::log(b+.1f);
    for(auto& seq:dev)n+=seq.size()-HISTORY;
    std::cout<<argv[2]<<" tokens="<<total<<" dev="<<n<<" sequences="<<train.size()<<" vocab="<<m.vocab<<std::endl;
    std::vector<int> order(train.size());
    std::iota(order.begin(),order.end(),0);
    double best=1e30;
    for(int epoch=1;epoch<=std::atoi(argv[3]);epoch++){
        std::shuffle(order.begin(),order.end(),t.rng);
        t.rate=.046f/std::sqrt(1+.15f*(epoch-1));
        for(int i:order)t.run(train[i],t.rng,true);
        double loss=0;
        std::mt19937 fixed(18227);
        for(auto& seq:dev)loss+=t.run(seq,fixed,false);
        std::cout<<argv[2]<<" epoch="<<epoch<<" nll="<<loss/n;
        if(loss<best){
            best=loss;
            m.save(output+".new",t.backward);
            if(std::rename((output+".new").c_str(),output.c_str()))return 3;
            std::cout<<" saved";
        }
        std::cout<<" seconds="<<std::chrono::duration<double>(std::chrono::steady_clock::now()-started).count()<<std::endl;
    }
}
