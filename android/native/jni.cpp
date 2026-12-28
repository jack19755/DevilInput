// SPDX-License-Identifier: GPL-3.0-or-later
#include "t9.hpp"
#include <jni.h>
#include <array>
#include <memory>
#include <stdexcept>

// Only the service's single decoder thread may own or access a native handle.
// No JVM objects or input snapshots are held across calls.
namespace {
std::string ascii(JNIEnv* env, jstring value) {
    const char* data=env->GetStringUTFChars(value,nullptr);
    if(!data)throw std::bad_alloc();
    auto release=[&](const char* ptr){env->ReleaseStringUTFChars(value,ptr);};
    std::unique_ptr<const char,decltype(release)> guard(data,release);
    return data;
}
mobile::T9& engine(jlong handle) {
    if(!handle)throw std::invalid_argument("closed");
    return *reinterpret_cast<mobile::T9*>(handle);
}
void fail(JNIEnv* env) {
    if(!env->ExceptionCheck()) {
        auto error=env->FindClass("java/lang/IllegalStateException");
        if(error)env->ThrowNew(error,"Local decoder unavailable");
    }
}
// Characters in the shared phonetic inventory are BMP code points.
jstring chinese(JNIEnv* env,const std::wstring& text) {
    std::vector<jchar> units(text.begin(),text.end());
    return env->NewString(units.data(),static_cast<jsize>(units.size()));
}
}

extern "C" JNIEXPORT jlong JNICALL
Java_org_devilinput_ime_NativeDecoder_open(JNIEnv* env,jclass,jstring directory) {
    try {return reinterpret_cast<jlong>(new mobile::T9(ascii(env,directory)));}
    catch(...) {fail(env);return 0;}
}
extern "C" JNIEXPORT void JNICALL
Java_org_devilinput_ime_NativeDecoder_release(JNIEnv*,jclass,jlong ptr) {
    delete reinterpret_cast<mobile::T9*>(ptr);
}
extern "C" JNIEXPORT void JNICALL
Java_org_devilinput_ime_NativeDecoder_forget(JNIEnv* env,jclass,jlong ptr) {
    try {engine(ptr).reset();}catch(...) {fail(env);}
}
extern "C" JNIEXPORT jobjectArray JNICALL
Java_org_devilinput_ime_NativeDecoder_lookup(JNIEnv* env,jclass,jlong ptr,jstring digits,
                                            jstring lock,jstring history,jint limit) {
    try {
        auto raw=ascii(env,digits), locked=ascii(env,lock);
        std::array<jchar,32> units{};
        const auto n=env->GetStringLength(history);
        if(n>32||limit<1||limit>500||raw.empty()||raw.size()>64||
           raw[0]=='1'||raw.find("11")!=std::string::npos||
           raw.find_first_not_of("123456789")!=std::string::npos||
           locked.size()>6||locked.find_first_not_of("abcdefghijklmnopqrstuvwxyz")!=std::string::npos)
            throw std::invalid_argument("Invalid request");
        env->GetStringRegion(history,0,n,units.data());
        if(env->ExceptionCheck())return nullptr;
        auto page=engine(ptr).query(raw,locked,std::wstring(units.data(),units.data()+n),limit);
        auto stringClass=env->FindClass("java/lang/String");
        if(!stringClass)return nullptr;
        auto out=env->NewObjectArray(static_cast<jsize>(1+3*page.choices.size()),stringClass,nullptr);
        if(!out)return nullptr;
        jsize at=0;
        auto put=[&](jstring value) {
            if(!value)throw std::bad_alloc();
            env->SetObjectArrayElement(out,at++,value);
            env->DeleteLocalRef(value);
            if(env->ExceptionCheck())throw std::bad_alloc();
        };
        std::string readings;
        for(auto& sound:page.readings) {
            if(!readings.empty())readings+=' ';
            readings+=sound;
        }
        put(env->NewStringUTF(readings.c_str()));
        for(const auto& item:page.choices) {
            put(chinese(env,item.text));
            put(env->NewStringUTF(item.pinyin.c_str()));
            put(env->NewStringUTF(std::to_string(item.used).c_str()));
        }
        return out;
    }catch(...) {fail(env);return nullptr;}
}
