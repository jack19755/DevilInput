// SPDX-License-Identifier: GPL-3.0-or-later
// COM and Text Services Framework registration. Called only by setup/removal.
#include "register.hpp"
#include <msctf.h>
#include <cstring>
#include <cwchar>
#include <new>
#include <string>

namespace {
using namespace devil;
constexpr wchar_t kName[] = L"混世魔王";
// GUID_TFCAT_TIPCAP_SYSTRAYSUPPORT is missing from some MinGW headers.
constexpr GUID kSystemTray = {0x25504fb4, 0x7bab, 0x4bc1, {0x9c, 0x69, 0xcf, 0x81, 0x89, 0x0f, 0x0e, 0xf5}};
const GUID* const kCategories[] = {&GUID_TFCAT_TIP_KEYBOARD, &kSystemTray};

struct Apartment {
    HRESULT result = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    ~Apartment() { if (SUCCEEDED(result)) CoUninitialize(); }
};

template<class T> struct Interface {
    T* ptr = nullptr;
    ~Interface() { if (ptr) ptr->Release(); }
    T* operator->() const { return ptr; }
    HRESULT create(REFCLSID id, REFIID iid) {
        return CoCreateInstance(id, nullptr, CLSCTX_INPROC_SERVER, iid,
                                reinterpret_cast<void**>(&ptr));
    }
};

struct Key {
    HKEY h = nullptr;
    void close() { if (h) RegCloseKey(h); h = nullptr; }
    ~Key() { close(); }
};

bool missing(LSTATUS rc) {
    return rc == ERROR_FILE_NOT_FOUND || rc == ERROR_PATH_NOT_FOUND;
}

LSTATUS setString(HKEY key, LPCWSTR name, LPCWSTR value) {
    DWORD bytes = static_cast<DWORD>((std::wcslen(value) + 1) * sizeof(wchar_t));
    return RegSetValueExW(key, name, 0, REG_SZ, reinterpret_cast<const BYTE*>(value), bytes);
}

struct Registration {
    std::wstring dll, clsidKey, profile;
    Interface<ITfInputProcessorProfileMgr> profiles;
    Interface<ITfCategoryMgr> categories;
    bool present = false;

    HRESULT prepare() {
        if (!g_module) return E_UNEXPECTED;
        wchar_t serviceId[39], profileId[39];
        if (!StringFromGUID2(kService, serviceId, 39) || !StringFromGUID2(kProfile, profileId, 39))
            return E_UNEXPECTED;
        dll.resize(32768);
        DWORD n = GetModuleFileNameW(g_module, dll.data(), static_cast<DWORD>(dll.size()));
        if (!n) return HRESULT_FROM_WIN32(GetLastError());
        if (n >= dll.size()) return HRESULT_FROM_WIN32(ERROR_FILENAME_EXCED_RANGE);
        dll.resize(n);
        clsidKey = std::wstring(L"SOFTWARE\\Classes\\CLSID\\") + serviceId;
        static_assert(kLanguage == 0x0804);
        profile = std::wstring(L"0x0804:") + serviceId + profileId;

        // COM is machine-wide; never register through the merged HKCR view.
        Key cls;
        LSTATUS rc = RegOpenKeyExW(HKEY_LOCAL_MACHINE, clsidKey.c_str(), 0,
                                  KEY_READ | KEY_WOW64_64KEY, &cls.h);
        if (missing(rc)) return S_OK;
        if (rc != ERROR_SUCCESS) return HRESULT_FROM_WIN32(rc);
        std::wstring path(32768, L'\0');
        DWORD bytes = static_cast<DWORD>(path.size() * sizeof(wchar_t));
        rc = RegGetValueW(cls.h, L"InprocServer32", nullptr, RRF_RT_REG_SZ,
                          nullptr, path.data(), &bytes);
        if (rc != ERROR_SUCCESS || CompareStringOrdinal(path.c_str(), -1, dll.c_str(), -1,
                                                      TRUE) != CSTR_EQUAL)
            return HRESULT_FROM_WIN32(ERROR_ALREADY_EXISTS);
        present = true;
        return S_OK;
    }

    HRESULT removeCom() const {
        // Remove only our two keys. Unexpected children prevent deletion.
        Key cls;
        LSTATUS rc = RegOpenKeyExW(HKEY_LOCAL_MACHINE, clsidKey.c_str(), 0,
                                   KEY_WRITE | KEY_WOW64_64KEY, &cls.h);
        if (missing(rc)) return S_OK;
        if (rc != ERROR_SUCCESS) return HRESULT_FROM_WIN32(rc);
        rc = RegDeleteKeyExW(cls.h, L"InprocServer32", KEY_WOW64_64KEY, 0);
        if (!missing(rc) && rc != ERROR_SUCCESS) return HRESULT_FROM_WIN32(rc);
        rc = RegDeleteKeyExW(HKEY_LOCAL_MACHINE, clsidKey.c_str(), KEY_WOW64_64KEY, 0);
        return missing(rc) ? S_OK : HRESULT_FROM_WIN32(rc);
    }

    HRESULT addCom() const {
        if (present) return S_OK;
        Key cls, server;
        DWORD disposition = 0;
        LSTATUS rc = RegCreateKeyExW(HKEY_LOCAL_MACHINE, clsidKey.c_str(), 0, nullptr,
                                     REG_OPTION_NON_VOLATILE, KEY_WRITE | KEY_WOW64_64KEY,
                                     nullptr, &cls.h, &disposition);
        if (rc != ERROR_SUCCESS) return HRESULT_FROM_WIN32(rc);
        if (disposition != REG_CREATED_NEW_KEY) return HRESULT_FROM_WIN32(ERROR_ALREADY_EXISTS);
        rc = setString(cls.h, nullptr, kName);
        if (rc == ERROR_SUCCESS)
            rc = RegCreateKeyExW(cls.h, L"InprocServer32", 0, nullptr, REG_OPTION_NON_VOLATILE,
                                 KEY_WRITE | KEY_WOW64_64KEY, nullptr, &server.h, nullptr);
        if (rc == ERROR_SUCCESS) rc = setString(server.h, nullptr, dll.c_str());
        if (rc == ERROR_SUCCESS) rc = setString(server.h, L"ThreadingModel", L"Apartment");
        if (rc != ERROR_SUCCESS) {
            server.close();
            cls.close();
            removeCom();
        }
        return HRESULT_FROM_WIN32(rc);
    }

    bool userOption(bool add) const {
        // Use only the operating system DLL. Do not replace other input methods
        // or change the default profile, system locale or logon desktop.
        HMODULE input = LoadLibraryExW(L"input.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
        BOOL ok = FALSE;
        if (input) {
            using Install = BOOL (WINAPI*)(LPCWSTR, DWORD);
            FARPROC proc = GetProcAddress(input, "InstallLayoutOrTip");
            Install install = nullptr;
            static_assert(sizeof(proc) == sizeof(install));
            std::memcpy(&install, &proc, sizeof(proc));
            constexpr DWORD uninstall = 1; // ILOT_UNINSTALL
            if (install) ok = install(profile.c_str(), add ? 0 : uninstall);
            FreeLibrary(input);
        }
        if (ok) return true;
        Interface<ITfInputProcessorProfiles> options;
        return SUCCEEDED(profiles->QueryInterface(IID_ITfInputProcessorProfiles,
               reinterpret_cast<void**>(&options.ptr))) &&
               options->EnableLanguageProfile(kService, kLanguage, kProfile, add) == S_OK;
    }

    HRESULT hasCategory(const GUID* category) const {
        GUID actual{};
        HRESULT hr = categories->FindClosestCategory(kService, &actual, &category, 1);
        if (FAILED(hr)) return hr;
        return IsEqualGUID(actual, *category) ? S_OK : S_FALSE;
    }

    HRESULT add() const {
        HRESULT hr = addCom();
        if (FAILED(hr)) return hr;
        TF_INPUTPROCESSORPROFILE info{};
        bool known = present && profiles->GetProfile(TF_PROFILETYPE_INPUTPROCESSOR, kLanguage,
                                                     kService, kProfile, nullptr, &info) == S_OK;
        if (!known) {
            hr = profiles->RegisterProfile(kService, kLanguage, kProfile, kName,
                                           static_cast<ULONG>(std::wcslen(kName)), dll.c_str(),
                                           static_cast<ULONG>(dll.size()), 0, nullptr, 0, FALSE, 0);
            if (FAILED(hr)) {
                if (!present) removeCom();
                return hr;
            }
        }
        const GUID* added[sizeof(kCategories) / sizeof(*kCategories)]{};
        size_t count = 0;
        for (const GUID* category : kCategories) {
            if (known && hasCategory(category) == S_OK) continue;
            hr = categories->RegisterCategory(kService, *category, kService);
            if (FAILED(hr)) {
                while (count) categories->UnregisterCategory(kService, *added[--count], kService);
                if (!known) profiles->UnregisterProfile(kService, kLanguage, kProfile, 0);
                if (!present) removeCom();
                return hr;
            }
            added[count++] = category;
        }
        // The language list belongs to the invoking user. Windows may reject
        // it e.g. if the calling account has no zh-CN language installed.
        if (!userOption(true))
            OutputDebugStringW(L"DevilInput: registered; add the zh-CN keyboard in Language settings.\n");
        return S_OK;
    }

    HRESULT remove() const {
        userOption(false);
        // When a category is already gone confirm this explicitly. E_FAIL on
        // its own can also mean a real failure that must keep the DLL in place.
        for (const GUID* category : kCategories) {
            HRESULT hr = categories->UnregisterCategory(kService, *category, kService);
            if (FAILED(hr) && hasCategory(category) != S_FALSE) return hr;
        }
        HRESULT hr = profiles->UnregisterProfile(kService, kLanguage, kProfile, 0);
        if (FAILED(hr)) return hr;
        return removeCom();
    }
};

HRESULT changeRegistration(bool install) noexcept {
    try {
        Apartment apartment;
        if (FAILED(apartment.result) && apartment.result != RPC_E_CHANGED_MODE)
            return apartment.result;
        Registration reg;
        HRESULT hr = reg.prepare();
        if (FAILED(hr) || (!install && !reg.present)) return hr;
        hr = reg.profiles.create(CLSID_TF_InputProcessorProfiles, IID_ITfInputProcessorProfileMgr);
        if (FAILED(hr)) return hr;
        hr = reg.categories.create(CLSID_TF_CategoryMgr, IID_ITfCategoryMgr);
        if (FAILED(hr)) return hr;
        return install ? reg.add() : reg.remove();
    } catch (const std::bad_alloc&) {
        return E_OUTOFMEMORY;
    } catch (...) {
        return E_UNEXPECTED;
    }
}
} // namespace

extern "C" HRESULT WINAPI DllRegisterServer() { return changeRegistration(true); }
extern "C" HRESULT WINAPI DllUnregisterServer() { return changeRegistration(false); }
