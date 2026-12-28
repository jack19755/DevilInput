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
namespace {
struct Entry {uint32_t offset;uint16_t score;uint8_t length,reserved;};
static_assert(sizeof(Entry)==8);
struct Match {Tokens tokens;int score;};
struct Pick {wstring text;float value;};
constexpr int BUCKETS=262144;
bool ends(const wstring& s,wstring_view suffix){
    return s.size()>=suffix.size()&&s.compare(s.size()-suffix.size(),suffix.size(),suffix)==0;
}
bool contains(const wstring& s, const wchar_t* word){return s.find(word)!=wstring::npos;}
wstring wide(const string& s){return wstring(s.begin(),s.end());}
// Only compiled, pronunciation-verified groups can change the first candidate.
// Completed clauses are separated from the direct neighbours used by the LM.
struct TopicWord {wstring_view word; initializer_list<wstring_view> cues;};
struct TopicGroup {initializer_list<string_view> sounds; initializer_list<TopicWord> members;};
const TopicGroup topics[]={
#include "topic.inc"
};
wstring_view chooseTopic(const TopicGroup& group,wstring_view original,wstring_view local,
                         wstring_view suffix,wstring_view history){
    if(none_of(group.members.begin(),group.members.end(),
               [&](auto& item){return item.word==original;}))return original;
    if((original==L"邮箱"||original==L"油箱")&&suffix.substr(0,2)==L"地址")return L"邮箱";
    auto match=[&](wstring_view before,wstring_view after,bool sameClause){
        wstring_view choice;
        for(const auto& item:group.members){
            bool found=false;
            for(auto cue:item.cues){
                // “重大” is a modifier immediately before “事件”, not a topic.
                if(!sameClause && cue==L"重大")continue;
                if(before.find(cue)!=wstring_view::npos||after.find(cue)!=wstring_view::npos){
                    found=true;
                    break;
                }
            }
            if(!found)continue;
            if(!choice.empty())return original; // conflicting evidence in one clause
            choice=item.word;
        }
        return choice;
    };
    auto choice=match(local,suffix,true);
    if(!choice.empty())return choice;
    // Newer clauses take precedence. Never make a cue from characters across a stop.
    while(!history.empty()){
        auto split=history.rfind(L'。');
        choice=match(history.substr(split==wstring_view::npos?0:split+1),{},false);
        if(!choice.empty())return choice;
        if(split==wstring_view::npos)break;
        history=history.substr(0,split);
    }
    // Empty means "no lexical evidence". A tie or a word outside this
    // verified homophone group explicitly retained the original above.
    return {};
}
struct Resources {
    fs::path dir;
    Blob dict;
    vector<string> sounds{""};
    vector<wchar_t> letters;
    Tokens group,sizes,first{0};
    array<T,65536> history{};
    const uint32_t* offsets=nullptr;
    const Entry* entries=nullptr;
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
        float second=-numeric_limits<float>::infinity();
        wstring_view word;
        for(const auto& item:group.members){
            auto it=discourseIds.find(item.word);
            if(it==discourseIds.end())return {};
            auto i=it->second;
            if(!top || scores[i]>scores[top]){
                if(top)second=scores[top];
                top=i;
                word=item.word;
            }else second=max(second,scores[i]);
        }
        // Reject weak, tied, or off-topic predictions. A high score alone
        // cannot introduce a new reading or change a different syllable.
        // The global maximum includes the abstention class (index 0).
        if(!top || scores[top]<2.6f || scores[top]-second<2.4f ||
           scores[top]<*max_element(scores.begin(),scores.end())-3.f)return {};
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
        entries=reinterpret_cast<const Entry*>(p+(BUCKETS+1)*4);
        pool=reinterpret_cast<const T*>(entries+total);
        if(offsets[0]!=0||offsets[BUCKETS]!=total)bad();
        spelling=make_unique<channel::Speller>(name("spelling.bin").c_str(),buf+8);
        if(size_t(spelling->n)!=sounds.size())bad();
    }
    void language(){
        if(pair&&masked)return;
        pair.reset(hs_open(name("forward.nn").c_str(),name("reverse.nn").c_str(),int(sizes.size()),sizes.data()));
        masked.reset(context_open(name("context.nn").c_str(),int(sizes.size()),sizes.data()));
        if(!pair||!masked)throw runtime_error("Cannot load sentence networks");
    }
    void repair(){
        if(noisy)return;
        noisy.reset(noisy_open(name("noisy_fwd.nn").c_str(),name("noisy_rev.nn").c_str(),spelling.get()));
        if(!noisy)throw runtime_error("Cannot load correction networks");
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
            const Entry& e=entries[i];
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
} // namespace

struct Model {
    Resources r;
    search_detail::WordSearch words;
    unique_ptr<DesktopStats> stats;
    unique_ptr<void,decltype(&hs_beam_free)> beam{nullptr,&hs_beam_free};
    explicit Model(const fs::path& dir,bool priors=true):words(dir,priors){
        r.load(dir);
        // IBus uses Python for the last statistical pass. Standalone builds
        // load an index compiled from the same original read-only tables.
        if(fs::is_regular_file(dir/"desktop.bin"))stats=make_unique<DesktopStats>(dir);
    }
    array<T,10> previous(const wstring& prefix)const{
        array<T,10> left{};
        for(size_t i=0;i<min<size_t>(10,prefix.size());++i){
            auto c=uint32_t(prefix[prefix.size()-i-1]);
            if(c<65536 && r.history[c]!=65535)left[9-i]=r.history[c];
        }
        return left;
    }
    // Score lexical and neural hypotheses jointly. All seeds are checked
    // against the same uninterrupted reading before entering either network.
    vector<Pick> sentence(const Tokens& p,const wstring& prefix,const vector<Match>& exact,
                          const Networks* nets=nullptr){
        vector<Pick> result;
        int n=int(p.size());
        if(n<2||n>32)return result;
        if(!nets)r.language();
        auto left=previous(prefix);
        T seeds[5*32]{},out[19*32]{};
        int k=0;
        for(const auto& match:exact){
            if(r.reading(match.tokens)!=p)continue;
            copy(match.tokens.begin(),match.tokens.end(),seeds+n*k);
            if(++k==5)break;
        }
        float logits[38]{};
        int count=hs_decode_ex(nets?nets->pair:r.pair.get(),left.data()+5,n,p.data(),k,seeds,19,
                               out,logits,nets?nets->beam:beam.get(),0);
        if(count<1||count>19)throw runtime_error("Sentence decode failed");
        vector<pair<float,Tokens>> full;
        for(int i=0;i<count;i++)
            full.push_back({.5f*(logits[2*i]+logits[2*i+1]),Tokens(out+i*n,out+(i+1)*n)});
        stable_sort(full.begin(),full.end(),[](const auto& a,const auto& b){return a.first>b.first;});
        // Only skip the wider graph when both networks strongly agree.
        if(nets && (count<2 || full[0].first < -.04f*n ||
                    full[0].first-full[1].first<2.2f))return {};
        for(const auto& h:full)result.push_back({r.text(h.second),h.first});
        if(n>=4){
            T source[6*32]{},alt[16*32]{};
            int nSeeds=min<int>(6,count);
            for(int i=0;i<nSeeds;i++)copy_n(full[i].second.begin(),n,source+i*n);
            float scores[32]{};
            int nr=context_search(nets?nets->masked:r.masked.get(),left.data(),p.data(),n,source,nSeeds,16,alt,scores);
            if(nr<1||nr>16)throw runtime_error("Context decode failed");
            if(nets){
                int best=0;
                for(int i=1;i<nr;i++)if(scores[2*i]>scores[2*best])best=i;
                if(!equal(alt+best*n,alt+(best+1)*n,full.front().second.begin()))return {};
            }
            vector<Pick> ranked;
            for(int i=0;i<nr;i++){
                const T* w=alt+i*n;
                int changes=0;
                for(int a=0;a<n;a++)changes+=w[a]!=source[a];
                float value=.90f*scores[2*i]+.10f*scores[2*i+1];
                value-=changes?1.15f+.35f*changes:0.f;
                if(i<nSeeds)value+=.24f*max(-8.f,full[i].first-full.front().first);
                else value-=.72f;
                ranked.push_back({r.text(Tokens(w,w+n)),value});
            }
            stable_sort(ranked.begin(),ranked.end(),[](const Pick& a,const Pick& b){return a.value>b.value;});
            if(!nets)result.insert(result.begin(),ranked.begin(),ranked.begin()+min<size_t>(2,ranked.size()));
        }
        return result;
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
    Page consensus(const string& raw,const wstring& left,const Networks& nets){
        if(raw.size()<9||raw.size()>channel::LETTERS || !nets.pair || !nets.masked ||
           raw.find_first_not_of("abcdefghijklmnopqrstuvwxyz")!=raw.npos)return {};
        auto split=r.spelling->parse(raw);
        if(split.count<5)return {};
        Tokens py(split.ids.begin(),split.ids.begin()+split.count);
        if(r.code(py)!=raw||ambiguous(py))return {};
        auto best=sentence(py,left,{},&nets);
        if(best.empty())return {};
        Page page;
        page.spelling=r.code(py,true);
        const auto add=[&](const wstring& text,size_t used,bool full){
            for(auto& c:page.choices)if(c.text==text)return;
            page.choices.push_back({text,used,{},full});
        };
        for(size_t i=0;i<min<size_t>(5,best.size());++i)add(best[i].text,raw.size(),true);
        // Independent of the priority overlay. Keep the option to select
        // just the leading word, and never consume an untyped final letter.
        for(const auto& c:seeds(raw).choices)add(c.text,c.used,false);
        return page;
    }
    vector<pair<wstring,wstring>> corrections(const string& raw,const wstring& prefix){
        r.repair();
        auto left=previous(prefix);
        T ids[32*32]{};float info[32*6]{};
        int n=noisy_search(r.noisy.get(),r.spelling.get(),raw.c_str(),left.data()+2,ids,info);
        if(n<0||n>32)throw runtime_error("Correction decode failed");
        vector<pair<float,pair<wstring,wstring>>> opts;
        for(int i=0;i<n;i++){
            Tokens seq;
            for(int j=0;j<32 && ids[i*32+j];++j)seq.push_back(ids[i*32+j]);
            auto py=r.reading(seq);
            string code=r.code(py);
            if(code==raw.substr(0,raw.size()-1)&&raw.back()!=raw[raw.size()-2])continue;
            auto x=info+6*i;
            float weight=.65f*x[0]+(x[5]>=2?.33f:.45f)*x[2]+.89f*x[3];
            wstring phrase=r.text(seq);
            auto known=r.words(code,false,4);
            for(const auto& e:known)if(r.reading(e.tokens)==py){
                if(e.score>=3300){phrase=r.text(e.tokens);weight+=3.1f;}
                else if(e.score>=1450&&r.text(e.tokens)==phrase)weight+=1.1f;
                break;
            }
            if(stats&&x[5]>=2&&phrase.size()>=2){
                // Initials carry little phonetic evidence. Use the phrase
                // prior at the leading boundary and length-normalized fluency.
                weight+=.04f*stats->weight(wstring_view(phrase).substr(0,2));
                weight+=.22f*clamp(4.f+float(stats->sentence(phrase,prefix)/phrase.size()),-1.f,1.f);
            }
            opts.push_back({weight,{phrase,wide(r.code(py,true))}});
        }
        stable_sort(opts.begin(),opts.end(),[](const auto& a,const auto& b){return a.first>b.first;});
        vector<pair<wstring,wstring>> top;
        for(auto& option:opts){
            if(top.size()>=3||option.first<opts.front().first-4.0f)break;
            if(find(top.begin(),top.end(),option.second)==top.end())top.push_back(option.second);
        }
        return top;
    }
    // Keep high-confidence compounds such as 邮箱地址 and 数据库服务器.
    // Only probe adjacent words in the current clause. Prior clauses never
    // participate in this lookup.
    bool inCompound(const Tokens& py,wstring_view text,size_t start,size_t width,wstring_view left){
        if(width>=4)return false;
        for(size_t a=0;a<=min(left.size()+start,4-width);++a){
            for(size_t b=0;b<=min(py.size()-start-width,4-width-a);++b){
                if(!a&&!b)continue;
                size_t extra=a>start?a-start:0;
                wstring fragment(left.substr(left.size()-extra));
                Tokens reading;
                for(wchar_t ch:fragment){
                    auto c=uint32_t(ch);
                    auto id=c<r.history.size()?r.history[c]:0;
                    if(!id||id==0xffff)break;
                    reading.push_back(r.group[id]);
                }
                if(reading.size()!=extra)continue;
                size_t begin=start+extra-a,end=start+width+b;
                fragment+=text.substr(begin,end-begin);
                reading.insert(reading.end(),py.begin()+begin,py.begin()+end);
                for(const auto& entry:r.words(r.code(reading),false,8)){
                    if(entry.score<1450)break;
                    if(r.text(entry.tokens)==fragment&&r.reading(entry.tokens)==reading)return true;
                }
            }
        }
        return false;
    }
    wstring adjust(const Tokens& py,wstring text,const wstring& left,wstring_view history,
                   optional<vector<float>>& discourseScores){
        if(text.size()!=py.size())return text;
        // Only modify verified homophones inside this composition.
        for(size_t j=0;j<py.size();j++){
            auto before=left+text.substr(0,j);
            auto after=text.substr(j+1);
            string s=r.sounds[py[j]];
            if(s=="zai" && text[j]==L'在' && !ends(before,L"正")&&!ends(before,L"现")&&!ends(before,L"还")){
                for(const auto* next:{L"多找",L"多看",L"多拍",L"多给",L"多加",L"多想",L"多说",L"多试",
                           L"多做",L"帮我检查",L"帮我看",L"帮我改",L"多等",L"说一遍",L"试一下",L"试一次"})
                    if(after.rfind(next,0)==0)text[j]=L'再';
            }
            if(j+1>=py.size())continue;
            if(!history.empty()){
                for(const auto& group:topics){
                    size_t n=group.sounds.size();
                    if(j+n>py.size() || !equal(group.sounds.begin(),group.sounds.end(),py.begin()+j,
                            [&](string_view sound,T token){return sound==r.sounds[token];}))continue;
                    auto original=wstring_view(text).substr(j,n);
                    auto choice=chooseTopic(group,original,before,wstring_view(text).substr(j+n),history);
                    // Ask the network only when the rule table abstains.
                    if(choice.empty()&&count_if(history.begin(),history.end(),discourse::han)>=3){
                        if(!discourseScores)discourseScores=r.predictDiscourse(history);
                        choice=r.predictedWord(group,*discourseScores);
                    }
                    if(!choice.empty()&&choice!=original&&!inCompound(py,text,j,n,left))
                        text.replace(j,n,choice);
                    break;
                }
            }
            string p=s+" "+r.sounds[py[j+1]];
            auto suffix=text.substr(j+2);
            if(p=="yong yu" && (suffix.empty()||suffix.rfind(L"的",0)==0||suffix.rfind(L"是",0)==0)){
                for(const auto* word:{L"日常",L"网络",L"文明",L"口头",L"礼貌",L"常见",L"专业",L"旅游",L"客服",L"聊天"})
                    if(ends(before,word))text.replace(j,2,L"用语");
            }
            if(p=="yi xia"&&text.substr(j,2)==L"一下"){
                for(const auto* word:{L"内容",L"条款",L"事项",L"各项",L"几点",L"几项"})
                    if(suffix.rfind(word,0)==0)text.replace(j,2,L"以下");
            }
            if(p=="yi xia"&&text.substr(j,2)==L"以下"&&suffix.empty()){
                for(const auto* word:{L"等",L"看",L"说",L"搜",L"试",L"找",L"改",L"想",L"检查",L"整理",L"确认",L"了解",L"研究"})
                    if(ends(before,word))text.replace(j,2,L"一下");
            }
            if(p=="da cuo" && j+2<py.size() && r.sounds[py[j+2]]=="zi" && !ends(before,L"犯了") &&
                (suffix.size()==1 || suffix.substr(1,1)==L"了"))text.replace(j,3,L"打错字");
            if(p=="shu ru" && j+2<py.size()&&r.sounds[py[j+2]]=="fa"&&suffix.size()==1)
                text.replace(j,3,L"输入法");
            if(!history.empty())continue;
            if(p=="deng lu"){
                if(contains(before,L"台风")||contains(before,L"沿海"))text.replace(j,2,L"登陆");
                else if(contains(before,L"用户")||contains(before,L"密码")||contains(before,L"账号"))text.replace(j,2,L"登录");
            }
            if(p=="you xiang"){
                if(contains(before,L"汽车")||contains(before,L"汽油")||contains(before,L"加油"))text.replace(j,2,L"油箱");
                else if(contains(before,L"邮件")||contains(before,L"电子"))text.replace(j,2,L"邮箱");
            }
            if(p=="shi jian"){
                if(contains(before,L"重大")||contains(before,L"突发"))text.replace(j,2,L"事件");
                else if(contains(before,L"会议")||contains(before,L"几点"))text.replace(j,2,L"时间");
            }
        }
        return text;
    }
    Page seeds(const string& raw,const wstring& left={},wstring_view history={}){
        Page page;
        page.choices=base(raw,left,history,page.spelling);
        return page;
    }
    vector<Choice> base(const string& raw,const wstring& left,wstring_view history,string& spelling){
        vector<Choice> out;
        optional<vector<float>> discourseScores;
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
        if(raw=="hao"||raw=="haode"||raw=="hao'de"){
            bool num=false;
            for(auto w:{L"手机",L"微信",L"电话",L"编",L"账",L"帐",L"车牌",L"房间",L"订单",L"工",L"学",L"卡"})num|=ends(left,w);
            wstring suffix=code=="hao"?L"":L"的";
            add((num?L"号":L"好")+suffix);add((num?L"好":L"号")+suffix);
        }
        if((code=="yixia"||code=="zhengliyixia")&&(!exact.empty())){
            wstring before=code=="yixia"?L"":L"整理";
            bool limit=false;
            if(before.empty())for(auto w:{L"岁",L"分钟",L"元",L"米",L"小时",L"公斤",L"包括",L"列出"})limit|=ends(left,w);
            add(before+(limit?L"以下":L"一下"));add(before+(limit?L"一下":L"以下"));
        }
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
                add(adjust(best,r.text(exact.front().tokens),left,history,discourseScores));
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
    // Rerank only full-consumption candidates. Keep all shorter choices,
    // including their original input lengths, when the winner changes.
    static void prefer(Page& page,const string& raw,wstring word,size_t at=0,wstring hint={}){
        if(word.empty())return;
        auto& rows=page.choices;
        auto old=find_if(rows.begin(),rows.end(),[&](const Choice& c){return c.text==word;});
        if(old!=rows.end()){
            if(old->used!=raw.size()){
                // A confirmed repair and a segment can have the same
                // spelling on screen. Preserve both consumption boundaries.
                if(hint.empty()||at||old->hint==L"分段")return;
                old->hint=L"分段";
            }else{
                if(size_t(old-rows.begin())<=at)return;
                rows.erase(old);
            }
        }
        rows.insert(rows.begin()+min(at,rows.size()),{move(word),raw.size(),move(hint),true});
    }
    void repair(Page& page,const string& raw,const wstring& left){
        if(raw.size()<4||raw.size()>channel::LETTERS||raw.find('\'')!=raw.npos||
           raw.find_first_of("aeiouv")==raw.npos||(stats&&stats->english(raw)))return;
        const auto original=page.choices.empty()?wstring():page.choices.front().text;
        auto guesses=corrections(raw,left);
        size_t rank=0;
        for(auto& item:guesses){
            string code;
            for(auto c:item.second)if(c!=L' ')code+=char(c);
            // A lone initial at the end can be the next word. Don't
            // autocomplete a longer spelling over a real prefix.
            bool completion=code.size()>raw.size()&&code.compare(0,raw.size(),raw)==0;
            bool trimmed=original.size()>item.first.size()&&
                (original.compare(0,item.first.size(),item.first)==0 ||
                 original.compare(original.size()-item.first.size(),item.first.size(),item.first)==0);
            if(!rank&&(completion||trimmed))++rank;
            prefer(page,raw,item.first,rank++,item.second);
        }
        // Use the same one-edit spelling channel as IBus alongside the
        // transducer. Only consider verified full readings at the best cost.
        float scores[9]{};
        T ids[9*channel::SYLLABLES]{};
        int count=r.spelling->suggest(raw,9,scores,ids);
        if(count<2||ids[0])return;
        for(int i=1;i<min(count,4)&&scores[i]>=scores[1]-5;++i){
            auto start=ids+i*channel::SYLLABLES;
            Tokens py(start,find(start,start+channel::SYLLABLES,T(0)));
            auto code=r.code(py);
            if(code==raw.substr(0,raw.size()-1)&&raw.back()!=raw[raw.size()-2])continue;
            auto choices=r.words(code,false,4);
            wstring word;
            int prior=0;
            for(const auto& entry:choices)if(r.reading(entry.tokens)==py){
                word=r.text(entry.tokens);
                prior=entry.score;
                break;
            }
            if(py.size()>=5||word.empty()){
                auto paths=sentence(py,left,choices);
                if(!paths.empty()&&paths.front().value>=-max(5.f,.9f*py.size()))
                    word=paths.front().text;
            }
            if(word.empty())continue;
            bool completion=code.compare(0,raw.size(),raw)==0;
            bool strong=prior>=3300&&code.size()==raw.size()&&!completion;
            prefer(page,raw,word,(strong||guesses.empty())&&!completion?0:1,wide(r.code(py,true)));
            break;
        }
    }
    vector<Choice> desktop(const string& raw,const wstring& left,wstring_view history){
        if(raw.empty()||raw.size()>96||raw.find_first_not_of("abcdefghijklmnopqrstuvwxyz'")!=string::npos)
            return {};
        // Resolve earlier clauses only once, after the local word prior.
        auto page=seeds(raw,left);
        const bool selected=!page.choices.empty()&&page.choices.front().used==raw.size();
        const wstring preferred=selected?page.choices.front().text:L"";
        const auto offset=left.empty()?words.lexicalOffset(raw):0;
        if(offset&&!page.choices.empty())words.lexical(page,offset);
        else words.expand(page,raw,left);
        auto py=readings(raw,page.spelling);
        string code=raw;
        code.erase(remove(code.begin(),code.end(),'\''),code.end());
        const bool direct=selected&&(raw=="nh"||raw=="xx"||raw=="srf"||raw=="pysrf"||
            raw=="shurfa"||raw=="shuruf"||raw=="pinyinsrf"||raw=="hsmw"||raw=="zg"||
            raw=="zj"||raw=="xian"||raw=="ne"||code=="hao"||code=="haode"||
            code=="yixia"||code=="zhengliyixia");
        if(direct){
            prefer(page,raw,preferred);
        }else if(py.empty()){
            repair(page,raw,left);
        }else if(py.size()>1&&py.size()<=channel::SYLLABLES){
            if(stats)stats->rerank(raw,left,page);
            if(py.size()==2&&selected&&(left.empty()||!history.empty())&&!encode(preferred,py).empty())
                prefer(page,raw,preferred);
            // Seed the shared bidirectional + masked searches with complete
            // word-graph paths. Never feed a partial prefix into either net.
            vector<Match> seeds;
            for(const auto& row:page.choices){
                if(row.used!=raw.size())continue;
                auto ids=encode(row.text,py);
                if(!ids.empty())seeds.push_back({move(ids),0});
                if(seeds.size()==5)break;
            }
            auto exact=r.words(code,false,5);
            auto strong=find_if(exact.begin(),exact.end(),[&](const Match& m){
                return m.score>=3000&&r.reading(m.tokens)==py;
            });
            if(strong!=exact.end() && (left.empty()||strong->score<4000))
                prefer(page,raw,r.text(strong->tokens));
            bool complete=!page.choices.empty()&&page.choices[0].used==raw.size();
            if(strong==exact.end()&&(!complete||py.size()>=3)){
                auto predictions=sentence(py,left,seeds);
                if(!predictions.empty()){
                    const auto& best=predictions[0];
                    const bool known=complete&&stats&&stats->weight(page.choices[0].text)>=8;
                    const bool number=complete&&page.choices[0].text.find(L'号')!=wstring::npos;
                    bool accept=!complete||py.size()>=5||(!known&&!number&&
                        (best.value>=-.85f||(!offset&&py.size()>=4)));
                    prefer(page,raw,best.text,accept?0:1);
                    for(size_t i=1;i<min<size_t>(predictions.size(),4);i++)
                        prefer(page,raw,predictions[i].text,i+1);
                }
            }
            if(!page.choices.empty()&&page.choices.front().used==raw.size()){
                auto winner=page.choices.front().text;
                optional<vector<float>> discourse;
                if(!encode(winner,py).empty())
                    prefer(page,raw,adjust(py,winner,left,history,discourse));
            }
        }
        // Leave room on the first page for a genuine prefix when
        // abbreviation and repair proposals otherwise fill every slot.
        if(page.choices.size()>5){
            auto& rows=page.choices;
            auto it=find_if(rows.begin(),rows.end(),[&](const Choice& c){
                return c.used<raw.size()&&c.text.size()>=2&&
                       rows[0].text.compare(0,c.text.size(),c.text)==0;
            });
            if(it!=rows.end()&&it>=rows.begin()+5)rotate(rows.begin()+4,it,it+1);
        }
        if(stats)stats->appendTail(raw,page);
        return move(page.choices);
    }
};
Decoder::Decoder(const wstring& dir):model(make_shared<Model>(fs::path(dir))){}
Decoder::Decoder(const string& dir,bool priors):model(make_shared<Model>(fs::u8path(dir),priors)){}
const void* Decoder::speller() const noexcept{return model->r.spelling.get();}
void Decoder::beginComposition() noexcept{
    if(!model->beam)model->beam.reset(hs_beam_new());
}
void Decoder::reset() noexcept{model->beam.reset();}
Page Decoder::lexical(const string& raw)const{
    auto pos=model->words.lexicalOffset(raw);
    if(!pos)return {};
    auto page=model->seeds(raw);
    model->words.lexical(page,pos);
    return page;
}
Page Decoder::graph(const string& raw,const wstring& prefix)const{
    auto page=model->seeds(raw);
    model->words.expand(page,raw,prefix);
    return page;
}
Page Decoder::consensus(const string& raw,const wstring& prefix,const Networks& nets)const{
    return model->consensus(raw,prefix,nets);
}
vector<Choice> Decoder::lookup(const string& code,const wstring& prefix)const{
    // Each separator is only a boundary marker, not part of the 32 Hanzi budget.
    wstring_view recent(prefix);
    size_t count=0;
    for(size_t i=recent.size();i>0;--i){
        if(recent[i-1]!=L'。'&&++count>32){recent.remove_prefix(i);break;}
    }
    auto split=recent.rfind(L'。');
    if(split==wstring_view::npos)return model->desktop(code,wstring(recent),{});
    return model->desktop(code,wstring(recent.substr(split+1)),recent.substr(0,split));
}
bool Decoder::verify()const{
    model->r.language();
    model->r.repair();
    return !model->r.predictDiscourse(L"之前的话。现在继续").empty();
}
} // namespace devil
