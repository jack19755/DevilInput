// SPDX-License-Identifier: GPL-3.0-or-later
// The immutable n-gram index has no query cache or editor state.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <memory>
#include <unordered_map>
#include <vector>

namespace {
struct Item {uint32_t ch,count;};
struct Group {uint32_t offset,size,total;};
struct Table {
    std::unordered_map<uint64_t, Group> groups;
    std::vector<Item> entries;
    std::array<uint32_t,65536> single{};
    double denominator=0;

    bool build(const char* data,size_t len){
        if(!data||len<24||len>64*1024*1024)return false;
        groups.reserve(len/32);
        entries.reserve(len/16);
        while(len){
            uint64_t key;uint32_t support,n;
            if(len<16)return false;
            std::memcpy(&key,data,8);std::memcpy(&support,data+8,4);
            std::memcpy(&n,data+12,4);
            data+=16;len-=16;
            if(!n||n>65535||n>len/8||!support)return false;
            if(!groups.emplace(key,Group{uint32_t(entries.size()),n,support}).second)return false;
            uint32_t previous=0;
            for(uint32_t i=0;i<n;i++){
                Item e;
                std::memcpy(&e.ch,data,4);std::memcpy(&e.count,data+4,4);
                if(e.ch<=previous||e.ch>=65536||!e.count)return false;
                previous=e.ch;
                if(!key)single[e.ch]=e.count;
                entries.push_back(e);
                data+=8;len-=8;
            }
            if(!key)denominator=double(support)+n;
        }
        return denominator>0;
    }

    double logp(uint32_t c,uint64_t context)const{
        double p=((c<65536?single[c]:0)+.5)/denominator;
        for(uint64_t mask=0xffff;context;mask=(mask<<16)|0xffff){
            const uint64_t suffix=context&mask;
            auto it=groups.find(suffix);
            if(it!=groups.end()){
                const auto& g=it->second;
                auto a=entries.begin()+g.offset,b=a+g.size;
                auto hit=std::lower_bound(a,b,c,[](const Item& x,uint32_t ch){return x.ch<ch;});
                if(hit!=b&&hit->ch==c){
                    const double k=12.+std::sqrt(double(g.total));
                    p=(hit->count+k*p)/(g.total+k);
                }
            }
            if(context==suffix)break;
        }
        return std::log(p);
    }

    static uint64_t key(const wchar_t* left){
        uint64_t v=0;
        for(;*left;left++)v=v<<16|uint16_t(*left);
        return v;
    }
};
}
extern "C" void* ngram_open(const char* bytes,size_t len){
    try{
        auto p=std::make_unique<Table>();
        if(p->build(bytes,len))return p.release();
    }catch(...){}
    return nullptr;
}
extern "C" void ngram_close(void* model){delete static_cast<Table*>(model);}
extern "C" double ngram_sentence(const void* handle,const wchar_t* left,const wchar_t* text){
    auto model=static_cast<const Table*>(handle);
    if(!model||!left||!text)return 0;
    auto key=Table::key(left);
    double sum=0;
    for(;*text;text++){
        sum+=model->logp(*text,key);
        key=key<<16|uint16_t(*text);
    }
    return sum;
}
extern "C" double ngram_boundary(const void* handle,const wchar_t* left,
                                 const wchar_t* word,const wchar_t* right){
    auto model=static_cast<const Table*>(handle);
    if(!model||!left||!word||!right)return 0;
    double delta=0;
    if(*left){
        auto before=Table::key(left);
        uint64_t alone=0;
        for(int i=0;i<2&&word[i];i++){
            delta+=model->logp(word[i],before)-model->logp(word[i],alone);
            before=before<<16|uint16_t(word[i]);
            alone=alone<<16|uint16_t(word[i]);
        }
    }
    if(*right)delta+=model->logp(*right,Table::key(word))-model->logp(*right,0);
    return std::clamp(delta,0.,2.7);
}
