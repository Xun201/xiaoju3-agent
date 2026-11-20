package com.xun.xiaoju3;

import android.app.Activity;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.PixelFormat;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.os.Build;
import android.provider.Settings;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.TextView;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/**
 * 「接管态」悬浮窗（2026-11-20 老板构想：学豆包手机的 AI 代操作观感）。
 *
 * 只做显示，不碰任何 App、不点任何按钮、不读屏幕内容：
 *   • 屏幕四边亮起一圈呼吸光晕（表示小橘正在接管）；
 *   • 顶部胶囊写状态文字（如「小橘正在操作 · 储蓄卡还款」）；
 *   • 胶囊右侧「停手」一点即撤，并回传 JS 事件 takeoverCancelled。
 *
 * 权限：需要 SYSTEM_ALERT_WINDOW（悬浮窗），由用户在系统设置里授予；
 * 未授予时 show() 返回 ok=false + reason，绝不静默失败。
 */
@CapacitorPlugin(name = "TakeoverOverlay")
public class TakeoverOverlayPlugin extends Plugin {

    private WindowManager windowManager;
    private View overlay;
    private FrameLayout root;
    private GlowBorderView border;

    @PluginMethod
    public void canShow(PluginCall call) {        JSObject ret = new JSObject();
        boolean ok = canDrawOverlays();
        ret.put("ok", ok);
        if (!ok) {
            ret.put("reason", "未授予悬浮窗权限，请在系统设置里允许「显示在其他应用上层」");
        }
        call.resolve(ret);
    }

    /** 代操作禁区判定（老板 2026-11-20 红线）：金融/支付类一律禁，没有例外通道。 */
    @PluginMethod
    public void checkPackage(PluginCall call) {
        String pkg = call.getString("packageName", "");
        JSObject ret = new JSObject();
        boolean blocked = GuardPolicy.isFinancial(pkg);
        ret.put("blocked", blocked);
        if (blocked) {
            ret.put("reason", GuardPolicy.reasonFor(pkg));
        }
        call.resolve(ret);
    }

    @PluginMethod
    public void show(PluginCall call) {
        String text = call.getString("text", "小橘正在操作");
        String tone = call.getString("tone", "active");   // active | paused | blocked
        // 金融红线：即使调用方说 active，只要目标包名命中禁区就强制转红
        String pkg = call.getString("packageName", "");
        if (GuardPolicy.isFinancial(pkg)) {
            tone = "blocked";
            text = GuardPolicy.reasonFor(pkg);
        }
        if (!canDrawOverlays()) {
            JSObject ret = new JSObject();
            ret.put("ok", false);
            ret.put("reason", "未授予悬浮窗权限，请在系统设置里允许「显示在其他应用上层」");
            call.resolve(ret);
            return;
        }
        try {
            showOverlay(text, tone);
            JSObject ret = new JSObject();
            ret.put("ok", true);
            call.resolve(ret);
        } catch (Exception e) {
            JSObject ret = new JSObject();
            ret.put("ok", false);
            ret.put("reason", "悬浮窗创建失败：" + e.getMessage());
            call.resolve(ret);
        }
    }

    @PluginMethod
    public void hide(PluginCall call) {
        removeOverlay();
        JSObject ret = new JSObject();
        ret.put("ok", true);
        call.resolve(ret);
    }

    private boolean canDrawOverlays() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) {
            return true;
        }
        return Settings.canDrawOverlays(getContext());
    }

    private void showOverlay(String text, String tone) {
        Activity activity = getActivity();
        removeOverlay();
        windowManager = (WindowManager) activity.getSystemService(Activity.WINDOW_SERVICE);

        root = new FrameLayout(activity);
        root.setClipChildren(false);

        // 四边光晕（不吃触摸，交给胶囊）
        border = new GlowBorderView(activity);
        border.setTone(tone);
        root.addView(border, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));

        // 顶部状态胶囊 + 停手
        FrameLayout.LayoutParams pillLp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT);
        pillLp.gravity = Gravity.TOP | Gravity.CENTER_HORIZONTAL;
        pillLp.topMargin = dp(56);
        root.addView(buildPill(activity, text, tone), pillLp);

        int type = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
                : WindowManager.LayoutParams.TYPE_PHONE;
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.MATCH_PARENT,
                type,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN
                        | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
                PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.START;
        windowManager.addView(root, lp);
    }

    private View buildPill(Activity activity, String text, String tone) {
        TextView pill = new TextView(activity);
        pill.setText(text + "   ● 停手");
        pill.setTextSize(13f);
        pill.setTextColor(Color.WHITE);
        pill.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        pill.setGravity(Gravity.CENTER_VERTICAL);
        pill.setPadding(dp(14), dp(9), dp(14), dp(9));
        int color;
        if ("blocked".equals(tone)) {
            color = 0xFFE0453F;          // 金融/高危：红
        } else if ("paused".equals(tone)) {
            color = 0xFFE8A33D;          // 需要人接管：琥珀
        } else {
            color = 0xFF2B6CFF;          // 正常接管：蓝
        }
        android.graphics.drawable.GradientDrawable bg =
                new android.graphics.drawable.GradientDrawable();
        bg.setColor(color);
        bg.setCornerRadius(dp(18));
        pill.setBackground(bg);
        pill.setElevation(dp(6));
        pill.setOnClickListener(v -> {
            removeOverlay();
            JSObject ret = new JSObject();
            ret.put("action", "stop");
            notifyListeners("takeoverCancelled", ret);
        });
        return pill;
    }

    private void removeOverlay() {
        if (overlay != null && windowManager != null) {
            try {
                windowManager.removeView(overlay);
            } catch (Exception ignored) {
            }
            overlay = null;
        }
        if (root != null && windowManager != null) {
            try {
                windowManager.removeView(root);
            } catch (Exception ignored) {
            }
            root = null;
            border = null;
        }
    }

    private int dp(int v) {
        return Math.round(getContext().getResources().getDisplayMetrics().density * v);
    }

    /** 四边呼吸光晕：透明内部 + 多层圆角描边叠加出「亮边」观感。 */
    private class GlowBorderView extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private String tone = "active";
        private long started = System.currentTimeMillis();

        GlowBorderView(Activity ctx) {
            super(ctx);
            paint.setStyle(Paint.Style.STROKE);
            setClickable(false);
            setFocusable(false);
        }

        void setTone(String tone) {
            this.tone = tone == null ? "active" : tone;
            invalidate();
        }

        @Override
        protected void onDraw(Canvas canvas) {
            int w = getWidth();
            int h = getHeight();
            int baseColor;
            if ("blocked".equals(tone)) {
                baseColor = 0xFFE0453F;
            } else if ("paused".equals(tone)) {
                baseColor = 0xFFE8A33D;
            } else {
                baseColor = 0xFF2B6CFF;
            }
            // 呼吸：0.65~1.0 之间缓慢起伏（3 秒一个来回）
            double phase = (System.currentTimeMillis() - started) % 3000 / 3000.0;
            float pulse = (float) (0.65 + 0.35 * (0.5 + 0.5 * Math.cos(phase * 2 * Math.PI)));
            float pad = dp(3);
            RectF rect = new RectF(pad, pad, w - pad, h - pad);
            float radius = dp(22);
            // 外层三次渐隐，做出光晕
            for (int i = 3; i >= 1; i--) {
                paint.setStrokeWidth(dp(2 + i * 3));
                paint.setColor(withAlpha(baseColor, (int) (28 * pulse * (4 - i) / 3.0)));
                canvas.drawRoundRect(rect, radius, radius, paint);
            }
            // 最内层实线
            paint.setStrokeWidth(dp(3));
            paint.setColor(withAlpha(baseColor, (int) (210 * pulse)));
            canvas.drawRoundRect(rect, radius, radius, paint);
            // 四角加亮
            paint.setStrokeWidth(dp(5));
            paint.setColor(withAlpha(baseColor, (int) (255 * pulse)));
            float c = dp(56);
            canvas.drawLine(pad, pad + radius, pad + c, pad, paint);
            canvas.drawLine(w - pad - c, pad, w - pad, pad + radius, paint);
            canvas.drawLine(pad, h - pad - radius, pad + c, h - pad, paint);
            canvas.drawLine(w - pad - c, h - pad, w - pad, h - pad - radius, paint);
            postInvalidateOnAnimation();
        }

        private int withAlpha(int color, int alpha) {
            return (color & 0x00FFFFFF) | ((alpha & 0xFF) << 24);
        }
    }
}
