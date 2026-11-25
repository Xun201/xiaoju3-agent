package com.xun.xiaoju3;

import android.content.Context;
import android.hardware.ConsumerIrManager;
import android.os.Build;

import com.getcapacitor.JSArray;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/**
 * 红外发射（格力空调协议）。
 *
 * 手机自带红外发射器时，通过系统 ConsumerIrManager 直接发码，不依赖任何 App、
 * 不联网、不用 root。协议与 IRremoteESP8266 的 ir_Gree 一致：
 * 38kHz 载波，头 9000/4500，位 620+1600(1)/540(0)，两块 4 字节中间插 3 位块尾 010，
 * 块间 620/19980，末字节高半字节是 Kelvinator 式块校验。
 *
 * JS 侧调用：
 *   IrRemote.hasEmitter()                    -> {hasIr, carriers}
 *   IrRemote.sendGree({power,mode,temp,fan,swingV}) -> {ok, state, hex}
 */
@CapacitorPlugin(name = "IrRemote")
public class IrRemotePlugin extends Plugin {

    private static final int CARRIER_HZ = 38000;
    private static final int HDR_MARK = 9000;
    private static final int HDR_SPACE = 4500;
    private static final int BIT_MARK = 620;
    private static final int ONE_SPACE = 1600;
    private static final int ZERO_SPACE = 540;
    private static final int MSG_SPACE = 19980;
    private static final int CHECKSUM_START = 10;
    private static final int[] BLOCK_FOOTER = {0, 1, 0};

    private ConsumerIrManager ir() {
        Context ctx = getContext();
        return (ConsumerIrManager) ctx.getSystemService(Context.CONSUMER_IR_SERVICE);
    }

    @PluginMethod
    public void hasEmitter(PluginCall call) {
        JSObject out = new JSObject();
        ConsumerIrManager ir = ir();
        boolean has = ir != null && (Build.VERSION.SDK_INT < 19 || ir.hasIrEmitter());
        out.put("hasIr", has);
        JSArray carriers = new JSArray();
        if (has) {
            try {
                for (ConsumerIrManager.CarrierFrequencyRange r : ir.getCarrierFrequencies()) {
                    JSObject o = new JSObject();
                    o.put("min", r.getMinFrequency());
                    o.put("max", r.getMaxFrequency());
                    carriers.put(o);
                }
            } catch (Exception ignored) {
            }
        }
        out.put("carriers", carriers);
        call.resolve(out);
    }

    @PluginMethod
    public void sendGree(PluginCall call) {
        final boolean power = Boolean.TRUE.equals(call.getBoolean("power", false));
        final int mode = call.getInt("mode", 1);        // 0自动 1制冷 2除湿 3送风 4制热
        final int temp = call.getInt("temp", 26);
        final int fan = call.getInt("fan", 0);          // 0自动 1小 2中 3大
        final int swingV = call.getInt("swingV", 0);

        ConsumerIrManager ir = ir();
        if (ir == null || (Build.VERSION.SDK_INT >= 19 && !ir.hasIrEmitter())) {
            call.reject("这台手机没有红外发射器");
            return;
        }
        final byte[] state;
        try {
            state = buildState(power, mode, temp, fan, swingV);
        } catch (Exception e) {
            call.reject("编码失败: " + e.getMessage());
            return;
        }
        final int[] pattern = stateToPattern(state);
        new Thread(() -> {
            JSObject out = new JSObject();
            try {
                ir.transmit(CARRIER_HZ, pattern);
                out.put("ok", true);
                out.put("state", describe(state));
                out.put("hex", hex(state));
                call.resolve(out);
            } catch (Exception e) {
                call.reject("发射失败: " + e.getMessage());
            }
        }, "xj3-ir-send").start();
    }

    /** 按格力位域拼 8 字节状态。 */
    private static byte[] buildState(boolean power, int mode, int temp, int fan, int swingV) {
        if (temp < 16) temp = 16;
        if (temp > 30) temp = 30;
        if (mode == 0) temp = 25;          // 自动模式锁定 25℃
        if (mode == 2) fan = 1;            // 除湿锁定小风
        boolean modelA = power;            // YAW1F 机型位随开机置位

        byte[] st = new byte[8];
        st[0] = (byte) ((mode & 0x07)
                | ((power ? 1 : 0) << 3)
                | ((fan & 0x03) << 4));
        st[1] = (byte) ((temp - 16) & 0x0F);
        st[2] = (byte) (0x20 | (modelA ? 1 << 6 : 0));
        st[3] = (byte) (0b0101 << 4);
        st[4] = (byte) (swingV & 0x0F);
        st[5] = (byte) (0b100 << 3);
        st[6] = 0;
        st[7] = (byte) (blockChecksum(st) << 4);
        return st;
    }

    private static int blockChecksum(byte[] state) {
        int sum = CHECKSUM_START;
        for (int i = 0; i < 4 && i < state.length - 1; i++) sum += state[i] & 0x0F;
        for (int i = 4; i < state.length - 1; i++) sum += (state[i] >> 4) & 0x0F;
        return sum & 0x0F;
    }

    private static int[] stateToPattern(byte[] state) {
        int[] buf = new int[160];
        int n = 0;
        buf[n++] = HDR_MARK;
        buf[n++] = HDR_SPACE;
        for (int i = 0; i < 4; i++) n = emitByte(buf, n, state[i]);
        n = emitFooter(buf, n);
        for (int i = 4; i < 8; i++) n = emitByte(buf, n, state[i]);
        n = emitFooter(buf, n);
        int[] out = new int[n];
        System.arraycopy(buf, 0, out, 0, n);
        return out;
    }

    private static int emitByte(int[] buf, int n, byte b) {
        for (int i = 7; i >= 0; i--) {
            int bit = (b >> i) & 1;
            buf[n++] = BIT_MARK;
            buf[n++] = bit == 1 ? ONE_SPACE : ZERO_SPACE;
        }
        return n;
    }

    private static int emitFooter(int[] buf, int n) {
        for (int bit : BLOCK_FOOTER) {
            buf[n++] = BIT_MARK;
            buf[n++] = bit == 1 ? ONE_SPACE : ZERO_SPACE;
        }
        buf[n++] = BIT_MARK;
        buf[n++] = MSG_SPACE;
        return n;
    }

    private static String describe(byte[] st) {
        int b0 = st[0] & 0xFF, b1 = st[1] & 0xFF;
        String[] modes = {"自动", "制冷", "除湿", "送风", "制热", "节能"};
        String[] fans = {"自动", "小风", "中风", "大风"};
        int mode = b0 & 0x07, fan = (b0 >> 4) & 0x03, temp = (b1 & 0x0F) + 16;
        return (power(b0) ? "开" : "关") + " " +
                (mode < modes.length ? modes[mode] : String.valueOf(mode)) + " " +
                temp + "℃ " + (fan < fans.length ? fans[fan] : String.valueOf(fan));
    }

    private static boolean power(int b0) {
        return ((b0 >> 3) & 1) == 1;
    }

    private static String hex(byte[] data) {
        StringBuilder sb = new StringBuilder();
        for (byte b : data) sb.append(String.format("%02x", b));
        return sb.toString();
    }
}
