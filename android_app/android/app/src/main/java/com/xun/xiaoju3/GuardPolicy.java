package com.xun.xiaoju3;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

/**
 * 代操作禁区（2026-11-20 老板红线，最高优先级）。
 *
 * 「银行和支付类就直接断掉，金融类 App 也可以直接断掉」——这里落成代码级
 * 判据：包名命中即视为禁区，调用方**必须先查这里**再决定能不能代为操作。
 *
 * 设计取舍：
 *   • 用包名关键词而不是白名单，宁可错杀（多禁一个 App）也不放过；
 *   • 一律小写比对，避免大小写绕过；
 *   • 只做判断，不执行任何动作——停手逻辑在调用方，且**不提供任何
 *     「确认后继续」的后门**（老板原话：不许有例外通道）。
 */
public final class GuardPolicy {

    /** 金融类包名关键词（命中即禁）。分成三段便于阅读与增补。 */
    private static final List<String> FINANCE_KEYWORDS = new ArrayList<>(Arrays.asList(
            // 银行
            "bank", "icbc", "ccb", "abchina", "boc", "cmbchina", "spdb", "cib",
            "cebbank", "psbc", "bocom", "cmbc", "ecitic", "pingan", "hxb",
            "bankof", "unionpay",
            // 支付 / 钱包 / 转账
            "alipay", "alipayhk", "tenpay", "wechatpay", "wxpay", "unionpay",
            "wallet", "paypal", "stripe", "pay", "payment", "bill",
            // 证券 / 基金 / 理财 / 期货
            "securities", "stock", "broker", "fund", "fortune", "wealth",
            "eastmoney", "ths", "hexun", "futures", "ctp", "tougu", "jiucaigupiao",
            // 加密货币
            "binance", "okx", "huobi", "coinbase", "wallet.crypto", "tokenpocket",
            "imtoken", "metamask",
            // 银行类安全控件 / 数字证书
            "ukey", "usbkey", "securitycontrol", "dncontrol"
    ));

    /** 明确豁免（自家 App 与系统设置，避免误伤自己）。 */
    private static final List<String> ALLOW_EXACT = Arrays.asList(
            "com.xun.xiaoju3",
            "com.android.settings"
    );

    private GuardPolicy() {
    }

    /** 是否金融/支付类（禁区）。命中即返回 true，调用方必须停手。 */
    public static boolean isFinancial(String packageName) {
        if (packageName == null) {
            return false;
        }
        String p = packageName.toLowerCase(Locale.ROOT).trim();
        if (p.isEmpty()) {
            return false;
        }
        for (String allow : ALLOW_EXACT) {
            if (p.equals(allow)) {
                return false;
            }
        }
        for (String kw : FINANCE_KEYWORDS) {
            if (p.contains(kw)) {
                return true;
            }
        }
        return false;
    }

    /** 拦截原因（人话，直接给界面用）。 */
    public static String reasonFor(String packageName) {
        return "「" + packageName + "」属于金融/支付类，小橘一律不代操作，请你自己处理";
    }
}
