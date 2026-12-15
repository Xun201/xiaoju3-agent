package com.xun.xiaoju3.chat;

/** 聊天通道抽象（第二根柱子）：实现可替换——0.0.2 用连电脑 HTTP 过渡通道，
 *  以后换「本地内核 ↔ Qt 版」新协议时只换实现类，界面与本地库零改动。 */
public interface ChatTransport {

    int CONNECTED = 0;
    int CONNECTING = 1;
    int DISCONNECTED = 2;

    interface Listener {
        /** 连接三态（未连接/连接中/已连接）唯一驱动点。 */
        void onState(int state);
        /** 电脑回复到达（role=bot 的新消息）。 */
        void onReply(String text, String source);
        /** send() 的结果回调（乐观插入的行按 rowId 收尾）。 */
        void onSendResult(long rowId, boolean ok, String error);
    }

    void setListener(Listener l);

    /** 连电脑：baseUrl 形如 http://192.168.x.x:5003。 */
    void connect(String baseUrl);

    void disconnect();

    boolean isBusy();

    /** 发一条用户消息（后台执行，结果经 onSendResult 回）。 */
    void send(long rowId, String text);
}
