package com.xun.xiaoju3.chat;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.atomic.AtomicBoolean;

/** 过渡实现：连电脑（HTTP）——协议与旧网页版一致：
 *  探活 GET {base}/api/status；发送 POST {base}/api/chat {"message":t}
 *  回复 {code:200, data:{reply, source}}。单飞（一次一条，回复到再发下条）。
 *  以后换「本地内核 ↔ Qt 版」新协议时替换本类即可（接口不变）。 */
public class PcHttpTransport implements ChatTransport {

    private final AtomicBoolean busy = new AtomicBoolean(false);
    private volatile Listener listener;
    private volatile String base;
    private volatile int state = DISCONNECTED;

    @Override
    public void setListener(Listener l) {
        listener = l;
    }

    @Override
    public void connect(final String baseUrl) {
        base = baseUrl == null ? "" : baseUrl.trim();
        if (base.isEmpty()) {
            state = DISCONNECTED;
            notifyState();
            return;
        }
        state = CONNECTING;
        notifyState();
        new Thread(new Runnable() {
            @Override
            public void run() {
                boolean ok = false;
                try {
                    HttpURLConnection c = (HttpURLConnection) new URL(base + "/api/status").openConnection();
                    c.setConnectTimeout(3000);
                    c.setReadTimeout(3000);
                    ok = c.getResponseCode() == 200;
                    c.disconnect();
                } catch (Exception ignore) { /* 探活失败=未连接 */ }
                state = ok ? CONNECTED : DISCONNECTED;
                notifyState();
            }
        }, "xj3-chat-connect").start();
    }

    @Override
    public void disconnect() {
        state = DISCONNECTED;
        notifyState();
    }

    @Override
    public boolean isBusy() {
        return busy.get();
    }

    @Override
    public void send(final long rowId, final String text) {
        if (busy.getAndSet(true)) {
            if (listener != null) {
                listener.onSendResult(rowId, false, "上一条还在等回复");
            }
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                String reply = null;
                String source = null;
                String err = null;
                try {
                    HttpURLConnection c = (HttpURLConnection) new URL(base + "/api/chat").openConnection();
                    c.setRequestMethod("POST");
                    c.setRequestProperty("Content-Type", "application/json");
                    c.setConnectTimeout(5000);
                    c.setReadTimeout(120000);   // 大模型生成可能要一两分钟
                    c.setDoOutput(true);
                    OutputStream os = c.getOutputStream();
                    os.write(new JSONObject().put("message", text).toString().getBytes("UTF-8"));
                    os.close();
                    int code = c.getResponseCode();
                    StringBuilder sb = new StringBuilder();
                    BufferedReader r = new BufferedReader(new InputStreamReader(
                            code >= 400 ? c.getErrorStream() : c.getInputStream(), "UTF-8"));
                    String line;
                    while ((line = r.readLine()) != null) { sb.append(line); }
                    r.close();
                    JSONObject j = new JSONObject(sb.toString());
                    if (j.optInt("code") == 200 && j.optJSONObject("data") != null) {
                        reply = j.optJSONObject("data").optString("reply", "");
                        source = j.optJSONObject("data").optString("source", "");
                    } else {
                        err = j.optString("error", "HTTP " + code);
                    }
                    c.disconnect();
                } catch (Exception e) {
                    err = e.getClass().getSimpleName() + ": " + e.getMessage();
                }
                busy.set(false);
                if (listener != null) {
                    listener.onSendResult(rowId, err == null, err);
                    if (reply != null && !reply.isEmpty()) {
                        listener.onReply(reply, source == null ? "" : source);
                    }
                }
            }
        }, "xj3-chat-send").start();
    }

    private void notifyState() {
        if (listener != null) { listener.onState(state); }
    }
}
