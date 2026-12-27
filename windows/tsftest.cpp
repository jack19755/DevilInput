// SPDX-License-Identifier: GPL-3.0-or-later
// Load the real TIP, popup and models into a small, deterministic TSF host.
// No registration, keyboard injection, system profile or real document is needed.
#include "register.hpp"
#include <msctf.h>
#include <inputscope.h>
#include <cstdio>
#include <cstring>
#include <stdexcept>
#include <string>

namespace {
using namespace devil;

void check(bool ok,const char* message) {
    if (!ok) throw std::runtime_error(message);
}

// Each supported interface borrows the same stack-owned test object. References
// are counted so that a leaked selection, compartment or sink fails the test.
struct Host final : ITfThreadMgr,ITfKeystrokeMgr,ITfSource,ITfContext,ITfRange,
                    ITfInsertAtSelection,ITfReadOnlyProperty,ITfInputScope,
                    ITfCompartmentMgr,ITfCompartment,ITfEditRecord {
    ULONG refs=1,reads=0,writes=0,surroundingReads=0;
    ITfKeyEventSink* keys=nullptr;
    ITfTextEditSink* edits=nullptr;
    InputScope scope=IS_DEFAULT;
    bool disabled=false,readOnly=false,denyLock=false,denyInsert=false,moved=false;
    std::wstring document;

    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID iid,void** out) override {
        if (!out) return E_POINTER;
        *out=nullptr;
        if (iid==IID_IUnknown || iid==IID_ITfThreadMgr) *out=static_cast<ITfThreadMgr*>(this);
        else if (iid==IID_ITfKeystrokeMgr) *out=static_cast<ITfKeystrokeMgr*>(this);
        else if (iid==IID_ITfSource) *out=static_cast<ITfSource*>(this);
        else if (iid==IID_ITfContext) *out=static_cast<ITfContext*>(this);
        else if (iid==IID_ITfRange) *out=static_cast<ITfRange*>(this);
        else if (iid==IID_ITfInsertAtSelection) *out=static_cast<ITfInsertAtSelection*>(this);
        else if (iid==IID_ITfReadOnlyProperty) *out=static_cast<ITfReadOnlyProperty*>(this);
        else if (iid==__uuidof(ITfInputScope)) *out=static_cast<ITfInputScope*>(this);
        else if (iid==IID_ITfCompartmentMgr) *out=static_cast<ITfCompartmentMgr*>(this);
        else if (iid==IID_ITfCompartment) *out=static_cast<ITfCompartment*>(this);
        else if (iid==IID_ITfEditRecord) *out=static_cast<ITfEditRecord*>(this);
        else return E_NOINTERFACE;
        AddRef();
        return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override {return ++refs;}
    ULONG STDMETHODCALLTYPE Release() override {return --refs;}
    HRESULT STDMETHODCALLTYPE AdviseKeyEventSink(TfClientId,ITfKeyEventSink* p,BOOL) override {
        keys=p;
        keys->AddRef();
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE UnadviseKeyEventSink(TfClientId) override {
        keys->Release();
        keys=nullptr;
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE AdviseSink(REFIID id,IUnknown* obj,DWORD* cookie) override {
        *cookie=1;
        if (id!=IID_ITfTextEditSink) return S_OK;
        *cookie=2;
        return obj->QueryInterface(id,reinterpret_cast<void**>(&edits));
    }
    HRESULT STDMETHODCALLTYPE UnadviseSink(DWORD cookie) override {
        if (cookie==2 && edits) {
            edits->Release();
            edits=nullptr;
        }
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE RequestEditSession(TfClientId,ITfEditSession* edit,DWORD flags,
                                                 HRESULT* result) override {
        if (denyLock || !(flags&TF_ES_SYNC)) return E_ACCESSDENIED;
        bool writable=(flags&TF_ES_READWRITE)==TF_ES_READWRITE;
        if (writable) ++writes; else ++reads;
        *result=edit->DoEditSession(writable?2:1);
        if (writable && edits) edits->OnEndEdit(this,1,this);
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE GetStatus(TF_STATUS* state) override {
        state->dwDynamicFlags=readOnly?TF_SD_READONLY:0;
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE GetSelection(TfEditCookie,ULONG,ULONG,TF_SELECTION* sel,ULONG* n) override {
        *n=1;
        *sel={this,{TF_AE_NONE,FALSE}};
        AddRef();
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE GetSelectionStatus(BOOL* changed) override {*changed=moved;return S_OK;}
    HRESULT STDMETHODCALLTYPE SetSelection(TfEditCookie,ULONG,const TF_SELECTION*) override {return S_OK;}
    HRESULT STDMETHODCALLTYPE Collapse(TfEditCookie,TfAnchor) override {return S_OK;}
    HRESULT STDMETHODCALLTYPE GetText(TfEditCookie,DWORD,WCHAR*,ULONG,ULONG*) override {
        ++surroundingReads;
        return E_ACCESSDENIED;
    }
    HRESULT STDMETHODCALLTYPE InsertTextAtSelection(TfEditCookie ec,DWORD,const WCHAR* value,LONG len,
                                                     ITfRange** added) override {
        if (ec!=2 || denyInsert) return E_ACCESSDENIED;
        document.append(value,len);
        *added=this;
        AddRef();
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE GetCompartment(REFGUID id,ITfCompartment** out) override {
        if (id!=GUID_COMPARTMENT_KEYBOARD_DISABLED) return E_NOTIMPL;
        *out=this;
        AddRef();
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE GetValue(VARIANT* value) override {
        value->vt=VT_I4;
        value->lVal=disabled;
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE GetAppProperty(REFGUID id,ITfReadOnlyProperty** out) override {
        static constexpr GUID scopeId={0x1713dd5a,0x68e7,0x4a5b,{0x9a,0xf6,0x59,0x2a,0x59,0x5c,0x77,0x8d}};
        if (id!=scopeId) return E_NOTIMPL;
        *out=this;
        AddRef();
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE GetValue(TfEditCookie,ITfRange*,VARIANT* value) override {
        value->vt=VT_UNKNOWN;
        value->punkVal=static_cast<ITfInputScope*>(this);
        AddRef();
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE GetInputScopes(InputScope** out,UINT* n) override {
        *out=static_cast<InputScope*>(CoTaskMemAlloc(sizeof(InputScope)));
        if (!*out) return E_OUTOFMEMORY;
        **out=scope;
        *n=1;
        return S_OK;
    }

    // Give the other methods a precise ABI and intentionally no functionality.
#define UNUSED_METHOD(name,...) HRESULT STDMETHODCALLTYPE name(__VA_ARGS__) override {return E_NOTIMPL;}
    UNUSED_METHOD(Activate,TfClientId*)
    UNUSED_METHOD(Deactivate)
    UNUSED_METHOD(CreateDocumentMgr,ITfDocumentMgr**)
    UNUSED_METHOD(EnumDocumentMgrs,IEnumTfDocumentMgrs**)
    UNUSED_METHOD(GetFocus,ITfDocumentMgr**)
    UNUSED_METHOD(SetFocus,ITfDocumentMgr*)
    UNUSED_METHOD(AssociateFocus,HWND,ITfDocumentMgr*,ITfDocumentMgr**)
    UNUSED_METHOD(IsThreadFocus,BOOL*)
    UNUSED_METHOD(GetFunctionProvider,REFCLSID,ITfFunctionProvider**)
    UNUSED_METHOD(EnumFunctionProviders,IEnumTfFunctionProviders**)
    UNUSED_METHOD(GetGlobalCompartment,ITfCompartmentMgr**)
    UNUSED_METHOD(GetForeground,CLSID*)
    UNUSED_METHOD(TestKeyDown,WPARAM,LPARAM,BOOL*)
    UNUSED_METHOD(TestKeyUp,WPARAM,LPARAM,BOOL*)
    UNUSED_METHOD(KeyDown,WPARAM,LPARAM,BOOL*)
    UNUSED_METHOD(KeyUp,WPARAM,LPARAM,BOOL*)
    UNUSED_METHOD(GetPreservedKey,ITfContext*,const TF_PRESERVEDKEY*,GUID*)
    UNUSED_METHOD(IsPreservedKey,REFGUID,const TF_PRESERVEDKEY*,BOOL*)
    UNUSED_METHOD(PreserveKey,TfClientId,REFGUID,const TF_PRESERVEDKEY*,const WCHAR*,ULONG)
    UNUSED_METHOD(UnpreserveKey,REFGUID,const TF_PRESERVEDKEY*)
    UNUSED_METHOD(SetPreservedKeyDescription,REFGUID,const WCHAR*,ULONG)
    UNUSED_METHOD(GetPreservedKeyDescription,REFGUID,BSTR*)
    UNUSED_METHOD(SimulatePreservedKey,ITfContext*,REFGUID,BOOL*)
    UNUSED_METHOD(InWriteSession,TfClientId,BOOL*)
    UNUSED_METHOD(GetStart,TfEditCookie,ITfRange**)
    UNUSED_METHOD(GetEnd,TfEditCookie,ITfRange**)
    UNUSED_METHOD(GetActiveView,ITfContextView**)
    UNUSED_METHOD(EnumViews,IEnumTfContextViews**)
    UNUSED_METHOD(GetProperty,REFGUID,ITfProperty**)
    UNUSED_METHOD(TrackProperties,const GUID**,ULONG,const GUID**,ULONG,ITfReadOnlyProperty**)
    UNUSED_METHOD(EnumProperties,IEnumTfProperties**)
    UNUSED_METHOD(GetDocumentMgr,ITfDocumentMgr**)
    UNUSED_METHOD(CreateRangeBackup,TfEditCookie,ITfRange*,ITfRangeBackup**)
    UNUSED_METHOD(SetText,TfEditCookie,DWORD,const WCHAR*,LONG)
    UNUSED_METHOD(GetFormattedText,TfEditCookie,IDataObject**)
    UNUSED_METHOD(GetEmbedded,TfEditCookie,REFGUID,REFIID,IUnknown**)
    UNUSED_METHOD(InsertEmbedded,TfEditCookie,DWORD,IDataObject*)
    UNUSED_METHOD(ShiftStart,TfEditCookie,LONG,LONG*,const TF_HALTCOND*)
    UNUSED_METHOD(ShiftEnd,TfEditCookie,LONG,LONG*,const TF_HALTCOND*)
    UNUSED_METHOD(ShiftStartToRange,TfEditCookie,ITfRange*,TfAnchor)
    UNUSED_METHOD(ShiftEndToRange,TfEditCookie,ITfRange*,TfAnchor)
    UNUSED_METHOD(ShiftStartRegion,TfEditCookie,TfShiftDir,BOOL*)
    UNUSED_METHOD(ShiftEndRegion,TfEditCookie,TfShiftDir,BOOL*)
    UNUSED_METHOD(IsEmpty,TfEditCookie,BOOL*)
    UNUSED_METHOD(IsEqualStart,TfEditCookie,ITfRange*,TfAnchor,BOOL*)
    UNUSED_METHOD(IsEqualEnd,TfEditCookie,ITfRange*,TfAnchor,BOOL*)
    UNUSED_METHOD(CompareStart,TfEditCookie,ITfRange*,TfAnchor,LONG*)
    UNUSED_METHOD(CompareEnd,TfEditCookie,ITfRange*,TfAnchor,LONG*)
    UNUSED_METHOD(AdjustForInsert,TfEditCookie,ULONG,BOOL*)
    UNUSED_METHOD(GetGravity,TfGravity*,TfGravity*)
    UNUSED_METHOD(SetGravity,TfEditCookie,TfGravity,TfGravity)
    UNUSED_METHOD(Clone,ITfRange**)
    UNUSED_METHOD(GetContext,ITfContext**)
    UNUSED_METHOD(InsertEmbeddedAtSelection,TfEditCookie,DWORD,IDataObject*,ITfRange**)
    UNUSED_METHOD(GetType,GUID*)
    UNUSED_METHOD(EnumRanges,TfEditCookie,IEnumTfRanges**,ITfRange*)
    UNUSED_METHOD(GetPhrase,BSTR**,UINT*)
    UNUSED_METHOD(GetRegularExpression,BSTR*)
    UNUSED_METHOD(GetSRGS,BSTR*)
    UNUSED_METHOD(GetXML,BSTR*)
    UNUSED_METHOD(ClearCompartment,TfClientId,REFGUID)
    UNUSED_METHOD(EnumCompartments,IEnumGUID**)
    UNUSED_METHOD(SetValue,TfClientId,const VARIANT*)
    UNUSED_METHOD(GetTextAndPropertyUpdates,DWORD,const GUID**,ULONG,IEnumTfRanges**)
#undef UNUSED_METHOD

    bool tap(WPARAM key) {
        BOOL will=FALSE,did=FALSE;
        keys->OnTestKeyDown(this,key,0,&will);
        if (will) keys->OnKeyDown(this,key,0,&did);
        BOOL up=FALSE;
        keys->OnTestKeyUp(this,key,0,&will);
        if (will) keys->OnKeyUp(this,key,0,&up);
        return did!=FALSE;
    }
    void type(const char* s) {
        while (*s) check(tap(*s++),"pinyin key not handled (check desktop, popup and dictionary)");
    }
    void verify() {
        type("NIHAO");
        check(document.empty(),"preedit leaked into application");
        check(tap('1') && document==L"你好","nihao + 1");
        type("HAODE");
        check(tap(VK_SPACE) && document==L"你好好的","haode + space");
        type("IPV");
        check(tap('4') && document==L"你好好的ipv4","ipv4");
        check(reads>0 && writes>0,"expected read and write sessions");
        std::puts("PASS  DLL, popup, read/write sessions, nihao, haode and ipv4");

        document.clear();
        type("SHOUJI");
        check(tap(VK_SPACE) && document==L"手机","seed local context");
        type("HAODE");
        check(tap(VK_SPACE) && document==L"手机号的","context ranking");
        keys->OnSetFocus(FALSE);
        check(!tap('N'),"inactive TIP intercepted key");
        keys->OnSetFocus(TRUE);
        document.clear();
        type("HAODE");
        check(tap(VK_SPACE) && document==L"好的","context was not cleared");
        type("PINYIN");
        check(tap(VK_RETURN) && document==L"好的pinyin","raw Enter");
        type("NI");
        check(edits!=nullptr,"edit subscription");
        moved=true;
        edits->OnEndEdit(this,1,this);
        moved=false;
        check(!tap(VK_SPACE),"stale composition after caret movement");
        std::puts("PASS  context disambiguation, blur, Enter and caret change");

        document.clear();
        for (auto sensitive:{IS_PASSWORD,IS_PRIVATE,IS_NUMERIC_PASSWORD,IS_NUMERIC_PIN,
                             IS_ALPHANUMERIC_PIN,IS_ALPHANUMERIC_PIN_SET}) {
            type("NI");
            scope=sensitive;
            check(!tap('A') && !tap(VK_SPACE),"protected field intercepted key");
            scope=IS_DEFAULT;
            check(!tap(VK_SPACE),"private field preserved composition");
        }
        readOnly=true;check(!tap('A'),"read-only field");readOnly=false;
        disabled=true;check(!tap('A'),"disabled field");disabled=false;
        denyLock=true;check(!tap('A'),"read lock refused");denyLock=false;
        type("NI");
        denyInsert=true;check(!tap(VK_SPACE),"failed insertion swallowed a key");denyInsert=false;
        check(!tap(VK_SPACE) && document.empty(),"failed commit replayed");
        check(surroundingReads==0,"read application text");
        std::puts("PASS  sensitive scopes, disabled fields, edit failures and no document reads");
    }
};

template<class F> F load(HMODULE dll,const char* name) {
    auto raw=GetProcAddress(dll,name);
    check(raw!=nullptr,name);
    F f{};
    static_assert(sizeof(f)==sizeof(raw));
    std::memcpy(&f,&raw,sizeof(f));
    return f;
}

void run() {
    std::wstring path(32768,L'\0');
    DWORD n=GetModuleFileNameW(nullptr,path.data(),DWORD(path.size()));
    check(n>0 && n<path.size(),"executable path");
    path.resize(n);
    path.resize(path.find_last_of(L"\\/")+1);
    path+=L"DevilInput.dll";
    HMODULE dll=LoadLibraryExW(path.c_str(),nullptr,
                             LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_SYSTEM32);
    check(dll!=nullptr,"load adjacent DevilInput.dll");
    auto create=load<HRESULT (WINAPI*)(REFCLSID,REFIID,void**)>(dll,"DllGetClassObject");
    auto canUnload=load<HRESULT (WINAPI*)()>(dll,"DllCanUnloadNow");
    IClassFactory* factory=nullptr;
    check(create(kService,IID_IClassFactory,reinterpret_cast<void**>(&factory))==S_OK,"factory");
    ITfTextInputProcessor* service=nullptr;
    HRESULT hr=factory->CreateInstance(nullptr,IID_ITfTextInputProcessor,reinterpret_cast<void**>(&service));
    factory->Release();
    check(hr==S_OK,"create TIP");
    Host host;
    hr=service->Activate(&host,1);
    try {
        check(hr==S_OK && host.keys,"activate TIP");
        host.verify();
    } catch (...) {
        if (SUCCEEDED(hr)) service->Deactivate();
        service->Release();
        throw;
    }
    hr=service->Deactivate();
    service->Release();
    check(hr==S_OK && !host.keys && !host.edits && host.refs==1,"unadvise and release host");
    check(canUnload()==S_OK && FreeLibrary(dll),"unload TIP");
    std::puts("PASS  subscriptions released, COM references balanced and DLL unloaded");
}
} // namespace

int wmain() {
    if (FAILED(CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED))) return 1;
    int result=0;
    try {run();}
    catch (const std::exception& e) {std::fprintf(stderr,"FAIL  %s\n",e.what());result=1;}
    CoUninitialize();
    return result;
}
