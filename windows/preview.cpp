// SPDX-License-Identifier: GPL-3.0-or-later
// Self-contained local test surface. Only keys addressed to our own EDIT
// control are processed. No COM registration, raw-input monitoring or hooks.
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include "engine.hpp"
#include "popup.hpp"
#include <windows.h>
#include <windowsx.h>
#include <commctrl.h>
#include <imm.h>
#include <shellapi.h>
#include <algorithm>
#include <array>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>

namespace devil { HMODULE g_module=nullptr; }

namespace {
constexpr wchar_t className[]=L"DevilInput.Preview.1";
constexpr wchar_t title[]=L"混世魔王 · 拼音试打";
enum : int { Editor=100, Mode, Example, Erase, Copy, Expiry, Restore };
template <typename T> T userApi(const char* name) {
    const FARPROC address=GetProcAddress(GetModuleHandleW(L"user32.dll"),name);
    T result=nullptr;
    static_assert(sizeof(result)==sizeof(address));
    std::memcpy(&result,&address,sizeof(result));
    return result;
}
std::wstring folder() {
    std::vector<wchar_t> buffer(32768);
    DWORD n=GetModuleFileNameW(nullptr,buffer.data(),DWORD(buffer.size()));
    if(!n || n>=buffer.size())throw std::runtime_error("Cannot find application directory");
    std::wstring s(buffer.data(),n);
    auto pos=s.find_last_of(L"\\/");
    if(pos==std::wstring::npos)throw std::runtime_error("Missing path separator");
    return s.substr(0,pos);
}
void rect(HDC dc,RECT r,COLORREF bg,int radius=0) {
    if(r.right<=r.left || r.bottom<=r.top)return;
    SetDCBrushColor(dc,bg);
    HGDIOBJ brush=GetStockObject(DC_BRUSH);
    if(!radius) {FillRect(dc,&r,static_cast<HBRUSH>(brush));return;}
    auto old=SelectObject(dc,brush);
    auto pen=SelectObject(dc,GetStockObject(NULL_PEN));
    RoundRect(dc,r.left,r.top,r.right+1,r.bottom+1,2*radius,2*radius);
    SelectObject(dc,pen);
    SelectObject(dc,old);
}
void text(HDC dc,HFONT font,COLORREF color,RECT area,const wchar_t* str,UINT align=DT_LEFT) {
    SetBkMode(dc,TRANSPARENT);
    SetTextColor(dc,color);
    HGDIOBJ old=SelectObject(dc,font);
    DrawTextW(dc,str,-1,&area,DT_VCENTER|DT_SINGLELINE|DT_NOPREFIX|DT_END_ELLIPSIS|align);
    SelectObject(dc,old);
}
struct Colors {
    COLORREF canvas,surface,ink,muted,line,accent,onAccent,tint,accentText;
    void read(){
        HIGHCONTRASTW hc{sizeof(hc),0,nullptr};
        if(SystemParametersInfoW(SPI_GETHIGHCONTRAST,sizeof(hc),&hc,0) && (hc.dwFlags&HCF_HIGHCONTRASTON)){
            *this={GetSysColor(COLOR_WINDOW),GetSysColor(COLOR_WINDOW),
                   GetSysColor(COLOR_WINDOWTEXT),GetSysColor(COLOR_WINDOWTEXT),
                   GetSysColor(COLOR_WINDOWFRAME),GetSysColor(COLOR_HIGHLIGHT),
                   GetSysColor(COLOR_HIGHLIGHTTEXT),GetSysColor(COLOR_WINDOW),GetSysColor(COLOR_WINDOWTEXT)};
            return;
        }
        DWORD light=1,n=sizeof(light);
        RegGetValueW(HKEY_CURRENT_USER,L"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",
                     L"AppsUseLightTheme",RRF_RT_REG_DWORD,nullptr,&light,&n);
        if(light)
            *this={RGB(246,246,252),RGB(255,255,255),RGB(32,29,56),RGB(100,99,125),
                   RGB(215,215,233),RGB(92,66,212),RGB(255,255,255),RGB(236,232,255),RGB(82,54,201)};
        else
            *this={RGB(25,25,34),RGB(35,35,47),RGB(249,249,253),RGB(181,180,201),
                   RGB(71,70,93),RGB(174,158,255),RGB(26,18,61),RGB(54,51,83),RGB(201,189,255)};
    }
};

struct Preview {
    devil::Engine engine;
    devil::Popup popup;
    HWND hwnd=nullptr,edit=nullptr,mode=nullptr,example=nullptr,copy=nullptr,erase=nullptr;
    HFONT header=nullptr,body=nullptr,small=nullptr,controls=nullptr;
    Colors color{};
    UINT dpi=96;
    RECT panel{};
    int length=0;
    bool failed=false;
    const bool smoke;
    explicit Preview(bool test):engine(folder()),smoke(test){}
    ~Preview(){
        if(hwnd)DestroyWindow(hwnd);
        clearFonts();
    }
    int px(int n)const{return MulDiv(n,int(dpi),96);}
    HFONT createFont(int size,int weight)const{
        return CreateFontW(-px(size),0,0,0,weight,FALSE,FALSE,FALSE,DEFAULT_CHARSET,
                           OUT_DEFAULT_PRECIS,CLIP_DEFAULT_PRECIS,CLEARTYPE_QUALITY,
                           DEFAULT_PITCH|FF_DONTCARE,L"Microsoft YaHei UI");
    }
    void clearFonts(){
        for(HFONT f:{header,body,small,controls})if(f)DeleteObject(f);
        header=body=small=controls=nullptr;
    }
    void setDpi(UINT nextDpi){
        if(nextDpi==dpi && body)return;
        dpi=nextDpi?nextDpi:96;
        HFONT oldBody=body;
        body=nullptr;
        clearFonts();
        header=createFont(23,FW_SEMIBOLD);
        body=createFont(20,FW_NORMAL);
        small=createFont(14,FW_NORMAL);
        controls=createFont(15,FW_MEDIUM);
        if(edit)SendMessageW(edit,WM_SETFONT,reinterpret_cast<WPARAM>(body),TRUE);
        if(oldBody)DeleteObject(oldBody);
    }
    HWND button(int id,const wchar_t* label){
        return CreateWindowExW(0,L"BUTTON",label,WS_CHILD|WS_VISIBLE|WS_TABSTOP|BS_OWNERDRAW,
                              0,0,1,1,hwnd,reinterpret_cast<HMENU>(INT_PTR(id)),devil::g_module,nullptr);
    }
    bool controlsReady(){
        color.read();
        edit=CreateWindowExW(0,L"EDIT",L"",WS_CHILD|WS_VISIBLE|WS_TABSTOP|WS_VSCROLL|
                    ES_MULTILINE|ES_WANTRETURN|ES_AUTOVSCROLL|ES_NOHIDESEL,0,0,1,1,hwnd,
                    reinterpret_cast<HMENU>(INT_PTR(Editor)),devil::g_module,nullptr);
        mode=button(Mode,L"中文   Shift");
        example=button(Example,L"试试  nizaima");
        erase=button(Erase,L"清空");
        copy=button(Copy,L"复制全文");
        if(!edit||!mode||!example||!erase||!copy)return false;
        if(!SetWindowSubclass(edit,editProc,1,reinterpret_cast<DWORD_PTR>(this)))return false;
        // Keep the system IME out of this one field, avoiding double input.
        ImmAssociateContext(edit,nullptr);
        SendMessageW(edit,EM_SETLIMITTEXT,1024*1024,0);
        SendMessageW(edit,WM_SETFONT,reinterpret_cast<WPARAM>(body),TRUE);
        EnableWindow(copy,FALSE); EnableWindow(erase,FALSE);
        return SetTimer(hwnd,Expiry,1000,nullptr)!=0;
    }
    void layout(){
        if(!edit||IsIconic(hwnd))return;
        RECT bounds{};
        GetClientRect(hwnd,&bounds);
        int right=bounds.right-px(24), bottom=bounds.bottom;
        int y=bottom-px(58);
        panel={px(24),px(99),right,bottom-px(119)};
        MoveWindow(edit,panel.left+px(15),panel.top+px(44),
                   std::max(1,int(panel.right-panel.left)-px(26)),
                   std::max(1,int(panel.bottom-panel.top)-px(56)),TRUE);
        MoveWindow(mode,right-px(110),px(25),px(110),px(36),TRUE);
        MoveWindow(example,px(24),y,px(144),px(37),TRUE);
        MoveWindow(erase,right-px(197),y,px(80),px(37),TRUE);
        MoveWindow(copy,right-px(107),y,px(107),px(37),TRUE);
        InvalidateRect(hwnd,nullptr,TRUE);
    }
    void paintButton(const DRAWITEMSTRUCT& item)const{
        bool off=item.itemState&ODS_DISABLED,down=item.itemState&ODS_SELECTED;
        bool primary=item.CtlID==Copy;
        bool light=item.CtlID==Mode || item.CtlID==Example;
        RECT r=item.rcItem;
        COLORREF bg=off || down ? color.line : primary?color.accent:light?color.tint:color.surface;
        COLORREF fg=off?color.muted:down?color.ink:primary?color.onAccent:light?color.accentText:color.ink;
        rect(item.hDC,r,color.canvas);
        rect(item.hDC,r,bg,px(9));
        wchar_t label[64]{};
        GetWindowTextW(item.hwndItem,label,64);
        text(item.hDC,controls,fg,r,label,DT_CENTER);
        if(item.itemState&ODS_FOCUS){InflateRect(&r,-px(4),-px(4));DrawFocusRect(item.hDC,&r);}
    }
    void paint()const{
        PAINTSTRUCT ps{};
        HDC dc=BeginPaint(hwnd,&ps);
        RECT bounds{};
        GetClientRect(hwnd,&bounds);
        int right=bounds.right-px(24);
        rect(dc,bounds,color.canvas);
        RECT badge{px(24),px(19),px(73),px(68)};
        rect(dc,badge,color.accent,px(14));
        text(dc,header,color.onAccent,badge,L"魔",DT_CENTER);
        text(dc,header,color.ink,{px(87),px(14),right-px(115),px(48)},L"混世魔王");
        text(dc,small,color.muted,{px(88),px(48),right-px(115),px(74)},L"离线拼音试打  ·  仅本窗口");
        rect(dc,panel,GetFocus()==edit?color.accent:color.line,px(13));
        RECT inner=panel;
        InflateRect(&inner,-px(1),-px(1));
        rect(dc,inner,color.surface,px(12));
        RECT head{panel.left+px(16),panel.top+px(4),right-px(16),panel.top+px(38)};
        text(dc,small,color.muted,head,L"试打区");
        wchar_t count[40]{};
        swprintf(count,40,L"%d 个字符",length);
        text(dc,small,color.muted,head,count,DT_RIGHT);
        rect(dc,{head.left,panel.top+px(38),head.right,panel.top+px(39)},color.line);
        text(dc,small,color.muted,{px(26),panel.bottom+px(6),right,panel.bottom+px(46)},
             L"空格确认     1–5 选词     ↑ ↓ 移动     PgUp / PgDn 翻页     Esc 取消");
        EndPaint(hwnd,&ps);
    }
    void syncMode() {
        SetWindowTextW(mode,engine.chinese()?L"中文   Shift":L"英文   Shift");
        InvalidateRect(mode,nullptr,FALSE);
    }
    void cancel()noexcept{
        popup.hide();
        engine.reset();
    }
    void render() {
        const auto& v=engine.view();
        if(!v.visible || (!smoke && GetFocus()!=edit)){
            popup.hide();
            return;
        }
        POINT pt{};
        if(!GetCaretPos(&pt))pt={0,0};
        ClientToScreen(edit,&pt);
        popup.show({pt.x,pt.y,pt.x+1,pt.y+px(27)},v.preedit,v.caret,v.page,
                   v.selected,v.pageIndex,v.pageCount,v.hint,[this](int id){
            if(!smoke && GetFocus()!=edit)return;
            std::wstring commit;
            if(engine.click(id,commit))submit(commit);
        });
    }
    void submit(const std::wstring& commit){
        if(!commit.empty()){
            SendMessageW(edit,EM_REPLACESEL,TRUE,reinterpret_cast<LPARAM>(commit.c_str()));
            SendMessageW(edit,EM_SCROLLCARET,0,0);
        }
        render();
    }
    bool key(UINT vk,bool shift=false,bool ctrl=false,bool alt=false,bool win=false,
             bool caps=false,bool up=false){
        // Mirror the TSF keyboard sink: letter releases preserve context,
        // navigation/shortcuts not handled by the IME invalidate it.
        if(!engine.wants(vk,shift,ctrl,alt,win,caps,up)){
            if(!up)cancel();
            return false;
        }
        std::wstring commit;
        bool chinese=engine.chinese();
        bool eaten=engine.key(vk,shift,ctrl,alt,win,caps,up,commit);
        if(chinese!=engine.chinese())syncMode();
        if(eaten || !commit.empty() || chinese!=engine.chinese())submit(commit);
        return eaten;
    }
    bool handle(MSG& msg) {
        if(msg.message==WM_KEYDOWN && msg.wParam==VK_TAB && !engine.view().visible){
            BOOL back=GetKeyState(VK_SHIFT)<0;
            HWND target=GetNextDlgTabItem(hwnd,msg.hwnd,back);
            if(target){SetFocus(target);return true;}
        }
        if(msg.hwnd!=edit)return false;
        if(msg.message!=WM_KEYDOWN && msg.message!=WM_KEYUP &&
           msg.message!=WM_SYSKEYDOWN && msg.message!=WM_SYSKEYUP)return false;
        bool up=msg.message==WM_KEYUP || msg.message==WM_SYSKEYUP;
        bool ctrl=GetKeyState(VK_CONTROL)<0,alt=GetKeyState(VK_MENU)<0;
        bool shift=GetKeyState(VK_SHIFT)<0,win=GetKeyState(VK_LWIN)<0||GetKeyState(VK_RWIN)<0;
        if(key(UINT(msg.wParam),shift,ctrl,alt,win,(GetKeyState(VK_CAPITAL)&1)!=0,up))return true;
        if(!up && ctrl && !alt && msg.wParam=='A'){
            SendMessageW(edit,EM_SETSEL,0,-1);
            return true;
        }
        return false;
    }
    void command(int id) {
        cancel();
        SetFocus(edit);
        if(id==Mode){
            engine.setChinese(!engine.chinese());
            syncMode();
        } else if(id==Example){
            engine.setChinese(true);
            syncMode();
            for(wchar_t c:std::wstring(L"NIZAIMA"))key(c);
        } else if(id==Erase){
            SetWindowTextW(edit,L"");
            SendMessageW(edit,EM_EMPTYUNDOBUFFER,0,0);
        } else if(id==Copy && length){
            // Explicit copy only. No ReadClipboard/OpenClipboard access.
            DWORD a=0,b=0;
            SendMessageW(edit,EM_GETSEL,reinterpret_cast<WPARAM>(&a),reinterpret_cast<LPARAM>(&b));
            SendMessageW(edit,EM_SETSEL,0,-1);
            SendMessageW(edit,WM_COPY,0,0);
            SendMessageW(edit,EM_SETSEL,a,b);
            SetWindowTextW(copy,L"已复制");
            SetTimer(hwnd,Restore,1500,nullptr);
        }
    }
    static LRESULT CALLBACK editProc(HWND h,UINT msg,WPARAM wp,LPARAM lp,UINT_PTR,DWORD_PTR data) {
        auto& app=*reinterpret_cast<Preview*>(data);
        switch(msg) {
        case WM_LBUTTONDOWN:case WM_RBUTTONDOWN:case WM_MOUSEWHEEL:case WM_VSCROLL:
        case WM_KILLFOCUS:case WM_CUT:case WM_PASTE:case WM_UNDO:
            app.cancel();
            break;
        case WM_NCDESTROY:
            RemoveWindowSubclass(h,editProc,1);
            app.edit=nullptr;
            break;
        }
        return DefSubclassProc(h,msg,wp,lp);
    }
    static LRESULT CALLBACK proc(HWND h,UINT msg,WPARAM wp,LPARAM lp){
        auto* app=reinterpret_cast<Preview*>(GetWindowLongPtrW(h,GWLP_USERDATA));
        if(msg==WM_NCCREATE){
            app=static_cast<Preview*>(reinterpret_cast<CREATESTRUCTW*>(lp)->lpCreateParams);
            app->hwnd=h;
            SetWindowLongPtrW(h,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(app));
        }
        if(!app)return DefWindowProcW(h,msg,wp,lp);
        try{return app->dispatch(msg,wp,lp);}
        catch(...){
            app->failed=true;
            app->cancel();
            PostMessageW(h,WM_CLOSE,0,0);
            return 0;
        }
    }
    LRESULT dispatch(UINT msg,WPARAM wp,LPARAM lp){
        switch(msg) {
        case WM_CREATE:return controlsReady()?0:-1;
        case WM_ERASEBKGND:return 1;
        case WM_PAINT:paint();return 0;
        case WM_SIZE:case WM_MOVE:
            if(edit){popup.hide();layout();render();}
            return 0;
        case WM_SETFOCUS:if(edit)SetFocus(edit);return 0;
        case WM_ACTIVATEAPP:if(!wp)cancel();break;
        case WM_DPICHANGED:{
            setDpi(HIWORD(wp));
            const RECT& r=*reinterpret_cast<RECT*>(lp);
            SetWindowPos(hwnd,nullptr,r.left,r.top,r.right-r.left,r.bottom-r.top,SWP_NOZORDER|SWP_NOACTIVATE);
            layout();return 0;}
        case WM_GETMINMAXINFO:{
            auto* info=reinterpret_cast<MINMAXINFO*>(lp);
            info->ptMinTrackSize={px(554),px(366)};
            return 0;}
        case WM_SETTINGCHANGE:case WM_THEMECHANGED:
            color.read();
            RedrawWindow(hwnd,nullptr,nullptr,RDW_INVALIDATE|RDW_ALLCHILDREN);
            return 0;
        case WM_DRAWITEM:paintButton(*reinterpret_cast<DRAWITEMSTRUCT*>(lp));return TRUE;
        case WM_CTLCOLOREDIT:{
            HDC dc=reinterpret_cast<HDC>(wp);
            SetTextColor(dc,color.ink);SetBkColor(dc,color.surface);
            SetDCBrushColor(dc,color.surface);
            return reinterpret_cast<LRESULT>(GetStockObject(DC_BRUSH));}
        case WM_COMMAND:
            if(LOWORD(wp)==Editor){
                if(HIWORD(wp)==EN_CHANGE){
                    length=GetWindowTextLengthW(edit);
                    EnableWindow(copy,length!=0);
                    EnableWindow(erase,length!=0);
                }
                if(HIWORD(wp)==EN_CHANGE || HIWORD(wp)==EN_SETFOCUS || HIWORD(wp)==EN_KILLFOCUS)
                    InvalidateRect(hwnd,&panel,FALSE);
            } else if(HIWORD(wp)==BN_CLICKED)command(LOWORD(wp));
            return 0;
        case WM_TIMER:
            if(wp==Expiry && engine.expire())render();
            else if(wp==Restore){ KillTimer(hwnd,Restore);SetWindowTextW(copy,L"复制全文"); }
            return 0;
        case WM_DESTROY:
            cancel();KillTimer(hwnd,Expiry);KillTimer(hwnd,Restore);
            PostQuitMessage(failed?1:0);return 0;
        case WM_NCDESTROY:{
            HWND h=hwnd;
            hwnd=nullptr;
            SetWindowLongPtrW(h,GWLP_USERDATA,0);
            return DefWindowProcW(h,msg,wp,lp);}
        }
        return DefWindowProcW(hwnd,msg,wp,lp);
    }
    int selfTest(){
        for(wchar_t c:std::wstring(L"NIHAO"))if(!key(c))return 10;
        if(!popup.visible() || engine.view().page.empty() || engine.view().page[0]!=L"你好")return 11;
        if(!key(VK_BACK) || !key('O') || !key('1'))return 12;
        wchar_t output[32]{};
        GetWindowTextW(edit,output,32);
        if(std::wstring(output)!=L"你好" || popup.visible())return 13;
        for(wchar_t c:std::wstring(L"HAODE"))key(c);
        if(!key(VK_SPACE))return 14;
        GetWindowTextW(edit,output,32);
        if(std::wstring(output)!=L"你好好的" || popup.visible())return 15;
        key('N');
        cancel();
        if(popup.visible() || engine.view().visible)return 16;
        key(VK_SHIFT,true);
        key(VK_SHIFT,false,false,false,false,false,true);
        return engine.chinese()?17:0;
    }
    int run(int cmd){
        WNDCLASSEXW wc{};
        wc.cbSize=sizeof(wc);wc.hInstance=devil::g_module;
        wc.lpszClassName=className;wc.lpfnWndProc=proc;
        wc.hCursor=LoadCursorW(nullptr,MAKEINTRESOURCEW(32512));
        wc.hIcon=LoadIconW(wc.hInstance,MAKEINTRESOURCEW(101));
        if(!wc.hIcon)wc.hIcon=LoadIconW(nullptr,MAKEINTRESOURCEW(32512));
        if(!RegisterClassExW(&wc))return 2;
        HDC dc=GetDC(nullptr);
        setDpi(dc?UINT(GetDeviceCaps(dc,LOGPIXELSX)):96);
        if(dc)ReleaseDC(nullptr,dc);
        RECT r{};
        SystemParametersInfoW(SPI_GETWORKAREA,0,&r,0);
        int width=std::min(px(768),int(r.right-r.left)),height=std::min(px(508),int(r.bottom-r.top));
        if(!CreateWindowExW(0,className,title,WS_OVERLAPPEDWINDOW|WS_CLIPCHILDREN,
                            (r.left+r.right-width)/2,(r.top+r.bottom-height)/2,width,height,
                            nullptr,nullptr,devil::g_module,this))return 3;
        layout();
        if(smoke)return selfTest();
        ShowWindow(hwnd,cmd);
        SetFocus(edit);
        UpdateWindow(hwnd);
        MSG msg{};
        while(GetMessageW(&msg,nullptr,0,0)>0){
            if(handle(msg))continue;
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        return failed?1:int(msg.wParam);
    }
};
} // namespace

int WINAPI wWinMain(HINSTANCE instance,HINSTANCE,LPWSTR,int cmd){
    devil::g_module=instance;
    auto setDpi=userApi<BOOL(WINAPI*)(DPI_AWARENESS_CONTEXT)>("SetProcessDpiAwarenessContext");
    if(!setDpi || !setDpi(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2))SetProcessDPIAware();
    int n=0;
    LPWSTR* args=CommandLineToArgvW(GetCommandLineW(),&n);
    bool test=args && n==2 && std::wstring(args[1])==L"--smoke";
    if(args)LocalFree(args);
    try{
        Preview app(test);
        int status=app.run(cmd);
        if(!test && status)MessageBoxW(nullptr,L"试打窗口无法启动，请检查安装文件。",title,MB_ICONERROR);
        return status;
    }catch(...){
        if(!test)MessageBoxW(nullptr,L"加载失败。请将预览程序与词库、模型放在同一目录后重试。",title,MB_ICONERROR);
        return 4;
    }
}
