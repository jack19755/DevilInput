// SPDX-License-Identifier: GPL-3.0-or-later
// Shared desktop pinyin core. All query state belongs to the caller.
#include "decoder.hpp"
#include "../neural/speller.hpp"
#include "../neural/discourse.hpp"
#include <algorithm>
#include <filesystem>
#include <initializer_list>
#include <limits>
#include <map>
#include <optional>
#include <set>
#include <string_view>
#include <stdexcept>
#include <utility>
#include <cstring>
#include "blob.hpp"
#include "word_search.hpp"
#include "desktop_stats.hpp"
#include "parallel.hpp"
#include <numeric>
#include <unordered_map>
#include <tuple>
#include <cmath>
using T=uint16_t;
extern "C" {
void* hs_open(const char*,const char*,int,const T*);
void hs_close(void*);
void* hs_beam_new();
void hs_beam_free(void*);
int hs_decode(const void*,const T*,int,const T*,int,const T*,int,T*,float*);
int hs_decode_ex(const void*,const T*,int,const T*,int,const T*,int,T*,float*,void*,int);
void* context_open(const char*,int,const T*);
void context_close(void*);
int context_search(const void*,const T*,const T*,int,const T*,int,int,T*,float*);
void* noisy_open(const char*,const char*,const channel::Speller*);
void noisy_close(void*);
int noisy_search(const void*,const channel::Speller*,const char*,const T*,T*,float*);
}
namespace devil {
using namespace std;
using Tokens=vector<T>;
namespace fs=std::filesystem;
struct WordIndexEntry {uint32_t offset;uint16_t score;uint8_t length,reserved;};
static_assert(sizeof(WordIndexEntry)==8);
struct Match {Tokens tokens;int score;};
struct Scored {wstring text;double value;};
constexpr int BUCKETS=262144;
static wstring wide(const string& s){return wstring(s.begin(),s.end());}
// Only compiled, pronunciation-verified groups can change the first candidate.
// Completed clauses are separated from the direct neighbours used by the LM.
struct TopicWord {wstring_view word; initializer_list<wstring_view> cues;};
struct TopicGroup {initializer_list<string_view> sounds; initializer_list<TopicWord> members;};
const TopicGroup topics[]={
#include "topic.inc"
};
struct Resources {
    fs::path dir;
    Blob dict;
    vector<string> sounds{""};
    vector<wchar_t> letters;
    Tokens group,sizes,first{0};
    array<T,65536> history{};
    const uint32_t* offsets=nullptr;
    const WordIndexEntry* entries=nullptr;
    const T* pool=nullptr;
    uint32_t total=0,tokenCount=0;
    unique_ptr<channel::Speller> spelling;
    unique_ptr<void,decltype(&hs_close)> pair{nullptr,&hs_close};
    unique_ptr<void,decltype(&context_close)> masked{nullptr,&context_close};
    unique_ptr<void,decltype(&noisy_close)> noisy{nullptr,&noisy_close};
    unique_ptr<discourse::Network> discourseNet;
    bool triedDiscourse=false;
    // Class names are the only persistent metadata. No input, feature vector
    // or prediction lives beyond the current lookup.
    map<wstring,size_t,less<>> discourseIds;
    vector<float> predictDiscourse(wstring_view earlier) noexcept {
        try{
            if(!triedDiscourse){
                triedDiscourse=true;
                auto network=make_unique<discourse::Network>();
                network->load(name("discourse.nn"));
                for(size_t i=1;i<network->words.size();++i){
                    const auto& label=network->words[i];
                    if(!discourseIds.emplace(wstring(label.begin(),label.end()),i).second)
                        return {};
                }
                for(const auto& group:topics)
                    for(const auto& item:group.members)
                        if(!discourseIds.count(item.word))return {};
                discourseNet=move(network);
            }
            if(!discourseNet)return {};
            // wchar_t and char16_t are distinct types even on Windows.
            auto scores=discourseNet->predict(u16string(earlier.begin(),earlier.end()));
            if(scores.size()!=discourseIds.size()+1 ||
               !all_of(scores.begin(),scores.end(),[](float x){return isfinite(x);}))return {};
            return scores;
        }catch(const exception&){
            // Missing or damaged optional weights must not disable the IME.
            return {};
        }
    }
    wstring_view predictedWord(const TopicGroup& group,const vector<float>& scores) const{
        if(scores.empty())return {};
        size_t top=0;
        double second=-numeric_limits<double>::infinity();
        wstring_view word;
        for(const auto& item:group.members){
            auto it=discourseIds.find(item.word);
            if(it==discourseIds.end())return {};
            auto i=it->second;
            if(!top || scores[i]>scores[top]){
                if(top)second=scores[top];
                top=i;
                word=item.word;
            }else second=max(second,double(scores[i]));
        }
        // Reject weak, tied, or off-topic predictions. A high score alone
        // cannot introduce a new reading or change a different syllable.
        // The global maximum includes the abstention class (index 0).
        if(!top || double(scores[top])<2.6 || double(scores[top])<second+2.4 ||
           double(scores[top])<double(*max_element(scores.begin(),scores.end()))-3.0)return {};
        return word;
    }
    string name(const string& file)const{return (dir/file).u8string();}
    void load(const fs::path& folder){
        dir=folder;dict.open(dir/"dictionary.bin");
        const auto* buf=dict.data;
        auto bad=[](){throw runtime_error("Invalid dictionary.bin");};
        if(memcmp(buf,"DEVILPY1",8))bad();
        uint32_t fields[5];memcpy(fields,buf+40,sizeof fields);
        size_t n=fields[0],v=fields[1];total=fields[3];tokenCount=fields[4];
        if(n<1||n>511||v<2||v>16384||fields[2]!=BUCKETS||
           dict.size!=60+n*12+((v+1)/2)*4+(BUCKETS+1)*4+size_t(total)*8+size_t(tokenCount)*2)bad();
        auto p=buf+60;
        group.push_back(0);
        for(unsigned i=1;i<=n;i++,p+=12){
            string s(reinterpret_cast<const char*>(p),8);
            s.resize(s.find_first_of(char(0))==string::npos?8:s.find_first_of(char(0)));
            if(s.empty()||s.size()>6||s.find_first_not_of("abcdefghijklmnopqrstuvwxyz")!=string::npos)bad();
            sounds.push_back(s);
            T count;memcpy(&count,p+8,2);
            if(!count||count>512)bad();
            first.push_back(T(group.size()));
            sizes.push_back(count);group.insert(group.end(),count,T(i));
        }
        if(group.size()!=v)bad();
        for(unsigned i=0;i<v;i++){
            T c;memcpy(&c,p+2*i,2);letters.push_back(wchar_t(c));
            if(i)history[c]=history[c]?0xffff:T(i);
        }
        p+=((v+1)/2)*4;
        offsets=reinterpret_cast<const uint32_t*>(p);
        entries=reinterpret_cast<const WordIndexEntry*>(p+(BUCKETS+1)*4);
        pool=reinterpret_cast<const T*>(entries+total);
        if(offsets[0]!=0||offsets[BUCKETS]!=total)bad();
        spelling=make_unique<channel::Speller>(name("spelling.bin").c_str(),buf+8);
        if(size_t(spelling->n)!=sounds.size())bad();
    }
    void language(){
        if(pair&&masked)return;
        pair.reset(hs_open(name("forward.nn").c_str(),name("reverse.nn").c_str(),int(sizes.size()),sizes.data()));
        masked.reset(context_open(name("context.nn").c_str(),int(sizes.size()),sizes.data()));

    }
    void repair(){
        if(noisy)return;
        noisy.reset(noisy_open(name("noisy_fwd.nn").c_str(),name("noisy_rev.nn").c_str(),spelling.get()));

    }
    wstring text(const Tokens& seq)const{
        wstring s;
        for(T t:seq)s+=letters.at(t);
        return s;
    }
    Tokens reading(const Tokens& seq)const{
        Tokens py;
        for(T x:seq)py.push_back(group.at(x));
        return py;
    }
    string code(const Tokens& py,bool space=false)const{
        string s;
        for(T t:py){if(space&&!s.empty())s+=' ';s+=sounds.at(t);}
        return s;
    }
    vector<Match> words(string_view raw,bool initials=false,size_t maxRows=80)const{
        vector<Match> result;
        if(raw.empty()||raw.size()>48)return result;
        uint32_t key=0;
        for(char c:raw)key=(key*31+unsigned(c))&(BUCKETS-1);
        auto lo=offsets[key],hi=offsets[key+1];
        if(hi>total||lo>hi)throw runtime_error("Bad index");
        for(auto i=lo;i<hi&&result.size()<maxRows;i++){
            const WordIndexEntry& e=entries[i];
            if(!e.length||e.length>8||size_t(e.offset)+e.length>tokenCount)throw runtime_error("Bad term");
            const T* ids=pool+e.offset;
            size_t pos=0;
            for(int j=0;j<e.length;j++){
                if(!ids[j]||ids[j]>=group.size())throw runtime_error("Bad token id");
                const string& py=sounds[group[ids[j]]];
                size_t used=initials?1:py.size();
                if(pos+used>raw.size()||raw.compare(pos,used,py.data(),used)!=0){pos=0;break;}
                pos+=used;
            }
            if(pos==raw.size())result.push_back({Tokens(ids,ids+e.length),int(e.score)});
        }
        return result;
    }
};

struct Session {
    unique_ptr<void,decltype(&hs_beam_free)> main{hs_beam_new(),&hs_beam_free};
    unique_ptr<void,decltype(&hs_beam_free)> repair{hs_beam_new(),&hs_beam_free};
};
struct Model {
    Resources r;
    search_detail::WordSearch words;
    unique_ptr<DesktopStats> stats;
    RepairWorker worker;
    explicit Model(const fs::path& dir,bool priors=true):words(dir,priors){
        r.load(dir);
        if(fs::is_regular_file(dir/"desktop.bin"))stats=make_unique<DesktopStats>(dir);
        r.language();
        r.repair();
        // Initialize all optional resources once before any sessions share them.
        r.predictDiscourse(L"");
    }
    array<T,10> previous(const wstring& prefix)const{
        array<T,10> left{};
        for(size_t i=0;i<min<size_t>(10,prefix.size());++i){
            auto c=uint32_t(prefix[prefix.size()-i-1]);
            if(c<65536 && r.history[c]!=65535)left[9-i]=r.history[c];
        }
        return left;
    }
    // A high-probability head does not by itself protect the alternatives on
    // the first page. Defer readings with known competing senses, or a
    // separable/unstressed particle, to the wider graph search.
    bool ambiguous(const Tokens& py)const{
        const string& end=r.sounds[py.back()];
        if(end.back()=='a'||end=="ne"||end=="le"||end=="de"||end=="me"||
                end=="o"||end=="en"||end=="ei")return true;
        for(const auto& group:topics){
            if(search(py.begin(),py.end(),group.sounds.begin(),group.sounds.end(),
                [&](T token,string_view sound){return r.sounds[token]==sound;})!=py.end())return true;
        }
        return false;
    }
    Page seeds(const string& raw){
        Page page;
        page.choices=base(raw,page.spelling);
        return page;
    }
    vector<Choice> base(const string& raw,string& spelling){
        vector<Choice> out;
        if(raw.empty()||raw.size()>96||raw.find_first_not_of("abcdefghijklmnopqrstuvwxyz'")!=string::npos)return out;
        string code; vector<size_t> cuts;
        for(char c:raw)if(c=='\'')cuts.push_back(code.size());else code+=c;
        if(code.empty())return out;
        auto add=[&](wstring s,size_t used=0,wstring hint={}){
            if(s.empty()||out.size()>=180)return;
            for(auto& entry:out)if(entry.text==s)return;
            out.push_back({move(s),used?used:raw.size(),move(hint)});
        };
        auto valid=[&](const Tokens& py){
            size_t off=0;
            for(T p:py){
                size_t end=off+r.sounds[p].size();
                for(auto c:cuts)if(c>off&&c<end)return false;
                off=end;
            }
            return true;
        };
        auto exact=r.words(code);
        exact.erase(remove_if(exact.begin(),exact.end(),[&](auto& e){return !valid(r.reading(e.tokens));}),exact.end());
        vector<Match> initials;
        if(cuts.empty()&&code.size()<=8)initials=r.words(code,true,35);
        if(raw=="xian")add(L"先");
        if(raw=="ne")add(L"呢");
        if(raw=="nh")add(L"你好");
        if(raw=="xx")add(L"谢谢");
        if(raw=="srf"||raw=="shurfa"||raw=="shuruf")add(L"输入法");
        if(raw=="pysrf"||raw=="pinyinsrf")add(L"拼音输入法");
        if(raw=="hsmw")add(L"混世魔王");
        if(raw=="zg")add(L"中国");
        if(raw=="zj")add(L"再见");
        if(raw=="hao"||raw=="haode"||raw=="hao'de"||
           ((code=="yixia"||code=="zhengliyixia")&&!exact.empty()))
            for(const auto& word:preferences(raw,L""))add(word);
        // An unambiguous dictionary entry can supply a less frequent split
        // (wan an instead of wa nan). Apostrophes are always binding.
        Tokens parts;
        if(code.size()<=channel::LETTERS){
            auto path=r.spelling->parse(code);
            if(path.count>0)parts.assign(path.ids.begin(),path.ids.begin()+path.count);
            if(!valid(parts))parts.clear();
            if(!cuts.empty()&&parts.empty()){
                size_t i=0;
                for(size_t j=0;j<=cuts.size();j++){
                    size_t end=j<cuts.size()?cuts[j]:code.size();
                    if(i==end)continue;
                    string piece=code.substr(i,end-i);
                    auto it=find(r.sounds.begin()+1,r.sounds.end(),piece);
                    if(it!=r.sounds.end())parts.push_back(T(it-r.sounds.begin()));
                    else{
                        auto part=r.spelling->parse(piece);
                        if(!part.count){parts.clear();break;}
                        parts.insert(parts.end(),part.ids.begin(),part.ids.begin()+part.count);
                    }
                    i=end;
                }
            }
        }
        if(!exact.empty()){
            auto best=r.reading(exact.front().tokens);
            if(parts.empty()||exact.front().score>=1600||best.size()==1)parts=best;
            if(best.size()==1 || exact.front().score>=1600)
                add(r.text(exact.front().tokens));
        }
        spelling=parts.empty()?raw:r.code(parts,true);
        if(!parts.empty()){
            for(auto& e:exact)add(r.text(e.tokens));
        }else{
            if(!initials.empty()&&(initials[0].score>=3000||code.find_first_of("aeiouv")==string::npos))
                add(r.text(initials.front().tokens));
        }
        if(!initials.empty()&&parts.empty())
            for(size_t i=0;i<min<size_t>(4,initials.size());i++)add(r.text(initials[i].tokens));
        // Prefix choices keep their original consumption boundary.
        vector<Choice> prefixes;
        for(size_t i=min<size_t>(code.size()-1,32);i>=1;--i){
            auto matches=r.words(string_view(code).substr(0,i),false,15);
            size_t used=i+count_if(cuts.begin(),cuts.end(),[&](size_t pos){return pos<=i;});
            for(const auto& x:matches){
                if(!valid(r.reading(x.tokens)))continue;
                if(!parts.empty()&&parts.size()==1)continue;
                prefixes.push_back({r.text(x.tokens),used,{}});
            }
        }
        for(const auto& c:prefixes)add(c.text,c.used);
        for(auto& e:initials)add(r.text(e.tokens));
        if(out.empty()&&raw.size()<=6){
            for(size_t i=1;i<r.sounds.size();++i){
                if(r.sounds[i].rfind(code,0)!=0)continue;
                auto list=r.words(r.sounds[i],false,2);
                for(auto& w:list)add(r.text(w.tokens));
            }
        }
        return out;
    }
    // Convert a graph spelling to neural tokens only when every letter,
    // explicit boundary and Hanzi are aligned. Initials never become finals.
    Tokens readings(const string& raw,const string& spelling)const{
        Tokens ids;
        size_t pos=0,begin=0;
        while(begin<spelling.size()){
            auto end=spelling.find(' ',begin);
            string sound=spelling.substr(begin,end-begin);
            if(sound.empty()||raw.compare(pos,sound.size(),sound))return {};
            auto it=find(r.sounds.begin()+1,r.sounds.end(),sound);
            if(it==r.sounds.end())return {};
            ids.push_back(T(it-r.sounds.begin()));
            pos+=sound.size();
            if(pos<raw.size()&&raw[pos]=='\'')++pos;
            if(end==string::npos)break;
            begin=end+1;
        }
        return pos==raw.size()?ids:Tokens{};
    }
    Tokens encode(const wstring& text,const Tokens& py)const{
        if(text.size()!=py.size())return {};
        Tokens tokens;
        for(size_t i=0;i<py.size();++i){
            auto start=r.first[py[i]];
            auto end=r.letters.begin()+start+r.sizes[py[i]-1];
            auto it=find(r.letters.begin()+start,end,text[i]);
            if(it==end)return {};
            tokens.push_back(T(it-r.letters.begin()));
        }
        return tokens;
    }
    static void promote(Page& page,const string& raw,const wstring& text,size_t at){
        auto& rows=page.choices;
        if(text.empty())return;
        auto it=find_if(rows.begin(),rows.end(),[&](const Choice& c){
            return !c.segment&&c.text==text;
        });
        if(it!=rows.end()){
            if(size_t(it-rows.begin())<=at)return;
            rows.erase(it);
        }
        rows.insert(rows.begin()+min(at,rows.size()),{text,raw.size(),{},false,true});
    }
    static bool present(const Page& page,const wstring& text){
        return any_of(page.choices.begin(),page.choices.end(),[&](const Choice& c){
            return !c.segment&&c.text==text;
        });
    }
    #include "phrase_rank.hpp"
    #include "neural_rank.hpp"
    #include "repair_rank.hpp"

    // A very confident full spelling skips the word graph, but must keep
    // its selectable shorter words. Both adapters use the same gate.
    Page consensus(const string& raw,const wstring& left,void* beam){
        if(raw.size()<9||raw.size()>channel::LETTERS||!r.pair||!r.masked||
           raw.find_first_not_of("abcdefghijklmnopqrstuvwxyz")!=raw.npos)return {};
        auto split=r.spelling->parse(raw);
        if(split.count<5)return {};
        Tokens py(split.ids.begin(),split.ids.begin()+split.count);
        if(r.code(py)!=raw||ambiguous(py))return {};
        auto paths=searchNN(py,left,{},beam);
        if(paths.size()<2||paths[0].value<-.04f*py.size()||
           paths[0].value-paths[1].value<2.2f)return {};
        Labels full;
        for(size_t i=0;i<min<size_t>(6,paths.size());++i)full.push_back(paths[i].text);
        T in[6*32],out[16*32];
        float scores[32];
        int k=neuralSeeds(py,full,6,in);
        auto history=previous(left);
        int n=int(py.size());
        int count=context_search(r.masked.get(),history.data(),py.data(),n,in,k,16,out,scores);
        if(count<1||count>16)return {};
        int best=0;
        for(int i=1;i<count;++i)if(scores[2*i]>scores[2*best])best=i;
        if(neuralText(out+best*n,n)!=paths.front().text)return {};
        Page page;
        page.spelling=r.code(py,true);
        for(size_t i=0;i<min<size_t>(5,paths.size());++i)
            if(!present(page,paths[i].text))page.choices.push_back({paths[i].text,raw.size(),{},true});
        for(auto& c:seeds(raw).choices)if(!present(page,c.text))page.choices.push_back(move(c));
        return page;
    }
    Page initial(const string& raw,const wstring& left,const Options& o,void* beam){
        if(left.empty()){
            if(auto offset=words.lexicalOffset(raw)){
                auto page=seeds(raw);
                words.lexical(page,offset);
                if(!page.choices.empty()){
                    page.route=Route::Lexical;
                    return page;
                }
            }
        }
        if(o.enhanced&&o.context&&o.neural&&o.refine&&o.disambiguate){
            auto page=consensus(raw,left,beam);
            if(!page.choices.empty()){
                page.route=Route::Consensus;
                return page;
            }
        }
        auto page=seeds(raw);
        words.expand(page,raw,left);
        if(!page.choices.empty())page.route=Route::Lattice;
        else page.spelling=raw;
        return page;
    }
    static Labels head(const Page& page,size_t n){
        Labels result;
        result.reserve(n);
        for(const auto& c:page.choices){
            result.push_back(c.text);
            if(result.size()==n)break;
        }
        return result;
    }
    void rerank(Page& page,const string& raw,const wstring& left,const Labels& earlier,
                const Options& opts,void* beam){
        auto& rows=page.choices;
        Labels full;
        if(opts.context&&rows[0].text.size()>=4){
            for(size_t i=0;i<min<size_t>(3,rows.size());i++)
                if(!rows[i].promoted&&rows[i].sentence)full.push_back(rows[i].text);
        }
        const string& spelling=page.spelling;
        auto [winner,extra]=stats->propose(raw,spelling,rows[0].text,left,opts.context,full);
        if(!winner.empty())promote(page,raw,winner,0);
        for(size_t i=0;i<extra.size();i++)
            if(!present(page,extra[i]))promote(page,raw,extra[i],3+i);
        if(!opts.neural||!opts.context)return;
        if(!full.empty()){
            Labels top{rows[0].text};
            for(auto& w:full)if(find(top.begin(),top.end(),w)==top.end())top.push_back(move(w));
            auto phrases=neuralPropose(raw,spelling,left,top,opts.refine,beam);
            if(!phrases.empty())promote(page,raw,phrases[0],0);
            if(phrases.size()>1&&!present(page,phrases[1]))promote(page,raw,phrases[1],2);
        }
        if(!opts.refine)return;
        auto word=refine(raw,spelling,left,head(page,5));
        if(!word.empty())promote(page,raw,word,0);
        if(opts.disambiguate){
            auto [text,pos]=maskedPropose(raw,spelling,left,head(page,6),page.route==Route::Lattice);
            if(!text.empty()&&(!pos||!present(page,text)))promote(page,raw,text,pos);
        }
        if(!earlier.empty()){
            auto text=across(raw,spelling,left,head(page,8),earlier,opts.discourse&&opts.disambiguate);
            if(!text.empty())promote(page,raw,text,0);
        }
    }
    Page decode(const string& raw,const wstring& left,const Labels& earlier,Options opts,Session* session){
        static const map<string,wstring,less<>> shortCodes={
            {"hsmw",L"混世魔王"},{"nh",L"你好"},{"zg",L"中国"},{"xiexie",L"谢谢"},
            {"xx",L"谢谢"},{"zj",L"再见"},{"srf",L"输入法"},{"pysrf",L"拼音输入法"}};
        auto shortcut=shortCodes.find(raw);
        bool english=stats&&stats->english(raw);
        opts.enhanced&=bool(stats);
        opts.refine&=stats&&stats->hasPriors();
        opts.neural&=bool(r.pair);
        opts.disambiguate&=bool(r.masked);
        opts.robust&=bool(r.noisy);
        opts.discourse&=bool(r.discourseNet);
        const bool enhanced=opts.enhanced&&shortcut==shortCodes.end();
        const bool repairable=enhanced&&opts.correction&&raw.size()>=4&&raw.size()<=64&&
            raw.find('\'')==raw.npos&&!english&&!neuralId(raw)&&preferences(raw,left).empty();
        Page page;
        RepairPlan plan;
        void* beam=session?session->main.get():nullptr;
        auto prepare=[&]{plan=prepareRepair(raw,left,opts,session?session->repair.get():nullptr);};
        auto generate=[&]{page=initial(raw,left,opts,beam);};
        if(repairable&&opts.parallel&&opts.robust&&opts.neural&&opts.context&&
           raw.find_first_of("aeiouv")!=raw.npos&&!r.spelling->parse(raw).count)
            // The edit channels have independent beams and write only
            // plan.multi or plan.single/weak. Complete both before merging.
            page.parallel=worker.overlap(
                [&]{multipleRepairs(plan,raw,left,session?session->repair.get():nullptr);},
                [&]{generate();singleRepairs(plan,raw,left,opts,beam);});
        else{
            generate();
            if(repairable)prepare();
        }
        auto original=move(page.choices);
        page.baseCount=original.size();
        page.choices.reserve(18);
        if(shortcut!=shortCodes.end())promote(page,raw,shortcut->second,0);
        size_t i=0;
        auto append=[&](size_t count){
            while(i<original.size()&&page.choices.size()<count){
                auto& row=original[i++];
                if(!present(page,row.text))page.choices.push_back(move(row));
            }
        };
        append(3);
        if(english&&!present(page,wide(raw)))promote(page,raw,wide(raw),page.choices.size());
        append(10);
        if(enhanced){
            if(page.baseCount&&!page.choices.empty()&&raw.size()>=4)
                rerank(page,raw,left,earlier,opts,beam);
            finishRepair(page,raw,left,opts,plan,beam);
        }
        // Original rows are already unique. Newly inserted choices are
        // compared only with that small first page, not with every tail pair.
        const size_t leading=page.initial=page.choices.size();
        if(i<original.size())page.choices.reserve(leading+original.size()-i);
        for(;i<original.size();++i){
            auto& row=original[i];
            if(none_of(page.choices.begin(),page.choices.begin()+leading,
                [&](const auto& c){return !c.segment&&c.text==row.text;}))
                page.choices.push_back(move(row));
        }
        return page;
    }
};
Decoder::Decoder(const wstring& dir):model(make_shared<Model>(fs::path(dir))){}
Decoder::Decoder(const string& dir,bool priors):model(make_shared<Model>(fs::u8path(dir),priors)){}
Decoder::Decoder(const Decoder& other):model(other.model){}
Decoder::~Decoder()=default;
void Decoder::beginComposition(){
    if(!session)session=make_unique<Session>();
}
void Decoder::reset() noexcept{session.reset();}
bool Decoder::active() const noexcept{return bool(session);}
bool Decoder::english(const string& raw)const{return model->stats&&model->stats->english(raw);}
string Decoder::edit(const string& raw,const Choice& item){
    if(item.hint.empty()||item.multi||item.segment)return {};
    string corrected;
    for(auto c:item.hint)if(c!=' ')corrected+=char(c);
    return string(Model::editKind(raw,corrected));
}
Page Decoder::query(const string& code,const wstring& context,const Options& options)const{
    if(code.empty()||code.size()>96||code.find_first_not_of("abcdefghijklmnopqrstuvwxyz'")!=string::npos)
        return {};
    // Only this field's previous commits, across at most 32 Hanzi. Clause
    // separators are boundaries and never consume part of the Hanzi budget.
    wstring_view recent=options.context?wstring_view(context):wstring_view();
    size_t count=0;
    for(size_t i=recent.size();i>0;--i){
        if(recent[i-1]!=L'。'&&++count>32){recent.remove_prefix(i);break;}
    }
    Labels earlier;
    size_t start=0;
    for(size_t i=0;i<recent.size();++i)if(recent[i]==L'。'){
        if(i!=start)earlier.emplace_back(recent.substr(start,i-start));
        start=i+1;
    }
    return model->decode(code,wstring(recent.substr(start)),earlier,options,session.get());
}
vector<Choice> Decoder::lookup(const string& code,const wstring& prefix,const Options& options)const{
    auto page=query(code,prefix,options);
    extend(page,code);
    return move(page.choices);
}
void Decoder::extend(Page& page,const string& code)const{
    if(model->stats&&page.baseCount)model->stats->appendTail(code,page);
}
unsigned Decoder::features()const{
    auto& r=model->r;
    return (model->stats?1u:0u)|(r.pair?2u:0u)|(r.masked?4u:0u)|
        (r.noisy?8u:0u)|(r.discourseNet?16u:0u);
}
bool Decoder::verify()const{
    if((features()&15)!=15||!model->stats->hasPriors())throw runtime_error("Missing or damaged language resources");
    return !model->r.predictDiscourse(L"之前的话。现在继续").empty();
}
} // namespace devil
