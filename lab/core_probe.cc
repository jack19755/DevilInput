// SPDX-License-Identifier: GPL-3.0-or-later
// Linux counterpart of the Windows Check.exe CLI. Invoke only on synthetic
// cases: this probe writes the code and up to five choices + offsets to stdout.
#include "../core/decoder.hpp"
#include <algorithm>
#include <codecvt>
#include <iostream>
#include <locale>
#include <stdexcept>

int main(int argc, char** argv) try {
    std::wstring_convert<std::codecvt_utf8<wchar_t>> utf;
    devil::Decoder decoder(L".");
    if (!decoder.verify()) throw std::runtime_error("Discourse model unavailable");
    for (int i=1; i<argc; ++i) {
        const std::string arg(argv[i]);
        const auto pos=arg.find(':');
        const auto prefix=pos==arg.npos ? std::wstring() : utf.from_bytes(arg.substr(0,pos));
        const auto code=pos==arg.npos ? arg : arg.substr(pos+1);
        auto choices=decoder.lookup(code,prefix);
        std::cout << arg << ' ';
        for (size_t j=0; j<std::min<size_t>(choices.size(),5); ++j)
            std::cout << utf.to_bytes(choices[j].text) << '/' << choices[j].used << ' ';
        std::cout << '\n';
    }
    return 0;
} catch (const std::exception& e) {
    std::cerr << "Linux core probe: " << e.what() << '\n';
    return 1;
}
