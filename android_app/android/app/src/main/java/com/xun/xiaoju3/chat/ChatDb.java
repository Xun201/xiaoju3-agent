package com.xun.xiaoju3.chat;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;

import java.util.ArrayList;

/** 聊天本地库（第二根柱子）：历史与待发消息全部落手机本地 SQLite，
 *  打开先读本地渲染、不等网络（柱子一口径）。 */
public class ChatDb extends SQLiteOpenHelper {

    public static class Msg {
        public long id;
        public String role;    // "user" | "bot"
        public String text;
        public long ts;        // 毫秒
        public String status;  // "sent" | "pending" | "failed"
        public String source;  // bot 消息的来源（☁️/🏠），user 为空
    }

    private static final String TABLE = "messages";

    public ChatDb(Context c) {
        super(c, "chat.db", null, 1);
    }

    @Override
    public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE " + TABLE + " ("
                + "_id INTEGER PRIMARY KEY AUTOINCREMENT, "
                + "role TEXT NOT NULL, text TEXT NOT NULL, ts INTEGER NOT NULL, "
                + "status TEXT NOT NULL DEFAULT 'sent', source TEXT)");
    }

    @Override
    public void onUpgrade(SQLiteDatabase db, int oldV, int newV) {
        // 0.0.2 首版，暂无升级路径
    }

    public long insert(String role, String text, long ts, String status, String source) {
        ContentValues v = new ContentValues();
        v.put("role", role);
        v.put("text", text);
        v.put("ts", ts);
        v.put("status", status);
        v.put("source", source);
        return getWritableDatabase().insert(TABLE, null, v);
    }

    public void updateStatus(long id, String status) {
        ContentValues v = new ContentValues();
        v.put("status", status);
        getWritableDatabase().update(TABLE, v, "_id=?", new String[]{String.valueOf(id)});
    }

    public void setSource(long id, String source) {
        ContentValues v = new ContentValues();
        v.put("source", source);
        getWritableDatabase().update(TABLE, v, "_id=?", new String[]{String.valueOf(id)});
    }

    /** 全量按时间正序（列表小，0.0.2 不做分页）。 */
    public ArrayList<Msg> loadAll() {
        ArrayList<Msg> out = new ArrayList<Msg>();
        Cursor c = getReadableDatabase().query(TABLE, null, null, null, null, null, "ts ASC, _id ASC");
        try {
            while (c.moveToNext()) {
                Msg m = new Msg();
                m.id = c.getLong(c.getColumnIndexOrThrow("_id"));
                m.role = c.getString(c.getColumnIndexOrThrow("role"));
                m.text = c.getString(c.getColumnIndexOrThrow("text"));
                m.ts = c.getLong(c.getColumnIndexOrThrow("ts"));
                m.status = c.getString(c.getColumnIndexOrThrow("status"));
                m.source = c.getString(c.getColumnIndexOrThrow("source"));
                out.add(m);
            }
        } finally {
            c.close();
        }
        return out;
    }
}
