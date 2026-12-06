package com.xun.xiaoju3;

import android.content.Intent;
import android.security.KeyChain;
import android.util.Base64;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/**
 * 批202（甲路线）：用户 CA 引导安装——把配对二维码携带的中继 CA
 * （PEM，Base64 传输）交给系统证书安装器。证书只进系统用户区，
 * 不落 app 私有目录、不进包（闸五继续拦截一切 .pem）。
 */
@CapacitorPlugin(name = "CertInstall")
public class CertInstallPlugin extends Plugin {

    @PluginMethod
    public void installCa(PluginCall call) {
        String b64 = call.getString("pemB64");
        if (b64 == null || b64.isEmpty()) {
            call.reject("pemB64 为空");
            return;
        }
        try {
            byte[] der = Base64.decode(b64, Base64.DEFAULT);
            Intent it = KeyChain.createInstallIntent();
            it.putExtra(KeyChain.EXTRA_CERTIFICATE, der);
            it.putExtra(KeyChain.EXTRA_NAME, "XiaoJu3 Relay CA");
            getActivity().startActivityForResult(it, 9107);
            call.resolve();
        } catch (Exception e) {
            call.reject("安装意图失败: " + e.getMessage());
        }
    }
}
