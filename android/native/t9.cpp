// SPDX-License-Identifier: GPL-3.0-or-later
#include "t9.hpp"
#include "../../core/blob.hpp"
#include "../../core/decoder.hpp"
#include "../../neural/speller.hpp"
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <stdexcept>
#include <string_view>
#include <unordered_set>
#include <utility>

namespace mobile {
namespace {
using namespace std;
using Id = uint16_t;
using Key = uint64_t;
constexpr char Keys[] = "22233344455566677778889999";
constexpr size_t Width = 13, RowBits = 21;
constexpr Key Mask = (Key{1} << RowBits) - 1;
constexpr auto Powers = [] {
    array<Key, Width + 1> p{1};
    for (size_t i = 1; i <= Width; ++i) p[i] = p[i-1] * 9;
    return p;
}();

// A zero base-9 digit terminates the spelling, leaving 1..8 for keys 2..9.
// 13 digits plus a 21-bit row number fit in 64 bits. Longer keys are
// checked against the actual syllables after the binary search.
Key key(string_view digits) {
    Key k = 0;
    size_t n = min(Width, digits.size());
    for (size_t i = 0; i < n; ++i) k = k * 9 + (digits[i] - '1');
    return (k * Powers[Width-n]) << RowBits;
}
struct Sound { string py, digits; };
struct Word {
    uint32_t offset;
    uint16_t score;
    uint8_t count, length;
};
static_assert(sizeof(Word) == 8);
void check(bool ok) {
    if (!ok) throw runtime_error("Invalid T9 dictionary");
}
struct Input {
    string digits;
    array<bool, 97> cut{};
    array<int, 97> used{};
    explicit Input(const string& raw) {
        int n = 0;
        for (char c : raw) {
            if (c == '1') cut[digits.size()] = true;
            else digits += c;
            used[digits.size()] = ++n;
        }
    }
};

struct Path {
    array<Id, 32> syllables{};
    int size = 0;
    float score = 0;
    int swaps = 0;
};
struct Beam {
    static constexpr size_t Capacity = 6;
    vector<Path> paths;
    void offer(const Path& path) {
        if (paths.size() == Capacity && path.score <= paths.back().score) return;
        for (auto it = paths.begin(); it != paths.end(); ++it) {
            if (path.syllables != it->syllables) continue;
            if (it->score >= path.score) return;
            paths.erase(it);
            break;
        }
        auto pos = upper_bound(paths.begin(), paths.end(), path.score,
            [](float score, const Path& p) { return score > p.score; });
        paths.insert(pos, path);
        if (paths.size() > Capacity) paths.pop_back();
    }
};
struct Hit {
    uint32_t row;
    int used;
    float score;
};
}

struct T9::Impl {
    devil::Decoder decoder;
    devil::Blob dict;
    vector<Sound> sounds{1};
    vector<Id> groups{0};
    const Id *chars = nullptr, *pool = nullptr;
    unique_ptr<channel::Speller> lm;
    vector<Word> words;
    vector<Key> full, brief, prefix;

    explicit Impl(const string& folder) : decoder(folder) {
        if (!decoder.verify()) throw runtime_error("Missing language resources");
        auto root = filesystem::u8path(folder);
        dict.open(root/"dictionary.bin");
        lm = make_unique<channel::Speller>((root/"spelling.bin").u8string().c_str(), dict.data + 8);
        index();
    }

    // Read the same DEVILPY1 token pool used by core/decoder.cpp. Its pool
    // offsets are assigned in descending frequency order by core/lexbuild.py.
    // Only the mapping from numeric keys to these rows is specific to Android.
    void index() {
        const auto* data = dict.data;
        uint32_t f[5];
        memcpy(f, data+40, sizeof(f));
        auto [n, tokens, buckets, rows, total] = f;
        check(!memcmp(data, "DEVILPY1", 8) && n + 1 == unsigned(lm->n) && n <= 511 &&
              tokens <= 16384 && buckets == 262144 && total <= Mask && rows <= Mask &&
              dict.size == 60 + n * 12 + ((tokens+1)/2)*4 + (buckets+1)*4 + rows*8 + total*2);
        auto p = data+60;
        for (Id i = 1; i <= n; ++i, p += 12) {
            check(p[0] && !p[7]);
            Sound s{reinterpret_cast<const char*>(p), {}};
            for (char c : s.py) {
                check(c >= 'a' && c <= 'z');
                s.digits += Keys[c-'a'];
            }
            sounds.push_back(move(s));
            Id size;
            memcpy(&size, p+8, 2);
            check(size > 0 && groups.size() + size <= tokens);
            groups.insert(groups.end(), size, i);
        }
        check(groups.size() == tokens);
        chars = reinterpret_cast<const Id*>(p);
        auto table = p + ((tokens+1)/2)*4 + (buckets+1)*4;
        pool = reinterpret_cast<const Id*>(table + rows*8);
        // Full and abbreviated spellings in dictionary.bin may reference
        // the same word. Emit each token sequence exactly once.
        vector<uint16_t> positions(total);
        for (uint32_t i = 0; i < rows; ++i) {
            Word w;
            memcpy(&w, table + i*8, 8);
            check(w.count && w.count <= 8 && w.offset < total && w.count <= total-w.offset && w.score < 8192);
            positions[w.offset] = uint16_t((w.score << 3) | (w.count-1));
        }
        words.reserve(rows/2 + tokens);
        full.reserve(words.capacity());
        char code[56], initials[8];
        for (uint32_t off = 0; off < total;) {
            uint16_t rec = positions[off];
            Word w{off, uint16_t(rec >> 3), uint8_t((rec & 7)+1), 0};
            check(w.score && off + w.count <= total);
            for (int j = 0; j < w.count; ++j) {
                Id token = pool[off+j];
                check(token && token < tokens);
                const auto& d = sounds[groups[token]].digits;
                initials[j] = d[0];
                memcpy(code+w.length, d.data(), d.size());
                w.length += static_cast<uint8_t>(d.size());
            }
            auto rank = words.size();
            words.push_back(w);
            auto digits = string_view(code, w.length);
            full.push_back(key(digits) | rank);
            if (w.count > 1 && w.score >= 1250)
                brief.push_back(key({initials, w.count}) | rank);
            if (w.count == 1 || w.score >= 1650)
                for (int len = w.count > 1 ? 2 : 1; len <= 5 && len < w.length; ++len)
                    prefix.push_back(key(digits.substr(0, len)) | rank);
            off += w.count;
        }
        for (auto* index : {&full, &brief, &prefix}) sort(index->begin(), index->end());
    }

    Id sound(const Word& w, int i) const { return groups[pool[w.offset+i]]; }
    bool completeLock(const string& lock) const {
        return lock.size() > 1 && any_of(sounds.begin()+1, sounds.end(),
            [&](const Sound& s){ return s.py == lock; });
    }
    bool matches(const Word& w, const Input& in, size_t pos, size_t end,
                 const string& lock, bool exactLock, bool abbreviated) const {
        if (!pos && !lock.empty()) {
            const auto& py = sounds[sound(w, 0)].py;
            if (exactLock ? py != lock : py.compare(0, lock.size(), lock) != 0) return false;
        }
        for (int i = 0; i < w.count && pos < end; ++i) {
            const auto& d = sounds[sound(w, i)].digits;
            size_t n = abbreviated ? 1 : d.size();
            for (size_t j = 0; j < n && pos < end; ++j, ++pos)
                if (d[j] != in.digits[pos] || (j && in.cut[pos])) return false;
        }
        return pos == end;
    }

    vector<string> readings(string_view head) const {
        vector<string> result;
        for (const auto& s : sounds) {
            if (s.digits.empty() || s.digits[0] != head[0]) continue;
            result.push_back(s.py.substr(0, 1));
            size_t n = min(s.digits.size(), head.size());
            if (head.substr(0,n) == string_view(s.digits).substr(0,n))
                result.push_back(s.py.substr(0,n));
        }
        sort(result.begin(), result.end(), [](const string& a, const string& b) {
            return a.size() == b.size() ? a < b : a.size() > b.size();
        });
        result.erase(unique(result.begin(), result.end()), result.end());
        return result;
    }

    // Segment digits into actual vocabulary pronunciations, keeping a small
    // beam of distinct readings at each offset. The desktop spelling model
    // supplies cross-word trigram probabilities even for a novel sentence.
    void advance(Beam& out, const Beam& from, const Word& w, int extra, bool swapped = false) const {
        float strength = (float(w.score) - (w.count == 1 ? 2200 : 1950)) / 190.f;
        float prior = min(strength, w.score >= 4200 ? 3.5f : 1.3f) - 2.4f;
        if (extra) prior -= 4.4f + 0.6f * extra;
        for (auto prev : from.paths) {
            if (prev.size + w.count > 32) continue;
            if (swapped && ++prev.swaps > 2) continue;
            prev.score += prior - (swapped ? 5.f : 0.f);
            for (int j = 0; j < w.count; ++j) {
                int n = prev.size;
                Id syllable = sound(w, j);
                prev.score += .7f * lm->logp(n < 2 ? 0 : prev.syllables[n-2],
                                             n < 1 ? 0 : prev.syllables[n-1], syllable);
                prev.syllables[prev.size++] = syllable;
            }
            out.offer(prev);
        }
    }

    Result query(const string& raw, const string& lock, const wstring& context, int limit) {
        Result result;
        if (raw.empty() || raw.size() > 96 || raw[0]=='1' || raw.find("11") != string::npos ||
            raw.find_first_not_of("123456789") != string::npos || limit <= 0) return result;
        limit = min(limit, 500);
        result.readings = readings(string_view(raw).substr(0, raw.find('1')));
        auto& readings = result.readings;
        if (!lock.empty() && find(readings.begin(), readings.end(), lock) == readings.end()) {
            // The user may have chosen an unfinished first sound (e.g. zh)
            // on the previous keystroke. Keep it active as they continue.
            if (lock.size() > 7 || lock.size() > raw.size() ||
                none_of(sounds.begin()+1, sounds.end(), [&](const Sound& s) {
                    return !s.py.compare(0, lock.size(), lock) &&
                           !raw.compare(0, lock.size(), s.digits, 0, lock.size());
                })) return result;
            readings.push_back(lock);
        }
        bool exactLock = completeLock(lock);
        Input in(raw);
        const string_view digits = in.digits;
        const size_t n = digits.size();
        vector<Beam> chart(n+1);
        chart[0].paths.emplace_back();
        vector<Hit> hits;
        for (size_t start = 0; start < n; ++start) {
            if (chart[start].paths.empty()) continue;
            auto scan = [&](size_t end, const vector<Key>& index, bool initial, bool partial) {
                auto code = key(digits.substr(start, end-start));
                int found = 0;
                for (auto it = lower_bound(index.begin(), index.end(), code);
                     it != index.end() && (*it & ~Mask) == code; ++it) {
                    auto row = uint32_t(*it & Mask);
                    const auto& w = words[row];
                    if (!initial && !partial && w.length != end-start) continue;
                    if (partial && in.cut[end] && (start || w.count != 1)) continue;
                    if (!matches(w, in, start, end, lock, exactLock, initial)) continue;
                    int extra = partial ? int(w.length) - int(end-start) : 0;
                    if (!start) {
                        float quality = min(float(w.score), 2400.f) + (w.score >= 4200 ? 160 : 0);
                        float bonus = end == n ? 580.f : 18.f*end;
                        if (initial) bonus -= w.score >= 4200 ? 260.f : 650.f;
                        if (partial) bonus -= (end < n ? 1150.f : end == 1 ? 15.f : 390.f) + 48.f*extra;
                        hits.push_back({row, in.used[end], quality+bonus});
                    }
                    if (!initial && found < 24 && (!partial || (end==n && extra<=5 && !in.cut[end])))
                        advance(chart[end], chart[start], w, extra);
                    if (++found >= (start ? 24 : max(limit, 36))) break;
                }
            };
            for (size_t end = start+1; end <= min(n, start+48); ++end) {
                scan(end, full, false, false);
                if (!start && end == n && n >= 2 && n <= 8 && lock.size() <= 1 &&
                    raw.find('1') == string::npos) scan(end, brief, true, false);
                if ((end == n || (!start && end == max<size_t>(1, lock.size()))) &&
                    end-start <= 5) scan(end, prefix, false, true);
            }
        }

        // Repair an otherwise unconvertible suffix without disturbing a
        // valid reading, an explicit boundary or an initial abbreviation.
        // Reuse the original chart up to the edit. Only the sparse repaired
        // states need to be propagated through the remaining input.
        if (n >= 4 && n <= 64 && lock.empty() && raw.size() == n &&
            chart[n].paths.empty() &&
            none_of(hits.begin(), hits.end(), [&](const Hit& h) { return h.used == int(n); })) {
            vector<Beam> repair(n+1);
            for (size_t start = 0; start < n; ++start) {
                if (chart[start].paths.empty() && repair[start].paths.empty()) continue;
                for (size_t end = start+1; end <= min(n, start+Width); ++end) {
                    auto tryWord = [&](bool swapped) {
                        auto code = key(digits.substr(start, end-start));
                        auto it = lower_bound(full.begin(), full.end(), code);
                        for (int k=0; k<8 && it != full.end() && (*it & ~Mask) == code; ++it, ++k) {
                            const auto& word = words[*it & Mask];
                            if (word.length != end-start) continue;
                            if (swapped) advance(repair[end], chart[start], word, 0, true);
                            advance(repair[end], repair[start], word, 0, swapped);
                        }
                    };
                    if (!repair[start].paths.empty()) tryWord(false);
                    for (size_t k = start+1; k < end; ++k) {
                        if (digits[k-1] == digits[k]) continue;
                        swap(in.digits[k-1], in.digits[k]);
                        tryWord(true);
                        swap(in.digits[k-1], in.digits[k]);
                    }
                }
            }
            if (!repair[n].paths.empty() &&
                repair[n].paths.front().score > -2.f*float(n) - 6.f)
                chart[n] = move(repair[n]);
        }

        stable_sort(hits.begin(), hits.end(), [](const Hit& a, const Hit& b) { return a.score > b.score; });
        unordered_set<wstring> seen;
        auto add = [&](wstring text, string py, int used) {
            if (int(result.choices.size()) < limit && used > 0 && !text.empty() &&
                seen.insert(text).second)
                result.choices.push_back({move(text), move(py), used});
        };
        size_t matched = n;
        while (matched && chart[matched].paths.empty()) --matched;
        if (matched) {
            auto& paths = chart[matched].paths;
            // Probability of ending a phrase matters for ambiguous final
            // syllables such as ma/na and le/ke on the same numeric keys.
            for (auto& path : paths) {
                int k = path.size;
                path.score += .85f * lm->logp(k < 2 ? 0 : path.syllables[k-2], path.syllables[k-1], 0);
            }
            stable_sort(paths.begin(), paths.end(),
                [](const Path& a, const Path& b) { return a.score > b.score; });
            vector<Item> prefixes;
            for (size_t i = 0; i < paths.size() && i < 3; ++i) {
                const auto& path = paths[i];
                string code, py;
                size_t pos = 0;
                vector<pair<size_t, size_t>> boundaries;
                for (int j = 0; j < path.size; ++j) {
                    const auto& s = sounds[path.syllables[j]].py;
                    if (j) {
                        py += ' ';
                        if ((pos < matched && in.cut[pos]) || (j == 1 && exactLock))
                            code += '\'';
                    }
                    py += s;
                    code += s;
                    pos += s.size();
                    boundaries.emplace_back(code.size(), py.size());
                }
                if (!i) decoder.beginComposition();
                devil::Options options;
                options.parallel = false;
                // Only run the expensive neural passes for the best reading.
                options.enhanced = !i;
                options.correction = !i && !path.swaps && pos == matched && lock.empty() && matched == n;
                auto page = decoder.query(code, context, options);
                size_t count = 0;
                for (const auto& c : page.choices) {
                    if (c.segment || c.text.empty() || c.text[0] < 128) continue;
                    if (c.used == code.size()) {
                        if (c.text.size() != size_t(path.size) && c.hint.empty()) continue;
                        if (count++ < (i ? 1u : 2u)) {
                            string display = c.hint.empty() ? py : string(c.hint.begin(), c.hint.end());
                            add(c.text, move(display), in.used[matched]);
                        }
                    } else if (!i && !path.swaps && c.text.size() < boundaries.size() && prefixes.size() < 2) {
                        auto [consumed, letters] = boundaries[c.text.size()-1];
                        auto digitsUsed = letters - (c.text.size()-1);
                        if (digitsUsed < matched && (c.used == consumed ||
                            (c.used == consumed + 1 && code[consumed] == '\'')))
                            prefixes.push_back({c.text, py.substr(0, letters), in.used[digitsUsed]});
                    }
                }
            }
            for (const auto& w : prefixes) add(w.text, w.pinyin, w.used);
        }
        for (const auto& hit : hits) {
            if (int(result.choices.size()) >= limit) break;
            const auto& w = words[hit.row];
            wstring text;
            string py;
            for (int i = 0; i < w.count; ++i) {
                text += wchar_t(chars[pool[w.offset+i]]);
                if (i) py += ' ';
                py += sounds[sound(w, i)].py;
            }
            add(move(text), move(py), hit.used);
        }
        if (!result.choices.empty()) {
            const auto& py = result.choices.front().pinyin;
            auto first = py.substr(0, py.find(' '));
            auto it = find(readings.begin(), readings.end(), first);
            if (it != readings.end()) rotate(readings.begin(), it, it+1);
        }
        return result;
    }
};

T9::T9(const std::string& folder) : impl(std::make_unique<Impl>(folder)) {}
T9::~T9() = default;
Result T9::query(const std::string& raw, const std::string& lock,
                 const std::wstring& context, int limit) {
    return impl->query(raw, lock, context, limit);
}
void T9::reset() { impl->decoder.reset(); }
}
