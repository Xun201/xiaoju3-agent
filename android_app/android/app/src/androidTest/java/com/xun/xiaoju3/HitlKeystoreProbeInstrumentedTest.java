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
 * 批117/118 仪器化测试（云测试平台可用，不依赖 ADB/开发者模式）：
 * 路径 a 编译不可行（compileSdk 34 但 cap 插件链无 Ed25519/EdDSA 支持）
 * → 探测恒报 supported=false/mode=b（自动降级）；AES-GCM 包装→解密往返一致。
 */
@RunWith(AndroidJUnit4.class)
public class HitlKeystoreProbeInstrumentedTest {

    private Context ctx() {
        return InstrumentationRegistry.getInstrumentation().getTargetContext();
    }

    @Test
    public void probeReportsUnsupportedAndModeB() {
        HitlKeystorePlugin plugin = new HitlKeystorePlugin();
        JSObject ret = plugin.probeInternal(ctx());
        assertNotNull(ret);
        assertFalse("unsupported 探测应返回 false",
            "true".equals(ret.getString("supported")));
        assertEquals("b", ret.getString("mode"));
        assertNotNull(ret.getString("reason"));
    }

    @Test
    public void wrapUnwrapRoundtrip() {
        HitlKeystorePlugin plugin = new HitlKeystorePlugin();
        byte[] priv = new byte[32];
        for (int i = 0; i < 32; i++) priv[i] = (byte) (i * 7);
        String privB64 = android.util.Base64.encodeToString(
            priv, android.util.Base64.DEFAULT);
        JSObject wrapped = plugin.wrapInternal(ctx(), privB64);
        assertTrue(wrapped.getBool("ok"));
        JSObject unwrapped = plugin.unwrapInternal(ctx());
        assertTrue(unwrapped.getBool("ok"));
        assertEquals(privB64, unwrapped.getString("privB64"));
    }
}
