// SPDX-License-Identifier: GPL-3.0-or-later
package org.devilinput.ime;

/** No Android framework, no device or network required. Run with -ea. */
public class DecoderTest {
    public static void main(String[] args) {
        RecentText memory = new RecentText();
        memory.begin(true);
        memory.append("当地", 100);
        memory.append("。", 19_999);
        assert memory.read(20_099).equals("当地。");
        assert memory.read(20_100).isEmpty();
        memory.append("字".repeat(50), 21_000);
        assert memory.read(21_001).equals("字".repeat(32));
        memory.clear();
        assert memory.read(21_002).isEmpty();
        memory.begin(false);
        memory.append("不会记住", 22_000);
        assert memory.read(22_001).isEmpty();
        memory.begin(true);
        memory.append("重新开始", 23_000);
        memory.append("A", 23_001);
        assert memory.read(23_002).isEmpty();
        try (NativeDecoder decoder = new NativeDecoder(args[0])) {
            String raw = "64426";
            Conversion page = null;
            for (int i = 1; i <= raw.length(); i++)
                page = decoder.query(raw.substring(0, i), "", "", 100);
            assert page.preview.equals("ni hao") : page.preview;
            assert page.choices.get(0).text.equals("你好");
            assert page.choices.get(0).used == 5;
            assert page.readings.contains("ni");
            assert page.choices.stream().anyMatch(c -> c.used == 2 && c.text.equals("你"));
            decoder.reset();
            assert decoder.query("64", "mi", "", 500).choices.get(0).text.equals("米");
            assert decoder.query("94126", "xi", "", 100).choices.get(0).text.equals("西安");
            assert decoder.query("634744", "", "当地", 100).choices.get(0).text.equals("美食");
            decoder.reset();
            assert decoder.query("634744", "", "", 100).choices.get(0).text.equals("没事");
            assert decoder.query("64462", "", "", 100).choices.get(0).text.equals("你好");
            assert decoder.query("943645494942", "", "", 100).choices.get(0).text.equals("整理一下");
            assert decoder.query("42633", "", "", 100).choices.get(0).text.equals("好的");
            assert decoder.query("4769", "", "", 100).choices.get(0).text.equals("混世魔王");
            try {
                decoder.query("10", "", "", 100);
                throw new AssertionError("Invalid input was accepted");
            } catch (IllegalStateException expected) { }
        }
        System.out.println("Java → JNI → T9 → shared decoder and context lifetime passed");
    }
}
