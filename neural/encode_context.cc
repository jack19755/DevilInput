// SPDX-License-Identifier: GPL-3.0-or-later
// Exact same weighted segmentation as lab/prepare13.py. All input is
// validated U+4E00..U+9FFF, so a character always occupies three bytes.
#include <array>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>
using namespace std;
struct Entry {int cost=0;array<uint16_t,8> token{};};
int main(int argc,char** argv) {
    if(argc!=2)return 2;
    const string folder=argv[1];
    unordered_map<string,Entry> lex;
    lex.reserve(600000);
    ifstream vocab(folder+"/lex.tsv");
    string w;
    int cost;
    while(vocab>>w>>cost){
        if(w.size()%3||w.size()>24)return 3;
        Entry e;e.cost=cost;
        for(size_t j=0;j<w.size()/3;j++)
            if(!(vocab>>e.token[j])||!e.token[j])return 4;
        lex.emplace(w,e);
    }
    if(lex.size()<500000)return 5;
    for(string part:{"train","dev"}){
        ifstream in(folder+"/"+part+".han");
        ofstream out(folder+"/"+part+".ids",ios::binary);
        ofstream stats(folder+"/"+part+".counts");
        string prev,src;
        long chars=0,skips=0,rows=0;
        auto flush=[&](){
            if(!prev.empty())stats<<prev<<' '<<chars<<' '<<rows<<' '<<skips<<'\n';
            prev=src;
            chars=skips=rows=0;
        };
        while(in>>src>>w){
            if(src!=prev)flush();
            if(w.size()%3||w.size()>3*96)return 6;
            int n=w.size()/3;
            int dp[97]{},step[96]{};
            const Entry *choice[96]{};
            for(int i=n-1;i>=0;i--){
                dp[i]=205+dp[i+1];step[i]=1;
                for(int j=1;j<=8&&i+j<=n;j++){
                    auto it=lex.find(w.substr(i*3,j*3));
                    if(it!=lex.end()&&dp[i+j]+it->second.cost<dp[i]){
                        dp[i]=dp[i+j]+it->second.cost;
                        step[i]=j;choice[i]=&it->second;
                    }
                }
            }
            uint16_t buf[97];
            buf[0]=n;
            bool complete=true;
            for(int i=0;i<n;i+=step[i]){
                if(!choice[i]){complete=false;break;}
                for(int j=0;j<step[i];j++)buf[i+j+1]=choice[i]->token[j];
            }
            if(!complete){skips+=n;continue;}
            out.write(reinterpret_cast<const char*>(buf),2*(n+1));
            chars+=n;rows++;
        }
        flush();out.close();stats.close();
        if(!out||!stats||!in.eof())return 7;
    }
}
