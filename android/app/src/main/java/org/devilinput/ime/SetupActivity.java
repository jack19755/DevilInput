// SPDX-License-Identifier: GPL-3.0-or-later
package org.devilinput.ime;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ComponentName;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.database.ContentObserver;
import android.graphics.Rect;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.text.InputType;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.contentcapture.ContentCaptureManager;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;
import android.view.inputmethod.InputMethodInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

import static android.view.ViewGroup.LayoutParams.MATCH_PARENT;
import static android.view.ViewGroup.LayoutParams.WRAP_CONTENT;

/** The launcher and IME settings share this page. Only keyboard preferences persist. */
public final class SetupActivity extends Activity {
    private static final int ORANGE = 0xffe54a27;
    private boolean dark, narrow, observing;
    private int paper, card, ink, muted, line, accent, soft, green, mint;
    private InputMethodManager ime;
    private SharedPreferences prefs;
    private LinearLayout page;
    private EditText trial;
    private TextView status, first, second, enable, choose;
    private final ContentObserver observer = new ContentObserver(new Handler(Looper.getMainLooper())) {
        @Override public void onChange(boolean selfChange) { updateState(); }
    };

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        ime = getSystemService(InputMethodManager.class);
        prefs = getSharedPreferences("keyboard", MODE_PRIVATE);
        Configuration c = getResources().getConfiguration();
        narrow = c.screenWidthDp < 350 || c.fontScale > 1.2f;
        dark = (c.uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        paper = dark ? 0xff191b21 : 0xfff5f6f9;
        card = dark ? 0xff252830 : 0xffffffff;
        ink = dark ? 0xfff7f7fa : 0xff1c202b;
        muted = dark ? 0xffb5bdcb : 0xff5e6778;
        line = dark ? 0xff383b43 : 0xffe8ebf0;
        accent = dark ? 0xffff9c7d : 0xffb7391a;
        soft = dark ? 0xff462a26 : 0xffffeee8;
        green = dark ? 0xff7fe1be : 0xff126e51;
        mint = dark ? 0xff193c36 : 0xffdff6ed;

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(paper);
        root.setSaveFromParentEnabled(false);
        if (Build.VERSION.SDK_INT >= 26)
            root.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        if (Build.VERSION.SDK_INT >= 29) {
            ContentCaptureManager capture = getSystemService(ContentCaptureManager.class);
            if (capture != null) capture.setContentCaptureEnabled(false);
        }
        setupInsets(root);
        ScrollView scroll = new ScrollView(this);
        scroll.setVerticalScrollBarEnabled(false);
        root.addView(scroll, new FrameLayout.LayoutParams(c.screenWidthDp > 600 ? dp(560) : MATCH_PARENT,
                MATCH_PARENT, Gravity.CENTER_HORIZONTAL));
        page = group(true);
        page.setPadding(dp(16), dp(22), dp(16), dp(28));
        page.setFocusableInTouchMode(true);
        scroll.addView(page);
        addHeader();
        addActivation();
        addTrial();
        addSettings();
        setContentView(root);
        page.requestFocus();
    }

    @SuppressWarnings("deprecation")
    private void setupInsets(FrameLayout root) {
        if (Build.VERSION.SDK_INT < 35) {
            getWindow().setStatusBarColor(paper);
            if (Build.VERSION.SDK_INT >= 26) getWindow().setNavigationBarColor(paper);
        }
        if (Build.VERSION.SDK_INT >= 30) {
            if (Build.VERSION.SDK_INT < 35) getWindow().setDecorFitsSystemWindows(false);
            root.setOnApplyWindowInsetsListener((v, insets) -> {
                android.graphics.Insets area = insets.getInsets(WindowInsets.Type.systemBars()
                        | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(area.left, area.top, area.right, area.bottom);
                return WindowInsets.CONSUMED;
            });
            root.post(() -> {
                WindowInsetsController bars = root.getWindowInsetsController();
                int flags = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                if (bars != null) bars.setSystemBarsAppearance(dark ? 0 : flags, flags);
            });
        } else {
            int flags = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
            if (Build.VERSION.SDK_INT >= 26) flags |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            getWindow().getDecorView().setSystemUiVisibility(dark ? 0 : flags);
        }
    }

    private void addHeader() {
        LinearLayout row = group(false);
        ImageView icon = new ImageView(this);
        icon.setImageResource(R.drawable.devil);
        row.addView(icon, dp(56), dp(56));
        LinearLayout names = group(true);
        names.setPadding(dp(12), 0, dp(4), 0);
        names.addView(text("混世魔王", narrow ? 21 : 24, ink, true));
        add(names, text("九宫格拼音  ·  2.2.0", 13, muted, false), 3);
        row.addView(names, flex());
        status = text("", 13, muted, true);
        status.setPadding(dp(11), dp(6), dp(11), dp(6));
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        row.addView(status);
        add(page, row, 0);
    }

    private void addActivation() {
        LinearLayout steps = card(20);
        first = text("", 14, ink, true);
        second = text("", 14, ink, true);
        enable = step(steps, first, "在系统中启用键盘");
        enable.setOnClickListener(v -> {
            try {
                startActivity(new Intent(Settings.ACTION_INPUT_METHOD_SETTINGS));
            } catch (ActivityNotFoundException | SecurityException e) {
                toast("请在系统设置中搜索「输入法」，启用混世魔王。");
            }
        });
        divider(steps);
        choose = step(steps, second, "选择混世魔王");
        choose.setOnClickListener(v -> {
            try {
                ime.showInputMethodPicker();
            } catch (SecurityException e) {
                toast("请在系统设置中将当前输入法切换为混世魔王。");
            }
        });
    }

    private TextView step(LinearLayout box, TextView mark, String title) {
        LinearLayout row = group(false);
        row.setPadding(dp(14), dp(9), dp(12), dp(9));
        mark.setGravity(Gravity.CENTER);
        row.addView(mark, dp(28), dp(28));
        TextView name = text(title, 15, ink, true);
        name.setPadding(dp(10), dp(4), dp(6), dp(4));
        row.addView(name, flex());
        Button action = new Button(this, null, android.R.attr.borderlessButtonStyle);
        action.setMinWidth(dp(76));
        action.setMinHeight(dp(48));
        action.setPadding(dp(10), dp(4), dp(10), dp(4));
        action.setTextSize(14);
        action.setTypeface(Typeface.DEFAULT_BOLD);
        action.setGravity(Gravity.CENTER);
        row.addView(action);
        add(box, row, 0);
        return action;
    }

    @Override protected void onResume() {
        super.onResume();
        updateState();
        try {
            getContentResolver().registerContentObserver(
                    Settings.Secure.getUriFor(Settings.Secure.DEFAULT_INPUT_METHOD), false, observer);
            observing = true;
        } catch (SecurityException ignored) {
            // Some ROMs restrict this observer. Window focus also refreshes the state.
        }
    }

    @Override protected void onPause() {
        if (observing) getContentResolver().unregisterContentObserver(observer);
        observing = false;
        clearTrial();
        super.onPause();
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (trial == null) return;
        if (focused) updateState();
        else clearTrial();
    }

    private boolean usingOurKeyboard() {
        ComponentName ours = new ComponentName(this, DevilService.class);
        try {
            if (Build.VERSION.SDK_INT >= 34) {
                InputMethodInfo current = ime.getCurrentInputMethodInfo();
                return current != null && ours.equals(current.getComponent());
            }
            String id = Settings.Secure.getString(getContentResolver(), Settings.Secure.DEFAULT_INPUT_METHOD);
            return id != null && ours.equals(ComponentName.unflattenFromString(id));
        } catch (SecurityException ignored) {
            return false;
        }
    }

    private void updateState() {
        ComponentName ours = new ComponentName(this, DevilService.class);
        boolean active = usingOurKeyboard(), enabled = active;
        if (!active) {
            try {
                for (InputMethodInfo info : ime.getEnabledInputMethodList()) {
                    if (ours.equals(info.getComponent())) { enabled = true; break; }
                }
            } catch (SecurityException ignored) {
                // Leave the trial disabled when the keyboard cannot be identified.
            }
        }
        status.setText(active ? "使用中" : enabled ? "待切换" : "待启用");
        status.setTextColor(active ? green : accent);
        status.setBackground(round(active ? mint : soft, 18));
        stepState(first, enable, "1", enabled, true, enabled ? "管理" : "去启用");
        stepState(second, choose, "2", active, enabled, active ? "切换" : "去选择");
        if (!active) clearTrial();
        trial.setEnabled(active);
        trial.setHint(active ? "点这里试打，离开即清空" : "选中混世魔王后即可试打");
    }

    private void stepState(TextView mark, TextView button, String number, boolean done,
                           boolean available, String action) {
        mark.setText(done ? "✓" : number);
        mark.setContentDescription(done ? "已完成" : "第" + number + "步");
        mark.setTextColor(done ? green : available ? accent : muted);
        mark.setBackground(round(done ? mint : available ? soft : paper, 14));
        button.setText(action);
        button.setEnabled(available);
        button.setTextColor(!available ? muted : done ? accent : 0xffffffff);
        button.setBackground(ripple(!available ? paper : done ? soft : 0xffc63b1b, 14));
    }

    private void addTrial() {
        LinearLayout demo = card(12);
        demo.setPadding(dp(16), dp(14), dp(16), dp(12));
        LinearLayout heading = group(narrow);
        TextView name = text("试打区", 16, ink, true);
        if (narrow) heading.addView(name);
        else heading.addView(name, flex());
        heading.addView(text("64426   →   你好", 14, accent, true));
        add(demo, heading, 0);

        LinearLayout field = group(false);
        field.setPadding(dp(12), 0, dp(6), 0);
        field.setBackground(round(paper, 12));
        trial = new EditText(this) {
            @Override public InputConnection onCreateInputConnection(EditorInfo info) {
                // The picker can change the keyboard before our observer is notified.
                if (!isEnabled() || !usingOurKeyboard()) {
                    post(SetupActivity.this::updateState);
                    return null;
                }
                return super.onCreateInputConnection(info);
            }
        };
        trial.setSingleLine(true);
        trial.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        // This editor is enabled only for our IME. Exercise the same in-memory
        // context preference as an ordinary text field without saving the text.
        trial.setImeOptions(EditorInfo.IME_ACTION_DONE | EditorInfo.IME_FLAG_NO_EXTRACT_UI);
        trial.setSaveEnabled(false);
        trial.setFreezesText(false);
        if (Build.VERSION.SDK_INT >= 26)
            trial.setTextClassifier(android.view.textclassifier.TextClassifier.NO_OP);
        if (Build.VERSION.SDK_INT >= 33) trial.setAutoHandwritingEnabled(false);
        trial.setEnabled(false);
        trial.setTextSize(16);
        trial.setTextColor(ink);
        trial.setHintTextColor(muted);
        trial.setBackground(null);
        trial.setPadding(0, dp(5), 0, dp(5));
        trial.setMinHeight(dp(52));
        field.addView(trial, flex());
        TextView close = text("收起", 14, accent, true);
        close.setGravity(Gravity.CENTER);
        close.setMinWidth(dp(50));
        close.setMinHeight(dp(48));
        close.setBackground(ripple(paper, 10));
        close.setVisibility(View.GONE);
        close.setOnClickListener(v -> dismissTrial());
        field.addView(close);
        trial.setOnFocusChangeListener((v, focused) -> {
            close.setVisibility(focused ? View.VISIBLE : View.GONE);
            if (!focused) trial.setText(""); // also discard EditText's undo history
        });
        trial.setOnEditorActionListener((v, action, event) -> {
            if (action != EditorInfo.IME_ACTION_DONE) return false;
            dismissTrial();
            return true;
        });
        add(demo, field, 10);
    }

    @Override public boolean dispatchTouchEvent(MotionEvent event) {
        if (trial != null && trial.hasFocus() && event.getActionMasked() == MotionEvent.ACTION_DOWN) {
            Rect area = new Rect();
            ((View) trial.getParent()).getGlobalVisibleRect(area);
            if (!area.contains((int) event.getX(), (int) event.getY())) dismissTrial();
        }
        return super.dispatchTouchEvent(event);
    }

    private void dismissTrial() {
        ime.hideSoftInputFromWindow(trial.getWindowToken(), 0);
        clearTrial();
    }

    private void clearTrial() {
        if (trial.hasFocus()) page.requestFocus();
        if (trial.length() > 0) trial.setText("");
    }

    private void addSettings() {
        TextView heading = text("键盘设置", 17, ink, true);
        heading.setPadding(dp(4), 0, 0, 0);
        add(page, heading, 22);
        LinearLayout settings = card(10);
        addChoice(settings, "键盘高度", "height", 1, "紧凑", "标准", "加高");
        divider(settings);
        addChoice(settings, "键盘外观", "theme", 0, "系统", "浅色", "深色");
        divider(settings);
        addSwitch(settings, "按键振动", "haptic");
        divider(settings);
        addSwitch(settings, "参考上文选词", "context");
        TextView tip = text("只参考混世魔王在同一输入框刚提交的最多 32 个汉字。前文仅存于内存，20 秒无新提交或失焦时清空。", 13, muted, false);
        tip.setPadding(dp(16), 0, dp(16), dp(15));
        tip.setLineSpacing(dp(3), 1);
        add(settings, tip, 0);
        LinearLayout more = card(12);
        link(more, "九键操作指南", v -> showText("九键操作指南",
                "连续输入\n依次点 6、4、4、2、6，按空格选中首选「你好」。\n\n"
                + "分词与选音\n点 1 键分隔音节。点左侧拼音可筛选读音，横滑候选栏查看更多字词。\n\n"
                + "输入数字\n长按或上滑字母键，输入右上角的数字。\n\n"
                + "清空拼音\n在删除键上向左滑动，取消当前拼音。\n\n"
                + "移动光标\n没有待选拼音时，左右滑动空格键。"));
        divider(more);
        link(more, "模型、词库与开源许可", v -> showLicenses());
        TextView notice = text("输入法全程离线，只保存键盘设置。上屏后的文字由接收它的应用处理。", 13, muted, false);
        notice.setLineSpacing(dp(3), 1);
        notice.setPadding(dp(4), 0, dp(4), 0);
        add(page, notice, 14);
    }

    private void addSwitch(LinearLayout box, String name, String key) {
        Switch control = new Switch(this);
        control.setText(name);
        control.setTextColor(ink);
        control.setTextSize(15);
        control.setGravity(Gravity.CENTER_VERTICAL);
        control.setBackground(ripple(card, 14));
        control.setMinHeight(dp(56));
        control.setPadding(dp(16), 0, dp(16), 0);
        int[][] states = {{android.R.attr.state_checked}, {}};
        control.setThumbTintList(new ColorStateList(states, new int[]{ORANGE, 0xfffbfbfc}));
        control.setTrackTintList(new ColorStateList(states, new int[]{dark ? 0xff904538 : 0xffffb39c, 0xff9097a4}));
        control.setChecked(prefs.getBoolean(key, true));
        control.setOnCheckedChangeListener((v, checked) -> prefs.edit().putBoolean(key, checked).apply());
        add(box, control, 0);
    }

    private void addChoice(LinearLayout box, String name, String key, int fallback, String... values) {
        LinearLayout row = group(narrow);
        row.setPadding(dp(16), dp(10), dp(14), dp(10));
        TextView title = text(name, 15, ink, false);
        if (narrow) add(row, title, 0);
        else row.addView(title, dp(88), WRAP_CONTENT);
        LinearLayout tabs = group(false);
        tabs.setPadding(dp(3), dp(3), dp(3), dp(3));
        tabs.setBackground(round(paper, 13));
        for (int i = 0; i < values.length; i++) {
            TextView tab = text(values[i], 14, muted, false);
            tab.setGravity(Gravity.CENTER);
            tab.setMinHeight(dp(44));
            tab.setContentDescription(name + "，" + values[i]);
            final int index = i;
            tab.setOnClickListener(v -> {
                prefs.edit().putInt(key, index).apply();
                select(tabs, index);
            });
            tabs.addView(tab, flex());
        }
        select(tabs, prefs.getInt(key, fallback));
        if (narrow) add(row, tabs, 8);
        else row.addView(tabs, flex());
        add(box, row, 0);
    }

    private void select(LinearLayout tabs, int selected) {
        for (int i = 0; i < tabs.getChildCount(); i++) {
            TextView tab = (TextView) tabs.getChildAt(i);
            tab.setSelected(i == selected);
            tab.setTextColor(i == selected ? accent : muted);
            tab.setBackground(ripple(i == selected ? card : paper, 10));
            tab.setTypeface(Typeface.DEFAULT, i == selected ? Typeface.BOLD : Typeface.NORMAL);
        }
    }

    private void link(LinearLayout box, String title, View.OnClickListener listener) {
        LinearLayout row = group(false);
        row.setBackground(ripple(card, 16));
        row.setPadding(dp(16), dp(6), dp(16), dp(6));
        row.setMinimumHeight(dp(56));
        row.addView(text(title, 15, ink, false), flex());
        TextView arrow = text("›", 24, muted, false);
        arrow.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        row.addView(arrow);
        row.setOnClickListener(listener);
        add(box, row, 0);
    }

    // Only bundled, non-clickable text is displayed. No WebView or network fallback.
    private void showLicenses() {
        List<String> files = new ArrayList<>();
        try {
            listFiles("licenses", files);
            if (files.isEmpty()) throw new IOException();
        } catch (IOException e) {
            toast("无法读取本地许可文件");
            return;
        }
        Collections.sort(files);
        if (files.remove("licenses/NOTICE.md")) files.add(0, "licenses/NOTICE.md");
        String[] titles = new String[files.size()];
        for (int i = 0; i < files.size(); ++i) {
            String file = files.get(i).substring("licenses/".length());
            titles[i] = file.equals("NOTICE.md") ? "模型与词库来源" :
                    file.equals("COPYING") ? "GPL 3.0 许可全文" : file;
        }
        dialog().setTitle("模型、词库与开源许可").setItems(titles, (d, i) -> {
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                    getAssets().open(files.get(i)), StandardCharsets.UTF_8))) {
                StringBuilder content = new StringBuilder();
                String line;
                while ((line = reader.readLine()) != null) content.append(line).append('\n');
                showText(titles[i], content.toString());
            } catch (IOException e) {
                toast("无法打开本地许可文件");
            }
        }).setNegativeButton("关闭", null).show();
    }

    private void listFiles(String dir, List<String> files) throws IOException {
        String[] names = getAssets().list(dir);
        if (names == null || names.length == 0) {
            if (!dir.equals("licenses")) files.add(dir);
            return;
        }
        for (String child : names) listFiles(dir + "/" + child, files);
    }

    private AlertDialog.Builder dialog() {
        return new AlertDialog.Builder(this, dark ? android.R.style.Theme_Material_Dialog_Alert
                : android.R.style.Theme_Material_Light_Dialog_Alert);
    }

    private void showText(String title, String message) {
        dialog().setTitle(title).setMessage(message).setPositiveButton("关闭", null).show();
    }

    private void toast(String message) {
        Toast.makeText(this, message, Toast.LENGTH_LONG).show();
    }

    private LinearLayout card(int top) {
        LinearLayout box = group(true);
        box.setBackground(round(card, 18));
        add(page, box, top);
        return box;
    }

    private void divider(LinearLayout box) {
        View rule = new View(this);
        rule.setBackgroundColor(line);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(MATCH_PARENT, dp(1));
        lp.setMargins(dp(16), 0, dp(16), 0);
        box.addView(rule, lp);
    }

    private LinearLayout group(boolean column) {
        LinearLayout view = new LinearLayout(this);
        view.setOrientation(column ? LinearLayout.VERTICAL : LinearLayout.HORIZONTAL);
        view.setBaselineAligned(false);
        if (!column) view.setGravity(Gravity.CENTER_VERTICAL);
        return view;
    }

    private TextView text(String content, int size, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(content);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setIncludeFontPadding(false);
        if (bold) view.setTypeface(Typeface.DEFAULT_BOLD);
        return view;
    }

    private GradientDrawable round(int color, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(dp(radius));
        return shape;
    }

    private RippleDrawable ripple(int color, int radius) {
        return new RippleDrawable(ColorStateList.valueOf(dark ? 0x20ffffff : 0x12000000),
                round(color, radius), null);
    }

    private static LinearLayout.LayoutParams flex() { return new LinearLayout.LayoutParams(0, WRAP_CONTENT, 1); }

    private void add(LinearLayout parent, View child, int top) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT);
        lp.topMargin = dp(top);
        parent.addView(child, lp);
    }

    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }
}
