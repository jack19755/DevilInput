// SPDX-License-Identifier: GPL-3.0-or-later
// Independent, stream-only audit of the encoded training and validation sets.
// Never writes input text, examples or per-row diagnostics.
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
#include <vector>
using namespace std;
using View=string_view;
using ID=uint16_t;
struct Entry {int cost; array<ID,8> tokens;};
struct Case {
    string gold;
    bool same=false,inside=false,one=false,one_inside=false;
};
struct Stats {
    size_t total=0,size=0,lost=0,unmapped=0,minlen=1000,maxlen=0;
};
void check(bool ok,const char* why){
    if (!ok) throw runtime_error(why);
}
string load(const string& path){
    ifstream f(path,ios::binary|ios::ate);
    check(f && f.tellg()>0,"Cannot open input");
    string s(static_cast<size_t>(f.tellg()),'\0');
    f.seekg(0);
    check(bool(f.read(s.data(),s.size())),"Short read");
    return s;
}
unsigned read16(const string& bytes,size_t& at) {
    check(at+2<=bytes.size(),"Incomplete token");
    unsigned low=static_cast<unsigned char>(bytes[at++]);
    return low+256*static_cast<unsigned char>(bytes[at++]);
}
int main(int argc,char**argv) try {
    check(argc==2,"Expected data directory");
    string root=argv[1]; root+="/";
    vector<string> chars(1);
    int num=0; check(bool(cin>>num) && num>=1 && num<65535,"Inventory size");
    for(int i=0;i<num;i++){
        string s;check(bool(cin>>s) && s.size()==3,"Inventory character");chars.push_back(s);
    }
    int ncases;check(bool(cin>>ncases)&&ncases>=0,"Case count");
    vector<Case> cases(ncases);
    // An equal-length window that differs at just one Chinese character
    // necessarily matches at least one of these two disjoint anchors.
    unordered_map<View,vector<pair<int,int>>> anchors;
    for(int i=0;i<ncases;i++) {
        string& s=cases[i].gold;
        check(bool(cin>>s) && s.size()>=18 && s.size()%3==0,"Incorrect test length");
        for(int offset : {0,static_cast<int>(s.size())-9})
            anchors[View(s).substr(offset,9)].push_back({i,offset});
    }
    string lextext=load(root+"lex.tsv");
    unordered_map<View,Entry> dict;dict.reserve(550000);
    size_t line=0;
    while(line<lextext.size()){
        auto end=lextext.find('\n',line), cut=lextext.find(' ',line);
        check(end!=string::npos && cut<end && (cut-line)%3==0 && cut-line<=24,"Dictionary key");
        View word=View(lextext).substr(line,cut-line);
        const char *p=lextext.data()+cut;
        auto integer=[&](){
            check(*p==' ',"Expected decimal field");
            ++p;
            int x=0;
            while(*p>='0' && *p<='9')x=10*x+(*p++-'0');
            return x;
        };
        Entry e{};
        e.cost=integer();
        for(size_t j=0;j<word.size();j+=3){
            int id=integer();
            check(id>0 && id<=num && chars[id]==word.substr(j,3),"Dictionary index mismatch");
            e.tokens[j/3]=ID(id);
        }
        check(p==lextext.data()+end && dict.emplace(word,e).second,"Duplicate or malformed dictionary entry");
        line=end+1;
    }
    cout<<"vocab "<<dict.size()<<"\n";
    for (const string split:{"train","dev"}){
        const auto han=load(root+split+".han"),ids=load(root+split+".ids");
        unordered_set<View> seen;seen.reserve(split=="train"?1600000:13000);
        map<string,Stats> stats;
        size_t pos=0,cp=0;
        while(pos<han.size()){
            auto end=han.find('\n',pos), sep=han.find(' ',pos);
            check(end!=string::npos && sep<end,"Malformed line");
            string label=han.substr(pos,sep-pos);
            View w=View(han).substr(sep+1,end-sep-1);
            check(w.size()<=192 && w.size()>=6 && w.size()%3==0,"Incorrect training length");
            pos=end+1;
            auto &s=stats[label];
            int n=static_cast<int>(w.size()/3);
            // Recompute minimum-cost segmentation from the end. For ties,
            // explicitly choose the smallest first token length.
            int costs[65]{};
            ID tokens[64]{};
            int sizes[64]{};
            for(int i=n-1;i>=0;i--){
                costs[i]=205+costs[i+1];sizes[i]=1;
                for(int width=min(n-i,8);width;--width){
                    auto it=dict.find(w.substr(i*3,width*3));
                    if(it==dict.end())continue;
                    const Entry& e=it->second;
                    int x=e.cost+costs[i+width];
                    if(x<costs[i] || (x==costs[i] && width<sizes[i])){
                        costs[i]=x;sizes[i]=width;
                    }
                }
            }
            bool mapped=true;
            for(int i=0;i<n;i+=sizes[i]){
                auto f=dict.find(w.substr(i*3,sizes[i]*3));
                if(f==dict.end()){mapped=false;break;}
                copy_n(f->second.tokens.begin(),sizes[i],tokens+i);
            }
            if(!mapped){s.unmapped+=n;s.lost++;continue;}
            check(read16(ids,cp)==unsigned(n),"Length differs from .han");
            for(int i=0;i<n;i++){
                auto id=read16(ids,cp);
                check(id>0 && id<=unsigned(num) && chars[id]==w.substr(i*3,3),"Decoded character differs");
                check(id==tokens[i],"Pronunciation differs from vocabulary segmentation");
            }
            check(seen.insert(w).second,"Duplicate encoded surface");
            s.total+=n;s.size++;s.minlen=min(s.minlen,size_t(n));s.maxlen=max(s.maxlen,size_t(n));
            if(split=="dev"||n<6)continue;
            for(size_t i=0;i+9<=w.size();i+=3){
                auto it=anchors.find(w.substr(i,9));if(it==anchors.end())continue;
                for(auto [index,offset]:it->second){
                    auto& c=cases[index];const string& g=c.gold;
                    if(i<size_t(offset)||i-offset+g.size()>w.size())continue;
                    View sub=w.substr(i-offset,g.size());
                    int dist=0;
                    for(size_t k=0;k<g.size() && dist<=1;k+=3)
                        dist+=(memcmp(sub.data()+k,g.data()+k,3)!=0);
                    if(!dist)(w.size()==g.size()?c.same:c.inside)=true;
                    if(dist==1)(w.size()==g.size()?c.one:c.one_inside)=true;
                }
            }
        }
        check(cp==ids.size(),"Unused bytes in .ids");
        for(auto& [label,s]:stats){
            cout<<split<<' '<<label<<' '<<s.total<<' '<<s.size<<' '<<s.unmapped<<' '<<s.lost<<' '<<s.minlen<<' '<<s.maxlen<<"\n";
        }
        cout<<split<<"_unique "<<seen.size()<<"\n";
    }
    for(const auto& c:cases) cout<<"match "<<c.same<<' '<<c.inside<<' '<<c.one<<' '<<c.one_inside<<"\n";
    return 0;
}catch(const exception& e){
    cerr<<"audit failed: "<<e.what()<<"\n";return 2;
}
