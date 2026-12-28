// SPDX-License-Identifier: GPL-3.0-or-later
// IBus bridge only. Strings and offsets are valid until devil_page_free,
// even if a subsequent key refreshes, resets or destroys the session.
#include "decoder.hpp"
#include <cstdint>
#include <memory>
#include <stdexcept>
#include <vector>

namespace {
using namespace devil;
struct Entry {
    const wchar_t *text,*hint;
    uint32_t used,flags;
};
struct Info {
    const char* spelling;
    const Entry* rows;
    uint32_t count,base,initial,method,flags;
};
struct Result {
    Page page;
    std::vector<Entry> entries;
    void expose(const std::string& code,Info& info){
        entries.clear();
        entries.reserve(page.choices.size());
        for(const auto& c:page.choices){
            if(c.text.empty()||!c.used||c.used>code.size())throw std::runtime_error("Invalid candidate");
            uint32_t kind=c.multi|(c.segment<<1)|(c.promoted<<2)|(c.sentence<<3);
            if(!c.hint.empty()){
                auto editType=Decoder::edit(code,c);
                kind|=(editType=="swap"?1:editType=="omission"?2:editType=="extra"?3:
                       editType=="neighbor"?4:0)<<4;
            }
            entries.push_back({c.text.c_str(),c.hint.empty()?nullptr:c.hint.c_str(),uint32_t(c.used),kind});
        }
        info={page.spelling.c_str(),entries.data(),uint32_t(entries.size()),uint32_t(page.baseCount),
              uint32_t(page.initial),uint32_t(page.route),
              uint32_t(page.complete|(page.strongFix<<1)|(page.parallel<<2))};
    }
};
}

extern "C" Decoder* devil_open(const char* dir,int priors){
    try{return dir?new Decoder(std::string(dir),priors!=0):nullptr;}catch(...){return nullptr;}
}
extern "C" Decoder* devil_session(const Decoder* d){
    try{return d?new Decoder(*d):nullptr;}catch(...){return nullptr;}
}
extern "C" void devil_close(Decoder* d){delete d;}
extern "C" void devil_reset(Decoder* d){if(d)d->reset();}
extern "C" unsigned devil_active(const Decoder* d){return d&&d->active();}
extern "C" unsigned devil_features(const Decoder* d){return d?d->features():0;}
extern "C" unsigned devil_english(const Decoder* d,const char* raw){
    try{return d&&raw&&d->english(raw);}catch(...){return 0;}
}
extern "C" void devil_page_free(Result* p){delete p;}
extern "C" int devil_extend(Decoder* d,Result* p,const char* raw,Info* info){
    if(!d||!p||!raw||!info)return 0;
    try{
        // Keep the previously returned views alive if an allocation fails.
        Result expanded{p->page,{}};
        d->extend(expanded.page,raw);
        expanded.expose(raw,*info);
        *p=std::move(expanded);
        info->spelling=p->page.spelling.c_str();
        return 1;
    }catch(...){return 0;}
}
extern "C" Result* devil_decode(Decoder* d,const char* raw,const wchar_t* history,
                               uint32_t flags,const char* edit,Info* out){
    if(!d||!raw||!history||!out)return nullptr;
    try{
        Options o;
        o.enhanced=flags&1;o.context=flags&2;o.neural=flags&4;o.correction=flags&8;
        o.robust=flags&16;o.refine=flags&32;o.disambiguate=flags&64;o.discourse=flags&128;
        o.parallel=flags&256;
        if(o.context&&edit)o.editHint=edit;
        d->beginComposition();
        auto result=std::make_unique<Result>();
        auto& page=result->page;
        const std::string code(raw);
        page=d->query(code,history,o);
        result->expose(code,*out);
        return result.release();
    }catch(...){d->reset();return nullptr;}
}
