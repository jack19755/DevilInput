// SPDX-License-Identifier: GPL-3.0-or-later
// The Windows host needs no Python, system pinyin service or on-disk history.
#include "decoder.hpp"
#include "../neural/speller.hpp"
#include <algorithm>
#include <filesystem>
#include <map>
#include <set>
#include <string_view>
#include <stdexcept>
#include <utility>
#include <cstring>
#ifdef _WIN32
#include <windows.h>
#endif
using T=uint16_t;
extern "C" {
void* hs_open(const char*,const char*,int,const T*);
void hs_close(void*);
int hs_decode(const void*,const T*,int,const T*,int,const T*,int,T*,float*);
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
struct Blob {
#ifdef _WIN32
    HANDLE file=INVALID_HANDLE_VALUE,section=nullptr;
    const unsigned char* data=nullptr;
    size_t size=0;
    ~Blob(){if(data)UnmapViewOfFile(data);if(section)CloseHandle(section);if(file!=INVALID_HANDLE_VALUE)CloseHandle(file);}
    void open(const fs::path& path){
        file=CreateFileW(path.c_str(),GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_DELETE,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
        LARGE_INTEGER n{};
        if(file==INVALID_HANDLE_VALUE||!GetFileSizeEx(file,&n)||n.QuadPart<64||n.QuadPart>100000000)
            throw runtime_error("Cannot open dictionary.bin");
        size=n.QuadPart;
        section=CreateFileMappingW(file,nullptr,PAGE_READONLY,0,0,nullptr);
        if(section)data=static_cast<const unsigned char*>(MapViewOfFile(section,FILE_MAP_READ,0,0,0));
        if(!data)throw runtime_error("Cannot map dictionary");
    }
#else
    vector<unsigned char> bytes;
    size_t size=0; const unsigned char* data=nullptr;
    void open(const fs::path& path){
        ifstream in(path,ios::binary|ios::ate);
        if(!in||in.tellg()<64||in.tellg()>100000000)throw runtime_error("Missing dictionary");
        size=in.tellg();bytes.resize(size);in.seekg(0);
        if(!in.read(reinterpret_cast<char*>(bytes.data()),size))throw runtime_error("Short dictionary");
        data=bytes.data();
    }
#endif
};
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
struct Resources {
    fs::path dir;
    Blob dict;
    vector<string> sounds{""};
    vector<wchar_t> letters;
    Tokens group,sizes;
    array<T,65536> history{};
    const uint32_t* offsets=nullptr;
    const Entry* entries=nullptr;
    const T* pool=nullptr;
    uint32_t total=0,tokenCount=0;
    unique_ptr<channel::Speller> spelling;
    unique_ptr<void,decltype(&hs_close)> pair{nullptr,&hs_close};
    unique_ptr<void,decltype(&context_close)> masked{nullptr,&context_close};
    unique_ptr<void,decltype(&noisy_close)> noisy{nullptr,&noisy_close};
    string name(const string& file)const{return (dir/file).u8string();}
    void load(const wstring& folder){
        dir=fs::path(folder);dict.open(dir/"dictionary.bin");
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
    explicit Model(const wstring& dir){r.load(dir);}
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
    vector<Pick> sentence(const Tokens& p,const wstring& prefix,const vector<Match>& exact){
        vector<Pick> result;
        int n=int(p.size());
        if(n<2||n>32)return result;
        r.language();
        auto left=previous(prefix);
        T seeds[5*32]{},out[19*32]{};
        int k=0;
        for(const auto& match:exact){
            if(r.reading(match.tokens)!=p)continue;
            copy(match.tokens.begin(),match.tokens.end(),seeds+n*k);
            if(++k==5)break;
        }
        float logits[38]{};
        int count=hs_decode(r.pair.get(),left.data()+5,n,p.data(),k,seeds,19,out,logits);
        if(count<1||count>19)throw runtime_error("Sentence decode failed");
        vector<pair<float,Tokens>> full;
        for(int i=0;i<count;i++)
            full.push_back({.5f*(logits[2*i]+logits[2*i+1]),Tokens(out+i*n,out+(i+1)*n)});
        stable_sort(full.begin(),full.end(),[](const auto& a,const auto& b){return a.first>b.first;});
        for(const auto& h:full)result.push_back({r.text(h.second),h.first});
        if(n>=4){
            T source[6*32]{},alt[16*32]{};
            int nSeeds=min<int>(6,count);
            for(int i=0;i<nSeeds;i++)copy_n(full[i].second.begin(),n,source+i*n);
            float scores[32]{};
            int nr=context_search(r.masked.get(),left.data(),p.data(),n,source,nSeeds,16,alt,scores);
            if(nr<1||nr>16)throw runtime_error("Context decode failed");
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
            result.insert(result.begin(),ranked.begin(),ranked.begin()+min<size_t>(2,ranked.size()));
        }
        return result;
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
    wstring adjust(const Tokens& py,wstring text,const wstring& left){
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
            string p=s+" "+r.sounds[py[j+1]];
            auto suffix=text.substr(j+2);
            if(p=="yong yu" && (suffix.empty()||suffix.rfind(L"的",0)==0||suffix.rfind(L"是",0)==0)){
                for(const auto* word:{L"日常",L"网络",L"文明",L"口头",L"礼貌",L"常见",L"专业",L"旅游",L"客服",L"聊天"})
                    if(ends(before,word))text.replace(j,2,L"用语");
            }
            if(p=="yi xia"&&text.substr(j,2)==L"以下"&&suffix.empty()){
                for(const auto* word:{L"等",L"看",L"说",L"搜",L"试",L"找",L"改",L"想",L"检查",L"整理",L"确认",L"了解",L"研究"})
                    if(ends(before,word))text.replace(j,2,L"一下");
            }
            if(p=="da cuo" && j+2<py.size() && r.sounds[py[j+2]]=="zi" && !ends(before,L"犯了") &&
                (suffix.size()==1 || suffix.substr(1,1)==L"了"))text.replace(j,3,L"打错字");
            if(p=="shu ru" && j+2<py.size()&&r.sounds[py[j+2]]=="fa"&&suffix.size()==1)
                text.replace(j,3,L"输入法");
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
    vector<Choice> lookup(const string& raw,const wstring& left){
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
                add(adjust(best,r.text(exact.front().tokens),left));
        }
        if(!parts.empty()){
            if(parts.size()>1&&parts.size()<=32){
                auto list=sentence(parts,left,exact);
                if(!list.empty()){
                    add(adjust(parts,list[0].text,left));
                    add(list[0].text);
                }
                for(size_t i=0;i<min<size_t>(3,exact.size());i++)add(r.text(exact[i].tokens));
                for(size_t i=1;i<min<size_t>(5,list.size());i++)add(list[i].text);
            }
            for(auto& e:exact)add(r.text(e.tokens));
        }else{
            if(!initials.empty()&&(initials[0].score>=3000||code.find_first_of("aeiouv")==string::npos))
                add(r.text(initials.front().tokens));
            if(cuts.empty()&&raw.size()>=4&&raw.size()<=64&&raw.find_first_of("aeiouv")!=string::npos){
                auto guesses=corrections(raw,left);
                for(auto& p:guesses)add(p.first,raw.size(),p.second);
            }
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
};
Decoder::Decoder(const wstring& dir):model(make_shared<Model>(dir)){}
vector<Choice> Decoder::lookup(const string& code,const wstring& prefix)const{
    return model->lookup(code,prefix.substr(prefix.size()>32?prefix.size()-32:0));
}
void Decoder::verify()const{model->r.language();model->r.repair();}
} // namespace devil
