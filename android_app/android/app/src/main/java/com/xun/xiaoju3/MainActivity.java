package com.xun.xiaoju3;

import android.Manifest;
import android.content.Intent;
import android.os.Bundle;
import androidx.core.app.ActivityCompat;
import com.getcapacitor.Bridge;
import com.getcapacitor.BridgeActivity;
import com.getcapacitor.BridgeWebViewClient;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebView;
import android.os.Build;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        // 2026-11-02 前台服务批：注册保活插件（本地插件须在 super.onCreate 前）
        registerPlugin(KeepAlivePlugin.class);
        // 批117：HITL 签名能力插件（Keystore 探测+Ed25519 签名+AES-GCM 降级存储）
        registerPlugin(HitlKeystorePlugin.class);
        // 批184：接管态悬浮窗（亮边框 + 状态条 + 停手），只做显示、不碰任何 App
        registerPlugin(TakeoverOverlayPlugin.class);
        // 家电控制：红外发射（格力空调协议），手机自带红外即可发码，不联网
        registerPlugin(IrRemotePlugin.class);
        // 批202（甲路线）：用户 CA 引导安装（KeyChain 系统安装器）
        registerPlugin(CertInstallPlugin.class);
        // 批203（乙′）：本地回环桥＋指纹首次信任
        registerPlugin(RelayBridgePlugin.class);
        // 批204（传文件阶段二·电脑→手机）：字节落进手机「下载」目录
        registerPlugin(FileSaverPlugin.class);
        // 批206c（意识包）：手机端读 .xj3soul（流式解密＋轻量记忆 SQLite）
        registerPlugin(SoulPackPlugin.class);
        super.onCreate(savedInstanceState);
        // 启动即请求运行时权限：相机（扫码配对）+ 麦克风（移动端语音转写，
        // WebView getUserMedia 需宿主持有授权后 onPermissionRequest 才会被放行）
        // + 通知（Android 13+ 前台服务常驻通知的展示权，拒绝则通知隐藏服务仍活）
        ActivityCompat.requestPermissions(this,
            new String[]{Manifest.permission.CAMERA,
                         Manifest.permission.RECORD_AUDIO,
                         Manifest.permission.POST_NOTIFICATIONS}, 1001);
        // 红线加固 A3：渲染进程崩溃接管（2026-10-31 队长最高指令）——
        // WebView 渲染进程被杀（OOM/异常）绝不留死屏，recreate() 整体重建
        //（mobile.html 资产本地，重建即活）
        //
        // ★ P0 修复（2026-10-31 白屏事故）：本块曾用裸 WebViewClient 整体替换
        //   桥 client，把 BridgeWebViewClient.shouldInterceptRequest —— Capacitor
        //   本地资产拦截的唯一入口 —— 一并拆掉，http://localhost/ 直落网络栈
        //   → net::ERR_CONNECTION_REFUSED → 白屏（v2.3.1-cap 坏包根因）。
        //   现改为继承 BridgeWebViewClient 仅覆写 onRenderProcessGone，并经
        //   Bridge.setWebViewClient 正门装回（同步更新桥内部 webViewClient
        //   引用，本地资产拦截/外链跳转/onPageStarted 全链保留）。
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && bridge != null) {
            bridge.setWebViewClient(new RenderGoneClient(bridge, this));
        }
    }

    /* 批206d：SAF 选文件结果转发（意识包）——CertInstall 用 9107，
     * 意识包用 9108，互不撞号；data=null=用户取消（如实回 JS「已取消」）。 */
    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == 9108) {
            SoulPackPlugin.onPickResult(resultCode == RESULT_OK ? data : null);
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    /**
     * 渲染进程崩溃接管 client。
     * 必须继承 BridgeWebViewClient：shouldInterceptRequest（本地资产服务）、
     * shouldOverrideUrlLoading（外链跳转）、onPageStarted（bridge.reset）全部
     * 继承保留，仅追加"渲染进程死亡→重建 Activity"一条语义。
     */
    private static class RenderGoneClient extends BridgeWebViewClient {
        private final MainActivity activity;

        RenderGoneClient(Bridge bridge, MainActivity activity) {
            super(bridge);
            this.activity = activity;
        }

        @Override
        public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
            // 先走桥原逻辑（通知 WebView 监听者），保住继承链语义；
            // 崩溃的 view 上 loadUrl 无效——recreate() 整体重建才是干净恢复
            super.onRenderProcessGone(view, detail);
            activity.recreate();
            return true;   // 已接管，不再销毁 Activity
        }
    }
}
