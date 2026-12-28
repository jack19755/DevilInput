// SPDX-License-Identifier: GPL-3.0-or-later
#include <windows.h>
#include <algorithm>
#include <chrono>
#include "engine.hpp"
#include "decoder.hpp"

namespace devil {
using namespace std;
using Clock=chrono::steady_clock;
namespace {
constexpr size_t kPage=5;
bool isShift(unsigned key){return key==VK_SHIFT||key==VK_LSHIFT||key==VK_RSHIFT;}
bool isNumber(unsigned key){return (key>='0'&&key<='9')||(key>=VK_NUMPAD0&&key<=VK_NUMPAD9);}
wchar_t punctuation(unsigned key,bool shift){
    if(shift){
        switch(key){
            case '1':return L'！';
            case VK_OEM_2:return L'？';
            case VK_OEM_1:return L'：';
            default:return 0;
        }
    }
    switch(key){
        case VK_OEM_COMMA:return L'，';
        case VK_OEM_PERIOD:return L'。';
        case VK_OEM_1:return L'；';
        case VK_OEM_5:return L'、';
        default:return 0;
    }
}
}
struct Engine::State {
    explicit State(wstring path):folder(move(path)){left.reserve(64);}
    wstring folder,left;
    size_t remembered=0;
    unique_ptr<Decoder> decoder;
    Clock::time_point time{};
    bool zh=true,pendingShift=false;
    string raw,lastEdit;
    vector<pair<wstring,string>> fixed;
    vector<Choice> candidates;
    size_t caret=0,index=0;
    View ui;

    void forget() noexcept {
        if(!left.empty())SecureZeroMemory(left.data(),left.size()*sizeof(wchar_t));
        if(decoder)decoder->reset();
        lastEdit.clear();
        left.clear();
        remembered=0;
    }
    void clear() noexcept {
        if(decoder)decoder->reset();
        fixed.clear();raw.clear();candidates.clear();
        caret=index=0;
        ui={};pendingShift=false;
    }
    wstring prefix() const {
        wstring s;
        for(auto& item:fixed)s+=item.first;
        return s;
    }
    wstring literal() const {return prefix()+wstring(raw.begin(),raw.end());}
    void finish(wstring& result,wstring text,wchar_t stop=0,string edit={}){
        lastEdit=move(edit);
        result=move(text);
        if(any_of(result.begin(),result.end(),[](wchar_t c){return c<0x3400||c>0x9fff;})){
            forget(); // literal, identifier or raw pinyin
        }else if(!result.empty()){
            for(wchar_t c:result){
                if(remembered==32){
                    left.erase(0,left[1]==L'。'?2:1);
                    --remembered;
                }
                left+=c;
                ++remembered;
            }
            time=Clock::now();
        }
        if(stop){
            lastEdit.clear();
            // Normalize boundaries, never prolong the timer for punctuation alone.
            if(!left.empty()&&left.back()!=L'。')left+=L'。';
            result+=stop;
        }
        clear();
    }
    void display(){
        ui.visible=!raw.empty();
        ui.preedit=literal();
        ui.caret=ui.preedit.size()-raw.size()+caret;
        ui.page.clear();
        ui.pageIndex=int(index/kPage);
        ui.pageCount=int((candidates.size()+kPage-1)/kPage);
        ui.selected=int(index%kPage);
        ui.hint.clear();
        if(!candidates.empty())ui.hint=candidates[index].hint;
        for(size_t i=index-index%kPage;i<min(index-index%kPage+kPage,candidates.size());i++)
            ui.page.push_back(candidates[i].text+(candidates[i].segment?L"〔分段〕":L""));
    }
    void refresh(){
        if(raw.empty()){clear();return;}
        if(!decoder)decoder=make_unique<Decoder>(folder);
        decoder->beginComposition();
        Options opts;
        opts.editHint=lastEdit;
        candidates=decoder->lookup(raw,left+prefix(),opts);
        index=0;
        display();
    }
    void choose(size_t pos,wstring& result){
        if(pos>=candidates.size())return;
        const auto& item=candidates[pos];
        if(item.used>=raw.size())finish(result,prefix()+item.text,0,Decoder::edit(raw,item));
        else {
            decoder->reset();
            fixed.emplace_back(item.text,raw.substr(0,item.used));
            raw.erase(0,item.used);
            caret=raw.size();
            refresh();
        }
    }
    void turn(bool forward){
        size_t offset=index-index%kPage;
        if(forward&&offset+kPage<candidates.size())index=offset+kPage;
        if(!forward&&offset>=kPage)index=offset-kPage;
        display();
    }
};
Engine::Engine(const wstring& path):state(make_unique<State>(path)){}
Engine::~Engine(){reset();}
const View& Engine::view()const noexcept{return state->ui;}
bool Engine::chinese()const noexcept{return state->zh;}
void Engine::reset()noexcept{state->clear();state->forget();}
void Engine::setChinese(bool enabled)noexcept{reset();state->zh=enabled;}
bool Engine::expire()noexcept{
    if(state->left.empty()||Clock::now()-state->time<chrono::seconds(20))return false;
    state->forget();
    if(state->raw.empty())return false;
    try{state->refresh();}catch(...){state->clear();}
    return true;
}
bool Engine::wants(unsigned vk,bool shift,bool ctrl,bool alt,bool win,bool caps,bool up)const noexcept{
    if(ctrl||alt||win||caps)return false;
    if(isShift(vk))return !up||state->pendingShift;
    if(up||!chinese())return false;
    if(punctuation(vk,shift))return true;
    if(shift)return false;
    if(vk>='A'&&vk<='Z')return true;
    if(state->raw.empty())return false;
    if(isNumber(vk))return true;
    switch(vk){
        case VK_BACK:case VK_DELETE:case VK_ESCAPE:case VK_RETURN:case VK_SPACE:
        case VK_LEFT:case VK_RIGHT:case VK_HOME:case VK_END:case VK_UP:case VK_DOWN:
        case VK_PRIOR:case VK_NEXT:case VK_OEM_MINUS:case VK_OEM_PLUS:case VK_OEM_7:
            return true;
        default:return false;
    }
}
bool Engine::click(int choice,wstring& result){
    result.clear();
    if(expire())return true; // the click belonged to the expired page
    if(!view().visible)return false;
    if(choice==-1||choice==-2)state->turn(choice==-2);
    else if(choice>=0&&size_t(choice)<view().page.size())
        state->choose(state->index-state->index%kPage+size_t(choice),result);
    else return false;
    return true;
}
bool Engine::key(unsigned vk,bool shift,bool ctrl,bool alt,bool win,bool caps,bool up,wstring& result){
    result.clear();
    if(!wants(vk,shift,ctrl,alt,win,caps,up)){
        if(!up)reset();
        return false;
    }
    expire();
    auto& s=*state;
    if(isShift(vk)){
        if(!up)s.pendingShift=true;
        else {
            if(!s.raw.empty())s.finish(result,s.literal());
            setChinese(!s.zh);
        }
        return true;
    }
    s.pendingShift=false;
    if(auto c=punctuation(vk,shift)){
        wstring text=s.literal();
        if(!s.candidates.empty()&&s.candidates[s.index].used==s.raw.size())
            text=s.prefix()+s.candidates[s.index].text;
        s.finish(result,move(text),c);
    }else if((vk>='A'&&vk<='Z')||vk==VK_OEM_7){
        char c=vk==VK_OEM_7?'\'':char(vk-'A'+'a');
        size_t count=s.raw.size();
        for(auto& part:s.fixed)count+=part.second.size();
        if(count>=96)s.finish(result,s.literal()+wchar_t(c));
        else {
            s.raw.insert(s.caret++,1,c);
            s.refresh();
        }
    }else if(isNumber(vk)){
        unsigned n=vk>=VK_NUMPAD0?vk-VK_NUMPAD0:vk-'0';
        bool literal=(!s.candidates.empty()&&s.candidates.front().text==wstring(s.raw.begin(),s.raw.end()))||
                     s.raw=="ipv"||s.raw=="python"||s.raw=="utf"||s.raw=="win"||
                     s.raw=="http"||s.raw=="usb"||s.raw=="sha"||s.raw=="mp";
        if(!literal&&n&&n<=s.ui.page.size())return click(int(n-1),result);
        s.finish(result,s.literal()+wchar_t(L'0'+n));
    }else switch(vk){
        case VK_ESCAPE:reset();break;
        case VK_RETURN:s.finish(result,s.literal());break;
        case VK_SPACE:
            if(s.candidates.empty())s.finish(result,s.literal());
            else s.choose(s.index,result);
            break;
        case VK_BACK:case VK_DELETE:
            if(!s.fixed.empty()&&((vk==VK_BACK&&s.caret==0)||s.raw.size()==1)){
                s.raw=s.fixed.back().second+s.raw;
                s.caret+=s.fixed.back().second.size();
                s.fixed.pop_back();
            }else if(vk==VK_BACK&&s.caret)s.raw.erase(--s.caret,1);
            else if(vk==VK_DELETE&&s.caret<s.raw.size())s.raw.erase(s.caret,1);
            s.refresh();break;
        case VK_LEFT:if(s.caret)--s.caret;s.display();break;
        case VK_RIGHT:if(s.caret<s.raw.size())++s.caret;s.display();break;
        case VK_HOME:s.caret=0;s.display();break;
        case VK_END:s.caret=s.raw.size();s.display();break;
        case VK_DOWN:if(s.index+1<s.candidates.size())++s.index;s.display();break;
        case VK_UP:if(s.index)--s.index;s.display();break;
        case VK_NEXT:case VK_OEM_PLUS:s.turn(true);break;
        case VK_PRIOR:case VK_OEM_MINUS:s.turn(false);break;
    }
    return true;
}
}
