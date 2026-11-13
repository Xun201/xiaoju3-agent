package com.xun.xiaoju3;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;

import android.content.Context;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import com.getcapacitor.JSObject;
import org.junit.Test;
import org.junit.runner.RunWith;

/**
 * 批117 仪器化测试（云测试平台可用，不依赖 ADB/开发者模式）：
 * 路径 a 编译不可行（compileSdk<33 无 Ed25519 Keystore）→ 探测恒报
 * supported=false/mode=b（自动降级）；AES-GCM 包装→解密往返一致。
 * 云测试跑一轮即得兼容性报告：设备数、降级触发比例（100% 预期）。
 */
@RunWith(AndroidJUnit4.class)
public class HitlKeystoreProbeInstrumentedTest {

    private Context ctx() {
        return InstrumentationRegistry.getInstrumentation().getTargetContext();
    }

    @Test
    public void probeReportsUnsupportedAndModeB() {
        // 探测恒降级 b′（编译期实锤 Ed25519 不可用），降级触发比例预期 100%
        HitlKeystorePlugin plugin = new HitlKeystorePlugin();
        JSObject ret = plugin.probeInternal(ctx());
        assertFalse(ret.getBool("supported", true));
        assertEquals("b", ret.getString("mode"));
        assertNotNull(ret.getString("reason"));
    }

    @Test
    public void wrapUnwrapRoundtrip() {
        // AES-GCM 包装→解密往返一致（密钥不出 Keystore）
        HitlKeystorePlugin plugin = new HitlKeystorePlugin();
        byte[] priv = new byte[32];   // tweetnacl Ed25519 私钥形态
        for (int i = 0; i < 32; i++) priv[i] = (byte) (i * 7);
        String privB64 = android.util.Base64.encodeToString(
            priv, android.util.Base64.DEFAULT);
        JSObject wrapped = plugin.wrapInternal(ctx(), privB64);
        assertTrue(wrapped.getBool("ok", false));
        assertEquals("b", wrapped.getString("mode"));
        JSObject unwrapped = plugin.unwrapInternal(ctx());
        assertTrue(unwrapped.getBool("ok", false));
        assertEquals(privB64, unwrapped.getString("privB64"));
    }
}
