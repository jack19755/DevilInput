// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstddef>
#include <memory>
#include <string>
#include <vector>

namespace devil {
struct View {
    bool visible=false;
    std::wstring preedit;
    size_t caret=0;
    std::vector<std::wstring> page;
    int selected=0,pageIndex=0,pageCount=0;
    std::wstring hint;
};
class Engine {
public:
    explicit Engine(const std::wstring& folder);
    ~Engine();
    Engine(const Engine&)=delete;
    Engine& operator=(const Engine&)=delete;
    void reset() noexcept;
    bool expire() noexcept; // true when an active preedit needs repainting
    bool wants(unsigned vk,bool shift,bool ctrl,bool alt,bool win,bool caps,bool keyUp) const noexcept;
    bool key(unsigned vk,bool shift,bool ctrl,bool alt,bool win,bool caps,bool keyUp,std::wstring& commit);
    bool click(int choice,std::wstring& commit);
    const View& view() const noexcept;
    bool chinese() const noexcept;
    void setChinese(bool enabled) noexcept;
private:
    struct State;
    std::unique_ptr<State> state;
};
}
