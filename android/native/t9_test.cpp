// SPDX-License-Identifier: GPL-3.0-or-later
// Run from the project root with the 2.2.0 model pack and desktop.bin.
// g++ -O2 -std=c++17 android/native/t9{,_test}.cpp ./hunshi_neural.so -o build/t9_test && build/t9_test
#include "t9.hpp"
#include <algorithm>
#include <cassert>
#include <iostream>
#include <random>
#include <unordered_set>

int main(int argc, char** argv) {
    mobile::T9 ime(argc > 1 ? argv[1] : ".");
    using namespace std;
    auto page = [&](const string& raw, const string& lock = "", const wstring& prefix = L"") {
        auto r = ime.query(raw, lock, prefix, 100);
        assert(!r.choices.empty() && r.choices.size() <= 100);
        unordered_set<wstring> words;
        for (const auto& c : r.choices) {
            assert(!c.text.empty() && words.insert(c.text).second);
            assert(!c.pinyin.empty() && c.pinyin.find_first_not_of("abcdefghijklmnopqrstuvwxyz ") == string::npos);
            assert(c.pinyin.compare(0, lock.size(), lock) == 0);
            assert(c.used > 0 && size_t(c.used) <= raw.size());
            assert(size_t(c.used) == raw.size() || raw[c.used] != '1');
        }
        return r;
    };
    auto top = [&](const string& raw, const wstring& word, const string& py,
                   const string& lock = "", const wstring& prefix = L"") {
        auto r = page(raw, lock, prefix);
        const auto& first = r.choices.front();
        assert(first.text == word && first.pinyin == py && size_t(first.used) == raw.size());
    };
    auto has = [](const mobile::Result& r, const wstring& word, int used) {
        return any_of(r.choices.begin(), r.choices.end(),
            [&](const auto& c) { return c.text == word && c.used == used; });
    };
    top("96", L"我", "wo");
    top("64", L"你", "ni");
    top("64", L"米", "mi", "mi");
    top("644", L"你好", "ni hao", "ni");
    top("64426", L"你好", "ni hao");
    top("42633", L"好的", "hao de");
    top("943645494942", L"整理一下", "zheng li yi xia");
    top("94664486", L"中国", "zhong guo", "zh");
    top("246647464", L"重庆", "chong qing");
    top("9464264", L"银行", "yin hang");
    top("7487832", L"输入法", "shu ru fa");
    top("9694264782345464", L"我想去北京", "wo xiang qu bei jing");
    top("54684268426749436426", L"今天天气真好", "jin tian tian qi zhen hao");
    top("4769", L"混世魔王", "hun shi mo wang");
    top("64462", L"你好", "ni hao");
    top("6464648246968564662", L"你明天有空吗", "ni ming tian you kong ma");
    top("634744", L"没事", "mei shi");
    top("634744", L"美食", "mei shi", "", L"当地");
    ime.reset();
    top("634744", L"没事", "mei shi");
    top("94126", L"西安", "xi an");
    auto split = page("94126", "xi");
    assert(has(split, L"西", 3) && !has(split, L"先", 5));
    top("644261744543", L"你好世界", "ni hao shi jie");
    assert(has(page("644261744543"), L"你好", 6));
    assert(has(page("64426744543"), L"你", 2));
    assert(has(page("64"), L"你好", 2));
    assert(has(page("94", "z"), L"中国", 2));
    for (auto raw : {"6", "62", "623", "6234"}) page(raw, "m");
    for (auto raw : {"", "1", "16", "2112", "0", "94a6"})
        assert(ime.query(raw, "", L"", 100).choices.empty());
    assert(ime.query("64", "xi", L"", 100).choices.empty());
    assert(ime.query("64", "", L"", 0).choices.empty());
    assert(ime.query("64426", "", L"", 1).choices.size() == 1);
    mt19937 random(22);
    for (char c = '2'; c <= '9'; ++c) {
        string first(1, c);
        auto r = page(first);
        for (const auto& lock : r.readings) page(first, lock);
    }
    for (int i = 0; i < 100; ++i) {
        string raw(1+random()%64, '2');
        for (auto& c : raw) c = char('2'+random()%8);
        page(raw);
    }
    cout << "T9 native tests passed\n";
}
