// SPDX-License-Identifier: GPL-3.0-or-later
package org.devilinput.ime;

/** Memory only. Times must come from a monotonic clock that includes suspend. */
final class RecentText {
    static final long TTL = 20_000;
    private String text = "";
    private long deadline;
    private boolean enabled;

    void begin(boolean allow) {
        clear();
        enabled = allow;
    }

    void clear() {
        text = "";
        deadline = 0;
    }

    String read(long now) {
        if (now >= deadline) clear();
        return text;
    }

    long remaining(long now) { return Math.max(0L, deadline - now); }

    void append(String value, long now) {
        if (!enabled || value.isEmpty()) return;
        StringBuilder next = new StringBuilder(read(now));
        int count = 0;
        for (int i = 0; i < value.length(); ++i) {
            char c = value.charAt(i);
            if (c >= 0x3400 && c <= 0x9fff) {
                count++;
                next.append(c);
            } else if ("，。；？！、：,.?!;:".indexOf(c) != -1 && next.length() > 0) {
                // Preserve sentence boundaries, without extending the previous TTL.
                char last = next.charAt(next.length() - 1);
                if (last >= 0x3400 && last <= 0x9fff) next.append(c);
            } else {
                clear();
                return;
            }
        }
        if (count > 0) deadline = now + TTL;
        text = next.substring(Math.max(0, next.length() - 32));
    }
}
