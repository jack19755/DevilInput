// SPDX-License-Identifier: GPL-3.0-or-later
#include <windows.h>
#include <algorithm>
#include <iostream>
#include <set>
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
        bool hasDiscourse=d.verify();
        if(argc==2&&wstring(argv[1])==L"--require-discourse"){
            require(hasDiscourse,"Missing or invalid discourse model");
        }else if(argc==2&&wstring(argv[1])==L"--require-fallback"){
            require(!hasDiscourse,"Unexpected discourse model");
        }else if(argc>1){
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
                    {"youxiang",L"油箱",L"我们在讨论汽车的油耗。"},
                    {"youxiang",L"邮箱",L"汽车。邮件。"},
                    {"youxiang",L"邮箱",L"汽车。电子"},
                    {"youxiang",L"邮箱",L"汽车和邮件。"},
                    {"youxiang",L"邮箱",L"汽。车。"},
                    {"youxiangdizhi",L"邮箱地址",L"汽车。"},
                    {"qingjianchayixiayouxiang",L"请检查一下油箱",L"汽车。"},
                    {"denglu",L"登陆",L"台风。"},{"denglu",L"登录",L"台风。账号"},
                    {"shijian",L"时间",L"重大。"},{"haode",L"好的",L"手机。"},
                    {"nihoa",L"你好"},{"zhnegliyixai",L"整理一下"},{"nimingtainyoukognma",L"你明天有空吗"},
                    {"nihaoshijie",L"你好世界"},{"xi'an",L"西安"},{"pysrf",L"拼音输入法"},
                    {"shoujihaode",L"手机号的"},{"wodehaoma",L"我的号码"},
                    {"xbyiqichifnba",L"下班一起吃饭吧"},{"qingjcyixiadaima",L"请检查一下代码"},
                    {"wmkyy",L"我们可以用"},{"woxiangqubeijing",L"我想去北京"},
                    {"qingbangwogaiyixiazheduandaima",L"请帮我改一下这段代码"},
                    {"nizaiduozhaoyixierichangyongyudeyangben",L"你再多找一些日常用语的样本"},
                    {"nikankanwoshibushidacuozile",L"你看看我是不是打错字了"}}){
            auto items=d.lookup(t.code,t.left);
            require(!items.empty(),"Missing default candidate");
            if(items.front().text!=t.expected || items.front().used!=strlen(t.code)){
                cerr<<t.code<<" expected "<<utf8(t.expected)<<", got "<<utf8(items.front().text)<<endl;
                return 2;
            }
        }
        auto shi=d.lookup("shi");
        set<wstring> singles;
        for(const auto& item:shi){
            if(item.used==3 && item.text.size()==1)singles.insert(item.text);
        }
        require(singles.size()>=200 && singles.count(L"䶡"),"Missing extended single-character table");
        auto parts=d.lookup("nihaoshijie");
        require(any_of(parts.begin(),parts.end(),[](const auto& c){
            return c.text==L"你好" && c.used==5;
        }),"Partial selection did not preserve the first two syllables");
        cout<<"Shared word graph, mixed initials, partial selection and deep paging passed."<<endl;
        // These readings have no lexical cues. With the same decoder and
        // dictionary, the earlier utterance can only act through discourse.nn.
        struct CrossCase { const wchar_t* earlier; const char* code; const wchar_t* learned; const wchar_t* fallback; };
        for(auto t:{CrossCase{L"新买的跑车明显比老车更费油。","youhao",L"油耗",L"友好"},
                    {L"我想知道每百公里用多少汽油。平均","youhao",L"油耗",L"友好"},
                    {L"请用鼠标点选弹出菜单。","youjian",L"右键",L"邮件"},
                    {L"讨论美味佳肴。","meishi",L"美食",L"没事"}}){
            auto items=d.lookup(t.code,t.earlier);
            auto expected=hasDiscourse?t.learned:t.fallback;
            if(items.empty()||items.front().text!=expected||items.front().used!=strlen(t.code)){
                cerr<<t.code<<" discourse check expected "<<utf8(expected)<<endl;
                return 3;
            }
        }
        auto reset=d.lookup("youjian");
        require(!reset.empty()&&reset.front().text==L"邮件","Cached discourse affected next field");
        for(size_t n:{30,31}){
            auto items=d.lookup("youxiang",L"汽车。"+wstring(n,L'好')+L"。");
            require(!items.empty()&&items.front().text==(n==30?L"油箱":L"邮箱"),"32 Hanzi topic bound");
        }
        require(d.lookup("").empty()&&d.lookup("42").empty()&&d.lookup(string(97,'a')).empty(),"Boundaries");
        cout<<"Offline model and context tests passed ("
            <<(hasDiscourse?"discourse network available":"lexical fallback")<<")."<<endl;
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
    e.reset();type("NIHAOSHIJIE");
    const auto& page=e.view().page;
    auto first=find(page.begin(),page.end(),L"你好");
    require(first!=page.end(),"No first-page partial selection");
    tap('1'+unsigned(first-page.begin()));
    require(result.empty()&&e.view().visible&&e.view().preedit==L"你好shijie","Remainder after partial selection");
    tap(VK_SPACE);require(result==L"你好世界","Partial selection final commit");
    e.reset();type("WMKYY");tap(VK_SPACE);
    require(result==L"我们可以用","Word graph keyboard input");
    e.reset();type("SHI");
    require(e.view().pageCount>=40,"Deep candidate paging");
    for(int i=0;i<39;i++)tap(VK_NEXT);
    require(e.view().pageIndex==39&&e.view().page.size()==5,"Missing page 40");
    auto rare=e.view().page[4];
    tap('5');require(result==rare&&!e.view().visible,"Select 200th candidate");
    e.reset();
    type("IPV");tap('4');require(result==L"ipv4","IPv4 input");
    type("SHOUJI");tap(VK_SPACE);require(result==L"手机","Context seed");
    type("HAODE");tap(VK_SPACE);require(result==L"号的","Context reuse");
    e.reset();type("HAODE");tap(VK_SPACE);require(result==L"好的","Reset on focus");
    for(auto key:{VK_OEM_PERIOD,VK_OEM_COMMA}){
        e.reset();
        type("QICHE");
        if(key==VK_OEM_PERIOD)tap(VK_SPACE);
        tap(key);
        require(result==(key==VK_OEM_PERIOD?L"。":L"汽车，"),"Punctuation commit");
        tap(VK_OEM_PERIOD);
        type("YOUXIANG");tap(VK_SPACE);
        require(result==L"油箱","Context across punctuation");
        e.reset();
        type("YOUXIANG");tap(VK_SPACE);
        require(result==L"邮箱","Topic cleared with focus");
    }
    e.reset();
    type("SHOUJI");tap(VK_OEM_PERIOD);
    type("HAODE");tap(VK_SPACE);
    require(result==L"好的","Do not carry an adjacent modifier across sentences");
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
