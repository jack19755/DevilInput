// SPDX-License-Identifier: GPL-3.0-or-later
#include "train_discourse.hpp"
int main(int argc,char** argv){
    if(argc!=3)return 2;
    string dir=argv[1],s;
    Converter convert;
    ifstream in(dir+"/train.txt");
    if(!in)throw runtime_error("Prepare training records first");
    vector<u16string> corpus;
    unordered_map<uint32_t,int> freq;
    while(getline(in,s)){
        corpus.push_back(convert.from_bytes(s));
        char16_t prev=0;
        for(auto c:corpus.back()){
            if(!han(c)){prev=0;continue;}
            ++freq[c];if(prev)++freq[pairKey(prev,c)];prev=c;
        }
    }
    vector<pair<int,uint32_t>> keys;
    for(auto [k,count]:freq)if(count>=8||k<65536)keys.emplace_back(count,k);
    sort(keys.rbegin(),keys.rend());
    keys.resize(min<size_t>(keys.size(),42000));
    Network m;
    mt19937 rng(17423);
    uniform_real_distribution<float> init(-.045f,.045f);
    vector<double> prob;
    int n=int(keys.size());
    m.input.resize(n);m.output.resize(n);
    m.index.reserve(n);
    for(int i=0;i<n;i++){
        auto [count,k]=keys[i];
        m.index[k]=i;
        float weight=clamp(log(3e5f/(count+20))*.22f,.16f,1.25f);
        m.gain.push_back(k<65536?weight:weight*1.2f);
        prob.push_back(k>65535?pow(count,.68):0.);
        for(auto& v:m.input[i].x)v=init(rng);
    }
    freq.clear();
    discrete_distribution<int> sample(prob.begin(),prob.end());
    vector<int> negatives(1<<19);
    for(auto& i:negatives)i=sample(rng);
    Optimizer input(n),output(n);
    vector<size_t> order(corpus.size());iota(order.begin(),order.end(),0);
    cout<<"rows "<<order.size()<<" features "<<n<<endl;
    for(int epoch=1;epoch<=stoi(argv[2]);epoch++){
        shuffle(order.begin(),order.end(),rng);
        double loss=0;
        int examples=0,cross=0;
        for(auto j:order){
            u16string_view t=corpus[j];
            int pos=-1,id=-1;
            size_t sep=t.find(u'。',3);
            bool prior=sep!=t.npos && sep+2<t.size() && rng()%4;
            size_t first=prior?sep+1:0;
            for(int trial=0;trial<5;trial++){
                int k=int(first+rng()%(t.size()-first-1));
                if(!han(t[k])||!han(t[k+1]))continue;
                int r=m.find(pairKey(t[k],t[k+1]));
                if(r<0||rng()%1000>1000*sqrt(2500.f/keys[r].first))continue;
                pos=k;id=r;break;
            }
            if(id<0)continue;
            u16string buffer;
            u16string_view context;
            if(prior){
                auto stop=t.rfind(u'。',pos);
                context=t.substr(0,stop);
            }else{
                int start=max(0,pos-14);
                buffer=t.substr(start,pos-start);
                buffer+=u'。';
                buffer+=t.substr(pos+2,14);
                context=buffer;
            }
            auto bag=m.features(context);
            if(bag.n<3)continue;
            ++examples;cross+=prior;
            float scale;Row h=m.hidden(bag,scale),grad{};
            float lr=.052f/(1+.18f*(epoch-1));
            for(int q=0;q<=7;q++){
                int i=q?negatives[rng()&(negatives.size()-1)]:id;
                if(q&&i==id)continue;
                float v=dot(h,m.output[i]);
                float y=1.f/(1.f+exp(-v));
                float delta=float(q==0)-y;
                loss-=log(max(1e-8f,q?1.f-y:y));
                axpy(grad,m.output[i],delta);
                output.add(i,m.output[i],h,lr,delta);
            }
            backprop(bag,h,grad,scale,input,m.input,lr);
        }
        cout<<"epoch "<<epoch<<" examples "<<examples<<" cross "<<cross
            <<" loss "<<loss/max(1,examples)<<endl;
    }
    ofstream out(dir+"/pretrained.bin",ios::binary);
    auto put=[&](const auto& v){out.write((const char*)&v,sizeof(v));};
    put(n);
    for(int i=0;i<n;i++){put(keys[i].second);put(m.gain[i]);put(m.input[i].x);}
    if(!out)throw runtime_error("Write failed");
}
