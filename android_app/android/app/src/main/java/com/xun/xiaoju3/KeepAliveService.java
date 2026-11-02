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
 * KeepAliveService —— 小橘后台保活前台服务。
 *
 * ⚠️ P0 闪退教训（2026-11-02，v1.2.1.4 真机实锤）：
 * 旧版 stop() 用 startForegroundService 发 STOP 意图→服务未调 startForeground
 * 即 stopSelf＝违反安卓 8+ 前台服务契约（"startForegroundService() did not
 * then call Service.startForeground()" RemoteServiceException 致命崩溃）。
 * 铁律：①stop 只走 stopService()（无契约）；②一切原生路径 try-catch，
 * 失败=优雅降级 stopSelf，绝不把 APP 搞闪退。
 *
 * 机制：前台服务提进程优先级→系统不冻结→WebView 事件驱动 JS（WSS/服务器
 * ping 的 pong 回包）后台续跑；partial WakeLock 保息屏 CPU（与服务同生命
 * 周期，onDestroy 必释放）。Android 14 合规：dataSync 型+四权限已在 Manifest。
 */
public class KeepAliveService extends Service {

    public static final String CHANNEL_ID = "xj3_keepalive";
    public static final int NOTIF_ID = 39001;
    private PowerManager.WakeLock wakeLock;

    @Override
    public IBinder onBind(Intent intent) {
        return null;   // 纯启动式服务
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        try {
            startForegroundWithNotification();
            acquireWakeLock();
        } catch (Throwable t) {
            // 任何失败（ROM 差异/权限被拒/通知渠道异常）=优雅退场，绝不带崩 APP
            try { stopKeepAlive(); } catch (Throwable ignored) { }
            stopSelf();
            return START_NOT_STICKY;
        }
        return START_STICKY;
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
            wakeLock.acquire();   // 与服务同生命周期；onDestroy 必释放
        } catch (Throwable ignored) {
            // WakeLock 获取失败不阻断服务（部分 ROM 限权场景）——保活主体是 FGS
        }
    }

    private void stopKeepAlive() {
        if (wakeLock != null && wakeLock.isHeld()) {
            try { wakeLock.release(); } catch (Throwable ignored) { }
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
        try { stopKeepAlive(); } catch (Throwable ignored) { }
        super.onDestroy();
    }

    /** 启动：仅前台态调用（JS 开关驱动）；任何异常由调用方捕获降级。 */
    public static void start(Context ctx) {
        Intent it = new Intent(ctx, KeepAliveService.class);
        ContextCompat.startForegroundService(ctx, it);
    }

    /**
     * 停止：只走 stopService()——绝不用 startForegroundService 发停止意图
     * （P0 闪退真根：FGS 契约要求 startForegroundService 启动的服务必须
     * startForeground，否则系统抛致命 RemoteServiceException）。
     */
    public static void stop(Context ctx) {
        try {
            ctx.stopService(new Intent(ctx, KeepAliveService.class));
        } catch (Throwable ignored) { }
    }
}
