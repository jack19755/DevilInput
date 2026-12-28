// SPDX-License-Identifier: GPL-3.0-or-later
// Aligned neural transducer. Each nonempty, possibly corrupted span emits a
// Hanzi token. Hierarchical softmax partitions the outputs by reading to
// reduce the cost of normalizing over 8830 classes. No gold reading in x.
#pragma once
#include <filesystem>
#include "net.hpp"
#include <string_view>

namespace noisy {
using namespace hsmw;
using View=std::string_view;
constexpr int HISTORY=8, HASH=8192, A=27, FIRST=26;
constexpr int LETTER=HASH, PAIR=LETTER+12*A, BASE=PAIR+4*A*A;
constexpr uint32_t ID=0x34314d48;
struct Features14 {
    int rows[28], n=0;
    float weights[28];
    void add(int row,float w=1){rows[n]=row; weights[n++]=w;}
};
inline unsigned alpha(char c){return c-'a'+1;}
inline Features14 spanFeatures(View span,View after){
    Features14 f;
    unsigned key=0;
    for(char c:span)key=key*31+alpha(c);
    f.add(key%HASH,1.25f);
    auto letter=[](View v,size_t i){return i<v.size()?alpha(v[i]):0u;};
    for(int i=0;i<5;i++)f.add(LETTER+i*A+letter(span,i),i==0?1.f:.68f);
    f.add(LETTER+5*A+alpha(span.back()),.7f);
    f.add(LETTER+6*A+span.size(),.5f);
    for(int i=0;i<5;i++)f.add(LETTER+(7+i)*A+letter(after,i),i==0?.9f:.48f);
    for(int i=0;i<2;i++){
        f.add(PAIR+i*A*A+letter(span,i)*A+letter(span,i+1),.65f);
        f.add(PAIR+(2+i)*A*A+letter(after,i)*A+letter(after,i+1),i==0?.85f:.52f);
    }
    return f;
}
inline void appendHistory(Features14& f,int vocab,const Token* before){
    for(int i=0;i<HISTORY;i++){
        Token t=before[-1-i];
        if(t||i<2)f.add(BASE+std::min(i,3)*vocab+t,i==0?1.3f:i==1?1.05f:i==2?.85f:i<5?.5f:.22f);
    }
}
inline Features14 features(int vocab,const Token* before,View span,View after){
    Features14 f=spanFeatures(span,after);
    appendHistory(f,vocab,before);
    return f;
}
struct Model {
    int vocab=1, groups=1;
    std::vector<std::string> py{""};
    std::vector<int> starts{0},group{0};
    std::array<int,FIRST+1> ranges{};
    std::vector<Row> in,out;
    std::vector<PackedRow> packed;
    std::vector<float> bias;

    void setup(const std::vector<std::string>& sounds,const std::vector<int>& counts,InputStorage storage=InputStorage::Float){
        if(sounds.empty()||sounds.size()>=512||counts.size()!=sounds.size())
            throw std::runtime_error("Invalid vocabulary");
        int first=0;
        for(size_t i=0;i<sounds.size();i++){
            const auto& s=sounds[i];
            if(s.empty()||s.size()>6||s.find_first_not_of("abcdefghijklmnopqrstuvwxyz")!=s.npos||
               counts[i]<1||counts[i]>MAXGROUP||vocab+counts[i]>MAXVOCAB||s<=py.back())
                throw std::runtime_error("Bad token group");
            while(first<=s[0]-'a')ranges[first++]=groups;
            py.push_back(s);
            starts.push_back(vocab);
            vocab+=counts[i];
            group.insert(group.end(),counts[i],groups++);
        }
        while(first<=FIRST)ranges[first++]=groups;
        starts.push_back(vocab);
        in.resize(storage==InputStorage::Packed?0:BASE+4*vocab);
        packed.resize(storage==InputStorage::Packed?BASE+4*vocab:0);
        out.resize(vocab+groups+FIRST);
        bias.resize(out.size());
    }
    int initial(int p)const{return py[p][0]-'a';}
    int initials()const{return vocab+groups;}
    void accumulate(const Features14& f,Row& h)const{
        if(!packed.empty())addPacked(h,packed,f.rows,f.weights,f.n);
        else for(int j=0;j<f.n;j++){
            const auto& r=in[f.rows[j]];
            for(int k=0;k<H;k++)h.v[k]+=r.v[k]*f.weights[j];
        }
    }
    void activate(const Features14& f,Row& h)const{
        accumulate(f,h);
        for(float& x:h.v)x=std::tanh(x);
    }
    // Normalized log probabilities for one branch of the output tree.
    void logp(int lo,int hi,const Row& h,float* dst)const{
        float maximum=-1e20f;
        for(int i=lo;i<hi;i++){
            float x=0;
            for(int k=0;k<H;k++)x+=h.v[k]*out[i].v[k];
            dst[i-lo]=x+bias[i];
            maximum=std::max(maximum,dst[i-lo]);
        }
        float sum=0;
        for(int i=0;i<hi-lo;i++)sum+=std::exp(dst[i]-maximum);
        float z=maximum+std::log(sum);
        for(int i=0;i<hi-lo;i++)dst[i]-=z;
    }
    void save(const std::string& path,int direction)const{
        if(!packed.empty())throw std::logic_error("Cannot save inference model");
        std::ofstream file(path,std::ios::binary);
        auto write=[&](const auto& x){file.write(reinterpret_cast<const char*>(&x),sizeof x);};
        write(ID);write(H);write(direction);write(groups);
        for(int i=1;i<groups;i++){
            char word[8]{};
            std::copy(py[i].begin(),py[i].end(),word);
            write(word);write(starts[i+1]-starts[i]);
        }
        for(auto layer:{&in,&out})for(const auto& row:*layer){
            float scale=1e-8;
            for(float x:row.v)scale=std::max(scale,std::abs(x)/127);
            write(scale);
            int8_t q[H];
            for(int j=0;j<H;j++)q[j]=int8_t(std::lround(row.v[j]/scale));
            write(q);
        }
        for(float x:bias)write(x);
        file.close();
        if(!file)throw std::runtime_error("Cannot save noisy model");
    }
    void load(const char* path,int direction,InputStorage storage=InputStorage::Float){
        std::ifstream file(std::filesystem::u8path(path),std::ios::binary);
        auto read=[&](auto& x){
            if(!file.read(reinterpret_cast<char*>(&x),sizeof x))
                throw std::runtime_error("Incomplete noisy model");
        };
        uint32_t tag;int h,dir,n;
        read(tag);read(h);read(dir);read(n);
        if(tag!=ID||h!=H||dir!=direction||n<2||n>512)throw std::runtime_error("Bad model");
        std::vector<int> counts(n-1);
        std::vector<std::string> sounds;
        for(int& count:counts){
            char word[8];read(word);read(count);
            sounds.emplace_back(word,std::find(word,word+8,0));
        }
        setup(sounds,counts,storage);
        readWeights(read,packed,in,out,[](float s){
            if(!(s>0 && s<10.f))throw std::runtime_error("Invalid weight scale");
        });
        for(float& x:bias){read(x);if(!(x>=-100&&x<=100))throw std::runtime_error("Invalid bias");}
        if(file.peek()!=EOF)throw std::runtime_error("Bad size");
    }
};
} // namespace
