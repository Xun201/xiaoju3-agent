package com.xun.xiaoju3;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/**
 * KeepAlivePlugin —— JS→原生 保活桥（2026-11-02 前台服务批）。
 *
 * 手机端 mobile_app.js 在中继隧道握手成功（wave_ack）时调 start()，
 * 中继关闭/降级/协议不匹配时调 stop()。浏览器/旧包无此插件=JS 侧守卫
 * 静默跳过（window.Capacitor.Plugins.KeepAlive 不存在）。
 *
 * 选型：自写内聚（~150 行）而非 npm 插件——@fainthit 包无 repository
 * 不可审计（法则 1 红线）、jpaschalis 包 2023 停更；详见 agent_events
 * 2026-11-02 decision 条目。
 */
@CapacitorPlugin(name = "KeepAlive")
public class KeepAlivePlugin extends Plugin {

    @PluginMethod
    public void start(PluginCall call) {
        JSObject ret = new JSObject();
        try {
            KeepAliveService.start(getContext().getApplicationContext());
            ret.put("ok", true);
        } catch (Throwable t) {
            // P0 教训（2026-11-02）：原生失败=降级为普通模式，绝不带崩 APP
            // （含 Android 12+ 后台启动限制 ForegroundServiceStartNotAllowedException）
            ret.put("ok", false);
            ret.put("error", String.valueOf(t.getMessage()));
        }
        call.resolve(ret);
    }

    @PluginMethod
    public void stop(PluginCall call) {
        JSObject ret = new JSObject();
        try {
            KeepAliveService.stop(getContext().getApplicationContext());
            ret.put("ok", true);
        } catch (Throwable t) {
            ret.put("ok", false);
        }
        call.resolve(ret);
    }
}
