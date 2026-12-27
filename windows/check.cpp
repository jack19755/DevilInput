// SPDX-License-Identifier: GPL-3.0-or-later
#include <windows.h>
#include <iostream>
#include <stdexcept>
#include "engine.hpp"
#include "decoder.hpp"
using namespace std;
using namespace devil;
static string utf8(const wstring& text){
    string s(text.size()*4,'\0');
    int n=WideCharToMultiByte(CP_UTF8,0,text.data(),int(text.size()),s.data(),int(s.size()),nullptr,nullptr);
    s.resize(n);
    return s;
}
static void require(bool pass,const char* what){
    if(!pass)throw runtime_error(what);
}
int wmain(int argc,wchar_t** argv) try {
    wstring dir(32768,L'\0');
    DWORD len=GetModuleFileNameW(nullptr,dir.data(),DWORD(dir.size()));
    require(len && len<dir.size(),"Module path");
    dir.resize(len);
    dir.resize(dir.find_last_of(L"\\/"));
    SetConsoleOutputCP(CP_UTF8);
    {
        Decoder d(dir);
        d.verify();
        if(argc>1){
            for(int i=1;i<argc;i++){
                wstring arg(argv[i]);size_t pos=arg.find(L':');
                auto prefix=pos==wstring::npos?wstring():arg.substr(0,pos);
                cout<<utf8(arg)<<" ";
                auto items=d.lookup(utf8(arg.substr(pos+1)),prefix);
                for(size_t j=0;j<min<size_t>(items.size(),5);j++)
                    cout<<utf8(items[j].text)<<"/"<<items[j].used<<" ";
                cout<<endl;
            }
            return 0;
        }
        struct Case { const char* code; const wchar_t* expected; const wchar_t* left=L""; };
        for(auto t:{Case{"nihao",L"你好"}, {"haode",L"好的"}, {"haode",L"号的",L"手机"},
                    {"zhengliyixia",L"整理一下"}, {"yixia",L"以下",L"十岁"},
                    {"yongyu",L"用语",L"日常"}, {"youxiang",L"油箱",L"汽车"},
                    {"shijian",L"事件",L"重大"},{"shijian",L"时间",L"会议"},
                    {"nihoa",L"你好"},{"zhnegliyixai",L"整理一下"},{"nimingtainyoukognma",L"你明天有空吗"},
                    {"nihaoshijie",L"你好世界"},{"xi'an",L"西安"},{"pysrf",L"拼音输入法"},
                    {"nizaiduozhaoyixierichangyongyudeyangben",L"你再多找一些日常用语的样本"},
                    {"nikankanwoshibushidacuozile",L"你看看我是不是打错字了"}}){
            auto items=d.lookup(t.code,t.left);
            require(!items.empty(),"Missing default candidate");
            if(items.front().text!=t.expected || items.front().used!=strlen(t.code)){
                cerr<<t.code<<" expected "<<utf8(t.expected)<<", got "<<utf8(items.front().text)<<endl;
                return 2;
            }
        }
        require(d.lookup("").empty()&&d.lookup("42").empty()&&d.lookup(string(97,'a')).empty(),"Boundaries");
        cout<<"Offline model and context tests passed."<<endl;
    }
    Engine e(dir);
    wstring result;
    auto tap=[&](unsigned vk,bool up=false){
        bool shift=vk==VK_SHIFT&&!up;
        require(e.wants(vk,shift,false,false,false,false,up),"Expected handled key");
        require(e.key(vk,shift,false,false,false,false,up,result),"Key was dropped");
    };
    auto type=[&](const string& keys){for(char c:keys)tap(c);};
    type("NIHAO");tap(VK_LEFT);tap(VK_BACK);tap('A');tap(VK_END);tap('1');
    require(result==L"你好"&&!e.view().visible,"Edit and select");
    type("IPV");tap('4');require(result==L"ipv4","IPv4 input");
    type("SHOUJI");tap(VK_SPACE);require(result==L"手机","Context seed");
    type("HAODE");tap(VK_SPACE);require(result==L"号的","Context reuse");
    e.reset();type("HAODE");tap(VK_SPACE);require(result==L"好的","Reset on focus");
    type("SHI");require(e.view().pageCount>1,"Paging");
    require(e.click(-2,result)&&e.view().pageIndex==1,"Next page");
    require(e.click(-1,result)&&!e.view().pageIndex,"Previous page");
    auto text=e.view().page.front();
    require(e.click(0,result)&&result==text,"Select with mouse");
    type("NI");tap(VK_ESCAPE);require(!e.view().visible,"Escape");
    tap(VK_SHIFT);tap(VK_SHIFT,true);require(!e.chinese(),"Shift toggle");
    require(!e.wants('A',false,false,false,false,false,false),"English pass-through");
    e.setChinese(true);
    require(!e.wants('V',false,true,false,false,false,false),"Shortcut pass-through");
    cout<<"Keyboard, focus reset and candidate tests passed."<<endl;
    return 0;
} catch(const exception& e){cerr<<"FAIL: "<<e.what()<<endl;return 1;}
