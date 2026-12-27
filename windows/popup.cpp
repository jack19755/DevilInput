// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include "popup.hpp"
#include <commctrl.h>
#include <windowsx.h>
#include <algorithm>
#include <array>
#include <cstring>
#include <utility>

namespace devil {
extern HMODULE g_module;
namespace {
constexpr int none = -3, previous = -1, next = -2;
struct Palette {
    COLORREF surface, border, ink, muted, faint, accent, accentInk, hover, accentSoft;
};
Palette palette() {
    HIGHCONTRASTW hc{sizeof(hc),0,nullptr};
    if (SystemParametersInfoW(SPI_GETHIGHCONTRAST,sizeof(hc),&hc,0) &&
        (hc.dwFlags&HCF_HIGHCONTRASTON)) {
        return {GetSysColor(COLOR_WINDOW), GetSysColor(COLOR_WINDOWFRAME),
                GetSysColor(COLOR_WINDOWTEXT), GetSysColor(COLOR_WINDOWTEXT),
                GetSysColor(COLOR_GRAYTEXT), GetSysColor(COLOR_HIGHLIGHT),
                GetSysColor(COLOR_HIGHLIGHTTEXT), GetSysColor(COLOR_WINDOW),
                GetSysColor(COLOR_WINDOWTEXT)};
    }
    DWORD light=1, bytes=sizeof(light);
    RegGetValueW(HKEY_CURRENT_USER,L"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",
                 L"AppsUseLightTheme",RRF_RT_REG_DWORD,nullptr,&light,&bytes);
    if (!light)
        return {RGB(31,31,41),RGB(77,77,97),RGB(249,249,253),RGB(186,185,204),RGB(110,110,128),
                RGB(173,157,255),RGB(26,19,62),RGB(56,53,78),RGB(193,181,255)};
    return {RGB(255,255,255),RGB(210,211,227),RGB(36,34,58),RGB(100,98,125),RGB(185,184,203),
            RGB(92,66,212),RGB(255,255,255),RGB(240,238,254),RGB(92,66,212)};
}

UINT windowDpi(HWND hwnd) {
    // Do not change DPI awareness in the application hosting our TSF DLL.
    UINT (WINAPI *fn)(HWND) = nullptr;
    const FARPROC ep=GetProcAddress(GetModuleHandleW(L"user32.dll"),"GetDpiForWindow");
    static_assert(sizeof(fn)==sizeof(ep));
    std::memcpy(&fn,&ep,sizeof(fn));
    if (fn) {
        UINT dpi=fn(hwnd);
        if (dpi) return dpi;
    }
    HDC dc=GetDC(hwnd);
    int dpi=dc ? GetDeviceCaps(dc,LOGPIXELSX) : 96;
    if (dc) ReleaseDC(hwnd,dc);
    return dpi>0 ? dpi : 96;
}
int w(const RECT& r) { return int(r.right-r.left); }
int h(const RECT& r) { return int(r.bottom-r.top); }
int measure(HDC dc, HFONT font, const std::wstring& s, size_t n=std::wstring::npos) {
    HGDIOBJ old=SelectObject(dc,font);
    SIZE size{};
    GetTextExtentPoint32W(dc,s.data(),int(std::min(n,s.size())),&size);
    SelectObject(dc,old);
    return size.cx;
}
void label(HDC dc, HFONT font, COLORREF ink, RECT r, const wchar_t* s, UINT align=DT_LEFT) {
    if (w(r)<=0 || h(r)<=0 || !*s) return;
    HGDIOBJ old=SelectObject(dc,font);
    SetTextColor(dc,ink);
    DrawTextW(dc,s,-1,&r,align|DT_SINGLELINE|DT_VCENTER|DT_NOPREFIX|DT_END_ELLIPSIS);
    SelectObject(dc,old);
}
void paintRect(HDC dc, RECT r, COLORREF color, int radius=0) {
    if (w(r)<=0 || h(r)<=0) return;
    auto brush=GetStockObject(DC_BRUSH);
    SetDCBrushColor(dc,color);
    if (!radius) { FillRect(dc,&r,static_cast<HBRUSH>(brush)); return; }
    HGDIOBJ oldBrush=SelectObject(dc,brush),oldPen=SelectObject(dc,GetStockObject(NULL_PEN));
    RoundRect(dc,r.left,r.top,r.right+1,r.bottom+1,radius*2,radius*2);
    SelectObject(dc,oldPen);
    SelectObject(dc,oldBrush);
}
void wipe(std::wstring& s) noexcept {
    if (!s.empty()) SecureZeroMemory(s.data(),s.size()*sizeof(wchar_t));
    s.clear();
}
} // namespace

struct Popup::Window {
    HWND hwnd=nullptr;
    UINT dpi=0;
    HFONT body=nullptr, roman=nullptr, small=nullptr, mark=nullptr;
    std::wstring reading, correction, counter;
    std::array<std::wstring,5> choices;
    size_t caret=0;
    int page=0,pages=1,count=0,selected=0,hot=none,pressed=none;
    int width=0,height=0,firstLine=0;
    bool expanded=false;
    RECT icon{},input{},hint{},back{},forward{},indicator{},preview{};
    std::array<RECT,5> boxes{};
    std::function<void(int)> click;
    Palette colors{};

    int px(int dip) const { return MulDiv(dip,int(dpi),96); }
    HFONT makeFont(int size,int weight,const wchar_t* face) const {
        return CreateFontW(-px(size),0,0,0,weight,FALSE,FALSE,FALSE,DEFAULT_CHARSET,
                           OUT_DEFAULT_PRECIS,CLIP_DEFAULT_PRECIS,CLEARTYPE_QUALITY,
                           DEFAULT_PITCH|FF_DONTCARE,face);
    }
    void clearFonts() noexcept {
        for (HFONT f:{body,roman,small,mark}) if(f) DeleteObject(f);
        body=roman=small=mark=nullptr;
    }
    void setFonts(UINT newDpi) {
        if (newDpi==dpi) return;
        clearFonts();
        dpi=newDpi;
        body=makeFont(18,FW_NORMAL,L"Microsoft YaHei UI");
        roman=makeFont(16,FW_MEDIUM,L"Microsoft YaHei UI");
        small=makeFont(13,FW_NORMAL,L"Microsoft YaHei UI");
        mark=makeFont(16,FW_BOLD,L"Microsoft YaHei UI");
    }
    ~Window() {
        hide();
        if (hwnd) {
            // The class belongs to USER32, not to us. Detach our callback
            // before destruction so no window class outlives DLL unloading.
            RemoveWindowSubclass(hwnd,proc,1);
            DestroyWindow(hwnd);
        }
        clearFonts();
    }
    void hide() noexcept {
        click={};
        pressed=hot=none;
        wipe(reading); wipe(correction);
        for(auto& t:choices) wipe(t);
        count=0;
        if(hwnd) {
            if(GetCapture()==hwnd) ReleaseCapture();
            ShowWindow(hwnd,SW_HIDE);
        }
    }
    bool ensure(POINT pos) {
        if (hwnd) return true;
        hwnd=CreateWindowExW(WS_EX_TOOLWINDOW|WS_EX_NOACTIVATE|WS_EX_TOPMOST|WS_EX_NOINHERITLAYOUT,
                            L"STATIC",L"",WS_POPUP|SS_NOTIFY,pos.x,pos.y,1,1,
                            nullptr,nullptr,g_module,nullptr);
        if (!hwnd) return false;
        if(!SetWindowSubclass(hwnd,proc,1,reinterpret_cast<DWORD_PTR>(this))) {
            DestroyWindow(hwnd);hwnd=nullptr;return false;
        }
        return true;
    }
    void layout(HDC dc, int limit, int availableHeight) {
        int margin=px(8), gap=px(3);
        int space=px(33);
        int slot=std::min(px(48),std::max(1,(limit-margin*2-gap*count)/std::max(count,1)));
        std::array<int,5> natural{};
        int total=0;
        for(int i=0;i<count;i++) {
            natural[i]=std::max(slot,measure(dc,body,choices[i])+space);
            total+=natural[i];
        }
        int navWidth = count ? px(52)+std::max(px(36),measure(dc,small,counter)+px(8)) : 0;
        int hintWidth=correction.empty()?0:std::min(px(240),measure(dc,small,correction)+px(18));
        int target=px(64)+measure(dc,roman,reading)+navWidth+hintWidth;
        int outside=margin*2+gap*std::max(count-1,0);
        width=std::min(limit,std::max({px(280),std::min(px(720),target),total+outside}));
        firstLine=px(40);
        height=count?px(86):firstLine;
        expanded=count && total+outside>width && (height+px(31)<=availableHeight);
        if(expanded) height+=px(31);

        // Keep every selection target visible, sharing the remaining width
        // proportionally. Keyboard navigation must not move hit rectangles.
        int extra=std::max(0,width-outside-slot*count), want=std::max(1,total-slot*count);
        int x=margin;
        for(int i=0;i<count;i++) {
            int diff=natural[i]-slot;
            int grant=extra>=want?diff:MulDiv(extra,diff,want);
            int cell=slot+grant;
            boxes[i]={x,firstLine+px(3),x+cell,firstLine+px(38)};
            x+=cell+gap;
            extra-=grant;
            want-=diff;
        }
        preview={margin+px(6),firstLine+px(40),width-margin-px(6),height-px(6)};
        icon={px(12),px(8),px(36),px(32)};
        int right=width-margin;
        forward={right-px(26),px(7),right,firstLine-px(7)};
        back={right-navWidth,forward.top,right-navWidth+px(26),forward.bottom};
        indicator={back.right,0,forward.left,firstLine};
        right=right-navWidth-px(4);
        hintWidth=std::clamp(hintWidth,0,std::max(0,right-px(126)));
        if (hintWidth<px(46)) hintWidth=0;
        hint={right-hintWidth,px(8),right,px(32)};
        input={px(46),0,hint.left-px(6),firstLine};
    }
    void place(const RECT& anchor) {
        HMONITOR monitor=MonitorFromRect(&anchor,MONITOR_DEFAULTTONEAREST);
        MONITORINFO mi{};
        mi.cbSize=sizeof(mi);
        if(!GetMonitorInfoW(monitor,&mi) || !ensure({anchor.left,anchor.bottom})) {
            hide();return;
        }
        const RECT work=mi.rcWork;
        if(MonitorFromWindow(hwnd,MONITOR_DEFAULTTONEAREST)!=monitor) {
            ShowWindow(hwnd,SW_HIDE);
            SetWindowPos(hwnd,nullptr,work.left,work.top,1,1,SWP_NOACTIVATE|SWP_NOZORDER);
        }
        setFonts(windowDpi(hwnd));
        colors=palette();
        const int edge=px(5);
        int limit=std::min(px(1080),w(work)-edge*2);
        if(limit<px(120)) { hide();return; }
        HDC dc=GetDC(hwnd);
        if(!dc) { hide();return; }
        layout(dc,limit,h(work)-edge*2);
        ReleaseDC(hwnd,dc);
        int x=std::clamp(int(anchor.left)-px(10),int(work.left)+edge,int(work.right)-width-edge);
        int y=int(anchor.bottom)+edge;
        if(y+height>work.bottom-edge) y=int(anchor.top)-edge-height;
        y=std::clamp(y,int(work.top)+edge,std::max(int(work.top)+edge,int(work.bottom)-height-edge));
        HRGN shape=CreateRoundRectRgn(0,0,width+1,height+1,px(22),px(22));
        if(shape && !SetWindowRgn(hwnd,shape,FALSE)) DeleteObject(shape);
        SetWindowPos(hwnd,HWND_TOPMOST,x,y,width,height,SWP_SHOWWINDOW|SWP_NOACTIVATE|SWP_NOOWNERZORDER);
        RedrawWindow(hwnd,nullptr,nullptr,RDW_INVALIDATE|RDW_UPDATENOW|RDW_NOERASE);
    }

    void arrow(HDC dc,const RECT& rect,int id,bool enabled) const {
        bool hover=enabled && hot==id;
        if(hover) paintRect(dc,rect,pressed==id?colors.accent:colors.hover,px(6));
        COLORREF c=!enabled?colors.faint:hover?(pressed==id?colors.accentInk:colors.accentSoft):colors.muted;
        int x=(rect.left+rect.right)/2, y=(rect.top+rect.bottom)/2;
        int d=id==previous?-1:1;
        POINT points[]={{x-d*px(2),y-px(4)},{x+d*px(2),y},{x-d*px(2),y+px(4)}};
        HPEN pen=CreatePen(PS_SOLID,std::max(1,px(2)),c);
        HGDIOBJ old=SelectObject(dc,pen);
        Polyline(dc,points,3);
        SelectObject(dc,old); DeleteObject(pen);
    }
    void draw(HDC dc) const {
        SetBkMode(dc,TRANSPARENT);
        paintRect(dc,{0,0,width,height},colors.border);
        paintRect(dc,{1,1,width-2,height-2},colors.surface,px(10));
        paintRect(dc,icon,colors.accent,px(7));
        label(dc,mark,colors.accentInk,icon,L"魔",DT_CENTER);
        if(w(input)>2) {
            const int cursor=measure(dc,roman,reading,caret);
            int offset=std::max(0,cursor+px(4)-w(input));
            const int state=SaveDC(dc);
            IntersectClipRect(dc,input.left,input.top,input.right,input.bottom);
            HGDIOBJ old=SelectObject(dc,roman);
            TEXTMETRICW fm{};GetTextMetricsW(dc,&fm);
            SetTextColor(dc,colors.ink);
            TextOutW(dc,input.left-offset,(firstLine-fm.tmHeight)/2,reading.data(),int(reading.size()));
            SelectObject(dc,old);
            int x=input.left-offset+cursor+1;
            paintRect(dc,{x,px(11),x+std::max(1,px(1)),firstLine-px(11)},colors.accentSoft);
            if(state) RestoreDC(dc,state);
        }
        if(w(hint)>0) {
            paintRect(dc,hint,colors.hover,px(7));
            RECT r=hint;
            InflateRect(&r,-px(8),0);
            label(dc,small,colors.accentSoft,r,correction.c_str());
        }
        if(!count)return;
        label(dc,small,colors.muted,indicator,counter.c_str(),DT_CENTER);
        arrow(dc,back,previous,page>0);
        arrow(dc,forward,next,page+1<pages);
        for(int i=0;i<count;i++){
            RECT r=boxes[i];
            bool strong=i==selected || (i==pressed && hot==i);
            if(strong || i==hot)paintRect(dc,r,strong?colors.accent:colors.hover,px(8));
            wchar_t index[]={wchar_t(L'1'+i),0};
            int start=r.left+px(7);
            label(dc,small,strong?colors.accentInk:colors.muted,
                  {start,r.top,start+px(12),r.bottom},index,DT_CENTER);
            r.left+=px(24); r.right-=px(7);
            label(dc,body,strong?colors.accentInk:colors.ink,r,choices[i].c_str());
        }
        if(expanded)label(dc,roman,colors.ink,preview,choices[selected].c_str());
    }
    void paint() const {
        PAINTSTRUCT ps{};
        HDC dc=BeginPaint(hwnd,&ps);
        if(dc){
            HDC buffer=CreateCompatibleDC(dc);
            HBITMAP bmp=buffer?CreateCompatibleBitmap(dc,width,height):nullptr;
            if(bmp){
                HGDIOBJ old=SelectObject(buffer,bmp);
                draw(buffer);
                BitBlt(dc,0,0,width,height,buffer,0,0,SRCCOPY);
                SelectObject(buffer,old);DeleteObject(bmp);
            } else draw(dc);
            if(buffer)DeleteDC(buffer);
        }
        EndPaint(hwnd,&ps);
    }
    int hit(POINT p) const {
        for(int i=0;i<count;i++)if(PtInRect(&boxes[i],p))return i;
        if(count && page>0 && PtInRect(&back,p))return previous;
        if(count && page+1<pages && PtInRect(&forward,p))return next;
        return none;
    }
    void hover(int id) {
        if(id!=hot){hot=id;InvalidateRect(hwnd,nullptr,FALSE);}
    }
    static LRESULT CALLBACK proc(HWND hwnd,UINT msg,WPARAM wp,LPARAM lp,UINT_PTR,DWORD_PTR data) {
        Window& self=*reinterpret_cast<Window*>(data);
        POINT pt{GET_X_LPARAM(lp),GET_Y_LPARAM(lp)};
        switch(msg){
        case WM_NCDESTROY:
            RemoveWindowSubclass(hwnd,proc,1);self.hwnd=nullptr;
            break;
        case WM_MOUSEACTIVATE:return MA_NOACTIVATE;
        case WM_ERASEBKGND:return 1;
        case WM_PAINT:self.paint();return 0;
        case WM_MOUSEMOVE:{
            TRACKMOUSEEVENT tracking{sizeof(tracking),TME_LEAVE,hwnd,0};
            TrackMouseEvent(&tracking);
            self.hover(self.hit(pt));
            SetCursor(LoadCursorW(nullptr,MAKEINTRESOURCEW(self.hot==none?32512:32649)));
            return 0;}
        case WM_MOUSELEAVE:self.hover(none);return 0;
        case WM_LBUTTONDOWN:
        case WM_LBUTTONDBLCLK:
            self.pressed=self.hit(pt);
            if(self.pressed!=none){
                self.hot=self.pressed;SetCapture(hwnd);InvalidateRect(hwnd,nullptr,FALSE);
            }
            return 0;
        case WM_CAPTURECHANGED:
            self.pressed=none;InvalidateRect(hwnd,nullptr,FALSE);return 0;
        case WM_LBUTTONUP:{
            int id=self.pressed;
            self.pressed=none;
            try {
                // Selection can immediately refresh or destroy the popup.
                auto callback=id!=none && self.hit(pt)==id?self.click:std::function<void(int)>{};
                if(GetCapture()==hwnd)ReleaseCapture();
                if(callback)callback(id);
            }catch(...){if(GetCapture()==hwnd)ReleaseCapture();}
            return 0;}
        }
        return DefSubclassProc(hwnd,msg,wp,lp);
    }
};

Popup::Popup() noexcept=default;
Popup::~Popup()=default;
void Popup::show(const RECT& anchorScreen,const std::wstring& preedit,size_t cursor,
                 const std::vector<std::wstring>& page,int selected,int pageIndex,int pageCount,
                 const std::wstring& hint,std::function<void(int)> onClick) noexcept {
    try {
        if(!window)window=std::make_unique<Window>();
        auto& ui=*window;
        wipe(ui.reading);wipe(ui.correction);
        ui.reading=preedit;ui.caret=std::min(cursor,preedit.size());
        ui.correction=hint;
        if(!hint.empty() && hint.find(L"纠错")!=0)ui.correction=L"纠错  "+hint;
        ui.count=int(std::min(page.size(),ui.choices.size()));
        for(int i=0;i<5;i++){
            wipe(ui.choices[i]);
            if(i<ui.count)ui.choices[i]=page[i];
        }
        ui.selected=std::clamp(selected,0,std::max(ui.count-1,0));
        ui.pages=std::max(pageCount,1);ui.page=std::clamp(pageIndex,0,ui.pages-1);
        ui.counter=std::to_wstring(ui.page+1)+L" / "+std::to_wstring(ui.pages);
        ui.hot=ui.pressed=none;
        ui.click=std::move(onClick);
        ui.place(anchorScreen);
    }catch(...){hide();}
}
void Popup::hide() noexcept {if(window)window->hide();}
bool Popup::visible() const noexcept {
    return window && window->hwnd && IsWindowVisible(window->hwnd);
}
} // namespace devil
