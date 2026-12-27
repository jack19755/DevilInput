// SPDX-License-Identifier: GPL-3.0-or-later
// Local COM / TSF smoke test. Does not register anything or inject keystrokes.
#include "register.hpp"
#include <msctf.h>
#include <cstdio>
#include <cstring>
#include <cwchar>
#include <string>

namespace {
using namespace devil;

template<class T> struct ComPtr {
    T* ptr = nullptr;
    ~ComPtr() { if (ptr) ptr->Release(); }
    void** out() { return reinterpret_cast<void**>(&ptr); }
    T* operator->() const { return ptr; }
};

int fail(const char* stage, HRESULT result = E_FAIL) {
    std::fprintf(stderr, "FAIL  %s (HRESULT 0x%08lX)\n", stage, static_cast<unsigned long>(result));
    return 1;
}

template<class Fn> Fn exported(HMODULE dll, const char* name) {
    FARPROC proc = GetProcAddress(dll, name);
    Fn fn = nullptr;
    static_assert(sizeof(fn) == sizeof(proc));
    std::memcpy(&fn, &proc, sizeof(proc));
    return fn;
}

int keyStatus(bool expectPresent) {
    wchar_t id[39];
    if (!StringFromGUID2(kService, id, 39)) return fail("StringFromGUID2");
    const auto path = std::wstring(L"SOFTWARE\\Classes\\CLSID\\") + id;
    HKEY key{};
    LSTATUS status = RegOpenKeyExW(HKEY_LOCAL_MACHINE, path.c_str(), 0, KEY_READ | KEY_WOW64_64KEY, &key);
    if (status == ERROR_SUCCESS) {
        RegCloseKey(key);
        return expectPresent ? 0 : fail("CLSID still registered");
    }
    if (!expectPresent && (status == ERROR_FILE_NOT_FOUND || status == ERROR_PATH_NOT_FOUND)) {
        std::puts("PASS  64-bit HKLM class removed");
        return 0;
    }
    return fail("Read HKLM class", HRESULT_FROM_WIN32(status));
}

int activateService(ITfTextInputProcessor* tip) {
    ComPtr<ITfThreadMgr> manager;
    HRESULT hr = CoCreateInstance(CLSID_TF_ThreadMgr, nullptr, CLSCTX_INPROC_SERVER,
                                  IID_ITfThreadMgr, manager.out());
    if (FAILED(hr)) return fail("Create TSF thread manager", hr);
    TfClientId host = 0;
    hr = manager->Activate(&host);
    if (FAILED(hr)) return fail("ITfThreadMgr::Activate", hr);

    ComPtr<ITfClientId> ids;
    TfClientId client = 0;
    hr = manager->QueryInterface(IID_ITfClientId, ids.out());
    if (SUCCEEDED(hr)) hr = ids->GetClientId(kService, &client);
    if (SUCCEEDED(hr)) hr = tip->Activate(manager.ptr, client);
    if (SUCCEEDED(hr)) hr = tip->Deactivate();
    HRESULT closed = manager->Deactivate();
    if (FAILED(hr)) return fail("Activate/deactivate local TSF service", hr);
    if (FAILED(closed)) return fail("ITfThreadMgr::Deactivate", closed);
    std::puts("PASS  TSF Activate / Deactivate on the test thread");
    return 0;
}

int checkService(ITfTextInputProcessor* tip, bool activate) {
    ComPtr<ITfKeyEventSink> keys;
    HRESULT hr = tip->QueryInterface(IID_ITfKeyEventSink, keys.out());
    if (FAILED(hr) || !keys.ptr) return fail("Query ITfKeyEventSink", hr);
    std::puts("PASS  ITfTextInputProcessor and ITfKeyEventSink");
    return activate ? activateService(tip) : 0;
}

int registered(bool activate) {
    if (keyStatus(true)) return 1;
    ComPtr<ITfInputProcessorProfileMgr> profiles;
    HRESULT hr = CoCreateInstance(CLSID_TF_InputProcessorProfiles, nullptr, CLSCTX_INPROC_SERVER,
                                  IID_ITfInputProcessorProfileMgr, profiles.out());
    if (FAILED(hr)) return fail("Create TSF profile manager", hr);
    TF_INPUTPROCESSORPROFILE p{};
    hr = profiles->GetProfile(TF_PROFILETYPE_INPUTPROCESSOR, kLanguage, kService, kProfile, nullptr, &p);
    if (hr != S_OK || p.dwProfileType != TF_PROFILETYPE_INPUTPROCESSOR || p.langid != kLanguage ||
        !IsEqualCLSID(p.clsid, kService) || !IsEqualGUID(p.guidProfile, kProfile) ||
        !IsEqualGUID(p.catid, GUID_TFCAT_TIP_KEYBOARD))
        return fail("Check registered zh-CN keyboard profile", hr == S_OK ? E_UNEXPECTED : hr);
    std::puts("PASS  64-bit HKLM class and TSF zh-CN keyboard profile");
    ComPtr<ITfTextInputProcessor> tip;
    hr = CoCreateInstance(kService, nullptr, CLSCTX_INPROC_SERVER, IID_ITfTextInputProcessor, tip.out());
    if (FAILED(hr) || !tip.ptr) return fail("CoCreateInstance(service)", hr);
    return checkService(tip.ptr, activate);
}

int direct(bool activate) {
    std::wstring path(32768, L'\0');
    DWORD len = GetModuleFileNameW(nullptr, path.data(), static_cast<DWORD>(path.size()));
    if (!len || len >= path.size()) return fail("Read test executable path");
    path.resize(len);
    const auto slash = path.find_last_of(L"\\/");
    if (slash == path.npos) return fail("Resolve DLL location");
    path.resize(slash + 1);
    path += L"DevilInput.dll";
    HMODULE dll = LoadLibraryExW(path.c_str(), nullptr,
                                LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!dll) return fail("Load adjacent DevilInput.dll", HRESULT_FROM_WIN32(GetLastError()));
    using GetClass = HRESULT (WINAPI*)(REFCLSID, REFIID, void**);
    using CanUnload = HRESULT (WINAPI*)();
    auto getClass = exported<GetClass>(dll, "DllGetClassObject");
    auto canUnload = exported<CanUnload>(dll, "DllCanUnloadNow");
    if (!getClass || !canUnload || !GetProcAddress(dll, "DllRegisterServer") ||
        !GetProcAddress(dll, "DllUnregisterServer"))
        return fail("Locate four COM exports");

    {
        ComPtr<IClassFactory> factory;
        HRESULT hr = getClass(kService, IID_IClassFactory, factory.out());
        if (FAILED(hr) || !factory.ptr) return fail("DllGetClassObject", hr);
        ComPtr<ITfTextInputProcessor> tip;
        hr = factory->CreateInstance(nullptr, IID_ITfTextInputProcessor, tip.out());
        if (FAILED(hr) || !tip.ptr) return fail("CreateInstance(service)", hr);
        if (canUnload() != S_FALSE) return fail("Module should be in use");
        if (checkService(tip.ptr, activate)) return 1;
    }
    HRESULT hr = canUnload();
    if (hr != S_OK) return fail("DllCanUnloadNow after Release", hr);
    if (!FreeLibrary(dll)) return fail("FreeLibrary", HRESULT_FROM_WIN32(GetLastError()));
    std::puts("PASS  Direct class factory and DLL unload");
    return 0;
}
} // namespace

int wmain(int argc, wchar_t** argv) {
    bool viaCom = false, activate = false;
    if (argc == 2 && std::wcscmp(argv[1], L"--removed") == 0) return keyStatus(false);
    for (int i = 1; i < argc; i++) {
        if (!std::wcscmp(argv[i], L"--registered")) viaCom = true;
        else if (!std::wcscmp(argv[i], L"--activate")) activate = true;
        else {
            std::fputs("Usage: comtest [--registered] [--activate] | --removed\n", stderr);
            return 2;
        }
    }
    HRESULT hr = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    if (FAILED(hr)) return fail("CoInitializeEx", hr);
    int result = viaCom ? registered(activate) : direct(activate);
    CoUninitialize();
    return result;
}
