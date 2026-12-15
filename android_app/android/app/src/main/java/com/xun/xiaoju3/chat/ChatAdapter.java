package com.xun.xiaoju3.chat;

import android.content.Context;
import android.graphics.Color;
import android.view.Gravity;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.List;

/** 聊天列表适配器：用户右侧蓝气泡、小橘左侧白气泡＋来源标签＋时间戳，
 *  失败/发送中带状态小字（原生控件，零 WebView）。 */
public class ChatAdapter extends BaseAdapter {

    private final ArrayList<ChatDb.Msg> rows;
    private final LayoutInflater inf;

    public ChatAdapter(Context c, ArrayList<ChatDb.Msg> rows) {
        this.rows = rows;
        this.inf = LayoutInflater.from(c);
    }

    @Override
    public int getCount() { return rows.size(); }

    @Override
    public ChatDb.Msg getItem(int position) { return rows.get(position); }

    @Override
    public long getItemId(int position) { return rows.get(position).id; }

    public void refill(ArrayList<ChatDb.Msg> newRows) {
        rows.clear();
        rows.addAll(newRows);
        notifyDataSetChanged();
    }

    @Override
    public View getView(int position, View convertView, ViewGroup parent) {
        ChatDb.Msg m = getItem(position);
        LinearLayout row = new LinearLayout(parent.getContext());
        row.setOrientation(LinearLayout.VERTICAL);
        row.setPadding(dp(parent, 8), dp(parent, 4), dp(parent, 8), dp(parent, 4));
        boolean mine = "user".equals(m.role);
        row.setGravity(mine ? Gravity.END : Gravity.START);

        TextView bubble = new TextView(parent.getContext());
        bubble.setText(m.text);
        bubble.setTextSize(16);
        bubble.setPadding(dp(parent, 12), dp(parent, 8), dp(parent, 12), dp(parent, 8));
        if (mine) {
            bubble.setBackgroundColor(Color.parseColor("#2563eb"));
            bubble.setTextColor(Color.WHITE);
        } else {
            bubble.setBackgroundColor(Color.WHITE);
            bubble.setTextColor(Color.parseColor("#1f2937"));
        }
        row.addView(bubble, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        TextView meta = new TextView(parent.getContext());
        String metaText = timeText(m.ts);
        if (!mine) {
            metaText += "  ·  " + (m.source == null || m.source.isEmpty() ? "🏠 本地" : m.source);
        }
        if ("pending".equals(m.status)) { metaText += "  ·  发送中…"; }
        if ("failed".equals(m.status)) { metaText += "  ·  发送失败（连上电脑后重发）"; }
        meta.setText(metaText);
        meta.setTextSize(11);
        meta.setTextColor(Color.parseColor("#9ca3af"));
        meta.setGravity(mine ? Gravity.END : Gravity.START);
        row.addView(meta, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        return row;
    }

    private String timeText(long ts) {
        java.util.Calendar c = java.util.Calendar.getInstance();
        c.setTimeInMillis(ts);
        return String.format("%02d:%02d", c.get(java.util.Calendar.HOUR_OF_DAY),
                c.get(java.util.Calendar.MINUTE));
    }

    private int dp(View v, int v2) {
        return Math.round(v2 * v.getResources().getDisplayMetrics().density);
    }
}
