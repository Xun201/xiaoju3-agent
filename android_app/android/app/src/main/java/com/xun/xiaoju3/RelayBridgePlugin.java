package com.xun.xiaoju3;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.cert.X509Certificate;
import java.util.Base64;
import java.util.concurrent.atomic.AtomicBoolean;

import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

/**
 * 批203（乙′）：本地回环桥＋指纹首次信任（TOFU）。
 *
 * 页面只连 ws://127.0.0.1:<port>（明文回环，NSC 已允许 cleartext）；本插件
 * 持 SSLSocket 直连中继（wss 目标），原始字节双向转发——不解析 WebSocket 帧，
 * 不碰 BridgeWebViewClient（10-31 白屏红线）。
 *
 * TOFU：TLS 握手用"只采集不校验"的 TrustManager 拿到服务端证书链，算出
 * 叶子证书 SHA-256 指纹；若已在信任表（SharedPreferences）→ 直接放行；
 * 否则主线程弹原生对话框展示指纹，用户点「信任」→ 存表放行；「取消」→ 断开。
 * 信任表可经 untrustAll 清除。
 *
 * 页面侧开关：localStorage xj3_bridge（'0'=关，退回直连）；桥异常自动回退
 * 由 JS 层处理（连续失败置 0 并提示，不静默）。
 */
@CapacitorPlugin(name = "RelayBridge")
public class RelayBridgePlugin extends Plugin {

    private static final String PREFS = "xj3_relay_trust";
    private static final int PORT_BASE = 17613;
    private static final int PORT_TRIES = 20;

    private ServerSocket server;
    private final AtomicBoolean running = new AtomicBoolean(false);
    private volatile String relayHost = "";
    private volatile int relayPort = 0;
    private volatile String pendingFp = "";
    private final Object trustGate = new Object();
    private volatile boolean trustGranted = false;
    private volatile boolean trustDecided = false;
    private final Handler main = new Handler(Looper.getMainLooper());

    /** 读取信任表。 */
    private String trustedFp(String host, int port) {
        SharedPreferences sp = ctx().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        return sp.getString(host + ":" + port, "");
    }

    /** 写信任表。 */
    private void saveTrusted(String host, int port, String fp) {
        SharedPreferences sp = ctx().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        sp.edit().putString(host + ":" + port, fp).apply();
    }

    private Context ctx() {
        return getContext() != null ? getContext() : bridge.getContext();
    }

    /** 首次连接：启动回环监听。返回 wsBase=ws://127.0.0.1:<port>。 */
    @PluginMethod
    public void start(PluginCall call) {
        String relayUrl = call.getString("relayUrl");
        if (relayUrl == null || !relayUrl.startsWith("wss://")) {
            call.reject("relayUrl 必须是 wss:// 地址（桥只转发 TLS 中继）");
            return;
        }
        String rest = relayUrl.substring("wss://".length());
        int slash = rest.indexOf('/');
        String hostport = slash >= 0 ? rest.substring(0, slash) : rest;
        int colon = hostport.lastIndexOf(':');
        relayPort = 443;
        try {
            relayHost = hostport.substring(0, colon);
            relayPort = Integer.parseInt(hostport.substring(colon + 1));
        } catch (Exception e) {
            relayHost = hostport;
        }
        if (relayHost.isEmpty()) {
            call.reject("中继地址解析失败");
            return;
        }
        stopLocked();
        final int port = findFreePort();
        if (port <= 0) {
            call.reject("回环端口分配失败");
            return;
        }
        try {
            server = new ServerSocket(port, 50,
                    InetAddress.getByName("127.0.0.1"));
        } catch (Exception e) {
            call.reject("回环监听失败: " + e.getMessage());
            return;
        }
        running.set(true);
        Thread t = new Thread(() -> {
            while (running.get()) {
                try {
                    Socket client = server.accept();
                    if (!running.get()) {
                        try { client.close(); } catch (Exception ignore) { }
                        break;
                    }
                    Thread hc = new Thread(() -> handleClient(client));
                    hc.setDaemon(true);
                    hc.start();
                } catch (Exception e) {
                    if (running.get()) {
                        try { Thread.sleep(200); } catch (Exception ignore) { }
                    }
                }
            }
        }, "RelayBridge-accept");
        t.setDaemon(true);
        t.start();
        JSObject ret = new JSObject();
        // 批204c 实锤修复：必须返回 ws://（WebSocket 构造器只认 ws/wss，
        // 旧实现返回 http:// → 页面 new WebSocket('http://…') 直接抛异常
        // → 桥从未成功过一次）。与第 80 行注释契约一致。
        ret.put("wsBase", "ws://127.0.0.1:" + port);
        ret.put("port", port);
        call.resolve(ret);
    }

    private synchronized void stopLocked() {
        running.set(false);
        if (server != null) {
            try { server.close(); } catch (Exception ignore) { }
            server = null;
        }
    }

    @PluginMethod
    public void stop(PluginCall call) {
        stopLocked();
        call.resolve();
    }

    /** 清空信任表（设置里的「清除已信任中继」）。 */
    @PluginMethod
    public void untrustAll(PluginCall call) {
        SharedPreferences sp = ctx().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        sp.edit().clear().apply();
        call.resolve();
    }

    /** 当前信任表（调试/设置展示用）。 */
    @PluginMethod
    public void trustList(PluginCall call) {
        SharedPreferences sp = ctx().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        JSObject ret = new JSObject();
        for (var e : sp.getAll().entrySet()) {
            ret.put(e.getKey(), e.getValue());
        }
        call.resolve(ret);
    }

    /** 批204c：TOFU 状态查询（JS 超时保护用）。
     * pending=首连弹窗正在等用户点「信任」（此时页面绝不能掐 ws——原生层
     * 最长等 120s）；known=当前中继已信任（新连接应秒通）。 */
    @PluginMethod
    public void trustState(PluginCall call) {
        JSObject ret = new JSObject();
        boolean pending;
        synchronized (trustGate) {
            pending = !trustDecided && pendingFp != null && !pendingFp.isEmpty();
        }
        SharedPreferences sp = ctx().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String known = (relayHost.isEmpty() || relayPort == 0)
                ? "" : sp.getString(relayHost + ":" + relayPort, "");
        ret.put("pending", pending);
        ret.put("known", !known.isEmpty());
        call.resolve(ret);
    }

    private int findFreePort() {
        for (int i = 0; i < PORT_TRIES; i++) {
            int p = PORT_BASE + i;
            try (ServerSocket s = new ServerSocket(p, 1,
                    InetAddress.getByName("127.0.0.1"))) {
                return p;
            } catch (Exception ignore) {
                // 端口被占，试下一个
            }
        }
        return -1;
    }

    /** 单条回环连接：先 TOFU 建 TLS，再双向裸转发。 */
    private void handleClient(Socket client) {
        Socket down = null;
        SSLSocket up = null;
        try {
            up = openTlsWithTofu();
            if (up == null) {
                try { client.close(); } catch (Exception ignore) { }
                return;
            }
            up.startHandshake();
            final SSLSocket upF = up;
            client.setTcpNoDelay(true);
            up.setTcpNoDelay(true);
            InputStream cin = client.getInputStream();
            OutputStream cout = client.getOutputStream();
            InputStream uin = up.getInputStream();
            OutputStream uout = up.getOutputStream();
            Thread a = new Thread(() -> {
                try {
                    byte[] buf = new byte[16384];
                    int n;
                    while ((n = cin.read(buf)) > 0) {
                        uout.write(buf, 0, n);
                    }
                    uout.flush();
                } catch (Exception ignore) { }
                try { upF.close(); } catch (Exception ignore) { }
                try { client.close(); } catch (Exception ignore) { }
            }, "RelayBridge-c2r");
            a.setDaemon(true);
            a.start();
            byte[] buf = new byte[16384];
            int n;
            while ((n = uin.read(buf)) > 0) {
                cout.write(buf, 0, n);
                cout.flush();
            }
        } catch (Exception ignore) {
            // 任何一侧断开＝本条连接结束（页面的重连循环会再起新桥连接）
        } finally {
            try { if (up != null) up.close(); } catch (Exception ignore) { }
            try { if (down != null) down.close(); } catch (Exception ignore) { }
            try { client.close(); } catch (Exception ignore) { }
        }
    }

    /**
     * TOFU TLS：TrustManager 只采集证书不校验；握手后比对指纹，
     * 未信任则弹原生对话框（主线程），等待用户决定。
     */
    private SSLSocket openTlsWithTofu() throws Exception {
        final String[] serverFp = {""};
        TrustManager tm = new X509TrustManager() {
            @Override public void checkClientTrusted(X509Certificate[] chain, String a) { }
            @Override public void checkServerTrusted(X509Certificate[] chain, String a) {
                try {
                    if (chain != null && chain.length > 0) {
                        byte[] enc = chain[0].getEncoded();
                        MessageDigest md = MessageDigest.getInstance("SHA-256");
                        StringBuilder sb = new StringBuilder();
                        for (byte b : md.digest(enc)) {
                            sb.append(String.format("%02X:", b));
                        }
                        serverFp[0] = sb.substring(0, sb.length() - 1);
                    }
                } catch (Exception ignore) { }
            }
            @Override public X509Certificate[] getAcceptedIssuers() {
                return new X509Certificate[0];
            }
        };
        SSLContext sc = SSLContext.getInstance("TLS");
        sc.init(null, new TrustManager[]{tm}, new SecureRandom());
        SSLSocket sock = (SSLSocket) sc.getSocketFactory().createSocket(
                relayHost, relayPort);
        sock.startHandshake();
        String fp = serverFp[0];
        if (fp.isEmpty()) {
            throw new IllegalStateException("未取得服务端证书指纹");
        }
        String known = trustedFp(relayHost, relayPort);
        if (known.equals(fp)) {
            return sock;   // 已信任，直接放行
        }
        // 未信任 → 主线程弹原生确认框，等待用户决定
        trustDecided = false;
        trustGranted = false;
        pendingFp = fp;
        main.post(() -> {
            try {
                Activity act = getActivity();
                if (act == null || act.isFinishing()) {
                    synchronized (trustGate) {
                        trustDecided = true;
                        trustGate.notifyAll();
                    }
                    return;
                }
                new AlertDialog.Builder(act)
                        .setTitle("首次连接：信任这台中继？")
                        .setMessage("目标：" + relayHost + ":" + relayPort
                                + "\n\n证书指纹 (SHA-256)：\n" + fp
                                + "\n\n信任后将记住该指纹，不再询问。"
                                + "指纹变化（如服务器重装）会再次询问。")
                        .setPositiveButton("信任", (d, w) -> {
                            saveTrusted(relayHost, relayPort, fp);
                            synchronized (trustGate) {
                                trustGranted = true;
                                trustDecided = true;
                                trustGate.notifyAll();
                            }
                        })
                        .setNegativeButton("取消", (d, w) -> {
                            synchronized (trustGate) {
                                trustDecided = true;
                                trustGate.notifyAll();
                            }
                        })
                        .setOnCancelListener(d -> {
                            synchronized (trustGate) {
                                trustDecided = true;
                                trustGate.notifyAll();
                            }
                        })
                        .show();
            } catch (Exception ignore) {
                synchronized (trustGate) {
                    trustDecided = true;
                    trustGate.notifyAll();
                }
            }
        });
        synchronized (trustGate) {
            long deadline = System.currentTimeMillis() + 120_000L;
            while (!trustDecided && System.currentTimeMillis() < deadline) {
                trustGate.wait(Math.min(2000L, deadline - System.currentTimeMillis()));
            }
        }
        if (!trustGranted) {
            try { sock.close(); } catch (Exception ignore) { }
            return null;   // 用户取消/超时：断开（页面如实收到连接失败，不静默）
        }
        return sock;
    }
}
