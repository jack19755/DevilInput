// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <windows.h>
#include <cstddef>
#include <functional>
#include <memory>
#include <string>
#include <vector>

namespace devil {
// Construct, use and release on the TSF/UI thread. Positions are screen
// coordinates and UTF-16 offsets. Buttons are page-relative: 0..4, -1, -2.
class Popup {
public:
    Popup() noexcept;
    ~Popup();
    Popup(const Popup&) = delete;
    Popup& operator=(const Popup&) = delete;
    void show(const RECT& anchorScreen, const std::wstring& preedit, size_t caret,
              const std::vector<std::wstring>& page, int selected, int pageIndex, int pageCount,
              const std::wstring& hint, std::function<void(int)> onClick) noexcept;
    void hide() noexcept;
    bool visible() const noexcept;
private:
    struct Window;
    std::unique_ptr<Window> window;
};
} // namespace devil
