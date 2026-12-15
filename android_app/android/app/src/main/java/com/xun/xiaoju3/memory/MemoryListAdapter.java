package com.xun.xiaoju3.memory;

import android.content.Context;
import android.graphics.Color;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.List;

/** 记忆列表适配器（原生 ListView 行：正文＋标签＋时间，作废置灰划线）。 */
public class MemoryListAdapter extends BaseAdapter {

    private final Context ctx;
    private final List<MemoryDb.Row> rows = new ArrayList<MemoryDb.Row>();

    public MemoryListAdapter(Context c) {
        this.ctx = c;
    }

    public void refill(List<MemoryDb.Row> newRows) {
        rows.clear();
        rows.addAll(newRows);
        notifyDataSetChanged();
    }

    @Override
    public int getCount() { return rows.size(); }

    @Override
    public MemoryDb.Row getItem(int position) { return rows.get(position); }

    @Override
    public long getItemId(int position) { return position; }

    @Override
    public View getView(int position, View convertView, ViewGroup parent) {
        MemoryDb.Row r = getItem(position);
        LinearLayout row = new LinearLayout(ctx);
        row.setOrientation(LinearLayout.VERTICAL);
        row.setPadding(d(12), d(10), d(12), d(10));
        TextView text = new TextView(ctx);
        text.setText(r.text);
        text.setTextSize(14);
        text.setTextColor(r.deleted ? Color.parseColor("#9ca3af")
                : Color.parseColor("#1f2937"));
        row.addView(text);
        TextView meta = new TextView(ctx);
        meta.setText((r.tags == null || r.tags.isEmpty() ? "" : r.tags + " · ")
                + (r.updatedAt == null ? "" : r.updatedAt)
                + (r.deleted ? " · 已作废" : ""));
        meta.setTextSize(11);
        meta.setTextColor(Color.parseColor("#9ca3af"));
        row.addView(meta);
        return row;
    }

    private int d(int v) {
        return Math.round(v * ctx.getResources().getDisplayMetrics().density);
    }
}
