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
        try {
            KeepAliveService.start(getContext().getApplicationContext());
            JSObject ret = new JSObject();
            ret.put("ok", true);
            call.resolve(ret);
        } catch (Exception e) {
            call.reject("keepalive start failed: " + e.getMessage());
        }
    }

    @PluginMethod
    public void stop(PluginCall call) {
        try {
            KeepAliveService.stop(getContext().getApplicationContext());
            JSObject ret = new JSObject();
            ret.put("ok", true);
            call.resolve(ret);
        } catch (Exception e) {
            call.reject("keepalive stop failed: " + e.getMessage());
        }
    }
}
