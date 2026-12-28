"""End-to-end IBus test. Run ./tests/test-ibus.sh, even inside a live desktop."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from xml.sax.saxutils import escape

APP = Path(__file__).resolve().parent.parent
ENGINE = "hunshimowang"


def isolated():
    # Run no program with a reference to either of the desktop's buses.
    template = (APP / "ibus" / "hunshimowang.xml.in").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="hunshi-ibus-", dir="/tmp") as temp:
        root = Path(temp)
        components = root / "components"
        components.mkdir()
        (components / f"{ENGINE}.xml").write_text(
            template.replace("@APPDIR@", escape(str(APP))), encoding="utf-8")
        env = {
            "HOME": temp, "LANG": "C.UTF-8", "PATH": "/usr/bin:/bin",
            "XDG_RUNTIME_DIR": temp, "XDG_DATA_HOME": f"{temp}/data",
            "XDG_CACHE_HOME": f"{temp}/cache", "XDG_CONFIG_HOME": f"{temp}/config",
            "IBUS_COMPONENT_PATH": str(components),
            "IBUS_ADDRESS_FILE": f"{temp}/address",
            "IBUS_ADDRESS": f"unix:path={temp}/private-bus",
            "GSETTINGS_BACKEND": "memory", "GIO_USE_VFS": "local",
        }
        return subprocess.run([
            "/usr/bin/dbus-run-session", "--", sys.executable, "-IB",
            str(Path(__file__).resolve()), "--private-bus", temp,
        ], env=env, cwd=temp).returncode


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def wait_for(predicate, label, timeout=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        poll()
        if predicate():
            return
        time.sleep(0.01)
    raise TimeoutError(label)


def poll():
    context = GLib.MainContext.default()
    while context.pending():
        context.iteration(False)


class Client:
    def __init__(self, bus):
        self.bus = bus
        self.commits = []
        self.preedit = ""
        self.caret = 0
        self.candidates = []
        self.page = 0
        self.aux = ''
        self.visible_updates = 0
        self.ic = bus.create_input_context("isolated-hunshimowang-check")
        self.ic.connect("commit-text", lambda _, text: self.commits.append(text.get_text()))
        self.ic.connect("update-preedit-text", self.on_preedit)
        self.ic.connect("hide-preedit-text", lambda *_: setattr(self, "preedit", ""))
        self.ic.connect("update-lookup-table", self.on_candidates)
        self.ic.connect("update-auxiliary-text", self.on_aux)
        self.ic.connect("hide-auxiliary-text", lambda *_: setattr(self, "aux", ""))
        self.ic.connect("hide-lookup-table", lambda *_: setattr(self, "candidates", []))
        caps = IBus.Capabilite
        self.ic.set_capabilities(caps.PREEDIT_TEXT | caps.LOOKUP_TABLE |
                                 caps.FOCUS | caps.AUXILIARY_TEXT | caps.PROPERTY)
        self.ic.focus_in()
        check(bus.set_global_engine(ENGINE), "IBus could not start the component")
        wait_for(lambda: self.ic.get_engine() and self.ic.get_engine().get_name() == ENGINE,
                 "Engine was not attached to the private context")
        check(bus.name_has_owner("org.freedesktop.IBus.HunshiMowang"),
              "Expected component does not own its private D-Bus name")

    def on_preedit(self, _, text, cursor, visible):
        self.preedit = text.get_text() if visible else ""
        self.caret = cursor
        self.visible_updates += bool(self.preedit)

    def on_aux(self, _, text, visible):
        self.aux = text.get_text() if visible else ''

    def on_candidates(self, _, table, visible):
        size = max(1, table.get_page_size())
        self.page = table.get_cursor_pos() // size
        start = self.page * size
        end = min(start + size, table.get_number_of_candidates())
        self.candidates = [
            table.get_candidate(i).get_text() for i in range(start, end)
        ] if visible else []
        self.visible_updates += bool(self.candidates)

    def key(self, value, state=0):
        key = ord(value) if isinstance(value, str) else value
        keycode = {IBus.KEY_Shift_L: 42, IBus.KEY_Shift_R: 54}.get(key, 0)
        handled = self.ic.process_key_event(key, keycode, state)
        release = state | IBus.ModifierType.RELEASE_MASK
        if key in (IBus.KEY_Shift_L, IBus.KEY_Shift_R):
            release |= IBus.ModifierType.SHIFT_MASK
        self.ic.process_key_event(key, keycode, release)
        poll()
        return handled

    def spell(self, raw):
        for char in raw:
            check(self.key(char), f"Unconsumed key while spelling {raw}")
        wait_for(lambda: self.preedit and self.candidates, f"No candidates after {raw}")

    def commit(self, key, expected):
        count = len(self.commits)
        check(self.key(key), "Selection key was ignored")
        wait_for(lambda: len(self.commits) > count, "No commit signal")
        check(self.commits[count:] == [expected], f"Unexpected commit for {expected}")
        wait_for(self.clear, "Stale preedit or candidate table after commit")

    def clear(self):
        return not self.preedit and not self.candidates

    def editing(self):
        self.spell("nihaoshijieabc")
        for _ in range(3):
            check(self.key(IBus.KEY_BackSpace), "Cannot return to a shorter spelling")
        wait_for(lambda: len(self.candidates)>3 and self.candidates[0]=="你好世界",
                 "Backspacing did not restore the original candidates")
        check(self.candidates[3] == "你好", "Expected a short prefix in slot 4")
        count = len(self.commits)
        check(self.key("4"), "Short prefix not selected")
        wait_for(lambda: self.preedit.startswith("你好") and self.candidates
                 and self.candidates[0] == "世界", "Partial selection lost the remainder")
        check(count == len(self.commits), "Prefix was committed prematurely")
        self.commit(" ", "你好世界")

        self.spell("nihxo")
        check(self.key(IBus.KEY_Left), "Left was ignored")
        wait_for(lambda: self.caret == 4 and self.preedit == "nihxo", "Wrong editing cursor")
        check(self.key(IBus.KEY_BackSpace), "Backspace was ignored")
        wait_for(lambda: self.caret == 3 and self.preedit == "niho", "Wrong deletion")
        check(self.key("a"), "Cannot insert at cursor")
        wait_for(lambda: self.caret == 4 and self.preedit == "nihao", "Wrong insertion")
        check(self.key(IBus.KEY_End), "End was ignored")
        self.commit(" ", "你好")
        self.spell("nihao")
        self.commit(IBus.KEY_Return, "nihao")
        print("PASS  Partial selection, cursor editing and literal return")

    def punctuation(self):
        self.spell("nihao")
        self.commit(",", "你好，")
        self.commit(".", "。")
        self.commit('"', "“")
        self.commit('"', "”")
        count = len(self.commits)
        for key in "3.14":
            check(not self.key(key), "Decimal number was intercepted")
        check(len(self.commits) == count, "Decimal punctuation became a full stop")
        check(self.key(".", IBus.ModifierType.CONTROL_MASK), "Ctrl+. not handled")
        check(not self.key(","), "ASCII punctuation was intercepted")
        check(self.key(".", IBus.ModifierType.CONTROL_MASK), "Ctrl+. not restored")
        self.commit(",", "，")
        print("PASS  Chinese punctuation, ASCII toggle and decimals")

    def shortcuts(self):
        masks = IBus.ModifierType
        # A chord sends one Shift press and a later release, not two Shift taps.
        self.ic.process_key_event(IBus.KEY_Shift_L, 42, 0)
        check(not self.key("A", masks.SHIFT_MASK), "Capital letter was intercepted")
        self.ic.process_key_event(IBus.KEY_Shift_L, 42, masks.SHIFT_MASK | masks.RELEASE_MASK)
        self.spell("zhongguo")
        self.commit(" ", "中国")
        for expected in ["中國", "中国"]:
            self.ic.process_key_event(IBus.KEY_Shift_L, 42, masks.CONTROL_MASK)
            check(self.key("F", masks.CONTROL_MASK | masks.SHIFT_MASK), "Ctrl+Shift+F ignored")
            self.ic.process_key_event(IBus.KEY_Shift_L, 42,
                                      masks.CONTROL_MASK | masks.SHIFT_MASK | masks.RELEASE_MASK)
            self.spell("zhongguo")
            self.commit(" ", expected)
        print("PASS  Shift+A, Ctrl+Shift+F and simplified/traditional output")

    def literal_input(self):
        for raw, final in [("ipv", "4"), ("i", "-"), ("v", "="), ("u", " "),
                           ("input", "1"), ("ipv", ".")]:
            for letter in raw:
                check(self.key(letter), "Literal letter lost")
            self.commit(final, raw + final)
        for raw in ("i" * 103, "nihao" * 20):
            for letter in raw:
                check(self.key(letter), "Long input letter lost")
            self.commit(IBus.KEY_Return, raw)
        self.key(IBus.KEY_Shift_L)
        mask = IBus.ModifierType
        check(not self.key("F", mask.CONTROL_MASK | mask.SHIFT_MASK),
              "English mode took over Ctrl+Shift+F")
        check(not self.key(".", mask.CONTROL_MASK), "English mode took over Ctrl+.")
        self.key(IBus.KEY_Shift_R)
        self.spell("zhongguo")
        self.commit(" ", "中国")
        self.commit(".", "。")
        print("PASS  Verbatim digits, punctuation, 96+ letters and direct-mode shortcuts")

    def switching_mid_phrase(self):
        self.spell("nihao")
        self.key(IBus.KEY_Caps_Lock)
        check(not self.key("A", IBus.ModifierType.LOCK_MASK), "Caps Lock intercepted")
        wait_for(self.clear, "Caps Lock left a stale composition")
        check(not self.key(" "), "Stale Chinese text was committed after Caps Lock")
        check(not self.key(IBus.KEY_KP_3) and not self.key("."), "Numpad decimal changed")
        self.spell("nihaoshijie")
        self.key("4")
        self.key("a")
        self.key(IBus.KEY_BackSpace)
        wait_for(lambda: self.preedit.startswith("你好") and self.candidates
                 and self.candidates[0] == "世界", "Edit after partial selection lost prefix")
        self.commit(" ", "你好世界")
        self.spell("nihaoshijie")
        self.key("4")
        self.key(IBus.KEY_BackSpace)
        wait_for(lambda: self.preedit.startswith("ni") and self.candidates
                 and self.candidates[0] == "你好世界", "Immediate selection undo failed")
        self.key(IBus.KEY_Escape)
        chord = IBus.ModifierType.CONTROL_MASK | IBus.ModifierType.SHIFT_MASK
        for expected in ("中國人", "中国人"):
            self.spell("zhongguoren")
            self.key("3")
            self.key("F", chord)
            self.commit(" ", expected)
        print("PASS  Caps Lock, keypad, incremental editing, selection undo, script switching")

    def contextual(self):
        def start():
            self.ic.reset()
            self.spell("zhongda")
            self.commit(" ", "重大")

        def plain():
            self.spell("shijian")
            check(self.candidates[0] == "时间", "Previous field affected the new ranking")
            self.key(IBus.KEY_Escape)

        self.ic.reset()
        plain()
        start()
        self.spell("shijian")
        self.commit(" ", "事件")
        self.ic.reset()
        self.spell("yonghu")
        self.commit(" ", "用户")
        self.spell("denglu")
        self.commit(" ", "登录")
        start()
        self.ic.focus_out()
        self.ic.focus_in()
        plain()
        start()
        self.ic.focus_out()
        other = Client(self.bus)
        other.spell("shijian")
        other.commit(" ", "时间")
        other.ic.focus_out()
        other.ic.destroy()
        self.ic.focus_in()
        plain()
        for purpose, hints in ((IBus.InputPurpose.PASSWORD, 0),
                               (IBus.InputPurpose.PIN, 0),
                               (IBus.InputPurpose.FREE_FORM, IBus.InputHints.PRIVATE)):
            start()
            self.ic.set_content_type(purpose, hints)
            check(not self.key("s"), "Sensitive key consumed")
            self.ic.set_content_type(IBus.InputPurpose.FREE_FORM, 0)
            plain()
        start()
        self.commit(".", "。")
        plain()
        start()
        self.key(IBus.KEY_Left)
        plain()
        start()
        self.ic.reset()
        plain()
        start()
        self.ic.property_activate("Context", IBus.PropState.UNCHECKED)
        plain()
        start()
        plain()
        self.ic.property_activate("Context", IBus.PropState.CHECKED)
        self.ic.reset()
        self.spell("zhongdashijian")
        self.key("3")
        wait_for(lambda: self.preedit.startswith("重大") and self.candidates
                 and self.candidates[0] == "事件", "No context from partial selection")
        self.commit(" ", "重大事件")
        print("PASS  Context, field boundaries, sensitive fields, punctuation, reset and opt-out")

    def cross_sentence(self):
        def car():
            self.ic.reset()
            self.spell("qiche")
            self.commit(".", "汽车。")

        car()
        self.spell("qingjianchayixiayouxiang")
        self.commit(" ", "请检查一下油箱")
        self.ic.reset()
        self.spell("qiche")
        self.commit(" ", "汽车")
        self.commit(".", "。")
        self.spell("youxiang")
        self.commit(" ", "油箱")
        self.ic.reset()
        self.spell("taifeng")
        self.commit(",", "台风，")
        self.spell("denglu")
        self.commit(" ", "登陆")
        for reset in ("blur", "reset", "cursor", "private", "off"):
            car()
            if reset == "blur":
                self.ic.focus_out()
                self.ic.focus_in()
            elif reset == "reset":
                self.ic.reset()
            elif reset == "cursor":
                self.key(IBus.KEY_Left)
            elif reset == "private":
                self.ic.set_content_type(IBus.InputPurpose.PASSWORD, 0)
                self.ic.set_content_type(IBus.InputPurpose.FREE_FORM, 0)
            else:
                self.ic.property_activate("Context", IBus.PropState.UNCHECKED)
                self.ic.property_activate("Context", IBus.PropState.CHECKED)
            self.spell("youxiang")
            self.commit(" ", "邮箱")
        self.ic.reset()
        print("PASS  Cross-sentence topics, punctuation commits and clearing on field changes")

    def discourse_model(self):
        self.ic.reset()
        self.spell("tingche")
        self.commit(".", "停车。")
        self.spell("jiayou")
        self.commit(".", "加油。")
        self.spell("youhao")
        check(self.candidates[:2]==["油耗","友好"], "Missing cross-sentence prediction")
        self.ic.property_activate("Disambiguate", IBus.PropState.UNCHECKED)
        wait_for(lambda: self.candidates and self.candidates[0]=="友好","Cannot disable neural discourse")
        self.ic.property_activate("Disambiguate", IBus.PropState.CHECKED)
        wait_for(lambda: self.candidates and self.candidates[0]=="油耗","Cannot restore neural discourse")
        self.commit("2","友好")
        self.ic.focus_out()
        self.ic.focus_in()
        self.spell("youhao")
        self.commit(" ","友好")
        self.ic.reset()
        print("PASS  Neural two-clause context, live switch, fallback and focus clearing")

    def language_model(self):
        # Both final six-character histories are identical. The topic is
        # available only through earlier commits within this same field.
        for first, topic, expected in (("dianziyoujian","电子邮件","邮箱"),
                                        ("qiche","汽车","油箱")):
            self.ic.reset()
            self.spell(first)
            self.commit(" ", topic)
            self.spell("qinggaosuwonide")
            self.commit(" ", "请告诉我你的")
            self.spell("youxiang")
            self.commit(" ", expected)
        for raw, phrase in (("yijiansanlian", "一键三连"), ("yunyuansheng","云原生"),
                            ("qingshurunindemima","请输入您的密码")):
            self.ic.reset()
            self.spell(raw)
            self.commit("1", phrase)
        self.ic.reset()
        print("PASS  Long context across commits, web and tech phrases, sentence ranking")

    def neural(self):
        # Real key events, including switching back while the preedit is live.
        self.ic.reset()
        self.spell("nihaimeishuima")
        # The word graph offers a better statistical alternative as well as
        # the old reading. Check the live opt-out matches the second key.
        check(self.candidates[:3] == ["你还没睡吗", "你还没睡马", "你还没水马"],
              "Neural insertion, statistical fallback or original absent")
        fallback=self.candidates[1]
        self.ic.property_activate("Neural", IBus.PropState.UNCHECKED)
        wait_for(lambda: self.candidates and self.candidates[0] == fallback, "Can't disable neural")
        self.ic.property_activate("Neural", IBus.PropState.CHECKED)
        wait_for(lambda: self.candidates and self.candidates[0] == "你还没睡吗", "Can't enable neural")
        self.commit("2", fallback)
        for raw, expected in [("xiabanyiqichifana","下班一起吃饭啊"),
                              ("nimingtianyoukongma","你明天有空吗"),
                              ("womingtianxiangquxi'an","我明天想去西安")]:
            self.ic.reset()
            self.spell(raw)
            self.commit(" ", expected)
        self.ic.reset()
        self.spell("nihaimeishuima")
        self.ic.set_content_type(IBus.InputPurpose.PASSWORD, 0)
        wait_for(self.clear, "A neural sentence survived a field change")
        self.ic.set_content_type(IBus.InputPurpose.FREE_FORM, 0)
        print("PASS  Neural sentence generation, opt-out, original candidate, private transition")

    def correction(self):
        for code,word in [('hao','好'),('de','的'),('haode','好的'),('zhengli','整理'),
                          ('yixia','一下'),("zhengli'yixia",'整理一下')]:
            self.spell(code)
            self.commit(" ",word)
        self.ic.reset()
        self.spell("zhengliyixia")
        self.key(str(1+self.candidates.index("整理")))
        wait_for(lambda: self.preedit.startswith("整理") and self.candidates[:2]==["一下","以下"],
                 "Wrong ranking after explicit selection")
        self.commit(" ", "整理一下")
        self.ic.reset()
        self.spell("haode")
        self.commit("2", "号的")
        self.ic.reset()
        self.spell("haoed")
        wait_for(lambda: "hao de" in self.aux, "No correction hint")
        self.ic.property_activate("Correction", IBus.PropState.UNCHECKED)
        wait_for(lambda: self.candidates and self.candidates[0]!="好的" and not self.aux,
                 "Correction not disabled")
        self.ic.property_activate("Correction", IBus.PropState.CHECKED)
        wait_for(lambda: self.candidates and self.candidates[0]=="好的","Correction not restored")
        self.commit(IBus.KEY_Return, "haoed")
        self.spell("zhengliyixa")
        self.commit(" ", "整理一下")
        self.ic.reset()
        self.spell("nihaoo")
        self.commit(str(1+self.candidates.index("你好")), "你好")
        self.ic.reset()
        self.spell("nihoa")
        self.ic.set_content_type(IBus.InputPurpose.PASSWORD,0)
        wait_for(lambda: self.clear() and not self.aux, "Repair data in password field")
        self.ic.set_content_type(IBus.InputPurpose.FREE_FORM,0)
        print("PASS  Acknowledgments, partial and explicit selections, typo correction, hint clearing")

    def disambiguate(self):
        self.ic.reset()
        raw='qingbangwogaiyixiazheduandaima'
        self.spell(raw)
        correct='请帮我改一下这段代码'
        old='请帮我该一下这段代码'
        check(self.candidates[:2]==[correct,old],'Missing masked prediction or fallback')
        self.ic.property_activate('Disambiguate', IBus.PropState.UNCHECKED)
        wait_for(lambda:self.candidates and self.candidates[0]==old,'Cannot restore 1.5.1')
        self.ic.property_activate('Disambiguate', IBus.PropState.CHECKED)
        wait_for(lambda:self.candidates and self.candidates[0]==correct,'Cannot re-enable new network')
        self.commit(' ',correct)
        self.ic.reset()
        self.spell('xianquchifanbaxiawuzailiao')
        self.commit(' ','先去吃饭吧下午再聊')
        self.ic.reset()
        print('PASS  Masked contextual ranking, fallback, live switch and complete submission')

    def full_pinyin(self):
        self.ic.reset()
        self.spell('nizaima')
        check(self.candidates[:2]==['你在吗','你在马'], 'Missing prior short reading')
        self.ic.property_activate('Refine', IBus.PropState.UNCHECKED)
        wait_for(lambda: self.candidates and self.candidates[0]=='你在马', 'Cannot disable short ranking')
        self.ic.property_activate('Refine', IBus.PropState.CHECKED)
        wait_for(lambda: self.candidates and self.candidates[0]=='你在吗', 'Cannot re-enable short ranking')
        self.commit('2','你在马')
        self.ic.reset()
        self.spell('pinyinshurufa')
        self.commit(' ','拼音输入法')
        self.ic.reset()
        self.spell('chilema')
        self.commit(IBus.KEY_Return,'chilema')
        print('PASS  Complete-pinyin switch, manual fallback, terms and raw Return')

    def robust(self):
        self.ic.reset()
        raw = 'nimingtainyoukognma'
        self.spell(raw)
        wait_for(lambda: self.candidates[0] == '你明天有空吗' and 'tian' in self.aux,
                 'Missing full-key repair')
        self.ic.property_activate('Robust', IBus.PropState.UNCHECKED)
        wait_for(lambda: self.candidates[0] != '你明天有空吗' and not self.aux,
                 'Multi-error predictions still active')
        self.ic.property_activate('Robust', IBus.PropState.CHECKED)
        wait_for(lambda: self.candidates[0] == '你明天有空吗', 'Cannot resume mixed decoding')
        self.commit(IBus.KEY_Return,raw)
        self.spell('xbyiqichifnba')
        self.commit(' ', '下班一起吃饭吧')
        self.ic.reset()
        self.spell('zhnegliyixai')
        self.ic.set_content_type(IBus.InputPurpose.PASSWORD,0)
        wait_for(lambda: self.clear() and not self.aux, 'Mixed repair in password field')
        self.ic.set_content_type(IBus.InputPurpose.FREE_FORM,0)
        print('PASS  Mixed initials and multiple errors, live switch, Return, password boundary')

    def tests(self):
        self.spell("nihao")
        check(self.candidates[0] == "你好", "nihao should rank 你好 first")
        self.commit(" ", "你好")
        for spelling, phrase in [("hunshimowang", "混世魔王"), ("hsmw", "混世魔王"),
                                 ("xi'an", "西安"), ("nihaoshijie", "你好世界")]:
            self.spell(spelling)
            check(self.candidates[0] == phrase, f"Unexpected first candidate for {spelling}")
            self.commit("1", phrase)
        self.spell("shi")
        check(len(self.candidates) > 1, "Expected multiple shi candidates")
        self.commit("2", self.candidates[1])
        print("PASS  Pinyin, space and numeric selection")
        self.spell("shi")
        page = self.candidates[:]
        check(self.key(IBus.KEY_Page_Down), "PageDown was ignored")
        wait_for(lambda: self.candidates and self.candidates != page, "No page change")
        check(self.key(IBus.KEY_Page_Up), "PageUp was ignored")
        wait_for(lambda: self.page == 0 and self.candidates == page, "PageUp did not restore candidates")
        check(self.key("="), "Equal was ignored")
        wait_for(lambda: self.candidates and self.candidates != page, "Equal did not page forward")
        check(self.key("-"), "Minus was ignored")
        wait_for(lambda: self.candidates == page, "Minus did not page back")
        check(self.key(IBus.KEY_Page_Down), "Second PageDown was ignored")
        wait_for(lambda: self.candidates and self.candidates != page, "No second page")
        self.commit("1", self.candidates[0])
        self.spell("shi")
        self.ic.reset()
        wait_for(self.clear, "Stale candidates after Reset")
        self.spell("ni")
        check(self.key(IBus.KEY_Escape), "Escape was ignored")
        wait_for(self.clear, "Stale candidates after Escape")
        print("PASS  Paging, reset and escape")
        self.editing()
        self.punctuation()
        self.shortcuts()
        self.literal_input()
        self.switching_mid_phrase()
        self.contextual()
        self.cross_sentence()
        self.discourse_model()
        self.language_model()
        self.neural()
        self.correction()
        self.robust()
        self.full_pinyin()
        self.disambiguate()
        count = len(self.commits)
        self.key(IBus.KEY_Shift_L)
        check(not self.key("a"), "Shift should enter direct ASCII mode")
        self.key(IBus.KEY_Shift_R)
        check(not self.key("c", IBus.ModifierType.CONTROL_MASK), "Ctrl+C was intercepted")
        self.spell("ni")
        self.ic.set_content_type(IBus.InputPurpose.PASSWORD, 0)
        wait_for(self.clear, "Password field retained preedit or candidates")
        updates = self.visible_updates
        for purpose, hints in [
            (IBus.InputPurpose.PASSWORD, 0), (IBus.InputPurpose.PIN, 0),
            (IBus.InputPurpose.FREE_FORM, IBus.InputHints.PRIVATE),
        ]:
            self.ic.set_content_type(purpose, hints)
            check(not self.key("a") and not self.key("3"), "Sensitive input was intercepted")
            check(self.clear() and self.visible_updates == updates, "Sensitive text reached candidate UI")
            check(len(self.commits) == count, "Unexpected commit in sensitive field")
        self.ic.set_content_type(IBus.InputPurpose.FREE_FORM, 0)
        self.spell("nihao")
        self.commit(" ", "你好")
        print("PASS  Shift, Ctrl, password/PIN/private and normal field recovery")


def lifetime(bus):
    # Exercise GLib timer and GI destruction callbacks on the isolated bus.
    sys.path.insert(0, str(APP))
    import engine
    errors = []
    original_hook = sys.excepthook
    sys.excepthook = lambda t, v, tb: errors.append(str(v))
    engine.Magic.model = engine.Dictionary()
    engine.CONTEXT_MS = 800
    obj = engine.Magic(engine_name=ENGINE,
                       object_path="/org/freedesktop/IBus/HunshiMowangTest",
                       connection=bus.get_connection())
    try:
        sample = "春夏秋冬" * 9 + "上下文"
        obj._commit(sample, hanzi=sample)
        check(obj.left == sample[-32:] and len(obj.left) == 32, "Expected 32 characters of memory")
        obj._commit("重大", hanzi="重大")
        for key in "shijian":
            obj.do_process_key_event(ord(key), 0, 0)
        check(obj.decoder.has_prefix, "Native prefix not active")
        check(len(obj.decoder._undo)==3, "Missing prefix snapshots")
        wait_for(lambda: not obj.left and not obj.expiry, "Context timer did not expire")
        check(not obj.decoder.has_prefix, "Native prefix persisted beyond the deadline")
        check(not obj.decoder._undo and obj.decoder._settings[:2]==('',()),
              "Old prefix snapshots survived context expiry")
        check(obj.decoder.items[0][0] == "时间", "Stale ranking after expiration")
        obj._cancel()
        obj._commit("汽车。", hanzi="汽车", separate=True)
        deadline = obj.expires_at
        obj.do_process_key_event(ord("."),0,0)
        check(obj.expires_at==deadline and obj.breaks==(2,), "Punctuation extended the deadline")
        for key in "youxiang":
            obj.do_process_key_event(ord(key),0,0)
        check(obj.decoder.items[0][0]=="油箱", "Topic missing after punctuation")
        wait_for(lambda: not obj.left and not obj.expiry, "Topic timer did not expire")
        check(not obj.breaks and obj.decoder.items[0][0]=="邮箱", "Stale topic after timeout")
        obj._cancel()
        obj._commit(sample+"。", hanzi=sample, separate=True)
        obj._commit("聊天。", hanzi="聊天", separate=True)
        obj._commit("继续", hanzi="继续")
        check(obj._context()==("继续",(sample[-28:], "聊天")), "Cross-clause 32-character budget")
        obj.fixed.append(("看看", "kankan"))
        check(obj._context()==("继续看看",(sample[-26:], "聊天")), "Selection exceeded context budget")
        obj._cancel()
        for key in "haoed":
            obj.do_process_key_event(ord(key),0,0)
        obj._pick(0)
        check(obj.last_edit=="swap", "Did not remember selected error type")
        obj.do_focus_out()
        check(not obj.last_edit and not obj.decoder.corrections, "Error data survived focus out")
        for key in "nimingtainyoukognma":
            obj.do_process_key_event(ord(key),0,0)
        check(obj.decoder._undo and obj.decoder.repair_beam.owner and obj.decoder.pending is None,
              "Correction did not finish within the active composition")
        obj._pick(0)
        check(not (obj.decoder._undo or obj.decoder.beam.owner or obj.decoder.repair_beam.owner),
              "Incremental data survived commit")
        check(obj.left=="你明天有空吗" and not obj.last_edit, "Incorrect adaptive state")
        obj.do_focus_out()
        check(not obj.left and not obj.decoder.multi, "Mixed context survived focus out")
        obj._commit("用户", hanzi="用户")
    finally:
        obj.destroy()
        engine.Magic.model.close()
        sys.excepthook = original_hook
    check(not errors, str(errors))
    check(not obj.expiry and not obj.left and not obj.decoder.raw and not obj.decoder.page and not obj.decoder._undo, "Incomplete teardown")
    print("PASS  32-character bound, expiry with active preedit and engine teardown")


def private_test(root):
    address = f"unix:path={root}/private-bus"
    check(root.parent == Path("/tmp") and root.name.startswith("hunshi-ibus-")
          and root == Path.cwd() == Path.home()
          and os.environ.get("IBUS_ADDRESS") == address
          and os.environ.get("IBUS_ADDRESS_FILE") == f"{root}/address"
          and os.environ.get("IBUS_COMPONENT_PATH") == f"{root}/components"
          and not (root / "private-bus").exists()
          and "DISPLAY" not in os.environ and "WAYLAND_DISPLAY" not in os.environ,
          "Refusing to run outside the isolated environment")
    daemon = subprocess.Popen([
        "/usr/bin/ibus-daemon", "--single", "--cache=none", "--address=" + address,
    ])
    try:
        address_file = root / "address"
        wait_for(lambda: address_file.exists() and f"IBUS_DAEMON_PID={daemon.pid}" in
                 address_file.read_text().splitlines(), "Private ibus-daemon did not start")
        IBus.init()
        check(IBus.get_address() == address, "Unexpected IBus address")
        bus = IBus.Bus.new()
        check(bus.is_connected(), "Private IBus connection failed")
        names = [engine.get_name() for engine in bus.list_engines()]
        check(names == [ENGINE], f"Unexpected engines in isolated component path: {names}")
        client = Client(bus)
        client.tests()
        client.ic.focus_out()
        client.ic.destroy()
        lifetime(bus)
    finally:
        daemon.terminate()
        try:
            daemon.wait(timeout=4)
        except subprocess.TimeoutExpired:
            daemon.kill()
            daemon.wait()


if __name__ == "__main__":
    if len(sys.argv) == 1:
        raise SystemExit(isolated())
    if len(sys.argv) != 3 or sys.argv[1] != "--private-bus":
        raise SystemExit("Usage: tests/test-ibus.sh")
    import gi
    gi.require_version("IBus", "1.0")
    from gi.repository import GLib, IBus
    private_test(Path(sys.argv[2]))
