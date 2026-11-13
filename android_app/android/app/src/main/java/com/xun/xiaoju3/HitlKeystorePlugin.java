package com.xun.xiaoju3;

import android.content.Context;
import android.content.SharedPreferences;
import java.security.KeyStore;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/**
 * HitlKeystorePlugin —— 批117 手机端 HITL 签名能力（探测+自适应降级）。
 *
 * 批117 编译期实锤：本工程 compileSdk 无 EdDSAParameterSpec（Android
 * Keystore Ed25519 需 compileSdk 33+），路径 a（Keystore 直存 Ed25519，
 * 私钥不出硬件）编译不可行 → probe 如实返回 supported=false/mode=b，
 * 自动降级路径 b′：
 *   Keystore 生成 AES-256-GCM 对称密钥（密钥不出硬件）→ JS 侧生成
 *   Ed25519 私钥 → 原生 AES-GCM 加密后落 SharedPreferences（密文 at
 *   rest）→ 签名时解密回 JS 由 tweetnacl 完成。
 * 未来 compileSdk 升 33+ 后恢复 Ed25519 分支（git 历史批117 有完整实现）。
 */
@CapacitorPlugin(name = "HitlKeystore")
public class HitlKeystorePlugin extends Plugin {

    private static final String KEYSTORE = "AndroidKeyStore";
    private static final String AES_ALIAS = "hitl_aes_wrap";
    private static final String PREFS = "hitl_keystore";
    private static final String KEY_WRAPPED_PRIV = "wrapped_priv_b64";

    // ── 探测：Ed25519 Keystore 能力（编译期已证不可用，运行时兜底探测）──
    public JSObject probeInternal(Context ctx) {
        JSObject ret = new JSObject();
        // 本工程 compileSdk 无 EdDSAParameterSpec，Ed25519 Keystore 路径 a
        // 编译不可行（批117 实锤）→ 如实报 unsupported，自动降级 b′。
        ret.put("supported", false);
        ret.put("mode", "b");
        ret.put("reason", "compileSdk<33 无 Ed25519 Keystore 支持（批117 编译实锤），自动降级 AES-GCM 包装路径");
        return ret;
    }

    // ── 路径 b′：AES-256-GCM 包装 Ed25519 私钥落盘（密钥不出硬件）──
    public JSObject wrapInternal(Context ctx, String privB64) {
        JSObject ret = new JSObject();
        try {
            SecretKey aes = ensureAesKey(ctx);
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
            c.init(Cipher.ENCRYPT_MODE, aes);
            byte[] iv = c.getIV();
            byte[] plain = android.util.Base64.decode(privB64,
                android.util.Base64.DEFAULT);
            byte[] cipherText = c.doFinal(plain);
            SharedPreferences sp = ctx.getApplicationContext()
                .getSharedPreferences(PREFS, Context.MODE_PRIVATE);
            sp.edit().putString(KEY_WRAPPED_PRIV,
                android.util.Base64.encodeToString(iv, android.util.Base64.DEFAULT)
                + ":"
                + android.util.Base64.encodeToString(cipherText,
                    android.util.Base64.DEFAULT)).apply();
            ret.put("ok", true);
            ret.put("mode", "b");
        } catch (Throwable t) {
            ret.put("ok", false);
            ret.put("error", String.valueOf(t.getMessage()));
        }
        return ret;
    }

    // ── 路径 b′：解密取回私钥（交 JS tweetnacl 签名）──
    public JSObject unwrapInternal(Context ctx) {
        JSObject ret = new JSObject();
        try {
            SecretKey aes = ensureAesKey(ctx);
            SharedPreferences sp = ctx.getApplicationContext()
                .getSharedPreferences(PREFS, Context.MODE_PRIVATE);
            String packed = sp.getString(KEY_WRAPPED_PRIV, null);
            if (packed == null) {
                ret.put("ok", false);
                ret.put("error", "no wrapped key");
                return ret;
            }
            String[] parts = packed.split(":");
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
            c.init(Cipher.DECRYPT_MODE, aes,
                new GCMParameterSpec(128, android.util.Base64.decode(
                    parts[0], android.util.Base64.DEFAULT)));
            byte[] plain = c.doFinal(android.util.Base64.decode(parts[1],
                android.util.Base64.DEFAULT));
            ret.put("ok", true);
            ret.put("privB64", android.util.Base64.encodeToString(
                plain, android.util.Base64.DEFAULT));
        } catch (Throwable t) {
            ret.put("ok", false);
            ret.put("error", String.valueOf(t.getMessage()));
        }
        return ret;
    }

    private SecretKey ensureAesKey(Context ctx) throws Throwable {
        KeyStore ks = KeyStore.getInstance(KEYSTORE);
        ks.load(null);
        if (ks.containsAlias(AES_ALIAS)) {
            return (SecretKey) ks.getKey(AES_ALIAS, null);
        }
        KeyGenerator kg = KeyGenerator.getInstance(
            KeyProperties.KEY_ALGORITHM_AES, KEYSTORE);
        kg.init(new KeyGenParameterSpec.Builder(AES_ALIAS,
            KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .build());
        return kg.generateKey();
    }

    // ── PluginCall 壳（JS→原生入口；内部逻辑全在 *Internal 可测方法）──
    @PluginMethod
    public void probe(PluginCall call) {
        call.resolve(probeInternal(getContext()));
    }

    @PluginMethod
    public void wrapAndStorePrivKey(PluginCall call) {
        call.resolve(wrapInternal(getContext(),
            call.getString("privB64", "")));
    }

    @PluginMethod
    public void unwrapPrivKey(PluginCall call) {
        call.resolve(unwrapInternal(getContext()));
    }
}
