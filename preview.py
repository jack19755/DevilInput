#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Standalone offline preview. Never registers a keyboard or touches IBus."""
import argparse
from contextlib import closing
import math
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from lexicon import Decoder, Dictionary

SIZE = 5
PUNCTUATION = {'.': '。', ',': '，', '?': '？', '!': '！', ';': '；', ':': '：'}


class Trial:
    """Committed output is for display only. Only recent choices feed the model."""
    def __init__(self, decoder, clock=time.monotonic):
        self.decoder = decoder
        self.clock = clock
        self.clear()

    def _reset(self):
        self.raw = ''
        self.parts = []
        self.start = 0
        self.undo = False
        self.decoder.clear()

    def _forget(self):
        self.recent = ''
        self.breaks = ()
        self.edit = None
        self.deadline = 0

    def blur(self):
        self._reset()
        self._forget()

    def clear(self):
        self.output = ''
        self.blur()

    def expire(self):
        if not self.deadline or self.clock() < self.deadline:
            return False
        self._forget()
        if self.raw:
            self._refresh()
        return True

    def prefix(self):
        return ''.join(word for word, _ in self.parts)

    def _refresh(self):
        self.start = 0
        fixed = self.prefix()[-32:]
        i = max(0, len(self.recent) + len(fixed) - 32)
        earlier = []
        for end in self.breaks:
            if end > i:
                earlier.append(self.recent[i:end])
                i = end
        self.decoder.refresh(self.raw, self.recent[i:] + fixed,
                             earlier=tuple(earlier), edit_hint=self.edit)

    def page(self):
        self.decoder.ensure(self.start + SIZE + 1)
        return [(word, self.decoder.corrections.get(word, ''))
                for word, _ in self.decoder.items[self.start:self.start + SIZE]]

    def next_page(self):
        self.decoder.ensure(self.start + SIZE + 1)
        return len(self.decoder.items) > self.start + SIZE

    def _commit(self, text, stop='', edit=None, chinese=False):
        self.output += text + stop
        self._reset()
        if text:
            if not chinese or any(not '一' <= c <= '鿿' for c in text):
                self._forget()
                return
            trim = max(0, len(self.recent) + len(text) - 32)
            self.recent = (self.recent + text)[-32:]
            self.breaks = tuple(i - trim for i in self.breaks if i > trim)
            self.deadline = self.clock() + 20
            self.edit = edit
        if stop:
            if self.recent and self.breaks[-1:] != (len(self.recent),):
                self.breaks += (len(self.recent),)
            self.edit = None

    def _choose(self, number, stop=''):
        while self.raw:
            index = self.start + number - 1
            self.decoder.ensure(index + 1)
            word, used = self.decoder.select(index)
            if not used:
                if not self.decoder.items:
                    self._commit(self.prefix() + self.raw, stop)
                return
            if used == len(self.raw):
                self._commit(self.prefix() + word, stop, self.decoder.edit(index), True)
                return
            self.parts.append((word, self.raw[:used]))
            self.raw = self.raw[used:]
            self.undo = True
            self._refresh()
            if not stop:
                return
            number = 1

    def key(self, key):
        if self.expire() and key in (' ', '1', '2', '3', '4', '5'):
            return  # A visible stale selection must not commit a new candidate.
        if key == 'clear':
            self.clear()
        elif key == 'Escape':
            self.blur()
        elif key == 'BackSpace':
            if self.parts and (self.undo or len(self.raw) == 1):
                self.raw = self.parts.pop()[1] + self.raw
                self.undo = bool(self.parts)
                self._refresh()
            elif self.raw:
                self.raw = self.raw[:-1]
                self._refresh()
            else:
                self.output = self.output[:-1]
                self._forget()
        elif key in ('Page_Up', '-'):
            self.start = max(0, self.start - SIZE)
        elif key in ('Page_Down', '='):
            if self.next_page():
                self.start += SIZE
        elif key == 'Return':
            self._commit(self.prefix() + self.raw if self.raw else '\n')
        elif key in PUNCTUATION:
            if self.raw:
                self._choose(1, PUNCTUATION[key])
            else:
                self._commit('', PUNCTUATION[key])
        elif key in (' ', '1', '2', '3', '4', '5'):
            if not self.raw or not self.decoder.items or (
                    not self.decoder.total and self.decoder.items[0][0] == self.raw):
                self._commit(self.prefix() + self.raw + key)
            else:
                self._choose(1 if key == ' ' else int(key))
        elif key in ('0', '6', '7', '8', '9'):
            self._commit(self.prefix() + self.raw + key)
        elif len(key) == 1 and ('a' <= key <= 'z' or (
                key == "'" and self.raw and not self.raw.endswith("'"))):
            if len(self.raw) + sum(len(raw) for _,raw in self.parts) >= 96:
                self._commit(self.prefix() + self.raw + key)
                return
            self.raw += key
            self.undo = False
            self._refresh()


def console(trial):
    if sys.stdin.isatty():
        print("每行输入一串拼音，按回车查看前五候选。各行独立，按 Ctrl+D 退出。")
    for line in sys.stdin:
        raw = line.strip().lower()
        if not raw:
            continue
        if not 1 <= len(raw) <= 96 or any(not ('a' <= c <= 'z' or c == "'") for c in raw):
            print("请输入不超过 96 键的拼音，可用单引号分音。", file=sys.stderr)
            continue
        trial.raw = raw
        trial._refresh()
        words = [f"{i} {word}" + (f"〔纠错 {hint}〕" if hint else "")
                 for i,(word,hint) in enumerate(trial.page(), 1)]
        trial.clear()
        print('    '.join(words) or '无候选', flush=True)


def window(trial):
    os.environ['GSETTINGS_BACKEND'] = 'memory'
    os.environ['GTK_IM_MODULE'] = 'gtk-im-context-simple'
    try:
        import gi
        gi.require_version('Gtk', '3.0')
        from gi.repository import Gtk, Gdk, GLib, Pango
    except (ImportError, ValueError):
        return False
    if not Gtk.init_check(None)[0]:
        return False

    win = Gtk.Window(title='混世魔王 · 离线试打')
    win.set_default_size(720, 550)
    if (ROOT/'mo.svg').is_file():
        try:
            win.set_icon_from_file(str(ROOT/'mo.svg'))
        except GLib.Error:
            pass
    bar = Gtk.HeaderBar(title='混世魔王', subtitle='离线试打  ·  仅在此窗口生效',
                        show_close_button=True)
    win.set_titlebar(bar)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=18)
    win.add(box)
    scroll = Gtk.ScrolledWindow()
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroll.set_min_content_height(92)
    output = Gtk.Label(xalign=0, yalign=0, wrap=True, margin=8)
    output.set_line_wrap_mode(Pango.WrapMode.CHAR)
    scroll.add(output)
    box.pack_start(scroll, True, True, 0)

    def bottom(*_):
        adj = scroll.get_vadjustment()
        adj.set_value(max(0, adj.get_upper()-adj.get_page_size()))
    output.connect('size-allocate', bottom)
    box.pack_start(Gtk.Separator(), False, False, 0)
    preedit = Gtk.Label(xalign=0, wrap=True)
    preedit.set_line_wrap_mode(Pango.WrapMode.CHAR)
    box.pack_start(preedit, False, False, 0)

    def button(text, key):
        b = Gtk.Button(label=text, can_focus=False)
        b.connect('clicked', lambda *_: press(key))
        return b
    bar.pack_end(button('清空', 'clear'))
    slots = []
    for i in range(1,SIZE+1):
        b = button('', str(i))
        b.get_child().set_xalign(0)
        b.get_child().set_ellipsize(Pango.EllipsizeMode.END)
        if i == 1:
            b.get_style_context().add_class('suggested-action')
        slots.append(b)
        box.pack_start(b, False, False, 0)
    nav = Gtk.Box(spacing=8)
    prev, following = button('上一页', '-'), button('下一页', '=')
    page = Gtk.Label()
    for widget in (prev,page,following):
        nav.pack_start(widget, False, False, 0)
    box.pack_start(nav, False, False, 0)
    help_text = Gtk.Label(label='空格选首项   1–5 选词   − / = 翻页   退格删除   回车提交拼音   Esc 取消',
                          xalign=0, wrap=True)
    help_text.get_style_context().add_class('dim-label')
    box.pack_start(help_text, False, False, 0)

    timer = 0
    def on_timeout():
        nonlocal timer
        timer = 0
        trial.expire()
        paint()
        return False

    def paint():
        nonlocal timer
        if timer:
            GLib.source_remove(timer)
            timer = 0
        if trial.deadline:
            ms = max(1, math.ceil((trial.deadline - trial.clock()) * 1000))
            timer = GLib.timeout_add(ms, on_timeout)
        output.set_text(trial.output or '在此直接键入拼音，例如 nihao 或 zhengliyixia。请勿输入敏感信息。')
        preedit.set_text(trial.prefix() + trial.decoder.spelling() if trial.raw else '等待输入拼音')
        rows = trial.page()
        for i,b in enumerate(slots):
            b.set_sensitive(i < len(rows))
            if i < len(rows):
                text,hint = rows[i]
                label = f'{i+1}     {text}' + (f'     纠错  {hint}' if hint else '')
                b.set_tooltip_text(label)
            else:
                label = str(i+1)
                b.set_tooltip_text(None)
            b.set_label(label)
        prev.set_sensitive(bool(trial.start))
        following.set_sensitive(trial.next_page())
        page.set_text(f'第 {1+trial.start//SIZE} 页' if rows else '暂无候选')

    def press(key):
        trial.key(key)
        paint()

    def event(_, ev):
        if ev.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK |
                       Gdk.ModifierType.SUPER_MASK):
            return False
        key = Gdk.keyval_name(ev.keyval)
        if key in ('Return','KP_Enter','BackSpace','Escape','Page_Up','Page_Down'):
            press('Return' if key == 'KP_Enter' else key)
        else:
            char = chr(Gdk.keyval_to_unicode(ev.keyval)).lower()
            if not char.isascii() or not char.isprintable():
                return False
            press(char)
        return True

    def leave(*_):
        trial.blur()
        paint()
        return False

    win.connect('key-press-event', event)
    win.connect('focus-out-event', leave)
    win.connect('destroy', lambda *_: Gtk.main_quit())
    paint()
    win.show_all()
    try:
        Gtk.main()
    finally:
        if timer:
            GLib.source_remove(timer)
        trial.clear()
    return True


def check(trial):
    for raw,expected in [('haode','好的'), ('zhengliyixia','整理一下'),
                         ('nimingtainyoukognma','你明天有空吗')]:
        trial.clear()
        for key in raw + ' ':
            trial.key(key)
        if trial.output != expected:
            raise RuntimeError(f'试打自检失败 {raw}')
    trial.clear()
    print('混世魔王 2.2.0 离线试打自检通过。没有更改系统输入源。')


def main():
    parser = argparse.ArgumentParser(description='免安装离线试打，不注册系统输入法。')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--check', action='store_true', help='无图形界面离线自检')
    modes.add_argument('--text', action='store_true', help='逐行试打，每行显示前五候选，不跨行联想')
    args = parser.parse_args()
    with closing(Dictionary(backend='core')) as model, closing(Decoder(model)) as decoder:
        if model.core.features != 31 or not model.phrases or not model.core.priors:
            raise ValueError('词库或神经模型缺失，请完整解压试打包。')
        trial = Trial(decoder)
        if args.check:
            check(trial)
        elif args.text or not window(trial):
            console(trial)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (ValueError, RuntimeError, OSError, AttributeError) as exc:
        sys.exit(f'混世魔王无法试打。{exc}')
