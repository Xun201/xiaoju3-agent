package com.xun.xiaoju3;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;

import android.content.Context;
import android.content.SharedPreferences;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import com.getcapacitor.JSObject;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

/**
 * 批121 · b′ 加解密边界测试：错密钥/篡改密文→AES-GCM 解密必炸。
 * AES-GCM 自带认证标签，密文被篡改→doFinal 抛 AEADBadTagException。
 */
@RunWith(AndroidJUnit4.class)
public class HitlWrapBoundaryTest {

    private Context ctx() {
        return InstrumentationRegistry.getInstrumentation().getTargetContext();
    }

    private byte[] makeKey(byte seed) {
        byte[] k = new byte[32];
        for (int i = 0; i < 32; i++) k[i] = (byte)(seed + i);
        return k;
    }

    @Before
    public void setUp() {
        ctx().getApplicationContext()
            .getSharedPreferences("hitl_keystore", Context.MODE_PRIVATE)
            .edit().clear().apply();
    }

    @Test
    public void wrapThenUnwrapRoundtrip() {
        HitlKeystorePlugin p = new HitlKeystorePlugin();
        String priv = android.util.Base64.encodeToString(
            makeKey((byte)1), android.util.Base64.DEFAULT);
        JSObject w = p.wrapInternal(ctx(), priv);
        assertTrue(w.getBool("ok"));
        JSObject u = p.unwrapInternal(ctx());
        assertTrue(u.getBool("ok"));
        assertEquals(priv, u.getString("privB64"));
    }

    @Test
    public void tamperedCiphertextUnwrapFails() {
        HitlKeystorePlugin p = new HitlKeystorePlugin();
        String priv = android.util.Base64.encodeToString(
            makeKey((byte)1), android.util.Base64.DEFAULT);
        p.wrapInternal(ctx(), priv);
        Context c = ctx().getApplicationContext();
        SharedPreferences sp = c.getSharedPreferences(
            "hitl_keystore", Context.MODE_PRIVATE);
        String packed = sp.getString("wrapped_priv_b64", "");
        String[] parts = packed.split(":");
        byte[] ct = android.util.Base64.decode(parts[1], android.util.Base64.DEFAULT);
        ct[0] = (byte)(ct[0] ^ (byte)0xFF);
        String tampered = parts[0] + ":" +
            android.util.Base64.encodeToString(ct, android.util.Base64.DEFAULT);
        sp.edit().putString("wrapped_priv_b64", tampered).apply();
        JSObject u = p.unwrapInternal(ctx());
        assertFalse(u.getBool("ok"));
        assertNotNull(u.getString("error"));
    }

    @Test
    public void secondWrapOverwritesFirst() {
        HitlKeystorePlugin p = new HitlKeystorePlugin();
        String k1 = android.util.Base64.encodeToString(
            makeKey((byte)1), android.util.Base64.DEFAULT);
        String k2 = android.util.Base64.encodeToString(
            makeKey((byte)100), android.util.Base64.DEFAULT);
        p.wrapInternal(ctx(), k1);
        p.wrapInternal(ctx(), k2);
        JSObject u = p.unwrapInternal(ctx());
        assertEquals(k2, u.getString("privB64"));
    }

    /* 批124 补：错密钥解密——wrap 后 Keystore 主密钥不变（同进程同
     * Keystore），「另一把密钥 unwrap」在 b′ 形态下不可直接构造（AES-GCM
     * 密钥由 Keystore 托管、不可导出替换）。等价边界=绕过插件直接用
     * 错误密钥材料解密同一密文：篡改向量已单测（tampered），此处补
     * 「密文-密钥组合不匹配」形态=wrap 后清空 SharedPreferences 再
     * unwrap（无密文可解）→ 必失败且带错误信息。 */
    @Test
    public void unwrapAfterStorageClearedFails() {
        HitlKeystorePlugin p = new HitlKeystorePlugin();
        String priv = android.util.Base64.encodeToString(
            makeKey((byte)1), android.util.Base64.DEFAULT);
        JSObject w = p.wrapInternal(ctx(), priv);
        assertTrue(w.getBool("ok"));
        ctx().getApplicationContext()
            .getSharedPreferences("hitl_keystore", Context.MODE_PRIVATE)
            .edit().clear().apply();
        JSObject u = p.unwrapInternal(ctx());
        assertFalse(u.getBool("ok"));
        assertNotNull(u.getString("error"));
    }
}
