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
    bool sentence=false;
};
struct Page {
    std::string spelling;
    std::vector<Choice> choices;
};
// Optional borrowed handles use the in-process 1.8 network ABI. Ownership
// always stays with the caller, including its per-composition beam session.
struct Networks {const void* pair; const void* masked; void* beam;};
struct Model;
class Decoder {
    std::shared_ptr<Model> model;
public:
    explicit Decoder(const std::wstring& folder);
    explicit Decoder(const std::string& utf8Folder,bool priors=true);
    // The Ubuntu adapter can run its own neural reranking on lexical seeds.
    Page lexical(const std::string& raw) const;
    Page graph(const std::string& raw,const std::wstring& prefix) const;
    Page consensus(const std::string& raw,const std::wstring& prefix,const Networks& nets) const;
    std::vector<Choice> lookup(const std::string& raw,const std::wstring& prefix={}) const;
    // Forget the incremental beam when the composition or field changes.
    void beginComposition() noexcept;
    void reset() noexcept;
    // Borrowed by the host's spelling and correction layers until close().
    const void* speller() const noexcept;
    bool verify() const; // checks required weights and reports optional discourse availability
};
}
