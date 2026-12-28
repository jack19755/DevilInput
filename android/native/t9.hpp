// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <memory>
#include <string>
#include <vector>

namespace mobile {
struct Item {
    std::wstring text;
    std::string pinyin;
    int used;  // Raw keys consumed, including any adjacent separator.
};
struct Result {
    std::vector<Item> choices;
    std::vector<std::string> readings;
};

// As with devil::Decoder, each instance belongs to one serial query worker.
// 2..9 select letters. 1 explicitly separates two syllables.
class T9 {
public:
    explicit T9(const std::string& folder);
    ~T9();
    Result query(const std::string& raw, const std::string& locked,
                 const std::wstring& context, int limit);
    void reset();
private:
    struct Impl;
    std::unique_ptr<Impl> impl;
};
}
