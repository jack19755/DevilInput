// SPDX-License-Identifier: GPL-3.0-or-later
package org.devilinput.ime;

import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.view.HapticFeedbackConstants;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.widget.Button;

/** Insets belong to the drawn cap, keeping gaps part of the touch target. */
final class Keys extends View {
    static final int NORMAL = 0, TOOL = 1, ACTION = 2, BAR = 3, ACTIVE = 4;
    private final Keyboard deck;
    private final String label, corner, action, hold;
    private final int style;
    private final float font;
    private final Paint ink = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF box = new RectF();
    private final Path path = new Path();
    private final Drawable brand;
    private float x, y, anchor;
    private boolean moved, sliding, cancelled;
    private final Runnable repeat = new Runnable() {
        @Override public void run() {
            if (!isPressed() || cancelled || !isAttachedToWindow()) return;
            moved = true;
            if ("del".equals(action) && deck.isComposing()) {
                deck.press("clear");
                return;
            }
            deck.press(hold);
            if ("del".equals(hold)) postDelayed(this, 70);
        }
    };

    Keys(Keyboard deck, String label, String alt, String action, String hold, int style, int font) {
        super(deck.getContext());
        this.deck = deck;
        this.label = label;
        brand = "@settings".equals(label) ? getContext().getDrawable(R.drawable.devil) : null;
        corner = alt;
        this.action = action;
        this.hold = hold;
        this.style = style;
        this.font = font;
        setClickable(true);
        setFocusable(true);
        setContentDescription(description(label));
        if (hold != null) setOnLongClickListener(v -> {
            deck.press("del".equals(hold) && deck.isComposing() ? "clear" : hold);
            return true;
        });
    }

    private static String description(String label) {
        switch (label) {
            case "@del": return "删除";
            case "@shift": return "大写";
            case "@caps": return "取消大写锁定";
            case "@space": return "空格";
            case "@enter": return "换行";
            case "@face": return "表情";
            case "@hide": return "收起键盘";
            case "@more": return "展开候选";
            case "@less": return "收起候选";
            case "@left": return "光标左移";
            case "@right": return "光标右移";
            case "@settings": return "键盘设置";
            case "@switch": return "切换输入法";
            case "@lang": return "中英文切换";
            default: return label;
        }
    }

    @Override public CharSequence getAccessibilityClassName() { return Button.class.getName(); }
    @Override public boolean performClick() {
        super.performClick();
        deck.press(action);
        return true;
    }
    @Override public boolean onTouchEvent(MotionEvent event) {
        float px = event.getX(), py = event.getY();
        switch (event.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                x = anchor = px; y = py;
                cancelled = moved = sliding = false;
                setPressed(true);
                invalidate();
                if (deck.haptic) performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
                if (hold != null) postDelayed(repeat, ViewConfiguration.getLongPressTimeout());
                break;
            case MotionEvent.ACTION_MOVE:
                if (cancelled) break;
                if ("space".equals(action) && !deck.isComposing()
                        && (!moved || sliding) && (sliding || Math.abs(px-x) > Math.abs(py-y))) {
                    int steps = (int)((px-anchor) / deck.dp(15));
                    if (steps != 0) {
                        moved = sliding = true;
                        removeCallbacks(repeat);
                        anchor += steps * deck.dp(15);
                        for (int i = 0; i < Math.min(Math.abs(steps), 12); ++i)
                            deck.press(steps < 0 ? "left" : "right");
                    }
                } else if (!moved && "del".equals(action) && deck.isComposing() && px < x - deck.dp(34)) {
                    removeCallbacks(repeat);
                    moved = true;
                    deck.press("clear");
                } else if (!moved && hold != null && hold.startsWith("out:")
                        && y-py > deck.dp(24) && y-py > Math.abs(px-x)) {
                    removeCallbacks(repeat);
                    moved = true;
                    deck.press(hold);
                } else if (px < -deck.dp(20) || px > getWidth() + deck.dp(20)
                        || py < -deck.dp(22) || py > getHeight() + deck.dp(22)) {
                    cancel();
                }
                break;
            case MotionEvent.ACTION_UP:
                boolean click = !cancelled && !moved && isPressed();
                cancel();
                if (click) performClick();
                break;
            case MotionEvent.ACTION_CANCEL: cancel(); break;
        }
        return true;
    }
    private void cancel() {
        cancelled = true;
        removeCallbacks(repeat);
        setPressed(false);
        invalidate();
    }
    @Override protected void onDetachedFromWindow() {
        cancel();
        super.onDetachedFromWindow();
    }

    @Override protected void onDraw(Canvas c) {
        float w = getWidth(), h = getHeight(), d = deck.density;
        boolean bar = style == BAR;
        float mx = (w < 50*d ? 2.0f : 2.65f)*d, my = 2.9f*d, r = 9*d;
        int fill = style == TOOL ? deck.special : style == ACTION ? deck.accent
                : style == ACTIVE ? deck.selected : deck.white;
        int fg = style == ACTION ? Color.WHITE : style == ACTIVE ? deck.hot : deck.text;
        if (isPressed()) { fill = deck.pressed; fg = deck.text; }
        if (!bar || isPressed()) {
            if (!bar) {
                ink.setColor(deck.shadow);
                box.set(mx, my + d, w-mx, h-my + d);
                c.drawRoundRect(box, r, r, ink);
            }
            ink.setColor(fill);
            box.set(mx, my, w-mx, h-my);
            c.drawRoundRect(box, r, r, ink);
        }
        if (brand != null) {
            int side = Math.round(Math.min(27*d, Math.min(w,h)*.66f));
            int l = (getWidth()-side)/2, t = (getHeight()-side)/2;
            brand.setBounds(l,t,l+side,t+side);
            brand.draw(c);
            return;
        }
        if (corner != null) {
            ink.setTypeface(Typeface.DEFAULT);
            ink.setTextSize(Math.min(h * .20f, 11*d));
            ink.setTextAlign(Paint.Align.RIGHT);
            ink.setColor(deck.muted);
            c.drawText(corner, w - mx - 6*d, my + ink.getTextSize() + d, ink);
        }
        if (label.startsWith("@") && label.length() > 1) {
            if (label.equals("@lang")) {
                ink.setTypeface(Typeface.DEFAULT);
                ink.setTextAlign(Paint.Align.CENTER);
                ink.setTextSize(Math.min(w*.275f,17*d));
                float baseline = h*.5f - (ink.ascent() + ink.descent())/2;
                ink.setColor(deck.mode.equals("zh") ? deck.hot : fg);
                c.drawText("中",w*.5f-ink.getTextSize()*.67f,baseline,ink);
                ink.setColor(deck.muted);
                c.drawText("/",w*.5f,baseline,ink);
                ink.setColor(deck.mode.equals("en") ? deck.hot : fg);
                c.drawText("英",w*.5f+ink.getTextSize()*.67f,baseline,ink);
                return;
            }
            float scale = Math.min(d, Math.min(w/31f, h/33f));
            c.save();
            c.translate(w/2f, h/2f);
            c.scale(scale, scale);
            icon(c, style == BAR ? deck.icon : fg);
            c.restore();
        } else {
            ink.setColor(fg);
            ink.setTypeface(style == NORMAL && corner != null ? deck.medium : Typeface.DEFAULT);
            ink.setTextAlign(Paint.Align.CENTER);
            ink.setTextSize(Math.min(font*d, h*.49f));
            float measured = ink.measureText(label);
            if (measured > w - mx*2 - 5*d)
                ink.setTextSize(ink.getTextSize() * (w - mx*2 - 5*d) / measured);
            float baseline = h*.5f - (ink.ascent() + ink.descent())/2 + (corner == null ? 0 : 2.0f*d);
            c.drawText(label, w*.5f, baseline, ink);
        }
    }

    private void icon(Canvas c, int fg) {
        ink.setStyle(Paint.Style.STROKE);
        ink.setStrokeWidth(1.7f);
        ink.setStrokeJoin(Paint.Join.ROUND);
        ink.setStrokeCap(Paint.Cap.ROUND);
        ink.setColor(fg);
        path.reset();
        switch (label) {
            case "@del":
                path.moveTo(-12,0);path.lineTo(-5,-8);path.lineTo(11,-8);path.lineTo(11,8);
                path.lineTo(-5,8);path.close();
                path.moveTo(-1,-3);path.lineTo(5,3);
                path.moveTo(-1,3);path.lineTo(5,-3);
                break;
            case "@space":
                ink.setColor(deck.muted);
                path.moveTo(-16,0);path.lineTo(-16,4);path.lineTo(16,4);path.lineTo(16,0);
                break;
            case "@enter":
                ink.setStrokeWidth(2);
                path.moveTo(10,-6);path.lineTo(10,3);path.lineTo(-10,3);
                path.moveTo(-5,-2);path.lineTo(-10,3);path.lineTo(-5,8);
                break;
            case "@caps": case "@shift":
                path.moveTo(-10,1);path.lineTo(0,-9);path.lineTo(10,1);path.lineTo(5,1);
                path.lineTo(5,8);path.lineTo(-5,8);path.lineTo(-5,1);path.close();
                if (label.equals("@caps")) c.drawLine(-6,11,6,11,ink);
                break;
            case "@face":
                c.drawCircle(0,0,9.5f,ink);
                c.drawLine(-3.5f,-3,-3.5f,-1.5f,ink);
                c.drawLine(3.5f,-3,3.5f,-1.5f,ink);
                path.moveTo(-4,3);path.quadTo(0,7,4,3);
                break;
            case "@switch":
                box.set(-11,-7.5f,11,7.5f);
                c.drawRoundRect(box,2,2,ink);
                for (int i = -6; i <= 6; i+=4) for (int j = -3; j <= 0; j+=3) c.drawPoint(i,j,ink);
                c.drawLine(-4,4,4,4,ink);
                break;
            case "@hide":
                c.drawLine(-8,-5,8,-5,ink);
                path.moveTo(-8,0);path.lineTo(0,7);path.lineTo(8,0);
                break;
            case "@more": case "@less":
                int m = label.equals("@more") ? 1 : -1;
                path.moveTo(-7,-3*m);path.lineTo(0,4*m);path.lineTo(7,-3*m);
                break;
            case "@left": case "@right":
                int dir = label.equals("@left") ? -1 : 1;
                path.moveTo(-7*dir,0);path.lineTo(8*dir,0);
                path.moveTo(2*dir,-6);path.lineTo(8*dir,0);path.lineTo(2*dir,6);
                break;
        }
        c.drawPath(path,ink);
        ink.setStyle(Paint.Style.FILL);
    }
}
