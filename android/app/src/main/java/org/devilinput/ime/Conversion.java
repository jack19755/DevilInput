// SPDX-License-Identifier: GPL-3.0-or-later
package org.devilinput.ime;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;

/** Only selections from the latest input snapshot may consume digits. */
final class Conversion {
    static final class Choice {
        final String text, pinyin;
        final int used;
        Choice(String text, String pinyin, int used) {
            this.text = text;
            this.pinyin = pinyin;
            this.used = used;
        }
    }
    final List<Choice> choices = new ArrayList<>();
    final List<String> readings;
    final String preview;

    Conversion(String raw, String[] fields) {
        if (fields.length % 3 != 1) throw new IllegalArgumentException();
        readings = fields[0].isEmpty() ? Collections.emptyList() : Arrays.asList(fields[0].split(" "));
        for (int i = 1; i < fields.length; i += 3) {
            int n = Integer.parseInt(fields[i + 2]);
            if (n < 1 || n > raw.length() || fields[i].isEmpty()) throw new IllegalArgumentException();
            if (n < raw.length() && raw.charAt(n) == '1') n++;
            choices.add(new Choice(fields[i], fields[i + 1], n));
        }
        if (choices.isEmpty()) preview = raw.replace('1', '’');
        else {
            Choice top = choices.get(0);
            String tail = raw.substring(top.used).replace('1', '’');
            preview = top.pinyin + (tail.isEmpty() ? "" : " " + tail)
                    + (tail.isEmpty() && raw.endsWith("1") ? "’" : "");
        }
    }
}
