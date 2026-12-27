// SPDX-License-Identifier: GPL-3.0-or-later
#include "speller.hpp"
using namespace channel;
extern "C" void* spell_open(const char* path,const unsigned char* digest){
    try {if(path && digest)return new Speller(path,digest);}catch(...){}
    return nullptr;
}
extern "C" void spell_close(void* handle){delete static_cast<Speller*>(handle);}
extern "C" int spell_suggest(void* handle,const char* raw,int cap,float* scores,uint16_t* ids){
    if(!handle || !raw || !scores || !ids || cap<2 || cap>32)return -1;
    try {
        std::string s(raw);
        if(s.size()<4 || s.size()>LETTERS || s.find_first_not_of("abcdefghijklmnopqrstuvwxyz")!=std::string::npos)return 0;
        return static_cast<Speller*>(handle)->suggest(s,cap,scores,ids);
    }catch(...){return -1;}
}
