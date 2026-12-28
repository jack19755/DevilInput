// SPDX-License-Identifier: GPL-3.0-or-later
// Narrow C ABI for IBus. The shared decoder is independent of libpinyin and GLib.
#include "decoder.hpp"
#include "lattice.hpp"
#include <algorithm>
#include <cstring>
#include <filesystem>
#include "blob.hpp"
#include <stdexcept>
#include <string_view>

namespace {
using namespace std;
using namespace devil;
// The syllable and word priorities come from public lexical sources only.
// This optional overlay carries no user context, correction or final ranking.
class Priors {
    Blob mapping;
    const unsigned char* bytes=nullptr;
    vector<uint32_t> offsets;
    string_view key(uint32_t off) const {
        return {reinterpret_cast<const char*>(bytes+off+3),bytes[off]};
    }
public:
    void open(const filesystem::path& folder) {
        mapping.open(folder/"lexical.bin");
        bytes=mapping.data;
        if(memcmp(bytes,"DEVLEX01",8))throw runtime_error("lexicon header");
        size_t off=40;
        auto need=[&](size_t count){if(count>mapping.size-off)throw runtime_error("truncated lexicon");};
        while(off<mapping.size){
            need(3);
            unsigned n=bytes[off],s=bytes[off+1],entries=bytes[off+2];
            if(!n||n>48||s<n||s>2*n||!entries||entries>12)throw runtime_error("lexicon row");
            need(3+n+s);
            if(!offsets.empty()&&key(offsets.back())>=key(off))throw runtime_error("lexicon order");
            offsets.push_back(off);
            off+=3+n+s;
            for(unsigned j=0;j<entries;j++){
                need(3);
                unsigned used=bytes[off],kind=bytes[off+1],width=bytes[off+2];
                if(!used||used>n||kind>1||!width||width>8)throw runtime_error("bad word");
                need(3+2*width);off+=3+2*width;
            }
        }
        if(offsets.empty())throw runtime_error("empty lexicon");
    }
    size_t find(string_view raw)const{
        auto it=lower_bound(offsets.begin(),offsets.end(),raw,
                 [this](uint32_t pos,string_view r){return key(pos)<r;});
        return it!=offsets.end()&&key(*it)==raw?*it:0;
    }
    // Keep the learned key for selecting a common leading word when the
    // contextual best sentence and the lexical reading agree. Never replace
    // the contextual leader or turn a partial selection into a full one.
    void stabilize(Page& page,string_view raw) const {
        if(page.choices.empty()||page.choices.front().text.size()<3)return;
        auto off=find(raw);
        if(!off){
            // For a novel 2+2 composition, keep the first two characters
            // accessible on key 3 without removing any complete alternative.
            auto& rows=page.choices;
            if(rows.front().text.size()==4 && rows.size()>=4 &&
               rows[3].used<raw.size() && rows[3].text==rows.front().text.substr(0,2))
                swap(rows[2],rows[3]);
            return;
        }
        auto p=bytes+off;
        if(string_view(reinterpret_cast<const char*>(p+3+p[0]),p[1])!=page.spelling)return;
        auto& rows=page.choices;
        int entries=min<int>(p[2],4);
        p+=3+p[0]+p[1];
        for(int slot=0;slot<entries;++slot){
            size_t used=p[0],width=p[2];
            p+=3;
            wstring word;
            for(size_t j=0;j<width;++j,p+=2)word+=wchar_t(p[0]|(p[1]<<8));
            if(!slot && word!=rows.front().text)return;
            if(slot<2||width<2||used>=raw.size())continue;
            if(rows.front().text.compare(0,width,word))return;
            auto it=find_if(rows.begin(),rows.end(),[&](const Choice& c){return c.text==word&&c.used==used;});
            if(it!=rows.end()&&it-rows.begin()>slot)rotate(rows.begin()+slot,it,it+1);
            return;
        }
    }
    void rank(Page& page,size_t off)const{
        auto p=bytes+off;
        int entries=p[2];
        page.spelling.assign(reinterpret_cast<const char*>(p+3+p[0]),p[1]);
        p+=3+p[0]+p[1];
        auto& choices=page.choices;
        size_t rank=0;
        for(int i=0;i<entries;i++){
            size_t used=p[0];bool sentence=p[1];unsigned n=p[2];p+=3;
            wstring word;
            for(unsigned j=0;j<n;j++,p+=2)word+=wchar_t(p[0]|(p[1]<<8));
            auto where=find_if(choices.begin(),choices.end(),[&](auto& a){return a.text==word;});
            if(where==choices.end()){
                // Extra readings absent from the simplified Rime character set.
                choices.insert(choices.begin()+rank,{move(word),used,{},sentence});
            }else{
                if(size_t(where-choices.begin())<rank)continue;
                where->used=used;
                where->sentence=sentence;
                rotate(choices.begin()+rank,where,where+1);
            }
            ++rank;
        }

    }
};
struct Core {
    Decoder decoder;
    Priors priors;
    Lattice lattice;
    explicit Core(const string& dir,bool usePriors):decoder(dir),lattice(filesystem::u8path(dir)/"lattice.bin"){
        if(usePriors)priors.open(filesystem::u8path(dir));
    }
};
struct Entry {wchar_t text[33]; uint32_t used,full;};
}

// 0 = lexical, 1 = standalone, 2 = high-confidence network consensus,
// 3 = word lattice and selectable prefixes for the host reranker.
extern "C" void* devil_open(const char* dir,int priors){
    try{return dir?new Core(dir,priors!=0):nullptr;}catch(...){return nullptr;}
}
extern "C" const void* devil_speller(const Core* p){return p?p->decoder.speller():nullptr;}
extern "C" void devil_close(Core* p){delete p;}
extern "C" int devil_query(const Core* p,const char* code,const wchar_t* prefix,int mode,
                           Entry* out,int capacity,char* spelling,size_t size,
                           const void* pair,const void* masked,void* beam){
    if(!p||!code||!out||!spelling||!capacity||size<193)return -1;
    try{
        string raw=code;
        if(raw.empty()||raw.size()>96||raw.find_first_not_of("abcdefghijklmnopqrstuvwxyz'")!=raw.npos)return 0;
        Page page;
        if(mode==0){
            auto offset=p->priors.find(raw);
            if(!offset)return 0;
            page=p->decoder.seeds(raw);
            if(page.choices.empty())return 0;
            p->priors.rank(page,offset);
        }else if(mode==1){
            page.choices=p->decoder.lookup(raw,prefix?prefix:L"");
            page.spelling=raw;
        }else if(mode==2){
            page=p->decoder.consensus(raw,prefix?prefix:L"",Networks{pair,masked,beam});
        }else if(mode==3){
            page=p->decoder.seeds(raw);
            auto paths=p->lattice.decode(raw,prefix?prefix:L"",3);
            if(!paths.empty()){
                page.spelling=paths[0].spelling;
                size_t rank=0;
                auto add=[&](wstring text,size_t used){
                    if(text.empty()||text.size()>32||!used)return;
                    auto& rows=page.choices;
                    auto it=find_if(rows.begin(),rows.end(),[&](const Choice& c){return c.text==text;});
                    if(it!=rows.end()){
                        if(size_t(it-rows.begin())<rank||it->used>used)return;
                        rows.erase(it);
                    }
                    rows.insert(rows.begin()+rank++,{move(text),used,{},used==raw.size()});
                };
                for(const auto& path:paths)add(path.text,raw.size());
                // With mixed initials a dictionary prefix can end in the
                // middle of an otherwise valid syllable. Follow the actual
                // path, so selecting it leaves the user's next key intact.
                for(const auto& path:paths){
                    if(!path.abbreviated||path.cuts.size()<2)continue;
                    auto end=path.cuts.front();
                    size_t letters=1,consumed=0;
                    for(char c:path.spelling){
                        if(consumed==end)break;
                        if(c==' ')++letters;
                        else{
                            ++consumed;
                            if(consumed<raw.size()&&raw[consumed]=='\'')++consumed;
                        }
                    }
                    if(letters<path.text.size())add(path.text.substr(0,letters),end);
                }
                if(!paths[0].abbreviated)p->priors.stabilize(page,raw);
            }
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
