// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <memory>
#include <string>
#include <vector>
namespace devil {
struct Choice {
    std::wstring text;
    size_t used;
    std::wstring hint;
};
struct Model;
class Decoder {
    std::shared_ptr<Model> model;
public:
    explicit Decoder(const std::wstring& folder);
    std::vector<Choice> lookup(const std::string& raw,const std::wstring& prefix={}) const;
    void verify() const;
};
}
