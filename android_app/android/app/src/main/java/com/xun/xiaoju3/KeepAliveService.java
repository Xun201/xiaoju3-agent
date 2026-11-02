package com.xun.xiaoju3;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;
import androidx.core.app.NotificationCompat;
import androidx.core.app.ServiceCompat;
import androidx.core.content.ContextCompat;

/**
 * KeepAliveService —— 小橘后台保活前台服务（2026-11-02 真机三连案 #379 提前落地）。
 *
 * 机制：前台服务把进程优先级提到 foreground → 系统不冻结进程（App Freezer
 * 豁免）→ WebView 的事件驱动 JS（WSS onmessage/服务器 ping 的 pong 回包）
 * 在后台继续执行 → 与电脑端的加密隧道长连存活（微信同款路线）。
 *
 * Android 14（targetSdk 34）合规：
 *  - Manifest：FOREGROUND_SERVICE + FOREGROUND_SERVICE_DATA_SYNC + WAKE_LOCK
 *  - service 声明 android:foregroundServiceType="dataSync"
 *  - startForeground 显式带类型（ServiceCompat，API 29+ 分支）
 *  - 常驻通知为系统硬性规定（队长已知悉；用户拒 POST_NOTIFICATIONS 时通知
 *    隐藏但服务仍活，状态栏仍显示"应用正在运行"小芯片——均属系统行为）。
 *
 * WakeLock：partial（息屏保 CPU）——start 时获取、stop/destroy 释放，
 * 仅在中继开启期间持有（用户关中继即彻底释放，不偷偷耗电）。
 */
public class KeepAliveService extends Service {

    public static final String CHANNEL_ID = "xj3_keepalive";
    public static final int NOTIF_ID = 39001;
    private static final String ACTION_STOP = "com.xun.xiaoju3.KEEPALIVE_STOP";
    private PowerManager.WakeLock wakeLock;

    @Override
    public IBinder onBind(Intent intent) {
        return null;   // 纯启动式服务
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            stopKeepAlive();
            stopSelf();
            return START_NOT_STICKY;
        }
        startForegroundWithNotification();
        acquireWakeLock();
        return START_STICKY;   // 进程被回收后系统尝试重建（重建路径=再走 start）
    }

    private void startForegroundWithNotification() {
        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && nm != null
                && nm.getNotificationChannel(CHANNEL_ID) == null) {
            NotificationChannel ch = new NotificationChannel(
                    CHANNEL_ID, "后台连接保活", NotificationManager.IMPORTANCE_LOW);
            ch.setDescription("小橘与电脑端连接的后台保活通知（安卓前台服务硬性要求）");
            ch.setShowBadge(false);
            nm.createNotificationChannel(ch);
        }

        Intent open = new Intent(this, MainActivity.class);
        open.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP);
        int piFlags = PendingIntent.FLAG_UPDATE_CURRENT
                | (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M ? PendingIntent.FLAG_IMMUTABLE : 0);
        PendingIntent contentPi = PendingIntent.getActivity(this, 0, open, piFlags);

        Notification notif = new NotificationCompat.Builder(this, CHANNEL_ID)
                .setSmallIcon(android.R.drawable.stat_notify_sync_noanim)
                .setContentTitle("小橘正在后台运行")
                .setContentText("保持与电脑端的加密连接（切后台/息屏不断线）")
                .setOngoing(true)
                .setContentIntent(contentPi)
                .setPriority(NotificationCompat.PRIORITY_LOW)
                .build();

        // API 29+ 必须显式携带 foregroundServiceType（Android 14 校验）
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ServiceCompat.startForeground(this, NOTIF_ID, notif,
                    android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        } else {
            startForeground(NOTIF_ID, notif);
        }
    }

    private void acquireWakeLock() {
        try {
            if (wakeLock != null && wakeLock.isHeld()) { return; }
            PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
            if (pm == null) { return; }
            wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "xiaoju3:keepalive");
            wakeLock.setReferenceCounted(false);
            wakeLock.acquire();   // 与服务同生命周期；stop/destroy 必释放
        } catch (Exception e) {
            // WakeLock 获取失败不阻断服务（部分 ROM 限权场景）——连接保活主体是 FGS
        }
    }

    private void stopKeepAlive() {
        if (wakeLock != null && wakeLock.isHeld()) {
            try { wakeLock.release(); } catch (Exception ignored) { }
        }
        wakeLock = null;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            stopForeground(STOP_FOREGROUND_REMOVE);
        } else {
            stopForeground(true);
        }
    }

    @Override
    public void onDestroy() {
        stopKeepAlive();
        super.onDestroy();
    }

    /** 供插件调用的启停入口（统一走显式 Intent）。 */
    public static void start(Context ctx) {
        Intent it = new Intent(ctx, KeepAliveService.class);
        ContextCompat.startForegroundService(ctx, it);
    }

    public static void stop(Context ctx) {
        Intent it = new Intent(ctx, KeepAliveService.class);
        it.setAction(ACTION_STOP);
        try {
            ContextCompat.startForegroundService(ctx, it);
        } catch (Exception e) {
            ctx.stopService(new Intent(ctx, KeepAliveService.class));
        }
    }
}
