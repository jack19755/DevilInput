// SPDX-License-Identifier: GPL-3.0-or-later
package org.devilinput.ime;

import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.Configuration;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.os.Build;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.widget.BaseAdapter;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.Locale;

import static org.devilinput.ime.Keys.*;
import static org.devilinput.ime.DevilService.*;

/** Input view only. The service owns the editor, query generation and commits. */
final class Keyboard extends LinearLayout {
    private final DevilService service;
    final float density;
    final Typeface medium = Typeface.create("sans-serif-medium", Typeface.NORMAL);
    private final LinearLayout top, body;
    private LinearLayout side;
    private ScrollView sideScroll;
    private ListView lower;
    private Conversion current;
    private boolean composing, expanded, sensitive, shift, caps;
    private long shiftTime;
    private int rowHeight, toolbarHeight, background;
    private int leftInset, rightInset, bottomInset;
    private String enter;
    private String lastPreview, lastLock;
    private TextView pendingNotice;
    private final Runnable announceDelay = () -> {
        if (pendingNotice != null) pendingNotice.setText("正在加载本地候选…");
    };
    String mode;
    boolean haptic;
    int white, text, muted, special, accent, pressed, shadow, hot, icon, selected;

    Keyboard(DevilService service) {
        super(service);
        this.service = service;
        density = getResources().getDisplayMetrics().density;
        setOrientation(VERTICAL);
        setLayoutDirection(LAYOUT_DIRECTION_LTR);
        setMotionEventSplittingEnabled(true);
        top = column();
        body = column();
        // A keyboard must never restore another editor's transient UI.
        setSaveEnabled(false);
        setSaveFromParentEnabled(false);
        setImportantForAutofillIfSupported();
        addView(top);
        addView(body);
        // With target SDK 35, the IME window also draws under the navigation
        // bar. Keep every key above it without padding older inset windows twice.
        if (Build.VERSION.SDK_INT >= 35) {
            setOnApplyWindowInsetsListener((view, insets) -> {
                WindowInsets original = view.getRootWindowInsets();
                android.graphics.Insets area = (original == null ? insets : original)
                        .getInsets(WindowInsets.Type.navigationBars() | WindowInsets.Type.displayCutout());
                leftInset = area.left;
                rightInset = area.right;
                bottomInset = area.bottom;
                setPadding(leftInset, 0, rightInset, dp(5) + bottomInset);
                return insets;
            });
        }
    }

    private void setImportantForAutofillIfSupported() {
        if (Build.VERSION.SDK_INT >= 26)
            setImportantForAutofill(IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        if (Build.VERSION.SDK_INT >= 30)
            setImportantForContentCapture(IMPORTANT_FOR_CONTENT_CAPTURE_NO_EXCLUDE_DESCENDANTS);
    }

    @Override protected void onAttachedToWindow() {
        super.onAttachedToWindow();
        if (Build.VERSION.SDK_INT >= 35) requestApplyInsets();
    }

    int dp(float value) { return Math.round(value * density); }
    private LinearLayout line(int direction) {
        LinearLayout group = new LinearLayout(service);
        group.setOrientation(direction);
        group.setBaselineAligned(false);
        return group;
    }
    private LinearLayout column() { return line(VERTICAL); }
    private LinearLayout row() { return line(HORIZONTAL); }
    private static final int MATCH = LayoutParams.MATCH_PARENT, WRAP = LayoutParams.WRAP_CONTENT;
    private void add(LinearLayout parent, View child, float weight) {
        parent.addView(child, new LayoutParams(0, MATCH, weight));
    }
    private LinearLayout next(LinearLayout parent) {
        LinearLayout strip = row();
        parent.addView(strip, MATCH, rowHeight);
        return strip;
    }

    void configure(String mode, boolean sensitive, String enter) {
        discardPendingNotice();
        this.enter = enter == null ? "@enter" : enter;
        this.mode = mode;
        this.sensitive = sensitive;
        shift = caps = expanded = false;
        lower = null;
        lastPreview = lastLock = "";
        current = null;
        composing = false;
        side = null;
        sideScroll = null;
        SharedPreferences pref = service.getSharedPreferences("keyboard", 0);
        int theme = pref.getInt("theme",0);
        haptic = pref.getBoolean("haptic",true);
        Configuration conf = getResources().getConfiguration();
        boolean night = theme == 2 || theme == 0 &&
                (conf.uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        boolean landscape = conf.orientation == Configuration.ORIENTATION_LANDSCAPE;
        background = night ? 0xff191b21 : 0xffe8ebf0;
        text = night ? 0xfff3f4f8 : 0xff1c2230;
        muted = night ? 0xffb1b6c1 : 0xff626c7c;
        icon = night ? 0xffd7dce4 : 0xff495566;
        white = night ? 0xff373b45 : 0xffffffff;
        special = night ? 0xff272b33 : 0xffd2d8e1;
        shadow = night ? 0xff0c0e13 : 0xffbcc4d0;
        pressed = night ? 0xff666d7a : 0xffbdc7d4;
        accent = night ? 0xffcc4324 : 0xffe54a27;
        selected = night ? 0xff583026 : 0xffffe4d9;
        hot = night ? 0xffff9475 : 0xffc53a17;
        setBackgroundColor(background);
        int prefHeight = Math.max(0, Math.min(2, pref.getInt("height",1)));
        int toolbarDp = landscape ? 42 : 56;
        int max = Math.max(34,(int)((conf.screenHeightDp * (landscape ? .62f : .53f) - toolbarDp - 5) / 4));
        rowHeight = dp(Math.min(max, (landscape ? 36 : 51) + prefHeight*(landscape ? 4 : 7)));
        toolbarHeight = dp(toolbarDp);
        top.setLayoutParams(new LayoutParams(MATCH,toolbarHeight));
        body.setLayoutParams(new LayoutParams(MATCH,4*rowHeight));
        body.setPadding(dp(2),0,dp(2),0);
        body.removeAllViews();
        setPadding(leftInset,0,rightInset,dp(5) + bottomInset);
        if (mode.equals(ZH)) chinese();
        else if (mode.equals(EN)) english();
        else if (mode.equals(NUM)) numbers();
        else symbols(mode.equals(EMOJI) ? 3 : sensitive ? 1 : 0);
        toolbar();
    }

    boolean isComposing() { return composing; }
    private Keys k(String label, String code, int type, int size) {
        return new Keys(this,label,null,code,"del".equals(code) ? "del" : null,type,size);
    }
    private Keys literal(String label) { return k(label,"out:"+label,NORMAL,21); }
    private Keys space() { return new Keys(this,"@space","0","space","out:0",NORMAL,18); }
    private Keys enter() { return k(enter,"enter",ACTION,17); }
    private Keys backspace() { return k("@del","del",TOOL,17); }
    private Keys language() {
        if (sensitive) return k("123", "mode:num", TOOL, 17);
        return k("@lang", "mode:"+(mode.equals(ZH) ? EN : ZH), TOOL, 16);
    }
    private void toolbar() {
        top.removeAllViews();
        LinearLayout actions = row();
        top.addView(actions,MATCH,MATCH);
        add(actions,k("@settings","settings",BAR,15),1);
        add(actions,k("@switch","picker",BAR,15),1);
        if (!sensitive) add(actions,k("@face", mode.equals(EMOJI) ? "mode:back" : "mode:emoji",BAR,15),1);
        else {
            // No history, emoji picker or language suggestions in password fields.
            TextView label = text("密码",13,muted);
            label.setContentDescription("密码键盘");
            add(actions,label,1);
        }
        // Group editing shortcuts separately from keyboard controls.
        add(actions,new View(service),.40f);
        add(actions,k("@left","left",BAR,15),1);
        add(actions,k("@right","right",BAR,15),1);
        add(actions,k("@hide","hide",BAR,15),1);
    }

    private GradientDrawable round(int fill, int radius) {
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(fill);
        bg.setCornerRadius(dp(radius));
        return bg;
    }
    private TextView text(String s, int size, int color) {
        TextView t = new TextView(service);
        t.setText(s);
        t.setTextColor(color);
        t.setTextSize(TypedValue.COMPLEX_UNIT_DIP,size);
        t.setGravity(Gravity.CENTER);
        t.setSingleLine(true);
        t.setIncludeFontPadding(false);
        return t;
    }
    private void clickable(TextView t, int normal, Runnable callback) {
        StateListDrawable bg = new StateListDrawable();
        bg.addState(new int[]{android.R.attr.state_pressed},round(pressed,6));
        bg.addState(new int[]{},round(normal,6));
        t.setBackground(bg);
        t.setOnClickListener(v -> {
            if (haptic) v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
            callback.run();
        });
        t.setFocusable(true);
    }

    private void chinese() {
        LinearLayout block = row();
        body.addView(block,MATCH,4*rowHeight);
        LinearLayout grid = column();
        add(block,grid, 83);
        LinearLayout tall = row();
        grid.addView(tall,MATCH,3*rowHeight);
        FrameLayout rail = new FrameLayout(service);
        add(tall,rail,16);
        rail.setPadding(dp(2.5f),dp(3),dp(2.5f),dp(3));
        sideScroll = new ScrollView(service);
        sideScroll.setBackground(round(special,9));
        sideScroll.setOverScrollMode(OVER_SCROLL_IF_CONTENT_SCROLLS);
        sideScroll.setVerticalScrollBarEnabled(false);
        side = column();
        sideScroll.addView(side,MATCH,WRAP);
        rail.addView(sideScroll,MATCH,MATCH);
        punctuation();
        LinearLayout keypad = column();
        add(tall,keypad,67);
        String[] keys = {"分词", "ABC","DEF","GHI","JKL","MNO","PQRS","TUV","WXYZ"};
        for (int n = 0; n < 9; n+=3) {
            LinearLayout strip = next(keypad);
            for (int i = n; i < n+3; ++i) {
                String digit = Integer.toString(i+1);
                add(strip,new Keys(this,keys[i],digit,"digit:"+digit,"out:"+digit,NORMAL,
                        i == 0 ? 17 : keys[i].length() > 3 ? 18 : 19),1);
            }
        }
        LinearLayout bottom = next(grid);
        add(bottom,k("符","mode:sym",TOOL,17),16);
        add(bottom,k("123","mode:num",TOOL,17),18);
        add(bottom,space(),31);
        add(bottom,language(),18);
        LinearLayout right = column();
        add(block,right,17);
        right.addView(backspace(),MATCH,rowHeight);
        right.addView(k("重输","clear",TOOL,16),MATCH,rowHeight);
        right.addView(enter(),MATCH,rowHeight*2);
    }

    private void punctuation() {
        if (side == null) return;
        side.removeAllViews();
        sideScroll.scrollTo(0,0);
        String[] values = {"，","。","？","！","、","～","：","；","…","@"};
        for (String value : values) {
            TextView t = text(value,21,text);
            clickable(t,0,() -> press("out:"+value));
            if ("，。、".contains(value)) t.setPadding(dp(10),0,0,dp(9));
            if ("？！：；".contains(value)) t.setPadding(dp(10),0,0,0);
            side.addView(t,MATCH,(3*rowHeight-dp(6))/4);
        }
    }

    private void readings(Conversion words,String lock) {
        if (side == null) return;
        side.removeAllViews();
        sideScroll.scrollTo(0,0);
        if (words == null) return;
        int n = 0;
        for (String phonetic : words.readings) {
            boolean active = phonetic.equals(lock);
            int h = (3*rowHeight-dp(6))/4;
            TextView t = text(phonetic, phonetic.length() > 5 ? 12 : 15, active ? hot : text);
            t.setSelected(active);
            if (active) t.setTypeface(medium);
            int capacity = Math.max(dp(28), sideScroll.getWidth() > 0 ? sideScroll.getWidth()-dp(4) : dp(44));
            t.setTextScaleX(Math.min(1f,capacity/Math.max(1,t.getPaint().measureText(phonetic))));
            clickable(t,active ? selected : 0,() -> service.filter(phonetic));
            side.addView(t, MATCH, h);
            if (active && n>3) {
                int y = (n-2)*h;
                sideScroll.post(() -> {
                    if (sideScroll != null && t.getParent() == side) sideScroll.scrollTo(0,y);
                });
            }
            n++;
        }
    }

    private void discardPendingNotice() {
        removeCallbacks(announceDelay);
        pendingNotice = null;
    }

    @Override protected void onDetachedFromWindow() {
        discardPendingNotice();
        super.onDetachedFromWindow();
    }

    private void closeMore() {
        if (lower != null) {
            lower.setAdapter(null);
            body.removeView(lower);
            lower = null;
        }
        if (body.getChildCount()>0) body.getChildAt(0).setVisibility(VISIBLE);
    }

    void idle() {
        if (!composing) return;
        discardPendingNotice();
        composing = false;
        current = null;
        expanded = false;
        lastPreview = lastLock = "";
        closeMore();
        toolbar();
        punctuation();
    }
    void notice(String message) {
        idle();
        discardPendingNotice();
        top.removeAllViews();
        top.addView(text(message,14,hot), MATCH, MATCH);
    }
    void composing(String display, Conversion words, String locked) {
        if (!mode.equals(ZH) || sensitive) return;
        discardPendingNotice();
        lastPreview = display;
        lastLock = locked;
        composing = true;
        current = words;
        // Never leave the previous composition's readings or choices clickable
        // between an edit and its asynchronous result.
        readings(words, locked);
        if (words != null && words.choices.isEmpty()) {
            expanded = false;
            closeMore();
        }
        top.removeAllViews();
        LinearLayout bar = row();
        top.addView(bar,MATCH,MATCH);
        if (expanded) {
            TextView spelling = text(display,16,icon);
            spelling.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
            spelling.setPadding(dp(13),0,dp(6),0);
            spelling.setEllipsize(TextUtils.TruncateAt.START);
            add(bar,spelling,1);
            bar.addView(k("重输","clear",BAR,15),dp(55),MATCH);
            bar.addView(k("@del","del",BAR,16),dp(48),MATCH);
            bar.addView(k("@less","expand",BAR,16),dp(45),MATCH);
            showMore(words);
            return;
        }
        LinearLayout left = column();
        add(bar,left,1);
        boolean compact = toolbarHeight < dp(50);
        TextView preview = text(display,compact ? 12 : 14,icon);
        preview.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        preview.setPadding(dp(13),0,dp(6),0);
        preview.setEllipsize(TextUtils.TruncateAt.START);
        left.addView(preview,MATCH,compact ? dp(16) : dp(20));
        if (words == null) {
            pendingNotice = text("",13,muted);
            pendingNotice.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
            pendingNotice.setPadding(dp(13),0,dp(6),0);
            left.addView(pendingNotice,MATCH,MATCH);
            postDelayed(announceDelay,250);
            bar.addView(k("@more","expand",BAR,16),dp(48),MATCH);
            return;
        }
        HorizontalScrollView scroll = new HorizontalScrollView(service);
        scroll.setHorizontalScrollBarEnabled(false);
        left.addView(scroll,MATCH,MATCH);
        LinearLayout choices = row();
        scroll.addView(choices, WRAP,MATCH);
        int i = 0;
        for (Conversion.Choice choice : words.choices) {
            if (i >= 25) break;
            TextView item = option(choice,i++ == 0);
            choices.addView(item,WRAP,MATCH);
        }
        if (i == 0) {
            choices.addView(text("   请选择其他拼音或重输",13,muted),WRAP,MATCH);
            bar.addView(k("重输","clear",BAR,15),dp(55),MATCH);
        } else {
            bar.addView(k("@more","expand",BAR,16),dp(48),MATCH);
        }
    }

    private TextView option(Conversion.Choice word, boolean first) {
        TextView item = text(word.text,20,first ? hot : text);
        item.setTypeface(first ? medium : Typeface.DEFAULT);
        item.setPadding(dp(13),0,dp(13),0);
        item.setMinWidth(dp(48));
        clickable(item,0,() -> service.choose(word));
        return item;
    }

    private void showMore(Conversion words) {
        if (lower == null) {
            lower = new ListView(service);
            lower.setItemsCanFocus(true);
            lower.setDivider(null);
            lower.setSelector(new android.graphics.drawable.ColorDrawable(0));
            body.getChildAt(0).setVisibility(GONE);
            body.addView(lower,MATCH,MATCH);
        }
        lower.setAdapter(words == null ? null : new CandidateRows(words));
    }

    /** Only inflate visible rows, even when several hundred alternatives exist. */
    private final class CandidateRows extends BaseAdapter {
        private final Conversion words;
        private final ArrayList<Integer> breaks = new ArrayList<>();
        private final int[] widths;
        private final int available;

        CandidateRows(Conversion words) {
            this.words = words;
            int width = getWidth() > 0 ? getWidth() : getResources().getDisplayMetrics().widthPixels;
            available = Math.max(dp(48),width-leftInset-rightInset-dp(10));
            Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
            paint.setTextSize(dp(20));
            widths = new int[words.choices.size()];
            breaks.add(0);
            int x = 0;
            for (int i=0; i<widths.length; ++i) {
                paint.setTypeface(i == 0 ? medium : Typeface.DEFAULT);
                int measured = (int)Math.ceil(paint.measureText(words.choices.get(i).text));
                int size = Math.min(available,Math.max(dp(50),measured+dp(28)));
                if (x + size > available) {
                    breaks.add(i);
                    x = 0;
                }
                widths[i] = size;
                x += size;
            }
            breaks.add(widths.length);
        }
        @Override public int getCount() { return breaks.size()-1; }
        @Override public Object getItem(int position) { return words.choices.get(breaks.get(position)); }
        @Override public long getItemId(int position) { return position; }
        @Override public boolean isEnabled(int position) { return false; }
        @Override public boolean areAllItemsEnabled() { return false; }
        @Override public View getView(int position, View recycled, ViewGroup parent) {
            LinearLayout strip = recycled instanceof LinearLayout ? (LinearLayout)recycled : row();
            strip.removeAllViews();
            int start = breaks.get(position), stop = breaks.get(position+1);
            float stretch = position == getCount()-1 ? 0 : 1;
            for (int i=start; i<stop; ++i) {
                TextView item = option(words.choices.get(i),i == 0);
                item.setMinHeight(dp(46));
                if (widths[i] == available) {
                    // Full sentences should stay legible when wider than one line.
                    item.setSingleLine(false);
                    item.setPadding(dp(12),dp(8),dp(12),dp(8));
                }
                strip.addView(item,new LayoutParams(widths[i],WRAP,stretch));
            }
            return strip;
        }
    }

    private void english() {
        body.removeAllViews();
        String[] letters = {"qwertyuiop","asdfghjkl","zxcvbnm"};
        for (int i = 0; i < letters.length; i++) {
            LinearLayout strip = next(body);
            if (i==1) add(strip,new View(service),.5f);
            if (i==2) add(strip,k(caps ? "@caps" : "@shift","shift",shift ? ACTIVE : TOOL,18),1.5f);
            String chars = shift ? letters[i].toUpperCase(Locale.ROOT) : letters[i];
            for (int t=0;t<chars.length();t++) {
                String alt = i == 0 ? String.valueOf((t+1)%10) : null;
                String glyph = chars.substring(t,t+1);
                add(strip,new Keys(this,glyph,alt,"out:"+glyph,alt == null ? null : "out:"+alt,NORMAL,20),1);
            }
            if (i==1) add(strip,new View(service),.5f);
            if (i==2) add(strip,backspace(),1.5f);
        }
        LinearLayout bottom = next(body);
        add(bottom,k("符","mode:sym",TOOL,17),1.25f);
        add(bottom,k("123","mode:num",TOOL,16),1.32f);
        add(bottom,literal(","),.9f);
        add(bottom,space(),3.15f);
        add(bottom,literal("."),.9f);
        if (!sensitive) add(bottom,language(),1.6f);
        else add(bottom,literal("@"),1);
        add(bottom,enter(),1.5f);
    }

    private void numbers() {
        String[] sideKeys = {"+","-","*"};
        for (int n=0; n<3; ++n) {
            LinearLayout strip = next(body);
            add(strip,literal(sideKeys[n]),16);
            for (int i=1;i<=3;i++) add(strip,literal(Integer.toString(n*3+i)),22.33f);
            add(strip,n==0 ? backspace() : literal(n == 1 ? "#" : "/"),17);
        }
        LinearLayout bottom = next(body);
        add(bottom,k("符","mode:sym",TOOL,17),16);
        add(bottom,k("返回","mode:back",TOOL,16),22.33f);
        add(bottom,literal("0"),22.33f);
        add(bottom,literal("."),22.33f);
        add(bottom,enter(),17);
    }

    private static final String[][] PAGES = {
        {"， 。 ？ ！ 、 ： ； ～", "“ ” ‘ ’ （ ） 《 》", "【 】 … — · ￥ ％ ……"},
        {", . ? ! @ # $ %","& * - _ = + / \\",": ; ' \" ( ) [ ]"},
        {"< > { } | ~ ^ `","× ÷ ± ≈ ≠ ≤ ≥ °","¥ € £ © ® ™ ㎡ √"},
        {"😊 😂 😅 😍 🥰 😘 😭 🤣","👍 👏 🙏 😁 😃 😎 🤔 😋","❤️ 🌹 🎉 💪 👌 😆 😳 😀"}
    };
    private void symbols(int page) {
        body.removeAllViews();
        for (String row : PAGES[page]) {
            LinearLayout strip = next(body);
            for (String s : row.split(" ")) add(strip,literal(s),1);
        }
        LinearLayout bottom = next(body);
        add(bottom,k("返回","mode:back",TOOL,15),1.25f);
        String[] names = {"中文","英文","数学","表情"};
        for (int i=sensitive?1:0; i < (sensitive?3:4); ++i)
            add(bottom,k(names[i],"symbols:"+i,page==i ? ACTIVE : TOOL,15),1);
        add(bottom,space(),1.2f);
        add(bottom,backspace(),1.2f);
    }

    void press(String action) {
        if ("settings".equals(action)) {
            service.key("hide");
            service.startActivity(new Intent(service,SetupActivity.class)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP));
        } else if ("shift".equals(action)) {
            long now = android.os.SystemClock.uptimeMillis();
            if (shift && !caps && now - shiftTime < 420) caps = true;
            else { caps = false; shift = !shift; }
            shiftTime = now;
            english();
        } else if (action.startsWith("symbols:")) {
            symbols(Integer.parseInt(action.substring(8)));
        } else if ("expand".equals(action)) {
            expanded = !expanded;
            if (!expanded) closeMore();
            composing(lastPreview,current,lastLock);
            if (expanded) service.expand();
        } else {
            service.key(action);
            if (mode.equals(EN) && shift && !caps && action.startsWith("out:")) {
                shift = false;
                english();
            }
        }
    }
}
