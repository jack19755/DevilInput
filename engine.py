#!/usr/bin/python3
"""混世魔王 — GNOME/IBus frontend for the offline desktop decoder."""
import signal
import sys

import gi
gi.require_version('IBus', '1.0')
from gi.repository import GLib, IBus

from lexicon import Dictionary, Decoder
from spelling import edit_kind

NAME = 'hunshimowang'
BUS_NAME = 'org.freedesktop.IBus.HunshiMowang'
SIZE = 5
# Limit one native decode, never discard the rest of the user's composition.
DECODE_WINDOW = 96
CONTEXT_CHARS = 32
CONTEXT_MS = 20_000
text = IBus.Text.new_from_string
M = IBus.ModifierType
SHORTCUT = (M.CONTROL_MASK | M.MOD1_MASK | M.MOD4_MASK | M.MOD5_MASK |
            M.SUPER_MASK | M.HYPER_MASK | M.META_MASK)
PUNCT = dict(zip(',.?!;:()[]<>', '，。？！；：（）【】《》'))
PUNCT.update({'\\': '、', '^': '……', '_': '——', '~': '～', '$': '￥'})
QUOTES = {'"': '“”', "'": '‘’'}
# Separate clauses without storing punctuation or joining words across it.
SEPARATORS = frozenset((*PUNCT.values(), *'“”‘’', *',.?!;:'))
ENTER = (IBus.KEY_Return, IBus.KEY_KP_Enter)
SHIFT = (IBus.KEY_Shift_L, IBus.KEY_Shift_R)


class Magic(IBus.Engine):
    __gtype_name__ = 'HunshiMowangEngine'
    model = None

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.decoder = Decoder(Magic.model)
        self.chinese = True
        self.punct = True
        self.private = False
        self.use_context = True
        self.use_neural = True
        self.use_correction = True
        self.use_robust = True
        self.use_refine = True
        self.use_disambiguation = True
        self.last_edit = None
        self.left = ''
        self.breaks = ()
        self.expiry = 0
        self.expires_at = 0
        self.pending_shift = None
        self.quote_state = set()
        self.decimal = False
        self.raw = ''
        self.fixed = []
        self.undo_selection = False
        self.caret = self.pos = 0

    @property
    def prefix(self):
        return self.decoder.display(self.source_prefix)

    @property
    def source_prefix(self):
        return ''.join(word for word, _ in self.fixed)

    def _properties(self):
        direct = self.private or not self.chinese
        can_repair = (self.use_context and self.use_neural and self.use_correction
                      and self.model.neural and self.model.speller and self.model.robust)
        can_refine = bool(self.use_context and self.use_neural and self.model.neural
                          and self.model.phrases)
        can_disambiguate = can_refine and self.use_refine and bool(self.model.disambiguator)
        props = IBus.PropList()
        descriptions = [
            ('InputMode', '英' if direct else '魔', '中文输入', not direct, 'Shift'),
            ('Punctuation', '。' if self.punct else '.', '中文标点', self.punct, 'Ctrl + .'),
            ('Traditional', '繁' if self.decoder.traditional else '简', '繁体输出',
             self.decoder.traditional, 'Ctrl + Shift + F'),
            ('Context', '联', '上下文排序', self.use_context,
             '仅参考本输入框中由本输入法提交的最近 32 个汉字，20 秒后清空'),
            ('Neural', '句', '神经网络整句优化',
             self.use_neural and self.use_context and bool(self.model.neural),
             '在本机为全拼补充候选，关闭后使用原统计模型'),
            ('Refine', '词', '全拼首选优化', self.use_refine and can_refine,
             '为全拼短句、同音词和术语调整首选。关闭可比较 1.4 的排序'),
            ('Disambiguate', '辨', '整句同音消歧',
             self.use_disambiguation and can_disambiguate,
             '结合当前整句和刚完成的短句判断同音词，关闭时保留原来的话题规则'),
            ('Correction', '纠', '拼音容错', self.use_correction and bool(self.model.speller),
             '修正单处错拼，关闭后也会停用多处纠错。回车提交原文'),
            ('Robust', '混', '多处纠错与混合简拼', self.use_robust and bool(can_repair),
             '本机神经网络处理多处错拼和混合简拼。需同时开启上下文、神经网络和拼音容错')
        ]
        for name, symbol, label, checked, shortcut in descriptions:
            enabled = not self.private and (name != 'Neural' or
                                             (self.use_context and bool(self.model.neural)))
            if name == 'Correction':
                enabled = enabled and bool(self.model.speller)
            if name == 'Refine':
                enabled = enabled and can_refine
            if name == 'Disambiguate':
                enabled = enabled and can_disambiguate
            if name == 'Robust':
                enabled = enabled and bool(can_repair)
            prop = IBus.Property.new(name, IBus.PropType.TOGGLE, text(label), None,
                                     text(shortcut), enabled, True,
                                     IBus.PropState.CHECKED if checked else IBus.PropState.UNCHECKED, None)
            prop.set_symbol(text(symbol))
            props.append(prop)
        self.register_properties(props)

    def do_focus_in(self):
        self._cancel()
        self._properties()

    def do_enable(self):
        self._properties()

    def do_focus_out(self):
        self._cancel()

    def do_disable(self):
        self._cancel()

    def do_reset(self):
        self._cancel()

    def do_destroy(self):
        self._forget()
        if getattr(self, 'decoder', None):
            self.decoder.close()
        IBus.Engine.do_destroy(self)

    def do_set_content_type(self, purpose, hints):
        private = bool(hints & IBus.InputHints.PRIVATE) or purpose in (
            IBus.InputPurpose.PASSWORD, IBus.InputPurpose.PIN)
        if self.private != private:
            self.private = private
            self._cancel()
            self._properties()

    def do_property_activate(self, name, _state):
        if self.private:
            return
        if name == 'InputMode':
            self._cancel()
            self.chinese = not self.chinese
        elif name == 'Traditional':
            self.decoder.toggle_traditional()
            if self.raw:
                self._refresh()
        elif name == 'Context':
            self.use_context = not self.use_context
            self._forget()
            if self.raw:
                self._refresh()
        elif name == 'Neural' and self.use_context and self.model.neural:
            self.use_neural = not self.use_neural
            if self.raw:
                self._refresh()
        elif (name == 'Refine' and self.use_context and self.use_neural
              and self.model.neural and self.model.phrases):
            self.use_refine = not self.use_refine
            if self.raw:
                self._refresh()
        elif (name == 'Disambiguate' and self.use_context and self.use_neural
              and self.use_refine and self.model.disambiguator and self.model.phrases):
            self.use_disambiguation = not self.use_disambiguation
            if self.raw:
                self._refresh()
        elif name == 'Correction' and self.model.speller:
            self.use_correction = not self.use_correction
            self.last_edit = None
            if self.raw:
                self._refresh()
        elif (name == 'Robust' and self.use_neural and self.use_context and self.use_correction
              and self.model.neural and self.model.speller and self.model.robust):
            self.use_robust = not self.use_robust
            if self.raw:
                self._refresh()
        elif name == 'Punctuation':
            self.punct = not self.punct
            self.quote_state.clear()
        self._properties()

    def _clear(self):
        self.raw = ''
        self.fixed.clear()
        self.undo_selection = False
        self.caret = self.pos = 0
        self.decoder.clear()
        self.update_preedit_text(text(''), 0, False)
        self.update_auxiliary_text(text(''), False)
        self.hide_lookup_table()

    def _cancel(self):
        self._forget()
        self.pending_shift = None
        self.decimal = False
        self.quote_state.clear()
        self._clear()

    def _forget(self):
        self.left = ''
        self.breaks = ()
        self.last_edit = None
        self.expires_at = 0
        if self.expiry:
            GLib.source_remove(self.expiry)
            self.expiry = 0

    def _expire(self):
        self.expiry = 0
        self._drop_left()
        return GLib.SOURCE_REMOVE

    def _drop_left(self):
        had_left = bool(self.left)
        self._forget()
        if had_left and self.raw:
            self._refresh()

    def _recent(self):
        if self.left and GLib.get_monotonic_time() >= self.expires_at:
            self._forget()
        return self.left

    def _separate(self):
        # A punctuation-only commit does not buy another 20 seconds.
        end = len(self._recent())
        if end and self.breaks[-1:] != (end,):
            self.breaks += (end,)
        self.last_edit = None

    def _commit(self, string, *, hanzi='', edit=None, separate=False):
        # No editor read-back. Accept only confirmed Chinese candidates, never
        # raw keys, pasted text, private fields, punctuation or identifiers.
        prior = self._recent()
        breaks = self.breaks
        self._forget()
        self._clear()
        if string:
            self.commit_text(text(string))
        if (self.use_context and self.chinese and not self.private and hanzi
                and all('一' <= ch <= '鿿' for ch in hanzi)):
            combined = prior + hanzi
            trim = max(0, len(combined) - CONTEXT_CHARS)
            self.left = combined[trim:]
            self.breaks = tuple(end - trim for end in breaks if end > trim)
            self.last_edit = edit
            self.expires_at = GLib.get_monotonic_time() + CONTEXT_MS * 1000
            self.expiry = GLib.timeout_add(CONTEXT_MS, self._expire)
            if separate:
                self._separate()

    def _context(self):
        if not self.use_context:
            return '', ()
        recent = self._recent()
        fixed = self.source_prefix[-CONTEXT_CHARS:]
        start = max(0, len(recent) + len(fixed) - CONTEXT_CHARS)
        earlier = []
        for end in self.breaks:
            if end > start:
                earlier.append(recent[start:end])
                start = end
        return recent[start:] + fixed, tuple(earlier)

    def _refresh(self):
        self.pos = 0
        prefix, earlier = self._context()
        self.decoder.refresh(self.raw[:DECODE_WINDOW], prefix, earlier=earlier,
                             context=self.use_context, neural=self.use_neural,
                             correction=self.use_correction, edit_hint=self.last_edit,
                             robust=self.use_robust, refine=self.use_refine,
                             disambiguate=self.use_disambiguation)
        self._render()

    def _render(self):
        prefix = self.prefix
        if not self.raw and not prefix:
            self._clear()
            return
        # Use the literal buffer for editing so cursor movements map 1:1.
        at_end = self.caret == len(self.raw)
        spelling = self.decoder.spelling() + self.raw[DECODE_WINDOW:] if at_end else self.raw
        display = prefix + spelling
        preedit = text(display)
        preedit.append_attribute(IBus.AttrType.UNDERLINE, IBus.AttrUnderline.SINGLE,
                                 0, len(display))
        self.update_preedit_text_with_mode(preedit, len(display) if at_end else
                                           len(prefix) + self.caret, True,
                                           IBus.PreeditFocusMode.CLEAR)
        self._render_table()

    def _render_table(self):
        hint = ''
        if self.pos < len(self.decoder.items):
            rendered = self.decoder.items[self.pos][0]
            hint = self.decoder.corrections.get(rendered, '')
        self.update_auxiliary_text(text('纠错  ' + hint if hint else ''), bool(hint))
        if not self.decoder.items:
            self.hide_lookup_table()
            return
        # Only send the pages needed for the current cursor and the next page.
        # IBus/GNOME owns the candidate popup and mouse interaction.
        visible = (self.pos // SIZE + 2) * SIZE
        self.decoder.ensure(visible)
        table = IBus.LookupTable.new(SIZE, 0, True, False)
        table.set_orientation(IBus.Orientation.HORIZONTAL)
        for word, _ in self.decoder.items[:visible]:
            table.append_candidate(text(word))
        table.set_cursor_pos(self.pos)
        self.update_lookup_table(table, True)

    def _move(self, delta):
        target = max(0, self.pos + delta)
        self.decoder.ensure(target + 1)
        if target >= len(self.decoder.items):
            last = len(self.decoder.items) - 1
            if last < 0 or last // SIZE == self.pos // SIZE:
                return
            target = last
        self.pos = target
        self._render_table()

    def do_page_up(self):
        self._move(-SIZE)

    def do_page_down(self):
        self._move(SIZE)

    def do_cursor_up(self):
        self._move(-1)

    def do_cursor_down(self):
        self._move(1)

    def do_candidate_clicked(self, index, button, state):
        if button == 1 and index < SIZE and self.raw and not self.private:
            self._pick(self.pos // SIZE * SIZE + index)

    def _pick(self, index, punctuation=''):
        word, used = self.decoder.select(index)
        if not used:
            if not self.decoder.items:
                self._commit(self.prefix + self.raw + punctuation)
            return
        rest = self.raw[used:]
        if not rest:
            source = self.source_prefix + word
            label = self.decoder.display(word)
            # Mixed/compound candidates do not identify a single error type.
            corrected = None if label in self.decoder.multi else self.decoder.corrections.get(label)
            edit = edit_kind(self.raw,corrected.replace(' ','')) if corrected else None
            separate = punctuation in SEPARATORS
            self._commit(self.decoder.display(source) + punctuation,
                         hanzi=source if not punctuation or separate else '',
                         edit=edit, separate=separate)
            return
        self.fixed.append((word, self.raw[:used]))
        self.undo_selection = True
        self.raw = rest
        self.caret = len(rest)
        self._refresh()
        if punctuation:
            # Finish an explicit sequence of partial selections before punctuation.
            self._pick(0, punctuation)

    def _symbol(self, char):
        if not self.punct:
            return char
        if char in QUOTES:
            output = QUOTES[char][int(char in self.quote_state)]
            self.quote_state.symmetric_difference_update({char})
            return output
        return PUNCT.get(char, char)

    def do_process_key_event(self, keyval, keycode, state):
        if self.private:
            return False
        if state & M.RELEASE_MASK:
            if keyval in SHIFT:
                toggle = self.pending_shift == keyval
                self.pending_shift = None
                if toggle:
                    self.do_property_activate('InputMode', 0)
                return toggle
            self.pending_shift = None
            return False
        self.pending_shift = None
        if keyval in SHIFT:
            if not state & (SHORTCUT | M.SHIFT_MASK):
                self.pending_shift = keyval
            return False

        if not self.chinese:
            return False
        if keyval == IBus.KEY_Caps_Lock or state & M.LOCK_MASK:
            if self.raw or self.decimal or self.quote_state or self.left:
                self._cancel()
            return False
        char = chr(keyval) if 32 <= keyval < 127 else ''
        if IBus.KEY_KP_0 <= keyval <= IBus.KEY_KP_9:
            char = str(keyval - IBus.KEY_KP_0)
        if state & SHORTCUT:
            if state & SHORTCUT == M.CONTROL_MASK:
                if char == '.' and not state & M.SHIFT_MASK:
                    self.do_property_activate('Punctuation', 0)
                    return True
                if char.lower() == 'f' and state & M.SHIFT_MASK:
                    self.do_property_activate('Traditional', 0)
                    return True
            self._drop_left()
            return False
        after_number, self.decimal = self.decimal, False
        if 'a' <= char <= 'z' or (char == "'" and self.raw and self.caret):
            if char == "'" and self.raw[self.caret - 1] == "'":
                return True
            self.undo_selection = False
            self.raw = self.raw[:self.caret] + char + self.raw[self.caret:]
            self.caret += 1
            self._refresh()
            return True
        if self.raw:
            if keyval == IBus.KEY_Escape:
                self._cancel()
            elif keyval in ENTER:
                self._commit(self.prefix + self.raw)
            elif char and not self.decoder.total and (
                    not self.decoder.items or self.decoder.items[0][0] == self.raw):
                # No Chinese choice. "ipv4", "i=" and "input1" are literal
                # text, even if a standalone English word is on the list.
                self._commit(self.prefix + self.raw + char)
                self.decimal = char.isdigit()
            elif keyval == IBus.KEY_space:
                self._pick(self.pos)
            elif char in ('1','2','3','4','5'):
                self._pick(self.pos // SIZE * SIZE + int(char) - 1)
            elif keyval in (IBus.KEY_minus, IBus.KEY_Page_Up):
                self.do_page_up()
            elif keyval in (IBus.KEY_equal, IBus.KEY_Page_Down):
                self.do_page_down()
            elif keyval in (IBus.KEY_Down, IBus.KEY_Up):
                self._move(1 if keyval == IBus.KEY_Down else -1)
            elif keyval in (IBus.KEY_Left, IBus.KEY_Right, IBus.KEY_Home, IBus.KEY_End):
                self.undo_selection = False
                self.caret = {IBus.KEY_Home: 0, IBus.KEY_End: len(self.raw),
                              IBus.KEY_Left: max(0, self.caret - 1),
                              IBus.KEY_Right: min(len(self.raw), self.caret + 1)}[keyval]
                self._render()
            elif keyval in (IBus.KEY_BackSpace, IBus.KEY_Delete):
                if self.fixed and keyval == IBus.KEY_BackSpace and (
                        self.undo_selection or self.caret == 0):
                    _, part = self.fixed.pop()
                    self.raw = part + self.raw
                    self.caret = len(self.raw)
                    self.undo_selection = bool(self.fixed)
                else:
                    self.undo_selection = False
                    index = self.caret - int(keyval == IBus.KEY_BackSpace)
                    if 0 <= index < len(self.raw):
                        self.raw = self.raw[:index] + self.raw[index+1:]
                        self.caret = min(index, len(self.raw))
                    if not self.raw and self.fixed:
                        _, self.raw = self.fixed.pop()
                        self.caret = len(self.raw)
                self._refresh()
            elif not char:
                if keyval not in (IBus.KEY_Control_L, IBus.KEY_Control_R):
                    self._drop_left()
                return False
            elif char.isupper() or char.isdigit():
                self._commit(self.prefix + self.raw + char)
                self.decimal = char.isdigit()
            else:
                self._pick(self.pos, self._symbol(char))
            return True
        if self.punct and (char in PUNCT or char in QUOTES) and not (char == '.' and after_number):
            self._separate()
            self.commit_text(text(self._symbol(char)))
            return True
        self._forget()
        if char.isdigit():
            self.decimal = True
        return False


def main():
    if sys.argv[1:] != ['--ibus']:
        raise SystemExit('请通过 GNOME 输入源选择「混世魔王」。')
    IBus.init()
    bus = IBus.Bus.new()
    if not bus.is_connected():
        raise SystemExit('IBus is unavailable')
    loop = GLib.MainLoop()
    bus.connect('disconnected', lambda *_: loop.quit())
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, loop.quit)
    Magic.model = Dictionary()
    factory = IBus.Factory.new(bus.get_connection())
    factory.add_engine(NAME, Magic.__gtype__)
    if bus.request_name(BUS_NAME, 0) != 1:
        raise SystemExit('Unable to register IBus service')
    try:
        loop.run()
    finally:
        factory.destroy()
        Magic.model.close()


if __name__ == '__main__':
    main()
