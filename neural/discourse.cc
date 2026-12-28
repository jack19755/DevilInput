// SPDX-License-Identifier: GPL-3.0-or-later
#include "discourse.hpp"
#include <memory>

extern "C" {
void* discourse_open(const char* path,const char16_t* names,int size,int count){
    try{
        if(!path||!names||size<1||size>4096||count<2||count>512)return nullptr;
        auto n=std::make_unique<discourse::Network>();
        n->load(path);
        if(int(n->words.size())!=count)return nullptr;
        std::u16string actual;
        for(const auto& w:n->words){actual+=w;actual+=u'\0';}
        if(actual!=std::u16string_view(names,size))return nullptr;
        return n.release();
    }catch(...){return nullptr;}
}
void discourse_close(void* handle){delete static_cast<discourse::Network*>(handle);}
int discourse_predict(const void* handle,const char16_t* past,int size,float* result,int cap){
    try{
        auto n=static_cast<const discourse::Network*>(handle);
        if(!n||!past||!result||size<1||size>64||int(n->words.size())!=cap)return 0;
        auto logits=n->predict(std::u16string_view(past,size));
        std::copy(logits.begin(),logits.end(),result);
        return cap;
    }catch(...){return 0;}
}
}
