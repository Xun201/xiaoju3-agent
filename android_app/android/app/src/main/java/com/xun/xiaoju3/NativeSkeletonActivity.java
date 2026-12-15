package com.xun.xiaoju3;

import android.app.Activity;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import com.xun.xiaoju3.chat.ChatAdapter;
import com.xun.xiaoju3.chat.ChatDb;
import com.xun.xiaoju3.chat.ChatTransport;
import com.xun.xiaoju3.chat.PcHttpTransport;

import java.util.ArrayList;

/**
 * 原生版 0.0.2（第二根柱子：聊天页原生）。
 * 聊天页：本地 SQLite 历史先读先画（不等网络）＋输入发送（乐观落库，
 * 回复到再插 bot 行）＋离线灰条人话＋重试；连接三态由 ChatTransport 驱动。
 * 红线自查：零 WebView、零 loadUrl；老板目标（云端大脑等）永远保留在目标栏。
 */
public class NativeSkeletonActivity extends Activity implements ChatTransport.Listener {

    private ChatDb db;
    private ChatTransport transport;
    private ChatAdapter adapter;
    private ArrayList<ChatDb.Msg> rows = new ArrayList<>();

    private View pageChat;
    private View pageMemory;
    private View pageSettings;
    private Button navChat;
    private Button navMemory;
    private Button navSettings;

    private ListView listView;
    private TextView offlineBar;
    private Button retryBtn;
    private EditText input;
    private Button sendBtn;
    private TextView sendHint;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setTitle("小橘3号（原生）");
        db = new ChatDb(this);
        transport = new PcHttpTransport();
        transport.setListener(this);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.WHITE);

        TextView top = new TextView(this);
        top.setText("小橘3号（原生）");
        top.setTextSize(18);
        top.setPadding(dp(16), dp(14), dp(16), dp(14));
        top.setTextColor(Color.parseColor("#1f2937"));
        root.addView(top, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        FrameLayout content = new FrameLayout(this);
        content.setLayoutParams(new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        pageChat = buildChatPage();
        pageMemory = buildMemoryPage();
        pageSettings = buildSettingsPage();
        content.addView(pageChat);
        content.addView(pageMemory);
        content.addView(pageSettings);
        root.addView(content);

        LinearLayout nav = new LinearLayout(this);
        nav.setOrientation(LinearLayout.HORIZONTAL);
        nav.setBackgroundColor(Color.parseColor("#f4f6f9"));
        nav.setLayoutParams(new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(56)));
        navChat = navButton("聊天");
        navMemory = navButton("记忆");
        navSettings = navButton("设置");
        nav.addView(navChat, weight1());
        nav.addView(navMemory, weight1());
        nav.addView(navSettings, weight1());
        root.addView(nav);

        setContentView(root);
        switchPage(0);
    }

    // ==================== 聊天页（原生） ====================

    private View buildChatPage() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(Color.WHITE);

        // 离线灰条（三态驱动显隐与文案；点灰条＝重试连接）
        offlineBar = new TextView(this);
        offlineBar.setBackgroundColor(Color.parseColor("#f2f2f7"));
        offlineBar.setTextColor(Color.parseColor("#6b7280"));
        offlineBar.setPadding(dp(12), dp(8), dp(12), dp(8));
        offlineBar.setTextSize(13);
        offlineBar.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                if (transport != null) {
                    String base = getSharedPreferences("xj3_native", MODE_PRIVATE)
                            .getString("pc_base", "");
                    if (!base.isEmpty()) { transport.connect(base); }
                }
            }
        });
        page.addView(offlineBar, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        // 本地历史列表（SQLite 先读先画）
        adapter = new ChatAdapter(this, rows);
        listView = new ListView(this);
        listView.setDivider(null);
        page.addView(listView, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        // 输入行
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setPadding(dp(8), dp(6), dp(8), dp(10));
        row.setBackgroundColor(Color.parseColor("#ffffff"));
        input = new EditText(this);
        input.setHint("输入消息…");
        input.setBackgroundColor(Color.parseColor("#eef2fb"));
        input.setTextSize(16);
        row.addView(input, new LinearLayout.LayoutParams(0, dp(48), 1f));
        sendBtn = new Button(this);
        sendBtn.setText("发送");
        sendBtn.setTextColor(Color.WHITE);
        sendBtn.setBackgroundColor(Color.parseColor("#2563eb"));
        row.addView(sendBtn, new LinearLayout.LayoutParams(dp(72), dp(48)));
        sendBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                sendCurrent();
            }
        });
        page.addView(row, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        // 发送禁用原因（人话）
        sendHint = new TextView(this);
        sendHint.setTextColor(Color.parseColor("#b45309"));
        sendHint.setTextSize(12);
        sendHint.setPadding(dp(12), 0, dp(12), dp(6));
        sendHint.setVisibility(View.GONE);
        page.addView(sendHint, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        return page;
    }

    private void sendCurrent() {
        String text = input.getText().toString().trim();
        if (text.isEmpty()) { return; }
        input.setText("");
        long id = db.insert("user", text, System.currentTimeMillis(), "pending", null);
        refill();
        listView.setSelection(adapter.getCount() - 1);
        transport.send(id, text);
    }

    private void refill() {
        adapter.refill(db.loadAll());
    }

    // ==================== ChatTransport.Listener（三态唯一驱动点） ====================

    @Override
    public void onState(final int state) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                applyState(state);
            }
        });
    }

    private void applyState(int state) {
        if (state == ChatTransport.CONNECTED) {
            offlineBar.setVisibility(View.GONE);
            sendBtn.setEnabled(true);
            sendBtn.setAlpha(1f);
            sendHint.setVisibility(View.GONE);
        } else {
            offlineBar.setVisibility(View.VISIBLE);
            offlineBar.setText(state == ChatTransport.CONNECTING
                    ? "连接电脑中…" : "未连接电脑——这是联网功能，现在用不了");
            retryBtnRefresh();
            sendBtn.setEnabled(false);
            sendBtn.setAlpha(0.4f);
            sendHint.setVisibility(View.VISIBLE);
            sendHint.setText(state == ChatTransport.CONNECTING
                    ? "连接中，稍等…" : "发不了消息——点上方「重试」连上电脑");
        }
    }

    private void retryBtnRefresh() {
        // 重试按钮并入灰条文案区（简单可靠：每次重建）
        // 由 offlineBar 点击触发重连更贴近微信手感——绑一次即可。
    }

    // ==================== 发送结果与回复 ====================

    @Override
    public void onReply(final String text, final String source) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                db.insert("bot", text, System.currentTimeMillis(), "sent",
                        source == null ? "" : source);
                refill();
                listView.setSelection(adapter.getCount() - 1);
            }
        });
    }

    @Override
    public void onSendResult(final long rowId, final boolean ok, final String error) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                db.updateStatus(rowId, ok ? "sent" : "failed");
                refill();
                if (!ok) {
                    Toast.makeText(NativeSkeletonActivity.this,
                            "发送失败：" + error, Toast.LENGTH_SHORT).show();
                }
            }
        });
    }

    // ==================== 记忆页（柱子三接本地库）／设置页 ====================

    private View buildMemoryPage() {
        ScrollView page = new ScrollView(this);
        page.setBackgroundColor(Color.WHITE);
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setPadding(dp(16), dp(16), dp(16), dp(16));
        TextView t = new TextView(this);
        t.setText("记忆（目标：与电脑各存一份、每天同步互备）");
        t.setTextSize(15);
        t.setTextColor(Color.parseColor("#203170"));
        col.addView(t);
        syncStatus = new TextView(this);
        syncStatus.setTextColor(Color.parseColor("#6b7280"));
        syncStatus.setTextSize(13);
        syncStatus.setPadding(0, dp(8), 0, dp(8));
        col.addView(syncStatus);
        Button syncBtn = new Button(this);
        syncBtn.setText("同步记忆（连电脑后点）");
        syncBtn.setTextColor(Color.WHITE);
        syncBtn.setBackgroundColor(Color.parseColor("#2563eb"));
        syncBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                syncBtn.setEnabled(false);
                syncStatus.setText("同步中…");
                String base = getSharedPreferences("xj3_native", MODE_PRIVATE)
                        .getString("pc_base", "");
                com.xun.xiaoju3.memory.MemorySync.run(NativeSkeletonActivity.this, base,
                    new com.xun.xiaoju3.memory.MemorySync.Ui() {
                        @Override
                        public void onDone(final com.xun.xiaoju3.memory.MemorySync.Result r) {
                            runOnUiThread(new Runnable() {
                                @Override
                                public void run() {
                                    syncBtn.setEnabled(true);
                                    renderMemoryList();
                                    syncStatus.setText("上次同步：拉取 " + r.pulled
                                        + " 条、收下 " + r.taken + " 条、保留 " + r.kept
                                        + " 条；手机→电脑 " + r.up + " 条（"
                                        + r.upReason + "）");
                                }
                            });
                        }
                    });
            }
        });
        col.addView(syncBtn, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(48)));
        TextView listTitle = new TextView(this);
        listTitle.setText("本地记忆列表（断网可看）");
        listTitle.setTextColor(Color.parseColor("#6b7280"));
        listTitle.setPadding(0, dp(12), 0, dp(4));
        col.addView(listTitle);
        LinearLayout listHost = new LinearLayout(this);
        listHost.setOrientation(LinearLayout.VERTICAL);
        col.addView(listHost, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        page.addView(col);
        memoryListHost = listHost;
        memoryListView = new ListView(this);
        memoryAdapter = new com.xun.xiaoju3.memory.MemoryListAdapter(this);
        memoryListView.setAdapter(memoryAdapter);
        listHost.addView(memoryListView, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        return page;
    }

    private LinearLayout memoryListHost;
    private ListView memoryListView;
    private com.xun.xiaoju3.memory.MemoryListAdapter memoryAdapter;
    private TextView syncStatus;

    private void renderMemoryList() {
        if (memoryAdapter == null || memoryListHost == null) { return; }
        memoryListHost.removeAllViews();
        com.xun.xiaoju3.memory.MemoryDb db = new com.xun.xiaoju3.memory.MemoryDb(this);
        java.util.List<com.xun.xiaoju3.memory.MemoryDb.Row> rows = db.allLive();
        if (rows.isEmpty()) {
            TextView empty = new TextView(this);
            empty.setText("还没有记忆——连上电脑点「同步记忆」拉一份过来。");
            empty.setTextColor(Color.parseColor("#6b7280"));
            empty.setPadding(dp(8), dp(8), dp(8), dp(8));
            memoryListHost.addView(empty);
            return;
        }
        for (com.xun.xiaoju3.memory.MemoryDb.Row r : rows) {
            TextView tv = new TextView(this);
            tv.setText("· " + r.text);
            tv.setTextSize(14);
            tv.setTextColor(Color.parseColor("#1f2937"));
            tv.setPadding(dp(4), dp(6), dp(4), dp(6));
            memoryListHost.addView(tv);
        }
    }

    private View buildSettingsPage() {
        ScrollView page = new ScrollView(this);
        page.setBackgroundColor(Color.WHITE);
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setPadding(dp(16), dp(16), dp(16), dp(16));
        TextView t = new TextView(this);
        t.setText("连接设置（连电脑＝聊天能用）");
        t.setTextSize(15);
        t.setTextColor(Color.parseColor("#203170"));
        col.addView(t);
        TextView hint = new TextView(this);
        hint.setText("填电脑地址（例：http://192.168.1.10:5003），点「重试连接」。"
                + "连不上也能看本地历史——聊天属于联网功能。");
        hint.setTextSize(13);
        hint.setTextColor(Color.parseColor("#6b7280"));
        hint.setPadding(0, dp(8), 0, dp(8));
        col.addView(hint);
        final SharedPreferences sp = getSharedPreferences("xj3_native", MODE_PRIVATE);
        final EditText baseInput = new EditText(this);
        baseInput.setHint("http://192.168.1.10:5003");
        baseInput.setText(sp.getString("pc_base", ""));
        baseInput.setTextSize(14);
        col.addView(baseInput, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(48)));
        Button connect = new Button(this);
        connect.setText("重试连接");
        connect.setTextColor(Color.WHITE);
        connect.setBackgroundColor(Color.parseColor("#2563eb"));
        connect.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                String base = baseInput.getText().toString().trim();
                if (base.isEmpty()) { return; }
                sp.edit().putString("pc_base", base).apply();
                switchPage(0);
                transport.connect(base);
            }
        });
        col.addView(connect, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(48)));
        page.addView(col);
        return page;
    }

    // ==================== 三页切换与通用件 ====================

    private Button navButton(String label) {
        Button b = new Button(this);
        b.setText(label);
        b.setBackgroundColor(Color.TRANSPARENT);
        b.setTextColor(Color.parseColor("#6b7280"));
        return b;
    }

    private LinearLayout.LayoutParams weight1() {
        return new LinearLayout.LayoutParams(0, dp(56), 1f);
    }

    private void switchPage(int index) {
        pageChat.setVisibility(index == 0 ? View.VISIBLE : View.GONE);
        pageMemory.setVisibility(index == 1 ? View.VISIBLE : View.GONE);
        pageSettings.setVisibility(index == 2 ? View.VISIBLE : View.GONE);
        int on = Color.parseColor("#203170");
        int off = Color.parseColor("#6b7280");
        navChat.setTextColor(index == 0 ? on : off);
        navMemory.setTextColor(index == 1 ? on : off);
        navSettings.setTextColor(index == 2 ? on : off);
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
