// SPDX-License-Identifier: GPL-3.0-or-later
package org.devilinput.ime;

import android.content.Context;
import android.os.SystemClock;
import android.inputmethodservice.InputMethodService;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.KeyEvent;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;
import android.view.inputmethod.InputMethodManager;
import java.io.IOException;
import java.util.ArrayDeque;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** All composing state stays in this service. Editors see only committed text. */
public final class DevilService extends InputMethodService {
    static final String ZH = "zh", EN = "en", NUM = "num", SYM = "sym", EMOJI = "emoji";
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor(
            task -> new Thread(null, task, "DevilInput", 4 * 1024 * 1024));
    private final ArrayDeque<String> afterLookup = new ArrayDeque<>();
    private NativeDecoder dictionary; // worker thread only
    private Keyboard keyboard;
    private final RecentText recent = new RecentText();
    private final ArrayDeque<Integer> commits = new ArrayDeque<>();
    private int cursor;
    private boolean closing;
    private final Runnable expire = this::expireHistory;
    private void expireHistory() {
        long left = recent.remaining(SystemClock.elapsedRealtime());
        if (left > 0) { main.postDelayed(expire, left); return; }
        forget();
        if (!raw.isEmpty()) update();
    }

    private void resetNative() {
        if (!closing) worker.execute(() -> { if (dictionary != null) dictionary.reset(); });
    }

    private void forget() {
        recent.clear();
        main.removeCallbacks(expire);
        resetNative();
    }
    private String raw = "", locked = "", mode = ZH, base = ZH;
    private Conversion result;
    private volatile int version;
    private boolean loading, sensitive;
    private int requested = 100;
    private String actionName;

    @Override public void onCreate() {
        super.onCreate();
        worker.execute(this::openDictionary);
    }

    private void openDictionary() {
        try {
            dictionary = new NativeDecoder(ModelStore.prepare(getApplicationContext()));
        } catch (IOException | RuntimeException | LinkageError invalid) {
            dictionary = null;
        }
    }

    @Override public View onCreateInputView() {
        keyboard = new Keyboard(this);
        keyboard.configure(mode, sensitive, actionName);
        return keyboard;
    }

    @Override public boolean onEvaluateFullscreenMode() { return false; }

    // Tapping our own trial editor explicitly requests the touch keyboard,
    // including on tablets and emulators reporting a hardware keyboard.
    private boolean trialEditor() {
        EditorInfo field = getCurrentInputEditorInfo();
        return field != null && getPackageName().equals(field.packageName);
    }

    @Override public boolean onEvaluateInputViewShown() {
        return trialEditor() || super.onEvaluateInputViewShown();
    }

    @Override public boolean onShowInputRequested(int flags, boolean configChange) {
        return trialEditor() || super.onShowInputRequested(flags, configChange);
    }

    @Override public void onStartInput(EditorInfo info, boolean restart) {
        super.onStartInput(info, restart);
        clear();
        cursor = info.initialSelStart < 0 || info.initialSelEnd < 0 ? -1 :
                Math.min(info.initialSelStart, info.initialSelEnd);
        int field = info.inputType & InputType.TYPE_MASK_CLASS;
        int kind = info.inputType & InputType.TYPE_MASK_VARIATION;
        boolean number = field == InputType.TYPE_CLASS_NUMBER;
        sensitive = (number && kind == InputType.TYPE_NUMBER_VARIATION_PASSWORD)
                || (field == InputType.TYPE_CLASS_TEXT && (kind == InputType.TYPE_TEXT_VARIATION_PASSWORD
                || kind == InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD
                || kind == InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD));
        boolean noLearning = (info.imeOptions & EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING) != 0;
        recent.begin(!sensitive && !noLearning && field == InputType.TYPE_CLASS_TEXT
                && getSharedPreferences("keyboard", MODE_PRIVATE).getBoolean("context", true));
        boolean ascii = sensitive || field == InputType.TYPE_NULL || (info.imeOptions & EditorInfo.IME_FLAG_FORCE_ASCII) != 0
                || (field == InputType.TYPE_CLASS_TEXT && (kind == InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
                || kind == InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS || kind == InputType.TYPE_TEXT_VARIATION_URI));
        base = ascii ? EN : ZH;
        mode = number || field == InputType.TYPE_CLASS_PHONE || field == InputType.TYPE_CLASS_DATETIME ? NUM : base;
        actionName = action(info);
        if (keyboard != null) keyboard.configure(mode, sensitive, actionName);
    }

    @Override public void onStartInputView(EditorInfo info, boolean restarting) {
        super.onStartInputView(info, restarting);
        if (keyboard != null) keyboard.configure(mode, sensitive, actionName);
    }

    private static String action(EditorInfo e) {
        if ((e.imeOptions & EditorInfo.IME_FLAG_NO_ENTER_ACTION) != 0) return null;
        switch (e.imeOptions & EditorInfo.IME_MASK_ACTION) {
            case EditorInfo.IME_ACTION_SEND: return "发送";
            case EditorInfo.IME_ACTION_SEARCH: return "搜索";
            case EditorInfo.IME_ACTION_NEXT: return "下项";
            case EditorInfo.IME_ACTION_GO: return "前往";
            case EditorInfo.IME_ACTION_DONE: return "完成";
            case EditorInfo.IME_ACTION_PREVIOUS: return "上项";
            default: return null;
        }
    }

    @Override public void onFinishInputView(boolean finishing) {
        clear();
        super.onFinishInputView(finishing);
    }

    @Override public void onFinishInput() {
        clear();
        super.onFinishInput();
    }

    @Override public void onWindowHidden() {
        clear();
        super.onWindowHidden();
    }

    @Override public void onDestroy() {
        clear();
        closing = true;
        worker.execute(() -> {
            if (dictionary != null) dictionary.close();
            dictionary = null;
        });
        worker.shutdown();
        keyboard = null;
        super.onDestroy();
    }

    private void clear() {
        commits.clear();
        forget();
        afterLookup.clear();
        resetComposition();
    }

    private void resetComposition() {
        raw = locked = "";
        requested = 100;
        result = null;
        version++;
        loading = false;
        if (keyboard != null) keyboard.idle();
    }

    // New keystrokes invalidate queued lookups. Only a result for the same
    // input session and exact composition may update the UI or commit text.
    private void update() {
        if (raw.isEmpty()) { resetComposition(); resetNative(); return; }
        int token = ++version;
        loading = true;
        result = null;
        String sequence = raw, syllable = locked;
        int limit = requested;
        String context = recent.read(SystemClock.elapsedRealtime());
        keyboard.composing(sequence.replace('1', '’'), null, syllable);
        worker.execute(() -> {
            if (token != version) return;
            Conversion converted = null;
            try {
                if (dictionary != null)
                    converted = dictionary.query(sequence, syllable, context, limit);
            } catch (RuntimeException ignored) {
                // Do not include any input or editor data in diagnostics.
            }
            Conversion found = converted;
            main.post(() -> {
                if (token != version || keyboard == null) return;
                if (!context.equals(recent.read(SystemClock.elapsedRealtime()))) {
                    resetNative();
                    update();
                    return;
                }
                result = found;
                loading = false;
                if (found == null) {
                    clear();
                    keyboard.notice("模型加载失败，请检查可用空间并重启");
                    return;
                }
                if (afterLookup.isEmpty() || found.choices.isEmpty()) keyboard.composing(found.preview, found, syllable);
                while (!loading && !afterLookup.isEmpty()) handle(afterLookup.removeFirst());
            });
        });
    }

    void expand() {
        if (requested < 500 && result != null && result.choices.size() >= 95) {
            requested = 500;
            update();
        }
    }

    void choose(Conversion.Choice choice) {
        if (result == null || !result.choices.contains(choice)) return;
        if (!commit(choice.text)) { clear(); return; }
        raw = raw.substring(choice.used);
        if (!raw.isEmpty()) resetNative();
        locked = "";
        requested = 100;
        update();
    }

    void filter(String reading) {
        if (result == null || !result.readings.contains(reading)) return;
        locked = reading.equals(locked) ? "" : reading;
        requested = 100;
        update();
    }

    // No surrounding-text requests. Track only positions reported by the editor
    // so our own async commits do not look like manual cursor moves.
    @Override public void onUpdateSelection(int oldStart, int oldEnd, int start, int end,
                                            int composingStart, int composingEnd) {
        super.onUpdateSelection(oldStart, oldEnd, start, end, composingStart, composingEnd);
        if (start == end && commits.contains(end)) {
            while (!commits.isEmpty() && commits.removeFirst() != end) { }
            return;
        }
        if (oldStart != start || oldEnd != end) {
            if (cursor >= 0 && (start != end || start != cursor)) clear();
            cursor = Math.min(start, end);
        }
    }

    private boolean commit(String text) {
        InputConnection connection = getCurrentInputConnection();
        if (connection == null || text.isEmpty() || !connection.commitText(text, 1)) return false;
        if (cursor >= 0) {
            cursor += text.length();
            commits.addLast(cursor);
            if (commits.size() > 32) commits.removeFirst();
        }
        long now = SystemClock.elapsedRealtime();
        recent.append(text, now);
        main.removeCallbacks(expire);
        if (recent.remaining(now) > 0) main.postDelayed(expire, recent.remaining(now));
        return true;
    }

    private boolean first() {
        if (result == null || result.choices.isEmpty()) return false;
        choose(result.choices.get(0));
        return true;
    }

    void key(String key) {
        if (closing) return;
        if (key.equals("clear") || key.equals("hide") || key.equals("picker")) {
            clear();
            if (key.equals("hide")) requestHideSelf(0);
            if (key.equals("picker"))
                ((InputMethodManager)getSystemService(Context.INPUT_METHOD_SERVICE)).showInputMethodPicker();
            return;
        }
        // A fast space tap can arrive before its lookup. Preserve tap order.
        if (loading && (!afterLookup.isEmpty() || key.equals("space") || key.equals("enter")
                || key.startsWith("out:") || key.equals("mode:sym"))) {
            afterLookup.addLast(key);
            return;
        }
        handle(key);
    }

    private void handle(String key) {
        if (key.startsWith("digit:")) {
            if (!mode.equals(ZH) || sensitive) return;
            // During a burst, only the final digit before a selection needs
            // a lookup. Never drop part of the next word while waiting.
            int before = raw.length();
            while (true) {
                String d = key.substring(6);
                if (raw.length() < 64 && (!"1".equals(d) || (!raw.isEmpty() && !raw.endsWith("1"))))
                    raw += d;
                if (afterLookup.isEmpty() || !afterLookup.peekFirst().startsWith("digit:")) break;
                key = afterLookup.removeFirst();
            }
            if (raw.length() == before) return;
            requested = 100;
            update();
        } else if (key.startsWith("out:") || key.equals("mode:sym")) {
            if (!raw.isEmpty()) {
                if (result == null || result.choices.isEmpty()) return;
                if (result.choices.get(0).used < raw.length()) {
                    afterLookup.addFirst(key);
                    first();
                    return;
                }
                first();
            }
            if (key.equals("mode:sym")) {
                mode = SYM;
                keyboard.configure(mode, sensitive, actionName);
            } else commit(key.substring(4));
        } else if ("del".equals(key)) {
            if (!locked.isEmpty()) {
                locked = "";
                update();
            } else if (!raw.isEmpty()) {
                raw = raw.substring(0, raw.length() - 1);
                update();
            } else {
                clear();
                cursor = -1;
                sendDownUpKeyEvents(KeyEvent.KEYCODE_DEL);
            }
        } else if ("space".equals(key) || "enter".equals(key)) {
            if (!raw.isEmpty()) { first(); return; }
            if ("space".equals(key)) commit(" ");
            else {
                clear();
                cursor = -1;
                if (!sendDefaultEditorAction(true)) sendKeyChar('\n');
            }
        } else if ("left".equals(key) || "right".equals(key)) {
            if (raw.isEmpty()) {
                clear();
                cursor = -1;
                sendDownUpKeyEvents("left".equals(key)
                        ? KeyEvent.KEYCODE_DPAD_LEFT : KeyEvent.KEYCODE_DPAD_RIGHT);
            }
        } else if (key.startsWith("mode:")) {
            String target = key.substring(5);
            if (sensitive && (target.equals(ZH) || target.equals(EMOJI))) return;
            if (target.equals(NUM) && !raw.isEmpty()) {
                commit(raw.replace("1", ""));
                clear();
                return;
            }
            if (target.equals("back")) target = base;
            if (target.equals(ZH) || target.equals(EN)) base = target;
            clear();
            mode = target;
            keyboard.configure(mode, sensitive, actionName);
        }
    }
}
