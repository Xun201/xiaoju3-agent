package com.xun.xiaoju3.memory;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.List;

/** 电脑端只读拉取（第三根柱子）：GET {base}/api/memory/list（5003 现有只读
 *  路由，局域网可达；零生产改动）。手机→电脑的回传通道：电脑端当前
 *  无可写落点（9077 只绑 127.0.0.1、5003 记忆路由只读、生产代码不可改）——
 *  接口位已留（MemoryTransport 语义），落点待老板批准后再补，不瞎写。 */
public final class MemoryApi {

    private MemoryApi() { }

    public static final class RemoteItem {
        public String remoteId;
        public String text;
        public long ts;
        public String updatedAt;
        public String tags;
        public boolean deleted;
    }

    /** 拉取（只读 GET）；解析失败抛异常，由调用方记台账。 */
    public static List<RemoteItem> fetchList(String baseUrl) throws Exception {
        String base = baseUrl == null ? "" : baseUrl.trim();
        HttpURLConnection c = (HttpURLConnection) new URL(base + "/api/memory/list").openConnection();
        c.setConnectTimeout(4000);
        c.setReadTimeout(8000);
        StringBuilder sb = new StringBuilder();
        try {
            BufferedReader r = new BufferedReader(
                    new InputStreamReader(c.getInputStream(), "UTF-8"));
            String line;
            while ((line = r.readLine()) != null) { sb.append(line); }
            r.close();
        } finally {
            c.disconnect();
        }
        JSONObject j = new JSONObject(sb.toString());
        if (j.optInt("code") != 200) {
            throw new IllegalStateException("HTTP code != 200: " + j.optInt("code"));
        }
        JSONArray items = j.optJSONObject("data").optJSONArray("items");
        List<RemoteItem> out = new ArrayList<RemoteItem>();
        if (items == null) { return out; }
        for (int i = 0; i < items.length(); i++) {
            JSONObject o = items.optJSONObject(i);
            if (o == null) { continue; }
            RemoteItem it = new RemoteItem();
            Object id = o.opt("id");
            it.remoteId = String.valueOf(id);
            it.text = o.optString("content", "");
            it.updatedAt = o.optString("timestamp", "");
            it.ts = parseTs(it.updatedAt);
            it.tags = o.optString("category", "");
            it.deleted = false;   // 电脑端 list 只回活记忆
            if (it.remoteId != null && !it.text.isEmpty()) { out.add(it); }
        }
        return out;
    }

    private static long parseTs(String s) {
        try {
            java.text.SimpleDateFormat f = new java.text.SimpleDateFormat(
                    "yyyy-MM-dd HH:mm:ss");
            f.setTimeZone(java.util.TimeZone.getDefault());
            java.util.Date d = f.parse(s);
            return d == null ? 0L : d.getTime();
        } catch (Exception e) {
            return 0L;
        }
    }
}
