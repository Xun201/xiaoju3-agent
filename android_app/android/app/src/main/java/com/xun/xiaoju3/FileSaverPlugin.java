package com.xun.xiaoju3;

import android.Manifest;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import android.util.Base64;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.PermissionState;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.getcapacitor.annotation.Permission;
import com.getcapacitor.annotation.PermissionCallback;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;

/**
 * 批204（传文件阶段二·电脑→手机）：把网页层传来的字节落进手机「下载」目录。
 *
 * 参数：name（必填，只取文件名）、mime（可选）、dataB64（必填，Base64 字节）。
 * Android 10+：MediaStore.Downloads + IS_PENDING（无需任何存储权限）；
 * Android 9-：公共下载目录直写（需 WRITE_EXTERNAL_STORAGE，插件内申请）。
 * 返回：savedTo=真实落盘路径（取不到 DATA 列时回退 content:// URI）。
 * 纪律：任何失败 call.reject 带人话原因回给 JS 弹提示，绝不静默成功。
 */
@CapacitorPlugin(name = "FileSaver", permissions = {
        @Permission(strings = {Manifest.permission.WRITE_EXTERNAL_STORAGE}, alias = "storage")
})
public class FileSaverPlugin extends Plugin {

    /** 只留文件名，拒绝路径穿越与空名。 */
    private String sanitizeName(String raw) {
        if (raw == null) { return ""; }
        String name = raw.replace("\\", "/");
        int slash = name.lastIndexOf('/');
        if (slash >= 0) { name = name.substring(slash + 1); }
        name = name.trim();
        if (name.isEmpty() || ".".equals(name) || "..".equals(name)) { return ""; }
        if (name.length() > 200) { name = name.substring(name.length() - 200); }
        return name;
    }

    @PluginMethod
    public void save(PluginCall call) {
        String name = sanitizeName(call.getString("name"));
        if (name.isEmpty()) {
            call.reject("文件名缺失或非法（不许带路径）");
            return;
        }
        String dataB64 = call.getString("dataB64");
        if (dataB64 == null || dataB64.isEmpty()) {
            call.reject("文件内容为空（dataB64 缺失）");
            return;
        }
        byte[] bytes;
        try {
            bytes = Base64.decode(dataB64, Base64.DEFAULT);
        } catch (IllegalArgumentException e) {
            call.reject("文件内容解码失败（Base64 非法）：" + e.getMessage());
            return;
        }
        if (bytes.length <= 0) {
            call.reject("文件内容为空（0 字节）");
            return;
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            saveViaMediaStore(call, name, bytes);
        } else {
            // Android 9-：公共下载目录直写需要存储权限，未授则走插件权限申请
            if (getPermissionState("storage") != PermissionState.GRANTED) {
                requestPermissionForAlias("storage", call, "storagePermCb");
                return;
            }
            saveViaLegacyDownloads(call, name, bytes);
        }
    }

    @PermissionCallback
    private void storagePermCb(PluginCall call) {
        if (getPermissionState("storage") == PermissionState.GRANTED) {
            String name = sanitizeName(call.getString("name"));
            String dataB64 = call.getString("dataB64");
            byte[] bytes;
            try {
                bytes = (dataB64 == null) ? new byte[0]
                        : Base64.decode(dataB64, Base64.DEFAULT);
            } catch (IllegalArgumentException e) {
                call.reject("文件内容解码失败（Base64 非法）：" + e.getMessage());
                return;
            }
            if (name.isEmpty() || bytes.length <= 0) {
                call.reject("权限已授但保存参数已失效，请重试");
                return;
            }
            saveViaLegacyDownloads(call, name, bytes);
        } else {
            call.reject("存储权限被拒绝——请在系统设置里允许小橘3号访问存储后重试");
        }
    }

    /** Android 10+：MediaStore.Downloads（免权限），落「下载」目录。 */
    private void saveViaMediaStore(PluginCall call, String name, byte[] bytes) {
        String mime = mimeOrFallback(call.getString("mime"), name);
        try {
            ContentValues v = new ContentValues();
            v.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
            v.put(MediaStore.MediaColumns.MIME_TYPE, mime);
            v.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS);
            v.put(MediaStore.MediaColumns.IS_PENDING, 1);
            Uri uri = resolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
            if (uri == null) {
                call.reject("系统下载库拒绝写入（MediaStore insert 返回空）");
                return;
            }
            OutputStream os = null;
            try {
                os = resolver().openOutputStream(uri);
                if (os == null) { throw new IllegalStateException("输出流打开失败"); }
                os.write(bytes);
                os.flush();
            } finally {
                if (os != null) { try { os.close(); } catch (Exception ignore) { } }
            }
            ContentValues done = new ContentValues();
            done.put(MediaStore.MediaColumns.IS_PENDING, 0);
            resolver().update(uri, done, null, null);
            JSObject ret = new JSObject();
            ret.put("savedTo", queryDataPath(uri, "下载目录(" + name + ")"));
            ret.put("bytes", bytes.length);
            call.resolve(ret);
        } catch (Exception e) {
            call.reject("保存到下载目录失败：" + e.getMessage());
        }
    }

    /** Android 9-：公共下载目录直写（权限已由 save() 先行保证）。 */
    private void saveViaLegacyDownloads(PluginCall call, String name, byte[] bytes) {
        try {
            File dir = Environment.getExternalStoragePublicDirectory(
                    Environment.DIRECTORY_DOWNLOADS);
            if (!dir.exists() && !dir.mkdirs()) {
                call.reject("下载目录创建失败：" + dir.getAbsolutePath());
                return;
            }
            File target = uniqueLegacyFile(dir, name);
            FileOutputStream fos = null;
            try {
                fos = new FileOutputStream(target);
                fos.write(bytes);
                fos.flush();
            } finally {
                if (fos != null) { try { fos.close(); } catch (Exception ignore) { } }
            }
            JSObject ret = new JSObject();
            ret.put("savedTo", target.getAbsolutePath());
            ret.put("bytes", bytes.length);
            call.resolve(ret);
        } catch (Exception e) {
            call.reject("保存到下载目录失败：" + e.getMessage());
        }
    }

    /** 重名自动加 (1)(2)…（MediaStore 路径由系统自动去重，此处对齐旧路径行为）。 */
    private File uniqueLegacyFile(File dir, String name) {
        File f = new File(dir, name);
        if (!f.exists()) { return f; }
        int dot = name.lastIndexOf('.');
        String base = (dot > 0) ? name.substring(0, dot) : name;
        String ext = (dot > 0) ? name.substring(dot) : "";
        for (int i = 1; i < 1000; i++) {
            File n = new File(dir, base + " (" + i + ")" + ext);
            if (!n.exists()) { return n; }
        }
        return new File(dir, base + "-" + System.currentTimeMillis() + ext);
    }

    /** 查 DATA 列拿真实路径；查不到回退 URI 字符串（30+ 上 DATA 已非可靠）。 */
    private String queryDataPath(Uri uri, String fallback) {
        try {
            Cursor c = resolver().query(uri,
                    new String[]{MediaStore.MediaColumns.DATA}, null, null, null);
            if (c != null) {
                try {
                    if (c.moveToFirst()) {
                        String p = c.getString(0);
                        if (p != null && !p.isEmpty()) { return p; }
                    }
                } finally {
                    c.close();
                }
            }
        } catch (Exception ignore) { /* 查询失败回退 fallback */ }
        return fallback;
    }

    private String mimeOrFallback(String mime, String name) {
        if (mime != null && !mime.trim().isEmpty()) { return mime.trim(); }
        String low = name.toLowerCase();
        if (low.endsWith(".pdf")) { return "application/pdf"; }
        if (low.endsWith(".png")) { return "image/png"; }
        if (low.endsWith(".jpg") || low.endsWith(".jpeg")) { return "image/jpeg"; }
        if (low.endsWith(".gif")) { return "image/gif"; }
        if (low.endsWith(".webp")) { return "image/webp"; }
        if (low.endsWith(".svg")) { return "image/svg+xml"; }
        if (low.endsWith(".txt") || low.endsWith(".md") || low.endsWith(".py")
                || low.endsWith(".js") || low.endsWith(".json")) { return "text/plain"; }
        if (low.endsWith(".mp3")) { return "audio/mpeg"; }
        if (low.endsWith(".wav")) { return "audio/wav"; }
        if (low.endsWith(".ogg")) { return "audio/ogg"; }
        if (low.endsWith(".mp4")) { return "video/mp4"; }
        if (low.endsWith(".webm")) { return "video/webm"; }
        if (low.endsWith(".zip")) { return "application/zip"; }
        if (low.endsWith(".apk")) { return "application/vnd.android.package-archive"; }
        return "application/octet-stream";
    }

    private Context ctx() {
        return getContext() != null ? getContext() : bridge.getContext();
    }

    private android.content.ContentResolver resolver() {
        return ctx().getContentResolver();
    }
}
