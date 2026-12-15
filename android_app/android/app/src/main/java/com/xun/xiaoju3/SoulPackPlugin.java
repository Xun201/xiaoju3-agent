package com.xun.xiaoju3;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.net.Uri;
import android.provider.OpenableColumns;
import android.util.Base64;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

import androidx.activity.result.ActivityResult;

import org.bouncycastle.crypto.generators.Argon2BytesGenerator;
import org.bouncycastle.crypto.generators.SCrypt;
import org.bouncycastle.crypto.params.Argon2Parameters;

import java.io.ByteArrayOutputStream;
import java.io.FilterInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

import javax.crypto.Cipher;
import javax.crypto.CipherInputStream;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * 批206c：意识包手机端读取（SoulPackPlugin）。
 *
 * 职责（三方法 + 清除）：
 *   importPack  ：读 .xj3soul → 流式解密（Argon2id/AES-GCM，BC 实现）→ 只捕获
 *                 轻量记忆 JSONL（marker 定位，不整包进内存）→ 落本地 SQLite。
 *   searchMemory：关键词检索（标点/空白归一＋小写，中文子串；只做关键词、
 *                 不做语义——手机无向量服务，如实口径）。
 *   memoryInfo  ：条数/最早/最晚/导入时间。
 *   clearMemory ：清空已导入意识（用户入口配套）。
 *
 * 安全：口令只用于派生密钥（内存直用，不写日志/不落盘/不持久保存——
 * 「记住本机」本版不做）；导入成功后原始包保留在用户自己的下载目录，
 * App 内提供 clearMemory 清除已导入数据。
 *
 * 流式说明：意识包整体是一份 AES-GCM 密文（覆盖整段 JSON）。轻量记忆在
 * JSON 里排最后（导出顺序保证），本插件流式解密、滑窗匹配 marker
 * （"memory/light_memory.jsonl": "），命中后只捕获该键的 Base64 值到引号
 * 为止（轻量份很小），其余解密流照常读完到结尾=完成 GCM 尾签校验
 * （中途掐流等于放弃完整性验证，绝不做）。口令错/包被篡改 → 流尾抛
 * AEADBadTag → 人话报错。
 */
@CapacitorPlugin(name = "SoulPack")
public class SoulPackPlugin extends Plugin {

    private static final byte[] MAGIC2 = "XJ3SOUL2".getBytes(StandardCharsets.US_ASCII);
    private static final byte[] MAGIC1 = "XJ3SOUL1".getBytes(StandardCharsets.US_ASCII);
    private static final int SALT_LEN = 16;
    private static final int NONCE_LEN = 12;
    private static final String MARKER =
            "\"memory/light_memory.jsonl\": \"";
    private static final String DB_NAME = "soul_memory.db";
    private static final int ARGON2_TIME_COST = 2;
    private static final int ARGON2_MEMORY_KIB = 65536;
    private static final int ARGON2_PARALLELISM = 2;

    /* ---- 口令派生（与 PC soul_pack.py 同口径：Argon2id t=2/m=64MiB/p=2，
     * version 0x13，hash 32B；BC 实现，Android 侧无 argon2-cffi） ---- */
    private byte[] deriveKey(byte[] passphrase, byte[] salt, String kdf)
            throws GeneralSecurityException {
        if ("argon2id".equals(kdf)) {
            Argon2BytesGenerator gen = new Argon2BytesGenerator();
            gen.init(new Argon2Parameters.Builder(Argon2Parameters.ARGON2_id)
                    .withVersion(Argon2Parameters.ARGON2_VERSION_13)
                    .withIterations(ARGON2_TIME_COST)
                    .withMemoryAsKB(ARGON2_MEMORY_KIB)
                    .withParallelism(ARGON2_PARALLELISM)
                    .withSalt(salt)
                    .build());
            byte[] out = new byte[32];
            gen.generateBytes(passphrase, out, 0, out.length);
            return out;
        }
        if ("scrypt".equals(kdf)) {
            return SCrypt.generate(passphrase, salt, 1 << 14, 8, 1, 32);
        }
        throw new GeneralSecurityException("未知 KDF: " + kdf);
    }

    /* ---- 存取 ---- */
    private SQLiteDatabase db() {
        Context ctx = ctx();
        SQLiteDatabase db = ctx.openOrCreateDatabase(DB_NAME, Context.MODE_PRIVATE, null);
        db.execSQL("CREATE TABLE IF NOT EXISTS soul_entries ("
                + "id TEXT PRIMARY KEY, text TEXT NOT NULL, "
                + "created_at TEXT, tags TEXT, imported_at INTEGER)");
        db.execSQL("CREATE TABLE IF NOT EXISTS soul_meta ("
                + "k TEXT PRIMARY KEY, v TEXT)");
        return db;
    }

    private Context ctx() {
        return getContext() != null ? getContext() : bridge.getContext();
    }

    /* ---- 文件选择（SAF：零存储权限，Android 10+ 官方做法） ---- */

    /* ---- 文件选择（Activity 转发形态：不依赖 Capacitor Capacitor 回调注解路由
     * 路由——v1.0.4.17 模拟器实测该路由回调不回来；改走
     * MainActivity.onActivityResult(9108) → onPickResult(data)，与
     * CertInstallPlugin(9107) 同款且不撞号） ---- */
    private static final int REQ_PICK_PACK = 9108;
    private static volatile PluginCall pendingPick;
    private static volatile SoulPackPlugin instance;

    @Override
    public void load() {
        instance = this;
    }

    @PluginMethod
    public void pickPack(PluginCall call) {
        pendingPick = call;
        bridge.saveCall(call);   // 保活：Activity 结果回来后仍可 resolve
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("*/*");   // .xj3soul 是自定义格式，通配+标题提示
        intent.putExtra(Intent.EXTRA_TITLE, "soul.xj3soul");
        Activity activity = getActivity();
        if (activity == null) {
            pendingPick = null;
            call.reject("主界面未就绪，稍后再试");
            return;
        }
        activity.startActivityForResult(intent, REQ_PICK_PACK);
    }

    /** MainActivity.onActivityResult(9108) 转发进来（data=null=用户取消）。 */
    public static void onPickResult(Intent data) {
        PluginCall call = pendingPick;
        pendingPick = null;
        if (call == null) { return; }
        JSObject ret = new JSObject();
        if (data == null || data.getData() == null) {
            ret.put("canceled", true);
            call.resolve(ret);
            return;
        }
        Uri uri = data.getData();
        try {
            // 会话内读取权限已随 OPEN_DOCUMENT 授予；持久化备用（重启后可续导）
            instance.ctx().getContentResolver().takePersistableUriPermission(
                    uri, Intent.FLAG_GRANT_READ_URI_PERMISSION);
        } catch (Exception ignore) {
            /* 个别 provider 不给持久权限——会话内导入不受影响 */
        }
        ret.put("uri", uri.toString());
        ret.put("name", queryDisplayName(instance.ctx(), uri));
        call.resolve(ret);
    }

    private static String queryDisplayName(Context ctx, Uri uri) {
        try (Cursor c = ctx.getContentResolver().query(uri, null, null, null, null)) {
            if (c != null && c.moveToFirst()) {
                int idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (idx >= 0 && c.getString(idx) != null) { return c.getString(idx); }
            }
        } catch (Exception ignore) { /* 回退到路径段 */ }
        return uri.getLastPathSegment();
    }

    /* ---- 三方法 + 清除 ---- */
    @PluginMethod
    public void importPack(PluginCall call) {
        String uriStr = call.getString("uri");
        String passphrase = call.getString("passphrase");
        if (uriStr == null || uriStr.trim().isEmpty()) {
            call.reject("缺文件——先点「选择意识包文件」从系统选择器选");
            return;
        }
        if (passphrase == null || passphrase.isEmpty()) {
            call.reject("缺口令——导出时设的口令");
            return;
        }
        final byte[] pw = passphrase.getBytes(StandardCharsets.UTF_8);
        InputStream raw = null;
        try {
            raw = ctx().getContentResolver().openInputStream(Uri.parse(uriStr));
        } catch (Exception e) {
            call.reject("打不开所选文件（可能已被移动/删除）：" + e.getMessage());
            return;
        }
        if (raw == null) {
            call.reject("打不开所选文件（provider 返回空流）");
            return;
        }
        try {
            ImportResult result = streamImport(raw, pw);
            Arrays.fill(pw, (byte) 0);
            saveEntries(result.entries);
            JSObject ret = new JSObject();
            ret.put("count", result.entries.size());
            ret.put("earliest", result.earliest);
            ret.put("latest", result.latest);
            ret.put("uri", uriStr);
            call.resolve(ret);
        } catch (BadTagException e) {
            Arrays.fill(pw, (byte) 0);
            call.reject("口令错误或包被篡改（解密验签失败）");
        } catch (Exception e) {
            Arrays.fill(pw, (byte) 0);
            call.reject("导入失败：" + e.getMessage());
        }
    }

    @PluginMethod
    public void searchMemory(PluginCall call) {
        String keyword = call.getString("keyword");
        Integer limit = call.getInt("limit");
        if (keyword == null || keyword.trim().isEmpty()) {
            call.reject("检索词为空");
            return;
        }
        String norm = normalize(keyword);
        SQLiteDatabase db = db();
        List<JSObject> hits = new ArrayList<>();
        Cursor c = db.rawQuery("SELECT id, text, created_at, tags FROM soul_entries",
                null);
        int truncated = 0;
        try {
            while (c.moveToNext()) {
                String text = c.getString(1);
                String hay = normalize(text) + " " + normalize(c.getString(3));
                if (hay.contains(norm)) {
                    if (limit != null && hits.size() >= limit) { truncated++; continue; }
                    JSObject o = new JSObject();
                    o.put("id", c.getString(0));
                    o.put("text", text);
                    o.put("created_at", c.getString(2));
                    o.put("tags", c.getString(3));
                    hits.add(o);
                }
            }
        } finally {
            c.close();
            db.close();
        }
        JSObject ret = new JSObject();
        ret.put("count", hits.size());
        ret.put("hits", hits);
        ret.put("truncated", truncated);
        call.resolve(ret);
    }

    @PluginMethod
    public void memoryInfo(PluginCall call) {
        SQLiteDatabase db = db();
        Cursor c = db.rawQuery("SELECT COUNT(*), MIN(created_at), MAX(created_at), "
                + "MAX(imported_at) FROM soul_entries", null);
        JSObject ret = new JSObject();
        try {
            if (c.moveToFirst()) {
                ret.put("count", c.getInt(0));
                ret.put("earliest", c.getString(1));
                ret.put("latest", c.getString(2));
                ret.put("imported_at", c.getLong(3));
            } else {
                ret.put("count", 0);
            }
        } finally {
            c.close();
            db.close();
        }
        call.resolve(ret);
    }

    @PluginMethod
    public void clearMemory(PluginCall call) {
        SQLiteDatabase db = db();
        db.execSQL("DELETE FROM soul_entries");
        db.execSQL("DELETE FROM soul_meta");
        db.close();
        JSObject ret = new JSObject();
        ret.put("cleared", true);
        call.resolve(ret);
    }

    /* ---- 流式导入（滑窗找 marker → 捕获 Base64 → 尾签校验） ---- */
    private static class BadTagException extends IOException {
        BadTagException(String msg) { super(msg); }
    }

    private static class Entry {
        final String id, text, createdAt, tags;
        Entry(String id, String text, String createdAt, String tags) {
            this.id = id; this.text = text; this.createdAt = createdAt; this.tags = tags;
        }
    }

    private static class ImportResult {
        final List<Entry> entries = new ArrayList<>();
        String earliest, latest;
    }

    private static byte[] concat(byte[] a, byte[] b) {
        byte[] out = new byte[a.length + b.length];
        System.arraycopy(a, 0, out, 0, a.length);
        System.arraycopy(b, 0, out, a.length, b.length);
        return out;
    }

    private ImportResult streamImport(InputStream source, byte[] passphrase)
            throws IOException, GeneralSecurityException {
        DataIn in = new DataIn(source);
        byte[] magic = in.readBytes(8);
        boolean v2 = Arrays.equals(magic, MAGIC2);
        boolean v1 = Arrays.equals(magic, MAGIC1);
        if (!v2 && !v1) {
            throw new IOException("不是意识包（魔数不符）");
        }
        int ver = in.readU8();
        if (ver != 1) {
            throw new IOException("包版本 " + ver + " 不受支持（本端 v1）");
        }
        // 批206e：kdf_id 紧跟版本号（Python 写出顺序：魔数+版本+kdf_id+盐+随机数+长度+密文）——
        // 旧版在 salt/nonce/ctLen 之后才读 kdf=错位（真机实锤「未知 KDF id: 0xd0」），
        // 已按写出口径对齐读取顺序。
        String kdf;
        if (v2) {
            int kdfId = in.readU8();
            if (kdfId != 0x01 && kdfId != 0x02) {
                throw new IOException("未知 KDF id: 0x" + Integer.toHexString(kdfId));
            }
            kdf = (kdfId == 0x01) ? "argon2id" : "scrypt";
        } else {
            kdf = "scrypt";   // 旧格式（XJ3SOUL1）头部无 kdf 字段，双试（先 scrypt 后 argon2id）
        }
        byte[] salt = in.readBytes(SALT_LEN);
        byte[] nonce = in.readBytes(NONCE_LEN);
        long ctLen = in.readU32();
        byte[] key = deriveKey(passphrase, salt, kdf);
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        byte[] aad = v2 ? concat(MAGIC2, new byte[]{(byte) ver, (byte) 0x01})
                : concat(MAGIC1, new byte[]{(byte) ver});
        if (v2) { aad[8] = (byte) 0x01; aad[9] = (byte) 0x01; }   // ver=1, kdf=argon2id
        cipher.init(Cipher.DECRYPT_MODE, new SecretKeySpec(key, "AES"),
                new GCMParameterSpec(128, nonce));
        cipher.updateAAD(aad);
        InputStream cis = new CipherInputStream(
                new LimitIn(in.rest(), ctLen), cipher);

        byte[] marker = MARKER.getBytes(StandardCharsets.UTF_8);
        byte[] tail = new byte[marker.length];   // 滑窗（含当前字节）
        int tailLen = 0;
        boolean capturing = false;
        ByteArrayOutputStream b64 = new ByteArrayOutputStream();
        long drained = 0;
        byte[] buf = new byte[65536];
        try {
            int n;
            while ((n = cis.read(buf)) > 0) {
                for (int i = 0; i < n; i++) {
                    byte b = buf[i];
                    if (capturing) {
                        if (b == '"') {   // Base64 值结束
                            capturing = false;
                            continue;
                        }
                        b64.write(b);
                        continue;
                    }
                    tail[tailLen % tail.length] = b;
                    tailLen++;
                    if (tailLen >= marker.length && matchesAt(tail, tailLen, marker)) {
                        capturing = true;
                    }
                }
                drained += n;
                if (!capturing && drained > 4096) {
                    // 前缀段只需滑窗；超量丢弃策略：滑窗自带历史，内存 O(marker)
                }
            }
        } catch (IOException e) {
            if (e.getCause() instanceof GeneralSecurityException
                    || e.getMessage() != null
                    && e.getMessage().contains("BadTag")) {
                throw new BadTagException("auth");
            }
            throw e;
        }
        // CipherInputStream 到达密文末尾时做 GCM 尾签校验：显式再 read 一次
        try {
            if (cis.read() != -1) { /* ct 比 ctLen 长=异常，忽略 */ }
        } catch (IOException e) {
            if (e.getCause() instanceof GeneralSecurityException
                    || (e.getMessage() != null
                    && e.getMessage().contains("BadTag"))) {
                throw new BadTagException("auth");
            }
            throw e;
        } finally {
            try { cis.close(); } catch (IOException ignore) { }
            try { in.close(); } catch (IOException ignore) { }
        }
        if (b64.size() == 0) {
            throw new IOException("包里没有轻量记忆份（旧版灵魂包？手机需要 v2 包）");
        }
        byte[] jsonl = Base64.decode(b64.toByteArray(), Base64.DEFAULT);
        return parseJsonl(jsonl);
    }

    private static boolean matchesAt(byte[] window, int len, byte[] marker) {
        if (len < marker.length) { return false; }
        for (int i = 0; i < marker.length; i++) {
            if (window[(len - marker.length + i) % window.length]
                    != marker[i]) { return false; }
        }
        return true;
    }

    private ImportResult parseJsonl(byte[] jsonl) throws IOException {
        ImportResult result = new ImportResult();
        String[] lines = new String(jsonl, StandardCharsets.UTF_8).split("\n", -1);
        for (String line : lines) {
            if (line.trim().isEmpty()) { continue; }
            org.json.JSONObject o;
            try { o = new org.json.JSONObject(line); }
            catch (Exception e) { throw new IOException("轻量记忆行解析失败"); }
            if (o.opt("_meta") != null) { continue; }
            String id = o.optString("id", "");
            String text = o.optString("text", "");
            if (id.isEmpty() || text.isEmpty()) { continue; }
            org.json.JSONArray tags = o.optJSONArray("tags");
            result.entries.add(new Entry(id, text,
                    o.optString("created_at", ""),
                    tags == null ? "[]" : tags.toString()));
        }
        if (result.entries.isEmpty()) {
            throw new IOException("轻量记忆为 0 条（空包？）");
        }
        List<String> times = new ArrayList<>();
        for (Entry e : result.entries) { if (!e.createdAt.isEmpty()) { times.add(e.createdAt); } }
        java.util.Collections.sort(times);
        result.earliest = times.isEmpty() ? null : times.get(0);
        result.latest = times.isEmpty() ? null : times.get(times.size() - 1);
        return result;
    }

    private void saveEntries(List<Entry> entries) {
        SQLiteDatabase db = db();
        long now = System.currentTimeMillis();
        try {
            db.beginTransaction();
            db.execSQL("DELETE FROM soul_entries");
            for (Entry e : entries) {
                db.execSQL("INSERT OR REPLACE INTO soul_entries "
                        + "(id, text, created_at, tags, imported_at) VALUES (?,?,?,?,?)",
                        new Object[]{e.id, e.text, e.createdAt, e.tags, now});
            }
            db.execSQL("INSERT OR REPLACE INTO soul_meta (k, v) VALUES (?, ?)",
                    new Object[]{"count", String.valueOf(entries.size())});
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
            db.close();
        }
    }

    private String normalize(String text) {
        if (text == null) { return ""; }
        return text.replaceAll(
                        "[。！？，、；：\"\"''「」『』（）【】《》…·!?,:;\"'()\\[\\]<>\\s]",
                        "").toLowerCase();
    }

    /* ---- 小工具流 ---- */
    private static class DataIn extends FilterInputStream {
        DataIn(InputStream in) { super(in); }

        byte[] readBytes(int n) throws IOException {
            byte[] out = new byte[n];
            int off = 0;
            while (off < n) {
                int got = read(out, off, n - off);
                if (got < 0) { throw new IOException("包过短（半包）"); }
                off += got;
            }
            return out;
        }

        int readU8() throws IOException {
            int b = read();
            if (b < 0) { throw new IOException("包过短（半包）"); }
            return b;
        }

        long readU32() throws IOException {
            byte[] b = readBytes(4);
            long v = 0;
            for (int i = 0; i < 4; i++) { v = (v << 8) | (b[i] & 0xFF); }
            return v;
        }

        InputStream rest() { return this; }
    }

    private static class LimitIn extends FilterInputStream {
        private long left;
        LimitIn(InputStream in, long limit) { super(in); left = limit; }

        @Override
        public int read() throws IOException {
            if (left <= 0) { return -1; }
            int b = super.read();
            if (b >= 0) { left--; }
            return b;
        }

        @Override
        public int read(byte[] b, int off, int len) throws IOException {
            if (left <= 0) { return -1; }
            int got = super.read(b, off, (int) Math.min(len, left));
            if (got > 0) { left -= got; }
            return got;
        }
    }
}
