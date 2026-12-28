// SPDX-License-Identifier: GPL-3.0-or-later
// Fine-tune the encoder on balanced homophone examples and a rejection class.
#include "train_discourse.hpp"

void save(const Network& m,const string& path){
    ofstream f(path,ios::binary);
    auto put=[&](const auto& v){f.write((const char*)&v,sizeof(v));};
    f.write("HSDISC01",8);put(uint32_t(m.index.size()));put(uint32_t(m.words.size()));
    vector<uint32_t> keys(m.index.size());
    for(auto [key,i]:m.index)keys[i]=key;
    for(size_t i=0;i<keys.size();i++){
        put(keys[i]);put(m.gain[i]);
        float limit=.0001f;
        for(float x:m.input[i].x)limit=max(limit,abs(x));
        put(limit/127.f);
        for(float x:m.input[i].x)put(int8_t(lround(127.f*x/limit)));
    }
    for(size_t i=0;i<m.words.size();i++){
        put(uint16_t(m.words[i].size()));
        for(auto c:m.words[i])put(c);
        put(m.bias[i]);put(m.output[i].x);
    }
    if(!f)throw runtime_error("Cannot write model");
}

int main(int argc,char** argv){
    if(argc!=3)return 2;
    string dir=argv[1];
    Converter convert;
    Network m;
    ifstream in(dir+"/pretrained.bin",ios::binary);
    auto get=[&](auto& x){
        if(!in.read((char*)&x,sizeof(x)))throw runtime_error("Truncated pretrained encoder");
    };
    int n;get(n);
    if(n<=0||n>65535)throw runtime_error("Feature count");
    m.input.resize(n);m.gain.resize(n);
    for(int i=0;i<n;i++){
        uint32_t key;get(key);get(m.gain[i]);get(m.input[i].x);
        m.index.emplace(key,i);
    }
    string line;
    m.words.emplace_back();
    ifstream labels(dir+"/labels.txt");
    while(getline(labels,line))m.words.push_back(convert.from_bytes(line));
    int k=m.words.size();
    if(k<=2 || k>512)throw runtime_error("Class count");
    m.output.resize(k);m.bias.resize(k);
    vector<pair<int,Bag>> data;
    ifstream examples(dir+"/fit.tsv");
    while(getline(examples,line)){
        int y=stoi(line);
        if(y<0||y>=k)throw runtime_error("Label");
        auto text=convert.from_bytes(line.substr(line.find('\t')+1));
        auto bag=m.features(text);
        if(bag.n)data.emplace_back(y,bag);
    }
    if(data.empty())throw runtime_error("No examples");
    cout<<"Classes "<<k<<" fit "<<data.size()<<endl;
    Optimizer emb(n),out(k);
    mt19937 rng(17024);
    vector<float> logits(k);
    vector<int> order(data.size());iota(order.begin(),order.end(),0);
    for(int epoch=1;epoch<=stoi(argv[2]);epoch++){
        shuffle(order.begin(),order.end(),rng);
        double loss=0;int correct=0;
        for(int index:order){
            auto [gold,bag]=data[index];
            for(int i=0;i<bag.n;i++)
                if(rng()%100<15)bag.data[i].scale=0;
            float norm;
            Row h=m.hidden(bag,norm);
            for(int i=0;i<k;i++)logits[i]=m.bias[i]+dot(h,m.output[i]);
            auto best=max_element(logits.begin(),logits.end());
            correct+=int(best-logits.begin())==gold;
            float peak=*best,denom=0;
            for(float& x:logits)denom+=x=exp(x-peak);
            loss-=log(max(1e-8f,logits[gold]/denom));
            Row grad{};
            float decay=1.f/(1.f+.10f*epoch);
            for(int i=0;i<k;i++){
                float error=.99f*float(i==gold)+.01f/k-logits[i]/denom;
                axpy(grad,m.output[i],error);
                m.bias[i]+=.025f*decay*error;
                out.add(i,m.output[i],h,.075f*decay,error);
            }
            backprop(bag,h,grad,norm,emb,m.input,.115f*decay);
        }
        cout<<"epoch "<<epoch<<" loss "<<loss/data.size()<<" acc "<<double(correct)/data.size()<<endl;
    }
    save(m,dir+"/discourse.nn");
    Network check;
    check.load(dir+"/discourse.nn");
    if(check.words!=m.words)throw runtime_error("Quantization check");
}
