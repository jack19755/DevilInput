// SPDX-License-Identifier: GPL-3.0-or-later
// Learned token averages with clause recency, followed by a nonlinear classifier.
// All input buffers are call-local. The installed network contains no sentences.
#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace discourse {
constexpr int D=48, LIMIT=32;
struct alignas(32) Row {float x[D]{};};
struct Bag {
    struct Part {int id; float scale;};
    Part data[LIMIT*2]{};
    int n=0;
    void add(int i,float w){if(i>=0)data[n++]={i,w};}
};
inline bool han(char16_t c){return c>=0x4e00&&c<=0x9fff;}
inline uint32_t pairKey(char16_t a,char16_t b){return (uint32_t(a)<<16)|b;}
inline float dot(const Row& a,const Row& b){
    float sum=0;
    for(int i=0;i<D;i++)sum+=a.x[i]*b.x[i];
    return sum;
}
inline void axpy(Row& a,const Row& b,float value){
    for(int i=0;i<D;i++)a.x[i]+=b.x[i]*value;
}
struct Network {
    std::unordered_map<uint32_t,int> index;
    std::vector<float> gain,bias;
    std::vector<Row> input,output;
    std::vector<std::u16string> words;
    int find(uint32_t code) const {
        auto j=index.find(code);return j==index.end()?-1:j->second;
    }
    Bag features(std::u16string_view context) const {
        Bag b;
        float age=1.f;
        char16_t next=0;
        int n=0;
        for(size_t pos=context.size();pos && n<LIMIT;){
            char16_t c=context[--pos];
            if(!han(c)){
                if(next)age*=.72f;
                next=0;
                continue;
            }
            int ch=find(c);
            if(ch>=0)b.add(ch,age*gain[ch]);
            if(next){
                int bi=find(pairKey(c,next));
                if(bi>=0)b.add(bi,age*gain[bi]);
            }
            next=c;
            ++n;
        }
        return b;
    }
    Row hidden(const Bag& b,float& scale) const {
        Row h{};
        float norm=1.f;
        for(int j=0;j<b.n;j++){
            auto part=b.data[j];
            norm+=part.scale*part.scale;
            axpy(h,input[part.id],part.scale);
        }
        scale=1.f/std::sqrt(norm);
        for(float& v:h.x)v=std::tanh(v*scale);
        return h;
    }
    std::vector<float> predict(std::u16string_view history) const {
        float scale;
        Row h=hidden(features(history),scale);
        std::vector<float> logits=bias;
        for(size_t i=0;i<logits.size();i++)logits[i]+=dot(h,output[i]);
        return logits;
    }
    void load(const std::string& path){
        std::ifstream f(std::filesystem::u8path(path),std::ios::binary);
        auto bad=[](){throw std::runtime_error("Invalid discourse network");};
        auto get=[&](auto& v){if(!f.read(reinterpret_cast<char*>(&v),sizeof(v)))bad();};
        char magic[8];get(magic);
        uint32_t n,k;get(n);get(k);
        if(std::string_view(magic,8)!="HSDISC01"||n<1||n>65535||k<3||k>512)bad();
        index.clear();index.reserve(n);input.resize(n);gain.resize(n);
        for(uint32_t i=0;i<n;i++){
            uint32_t key;get(key);get(gain[i]);
            float factor;get(factor);
            int8_t q[D];get(q);
            if(!index.emplace(key,int(i)).second || !(gain[i]>0 && gain[i]<10)
                    || !(factor>=0 && factor<1))bad();
            for(int j=0;j<D;j++)input[i].x[j]=factor*q[j];
        }
        words.resize(k);output.resize(k);bias.resize(k);
        for(uint32_t i=0;i<k;i++){
            uint16_t length;get(length);
            if(length>8||((length==0)!=(i==0)))bad();
            words[i].resize(length);
            for(auto& c:words[i]){get(c);if(!han(c))bad();}
            get(bias[i]);get(output[i].x);
            if(!(std::abs(bias[i])<100))bad();
            for(auto x:output[i].x)if(!(std::abs(x)<100))bad();
        }
        if(f.peek()!=EOF)bad();
    }
};
}
