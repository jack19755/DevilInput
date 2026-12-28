// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

namespace devil {
using Labels=std::vector<std::wstring>;
struct Choice {
    std::wstring text;
    size_t used;
    std::wstring hint;
    bool sentence=false, promoted=false, multi=false, segment=false;
};
enum class Route { Literal, Lexical, Consensus, Lattice };
struct Page {
    std::string spelling;
    std::vector<Choice> choices;
    bool complete=false,strongFix=false;
    size_t baseCount=0,initial=0;
    Route route=Route::Literal;
    bool parallel=false;
};
struct Options {
    bool enhanced=true,context=true,neural=true,correction=true,robust=true;
    bool refine=true,disambiguate=true,discourse=true,parallel=true;
    std::string editHint;
};
struct Model;
struct Session;
// One decoder per composition owner. Copies share immutable weights and
// static indexes, never a user's context or incremental beam.
class Decoder {
    std::shared_ptr<Model> model;
    std::unique_ptr<Session> session;
public:
    explicit Decoder(const std::wstring& folder);
    explicit Decoder(const std::string& utf8Folder,bool priors=true);
    Decoder(const Decoder& other);
    Decoder& operator=(const Decoder&)=delete;
    ~Decoder();
    Page query(const std::string& raw,const std::wstring& context={},const Options& options={}) const;
    std::vector<Choice> lookup(const std::string& raw,const std::wstring& prefix={},
                               const Options& options={}) const;
    void extend(Page& page,const std::string& raw) const;
    void beginComposition();
    void reset() noexcept;
    bool active() const noexcept;
    bool english(const std::string& raw) const;
    static std::string edit(const std::string& raw,const Choice& item);
    unsigned features() const;
    bool verify() const;
};
}
