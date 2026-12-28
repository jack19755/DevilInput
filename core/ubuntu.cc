// SPDX-License-Identifier: GPL-3.0-or-later
// Narrow C ABI for IBus. The shared decoder is independent of libpinyin and GLib.
#include "decoder.hpp"
#include <algorithm>
#include <cstring>
namespace {
using namespace std;
using namespace devil;
using Core=Decoder;
struct Entry {wchar_t text[33]; uint32_t used,full;};
}

// 0 = lexical, 1 = standalone, 2 = high-confidence network consensus,
// 3 = word lattice and selectable prefixes for the host reranker.
extern "C" void* devil_open(const char* dir,int priors){
    try{return dir?new Core(dir,priors!=0):nullptr;}catch(...){return nullptr;}
}
extern "C" const void* devil_speller(const Core* p){return p?p->speller():nullptr;}
extern "C" void devil_close(Core* p){delete p;}
extern "C" int devil_query(const Core* p,const char* code,const wchar_t* prefix,int mode,
                           Entry* out,int capacity,char* spelling,size_t size,
                           const void* pair,const void* masked,void* beam){
    if(!p||!code||!out||!spelling||capacity<=0||size<193)return -1;
    try{
        string raw=code;
        if(raw.empty()||raw.size()>96||raw.find_first_not_of("abcdefghijklmnopqrstuvwxyz'")!=raw.npos)return 0;
        Page page;
        if(mode==0){
            page=p->lexical(raw);
        }else if(mode==1){
            page.choices=p->lookup(raw,prefix?prefix:L"");
            page.spelling=raw;
        }else if(mode==2){
            page=p->consensus(raw,prefix?prefix:L"",Networks{pair,masked,beam});
        }else if(mode==3){
            page=p->graph(raw,prefix?prefix:L"");
        }else return -1;
        if(page.spelling.size()>=size)return -1;
        memcpy(spelling,page.spelling.c_str(),page.spelling.size()+1);
        int count=0;
        for(const auto& choice:page.choices){
            if(count>=capacity)break;
            size_t n=choice.text.size();
            if(!n||n>32||!choice.used||choice.used>raw.size())return -1;
            auto& entry=out[count++];
            copy_n(choice.text.c_str(),n+1,entry.text);
            entry.used=choice.used;
            entry.full=choice.sentence||(mode==1&&choice.used==raw.size()&&choice.hint.empty());
        }
        return count;
    }catch(...){return -1;}
}
