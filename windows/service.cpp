// SPDX-License-Identifier: GPL-3.0-or-later
// A desktop TSF text service. Preedit stays in our candidate window. The only
// document mutation is an explicit commit inside a TSF read/write session.
#include "engine.hpp"
#include "popup.hpp"
#include "register.hpp"
#include <msctf.h>
#include <inputscope.h>
#include <commctrl.h>
#include <cstdint>
#include <memory>
#include <new>
#include <utility>

namespace devil {
HMODULE g_module = nullptr;

namespace {
// MinGW 11 ships ITfTextInputProcessor but omits the Windows 8 extension.
// Keep the ABI of the SDK's ITfTextInputProcessorEx (one appended method).
const IID processorExId = {0x6e4e2102,0xf9cd,0x433d,{0xb4,0x96,0x30,0x3c,0xe0,0x3a,0x65,0x07}};
struct ProcessorEx : ITfTextInputProcessor {
    virtual HRESULT STDMETHODCALLTYPE ActivateEx(ITfThreadMgr*,TfClientId,DWORD) = 0;
};
// GUID_PROP_INPUTSCOPE is declared in inputscope.h but absent from some libuuid archives.
const GUID inputScopeProperty = {0x1713dd5a,0x68e7,0x4a5b,{0x9a,0xf6,0x59,0x2a,0x59,0x5c,0x77,0x8d}};

volatile LONG instances = 0;
volatile LONG locks = 0;

// Unloading is safe only after the last vtable, popup, clock and session go away.
class Lifetime {
    volatile LONG refs_ = 1;
protected:
    Lifetime() noexcept { InterlockedIncrement(&instances); }
    ~Lifetime() { InterlockedDecrement(&instances); }
    ULONG retain() noexcept { return InterlockedIncrement(&refs_); }
    ULONG drop() noexcept { return InterlockedDecrement(&refs_); }
};

// A COM pointer owning exactly one reference. Out parameters already transfer it.
template<class T> class Ref {
    T* p_ = nullptr;
public:
    Ref() = default;
    explicit Ref(T* borrowed) : p_(borrowed) { if (p_) p_->AddRef(); }
    ~Ref() { clear(); }
    Ref(const Ref&) = delete;
    Ref& operator=(const Ref&) = delete;
    T* get() const { return p_; }
    T* operator->() const { return p_; }
    explicit operator bool() const { return p_ != nullptr; }
    void clear() {
        T* old = std::exchange(p_,nullptr);
        if (old) old->Release();
    }
    void attach(T* p) { clear(); p_ = p; }
    void borrow(T* p) { if (p) p->AddRef(); attach(p); }
    T** put() { clear(); return &p_; }
    void** address() { return reinterpret_cast<void**>(put()); }
    bool query(IUnknown* obj) {
        return obj && SUCCEEDED(obj->QueryInterface(__uuidof(T),address())) && p_;
    }
};

bool identical(IUnknown* a, IUnknown* b) {
    if (a == b) return true;
    Ref<IUnknown> ia,ib;
    return ia.query(a) && ib.query(b) && ia.get()==ib.get();
}

class Subscription {
    Ref<ITfSource> source_;
    DWORD id_ = TF_INVALID_COOKIE;
public:
    bool listen(IUnknown* object, REFIID iid, IUnknown* sink) {
        stop();
        if (!source_.query(object)) return false;
        if (SUCCEEDED(source_->AdviseSink(iid,sink,&id_)) && id_!=TF_INVALID_COOKIE)
            return true;
        id_=TF_INVALID_COOKIE;
        source_.clear();
        return false;
    }
    void stop() {
        DWORD old=std::exchange(id_,TF_INVALID_COOKIE);
        if (old!=TF_INVALID_COOKIE && source_) source_->UnadviseSink(old);
        source_.clear();
    }
};

bool getCompartment(IUnknown* object,REFGUID key,Ref<ITfCompartment>& cell) {
    Ref<ITfCompartmentMgr> mgr;
    return mgr.query(object) && SUCCEEDED(mgr->GetCompartment(key,cell.put())) && cell;
}

bool setting(ITfCompartment* cell,bool fallback=false) {
    if (!cell) return fallback;
    VARIANT v{};
    if (cell->GetValue(&v)==S_OK && v.vt==VT_I4) fallback=v.lVal!=0;
    VariantClear(&v);
    return fallback;
}

bool nativePassword(HWND wnd) {
    wchar_t name[96]{};
    if (!wnd || !GetClassNameW(wnd,name,96)) return false;
    // ES_PASSWORD overlaps unrelated flags on other kinds of HWND.
    return (!_wcsicmp(name,L"Edit") || !_wcsnicmp(name,L"RichEdit",8))
        && (GetWindowLongPtrW(wnd,GWL_STYLE)&ES_PASSWORD)!=0;
}

bool blocked(ITfContext* ctx) {
    if (!ctx || nativePassword(GetFocus())) return true;
    TF_STATUS state{};
    if (SUCCEEDED(ctx->GetStatus(&state)) &&
        (state.dwDynamicFlags & (TF_SD_READONLY|TF_SD_LOADING))) return true;
    Ref<ITfCompartment> disabled,empty;
    if ((getCompartment(ctx,GUID_COMPARTMENT_KEYBOARD_DISABLED,disabled) && setting(disabled.get())) ||
        (getCompartment(ctx,GUID_COMPARTMENT_EMPTYCONTEXT,empty) && setting(empty.get()))) return true;
    Ref<ITfContextView> view;
    HWND hwnd=nullptr;
    return SUCCEEDED(ctx->GetActiveView(view.put())) && view &&
           SUCCEEDED(view->GetWnd(&hwnd)) && nativePassword(hwnd);
}

// Inspect only the input type of the selection. No GetText, range expansion,
// clipboard, window text or surrounding-document requests are needed.
bool privateScope(ITfContext* ctx, ITfRange* range,TfEditCookie ec) {
    Ref<ITfReadOnlyProperty> prop;
    HRESULT hr=ctx->GetAppProperty(inputScopeProperty,prop.put());
    if (FAILED(hr) || !prop) return false; // legacy controls expose no scope
    VARIANT v{};
    hr=prop->GetValue(ec,range,&v);
    bool deny=false;
    if (hr==S_OK && v.vt==VT_UNKNOWN && v.punkVal) {
        Ref<ITfInputScope> type;
        if (!type.query(v.punkVal)) {
            deny=true;
        } else {
            InputScope* values=nullptr;
            UINT n=0;
            hr=type->GetInputScopes(&values,&n);
            deny=FAILED(hr) || (n && !values);
            for (UINT i=0; !deny && i<n; ++i) {
                const auto value=values[i];
                deny=value==IS_PASSWORD || value==IS_PRIVATE || value==IS_NUMERIC_PASSWORD ||
                     value==IS_NUMERIC_PIN || value==IS_ALPHANUMERIC_PIN ||
                     value==IS_ALPHANUMERIC_PIN_SET;
            }
            CoTaskMemFree(values);
        }
    }
    VariantClear(&v);
    return deny;
}

bool publicSelection(ITfContext* ctx,TfEditCookie ec,Ref<ITfRange>& range,TfActiveSelEnd& end) {
    if (blocked(ctx)) return false;
    TF_SELECTION selection{};
    ULONG count=0;
    HRESULT hr=ctx->GetSelection(ec,TF_DEFAULT_SELECTION,1,&selection,&count);
    range.attach(selection.range);
    end=selection.style.ase;
    return SUCCEEDED(hr) && count==1 && range && !selection.style.fInterimChar &&
           !privateScope(ctx,range.get(),ec);
}

RECT anchor(ITfContext* ctx,ITfRange* selection,TfActiveSelEnd end,TfEditCookie ec) {
    RECT box{};
    Ref<ITfContextView> view;
    BOOL clipped=FALSE;
    if (SUCCEEDED(ctx->GetActiveView(view.put())) && view &&
        SUCCEEDED(selection->Collapse(ec,end==TF_AE_START?TF_ANCHOR_START:TF_ANCHOR_END)) &&
        SUCCEEDED(view->GetTextExt(ec,selection,&box,&clipped)) && !clipped && box.bottom>box.top)
        return box;
    GUITHREADINFO info{};
    info.cbSize=sizeof(info);
    if (GetGUIThreadInfo(GetCurrentThreadId(),&info) && info.hwndCaret) {
        box=info.rcCaret;
        MapWindowPoints(info.hwndCaret,nullptr,reinterpret_cast<POINT*>(&box),2);
        if (box.bottom>box.top) return box;
    }
    if (view && SUCCEEDED(view->GetScreenExt(&box)) && box.bottom>box.top)
        return {box.left,box.top,box.left+1,box.top+18};
    POINT point{};
    GetCursorPos(&point);
    return {point.x,point.y,point.x+1,point.y+16};
}

HRESULT insert(ITfContext* ctx,TfEditCookie ec,const std::wstring& text) {
    Ref<ITfInsertAtSelection> writer;
    Ref<ITfRange> added;
    if (!writer.query(ctx)) return E_NOINTERFACE;
    HRESULT hr=writer->InsertTextAtSelection(ec,0,text.data(),static_cast<LONG>(text.size()),added.put());
    if (FAILED(hr)) return hr;
    // An app may reject the caret move after accepting the insertion. Do
    // not replay a key or insert the same text twice if that happens.
    if (added && SUCCEEDED(added->Collapse(ec,TF_ANCHOR_END))) {
        TF_SELECTION next{added.get(),{TF_AE_NONE,FALSE}};
        ctx->SetSelection(ec,1,&next);
    }
    return S_OK;
}

struct Key {
    unsigned code=0;
    bool shift=false,ctrl=false,alt=false,win=false,caps=false,up=false;
    bool test=false,mouse=false;
    int choice=0;
};
bool down(int v) { return (GetKeyState(v)&0x8000)!=0; }

class Service;

// A click can run asynchronously if the host already holds a document lock.
// Its focus generation must still match when TSF eventually grants the lock.
class Edit final : private Lifetime, public ITfEditSession {
    Service* owner_;
    Ref<ITfContext> context_;
    Key key_;
    std::uint64_t epoch_;
public:
    bool handled=false;
    Edit(Service*,ITfContext*,const Key&,std::uint64_t);
    ~Edit();
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID id,void** out) override {
        if (!out) return E_POINTER;
        *out=nullptr;
        if (id!=IID_IUnknown && id!=IID_ITfEditSession) return E_NOINTERFACE;
        *out=static_cast<ITfEditSession*>(this);
        AddRef();
        return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return retain(); }
    ULONG STDMETHODCALLTYPE Release() override { ULONG n=drop(); if(!n) delete this; return n; }
    HRESULT STDMETHODCALLTYPE DoEditSession(TfEditCookie ec) override;
};

class Service final : private Lifetime, public ProcessorEx, public ITfKeyEventSink,
                      public ITfThreadMgrEventSink, public ITfThreadFocusSink,
                      public ITfTextEditSink, public ITfCompartmentEventSink {
    Ref<ITfThreadMgr> manager_;
    Ref<ITfKeystrokeMgr> keyboard_;
    Ref<ITfCompartment> open_;
    Subscription documents_,focus_,edits_,mode_;
    Ref<ITfContext> context_;
    TfClientId client_=0;
    bool advised_=false,ownSession_=false,syncMode_=false,foreground_=true,threadFocus_=true;
    std::uint64_t epoch_=0;
    HWND activeWindow_=nullptr,timer_=nullptr;
    ULONGLONG deadline_=0;
    std::unique_ptr<Engine> engine_;
    Popup popup_;
    RECT popupAnchor_{};
    friend class Edit;

    // No TIMERPROC is posted. Removing the subclass before unloading the DLL
    // prevents any queued WM_TIMER from retaining a pointer to service code.
    static LRESULT CALLBACK tick(HWND window,UINT msg,WPARAM wp,LPARAM lp,UINT_PTR,DWORD_PTR data) {
        auto* self=reinterpret_cast<Service*>(data);
        if (msg==WM_TIMER && wp==1) {
            if (self->deadline_ && GetTickCount64()>=self->deadline_) {
                self->stopClock();
                if (self->engine_ && self->engine_->expire()) {
                    ++self->epoch_; // clicks from the old candidate list are stale
                    try { self->draw(self->popupAnchor_); }
                    catch (...) { self->cancel(); }
                }
            }
            return 0;
        }
        if (msg==WM_NCDESTROY) {
            RemoveWindowSubclass(window,tick,1);
            self->timer_=nullptr;
        }
        return DefSubclassProc(window,msg,wp,lp);
    }
    void stopClock() noexcept {
        deadline_=0;
        if (timer_) KillTimer(timer_,1);
    }
    void remember() noexcept {
        if (!timer_) {
            HWND wnd=CreateWindowExW(0,L"STATIC",L"",0,0,0,0,0,HWND_MESSAGE,nullptr,g_module,nullptr);
            if (wnd && SetWindowSubclass(wnd,tick,1,reinterpret_cast<DWORD_PTR>(this))) timer_=wnd;
            else if (wnd) DestroyWindow(wnd);
        }
        // If no reliable timer can be created, keep no personal prefix.
        deadline_=GetTickCount64()+20000;
        if (!timer_ || !SetTimer(timer_,1,20100,nullptr)) {
            stopClock();
            if (engine_) engine_->reset();
        }
    }
    void cancel() noexcept {
        ++epoch_;
        stopClock();
        if (engine_) engine_->reset();
        popup_.hide();
    }
    void detach() {
        cancel();
        edits_.stop();
        context_.clear();
        activeWindow_=nullptr;
    }
    void close() {
        foreground_=false;
        detach();
        mode_.stop();
        focus_.stop();
        documents_.stop();
        if (std::exchange(advised_,false) && keyboard_)
            keyboard_->UnadviseKeyEventSink(client_);
        open_.clear();
        keyboard_.clear();
        manager_.clear();
        if (timer_) {
            RemoveWindowSubclass(timer_,tick,1);
            DestroyWindow(std::exchange(timer_,nullptr));
        }
        engine_.reset();
        client_=0;
    }
    void publishMode() {
        if (!engine_ || !open_) return;
        VARIANT v{};
        v.vt=VT_I4;
        v.lVal=engine_->chinese()?1:0;
        syncMode_=true;
        open_->SetValue(client_,&v);
        syncMode_=false;
    }
    bool current(ITfContext* ctx,std::uint64_t epoch) const {
        return manager_ && foreground_ && threadFocus_ && epoch_==epoch && engine_ &&
               ctx==context_.get() && activeWindow_==GetFocus();
    }
    void click(int choice,std::uint64_t epoch) noexcept {
        Ref<ProcessorEx> self(this);
        try {
            Ref<ITfContext> ctx(context_.get());
            Ref<ITfDocumentMgr> document;
            Ref<ITfContext> top;
            if (!ctx || !current(ctx.get(),epoch) || !engine_->view().visible) return;
            if (FAILED(manager_->GetFocus(document.put())) || !document ||
                FAILED(document->GetTop(top.put())) || !identical(top.get(),ctx.get()) ||
                blocked(ctx.get())) {
                cancel();
                return;
            }
            Key input{};
            input.mouse=true;
            input.choice=choice;
            if (current(ctx.get(),epoch)) request(ctx.get(),input);
        } catch (...) { cancel(); }
    }
    void draw(const RECT& rect) {
        const View& v=engine_->view();
        if (!v.visible) {
            popup_.hide();
            return;
        }
        popupAnchor_=rect;
        popup_.show(rect,v.preedit,v.caret,v.page,v.selected,v.pageIndex,v.pageCount,v.hint,
                    [this,epoch=epoch_](int id){click(id,epoch);});
    }
    HRESULT apply(ITfContext* ctx,TfEditCookie ec,const Key& input,
                  std::uint64_t epoch,bool& handled) {
        Ref<ITfRange> range;
        TfActiveSelEnd end=TF_AE_NONE;
        if (!current(ctx,epoch) || !publicSelection(ctx,ec,range,end) || !current(ctx,epoch))
            return E_ACCESSDENIED;
        if (input.test) {
            handled=true;
            return S_OK;
        }
        const bool previous=engine_->chinese();
        std::wstring commit;
        bool used=input.mouse ? engine_->click(input.choice,commit) :
            engine_->key(input.code,input.shift,input.ctrl,input.alt,input.win,input.caps,input.up,commit);
        if (!used) return S_FALSE;
        if (!commit.empty()) {
            bool confirmed=commit.front()>=0x3400 && commit.front()<=0x9fff;
            HRESULT write=insert(ctx,ec,commit);
            SecureZeroMemory(commit.data(),commit.size()*sizeof(wchar_t));
            if (FAILED(write)) return write;
            handled=true;
            if (!current(ctx,epoch)) return S_OK;
            if (confirmed) remember(); // punctuation alone keeps the original deadline
        }
        if (!current(ctx,epoch)) return S_FALSE;
        if (engine_->chinese()!=previous) {
            stopClock();
            publishMode();
        }
        if (!current(ctx,epoch)) return S_FALSE;
        RECT rect{};
        bool show=engine_->view().visible;
        if (show) rect=anchor(ctx,range.get(),end,ec);
        if (!current(ctx,epoch)) return S_FALSE;
        ++epoch_;
        draw(rect);
        if (show && !popup_.visible()) {
            cancel();
            return handled?S_OK:E_FAIL;
        }
        handled=true;
        return S_OK;
    }
    bool request(ITfContext* ctx,const Key& input) {
        Edit* edit=new Edit(this,ctx,input,epoch_);
        HRESULT session=E_FAIL;
        DWORD mode=input.test ? TF_ES_READ : TF_ES_READWRITE;
        // Keyboard callbacks must know before returning whether to eat the key.
        // Never leave a deferred key insertion after returning FALSE.
        mode|=input.mouse?TF_ES_ASYNCDONTCARE:TF_ES_SYNC;
        const auto epoch=epoch_;
        ownSession_=true;
        HRESULT result=ctx->RequestEditSession(client_,edit,mode,&session);
        ownSession_=false;
        const bool eaten=edit->handled;
        edit->Release();
        if (epoch_==epoch && (FAILED(result) || FAILED(session) || (!input.mouse && !eaten)))
            cancel();
        return eaten;
    }
    HRESULT key(ITfContext* ctx,WPARAM vk,bool up,bool test,BOOL* eaten) noexcept {
        if (!eaten) return E_POINTER;
        *eaten=FALSE;
        Ref<ProcessorEx> self(this);
        try {
            if (ownSession_ || !manager_ || !foreground_ || !threadFocus_) return S_OK;
            if (blocked(ctx)) {
                detach();
                return S_OK;
            }
            if (context_.get()!=ctx || activeWindow_!=GetFocus()) {
                detach();
                context_.borrow(ctx);
                activeWindow_=GetFocus();
                edits_.listen(ctx,IID_ITfTextEditSink,static_cast<ITfTextEditSink*>(this));
            }
            if (!engine_) {
                std::wstring path(32768,L'\0');
                DWORD count=GetModuleFileNameW(g_module,path.data(),static_cast<DWORD>(path.size()));
                if (!count || count>=path.size()) return S_OK;
                path.resize(count);
                size_t slash=path.find_last_of(L"\\/");
                if (slash==std::wstring::npos) return S_OK;
                path.resize(slash);
                engine_=std::make_unique<Engine>(path);
                engine_->setChinese(setting(open_.get(),true));
            }
            Key input{};
            input.code=static_cast<unsigned>(vk);
            input.shift=down(VK_SHIFT);
            input.ctrl=down(VK_CONTROL);
            input.alt=down(VK_MENU);
            input.win=down(VK_LWIN)||down(VK_RWIN);
            input.caps=(GetKeyState(VK_CAPITAL)&1)!=0;
            input.up=up;
            input.test=test;
            if (!engine_->wants(input.code,input.shift,input.ctrl,input.alt,
                                input.win,input.caps,input.up)) {
                // Normal letter releases must neither close the popup nor
                // discard the recent context. Shortcuts and navigation do.
                if (!up) cancel();
                return S_OK;
            }
            *eaten=request(ctx,input)?TRUE:FALSE;
        } catch (...) { cancel(); }
        return S_OK;
    }

public:
    ~Service() { close(); }
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID id,void** out) override {
        if (!out) return E_POINTER;
        *out=nullptr;
        if (id==IID_IUnknown || id==IID_ITfTextInputProcessor || id==processorExId)
            *out=static_cast<ProcessorEx*>(this);
        else if (id==IID_ITfKeyEventSink) *out=static_cast<ITfKeyEventSink*>(this);
        else if (id==IID_ITfThreadMgrEventSink) *out=static_cast<ITfThreadMgrEventSink*>(this);
        else if (id==IID_ITfThreadFocusSink) *out=static_cast<ITfThreadFocusSink*>(this);
        else if (id==IID_ITfTextEditSink) *out=static_cast<ITfTextEditSink*>(this);
        else if (id==IID_ITfCompartmentEventSink) *out=static_cast<ITfCompartmentEventSink*>(this);
        else return E_NOINTERFACE;
        AddRef();
        return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return retain(); }
    ULONG STDMETHODCALLTYPE Release() override { ULONG n=drop(); if(!n) delete this; return n; }
    HRESULT STDMETHODCALLTYPE Activate(ITfThreadMgr* manager,TfClientId id) override {
        Ref<ITfThreadMgrEx> extended;
        DWORD flags=0;
        if (extended.query(manager)) extended->GetActiveFlags(&flags);
        return ActivateEx(manager,id,flags);
    }
    HRESULT STDMETHODCALLTYPE ActivateEx(ITfThreadMgr* manager,TfClientId id,DWORD flags) override {
        if (!manager) return E_INVALIDARG;
        if (manager_) return E_UNEXPECTED;
        if (flags & (TF_TMAE_SECUREMODE|TF_TMAE_UIELEMENTENABLEDONLY)) return E_ACCESSDENIED;
        manager_.borrow(manager);
        client_=id;
        foreground_=threadFocus_=true;
        if (!keyboard_.query(manager) ||
            !documents_.listen(manager,IID_ITfThreadMgrEventSink,static_cast<ITfThreadMgrEventSink*>(this))) {
            close();
            return E_NOINTERFACE;
        }
        focus_.listen(manager,IID_ITfThreadFocusSink,static_cast<ITfThreadFocusSink*>(this));
        HRESULT hr=keyboard_->AdviseKeyEventSink(client_,this,TRUE);
        if (FAILED(hr)) {
            close();
            return hr;
        }
        advised_=true;
        if (getCompartment(manager,GUID_COMPARTMENT_KEYBOARD_OPENCLOSE,open_)) {
            mode_.listen(open_.get(),IID_ITfCompartmentEventSink,static_cast<ITfCompartmentEventSink*>(this));
            // Start in Chinese on selection. The thread's open/close
            // compartment remains available to the native language bar.
            VARIANT v{};
            v.vt=VT_I4;v.lVal=1;
            open_->SetValue(client_,&v);
        }
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE Deactivate() override {
        Ref<ProcessorEx> self(this);
        close();
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE OnSetFocus(BOOL foreground) override {
        foreground_=foreground!=FALSE;
        if (!foreground_) detach();
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE OnTestKeyDown(ITfContext* c,WPARAM v,LPARAM,BOOL* b) override {
        return key(c,v,false,true,b);
    }
    HRESULT STDMETHODCALLTYPE OnTestKeyUp(ITfContext* c,WPARAM v,LPARAM,BOOL* b) override {
        return key(c,v,true,true,b);
    }
    HRESULT STDMETHODCALLTYPE OnKeyDown(ITfContext* c,WPARAM v,LPARAM,BOOL* b) override {
        return key(c,v,false,false,b);
    }
    HRESULT STDMETHODCALLTYPE OnKeyUp(ITfContext* c,WPARAM v,LPARAM,BOOL* b) override {
        return key(c,v,true,false,b);
    }
    HRESULT STDMETHODCALLTYPE OnPreservedKey(ITfContext*,REFGUID,BOOL* eaten) override {
        if (!eaten) return E_POINTER;
        *eaten=FALSE;
        cancel();
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE OnInitDocumentMgr(ITfDocumentMgr*) override {return S_OK;}
    HRESULT STDMETHODCALLTYPE OnUninitDocumentMgr(ITfDocumentMgr*) override {detach();return S_OK;}
    HRESULT STDMETHODCALLTYPE OnSetFocus(ITfDocumentMgr*,ITfDocumentMgr*) override {detach();return S_OK;}
    HRESULT STDMETHODCALLTYPE OnPushContext(ITfContext*) override {detach();return S_OK;}
    HRESULT STDMETHODCALLTYPE OnPopContext(ITfContext*) override {detach();return S_OK;}
    HRESULT STDMETHODCALLTYPE OnSetThreadFocus() override {threadFocus_=true;return S_OK;}
    HRESULT STDMETHODCALLTYPE OnKillThreadFocus() override {threadFocus_=false;detach();return S_OK;}
    HRESULT STDMETHODCALLTYPE OnEndEdit(ITfContext* c,TfEditCookie ec,ITfEditRecord* record) override {
        if (!ownSession_ && context_.get()==c && record) {
            BOOL moved=FALSE;
            Ref<ITfRange> range;
            TfActiveSelEnd end=TF_AE_NONE;
            if (FAILED(record->GetSelectionStatus(&moved)) || moved ||
                !publicSelection(c,ec,range,end)) cancel();
        }
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE OnChange(REFGUID id) override {
        if (!syncMode_ && id==GUID_COMPARTMENT_KEYBOARD_OPENCLOSE && engine_) {
            bool next=setting(open_.get(),engine_->chinese());
            if (next!=engine_->chinese()) {
                cancel();
                engine_->setChinese(next);
            }
        }
        return S_OK;
    }
};

Edit::Edit(Service* owner,ITfContext* ctx,const Key& key,std::uint64_t epoch)
    :owner_(owner),context_(ctx),key_(key),epoch_(epoch) {
    owner_->AddRef();
}
Edit::~Edit() { owner_->Release(); }
HRESULT STDMETHODCALLTYPE Edit::DoEditSession(TfEditCookie ec) {
    try {
        HRESULT hr=owner_->apply(context_.get(),ec,key_,epoch_,handled);
        if (FAILED(hr) && owner_->epoch_==epoch_) owner_->cancel();
        return hr;
    } catch (...) {
        if (owner_->epoch_==epoch_) owner_->cancel();
        return E_FAIL;
    }
}

class Factory final : private Lifetime, public IClassFactory {
public:
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID id,void** out) override {
        if (!out) return E_POINTER;
        *out=nullptr;
        if (id!=IID_IUnknown && id!=IID_IClassFactory) return E_NOINTERFACE;
        *out=static_cast<IClassFactory*>(this);
        AddRef();
        return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return retain(); }
    ULONG STDMETHODCALLTYPE Release() override { ULONG n=drop(); if(!n) delete this; return n; }
    HRESULT STDMETHODCALLTYPE CreateInstance(IUnknown* outer,REFIID id,void** out) override {
        if (!out) return E_POINTER;
        *out=nullptr;
        if (outer) return CLASS_E_NOAGGREGATION;
        auto* obj=new(std::nothrow) Service();
        if (!obj) return E_OUTOFMEMORY;
        HRESULT hr=obj->QueryInterface(id,out);
        obj->Release();
        return hr;
    }
    HRESULT STDMETHODCALLTYPE LockServer(BOOL lock) override {
        if (lock) InterlockedIncrement(&locks);
        else InterlockedDecrement(&locks);
        return S_OK;
    }
};
} // namespace
} // namespace devil

extern "C" BOOL WINAPI DllMain(HINSTANCE instance,DWORD reason,LPVOID) {
    if (reason==DLL_PROCESS_ATTACH) devil::g_module=instance;
    return TRUE;
}
extern "C" HRESULT WINAPI DllCanUnloadNow() {
    return InterlockedCompareExchange(&devil::instances,0,0)==0 &&
           InterlockedCompareExchange(&devil::locks,0,0)==0 ? S_OK : S_FALSE;
}
extern "C" HRESULT WINAPI DllGetClassObject(REFCLSID cls,REFIID id,void** out) {
    if (!out) return E_POINTER;
    *out=nullptr;
    if (cls!=devil::kService) return CLASS_E_CLASSNOTAVAILABLE;
    auto* factory=new(std::nothrow) devil::Factory();
    if (!factory) return E_OUTOFMEMORY;
    HRESULT hr=factory->QueryInterface(id,out);
    factory->Release();
    return hr;
}
