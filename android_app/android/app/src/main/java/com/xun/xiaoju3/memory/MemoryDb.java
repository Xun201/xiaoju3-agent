package com.xun.xiaoju3.memory;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;

import java.util.ArrayList;
import java.util.List;

/** 记忆本地库 + 同步台账（第三根柱子）。
 *  memories：手机本地一份记忆（origin+remote_id 唯一＝与电脑按 id 对齐）；
 *  sync_log：每次同步一行（时间/方向/条数/结果原文）——台账可查。 */
public class MemoryDb extends SQLiteOpenHelper {

    public static class Row {
        public String remoteId;
        public String origin;
        public String text;
        public long ts;
        public String updatedAt;
        public String tags;
        public boolean deleted;
    }

    public static class SyncEntry {
        public long ts;
        public String direction;
        public int count;
        public String result;
    }

    private static final String MEM = "memories";
    private static final String LOG = "sync_log";

    public MemoryDb(Context c) {
        super(c, "memory.db", null, 1);
    }

    @Override
    public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE " + MEM + " ("
                + "origin TEXT NOT NULL, remote_id TEXT NOT NULL, "
                + "text TEXT NOT NULL, ts INTEGER NOT NULL DEFAULT 0, "
                + "updated_at TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '', "
                + "deleted INTEGER NOT NULL DEFAULT 0, "
                + "PRIMARY KEY(origin, remote_id))");
        db.execSQL("CREATE TABLE " + LOG + " ("
                + "ts INTEGER PRIMARY KEY, direction TEXT NOT NULL, "
                + "count INTEGER NOT NULL, result TEXT NOT NULL)");
    }

    @Override
    public void onUpgrade(SQLiteDatabase db, int o, int n) { /* 0.0.3 首版 */ }

    public boolean upsert(Row r) {
        ContentValues v = new ContentValues();
        v.put("origin", r.origin);
        v.put("remote_id", r.remoteId);
        v.put("text", r.text);
        v.put("ts", r.ts);
        v.put("updated_at", r.updatedAt);
        v.put("tags", r.tags);
        v.put("deleted", r.deleted ? 1 : 0);
        long id = getWritableDatabase().insertWithOnConflict(
                MEM, null, v, SQLiteDatabase.CONFLICT_REPLACE);
        return id != -1;
    }

    public Row find(String origin, String remoteId) {
        Cursor c = getReadableDatabase().query(MEM, null,
                "origin=? AND remote_id=?", new String[]{origin, remoteId},
                null, null, null);
        Row r = null;
        try {
            if (c.moveToFirst()) { r = rowFrom(c); }
        } finally {
            c.close();
        }
        return r;
    }

    public List<Row> allLive() {
        return query("deleted=0");
    }

    public List<Row> all() {
        return query(null);
    }

    private List<Row> query(String where) {
        List<Row> out = new ArrayList<Row>();
        Cursor c = getReadableDatabase().query(MEM, null, where, null,
                null, null, "ts DESC");
        try {
            while (c.moveToNext()) { out.add(rowFrom(c)); }
        } finally {
            c.close();
        }
        return out;
    }

    private Row rowFrom(Cursor c) {
        Row r = new Row();
        r.origin = c.getString(c.getColumnIndexOrThrow("origin"));
        r.remoteId = c.getString(c.getColumnIndexOrThrow("remote_id"));
        r.text = c.getString(c.getColumnIndexOrThrow("text"));
        r.ts = c.getLong(c.getColumnIndexOrThrow("ts"));
        r.updatedAt = c.getString(c.getColumnIndexOrThrow("updated_at"));
        r.tags = c.getString(c.getColumnIndexOrThrow("tags"));
        r.deleted = c.getInt(c.getColumnIndexOrThrow("deleted")) == 1;
        return r;
    }

    public void logSync(String direction, int count, String result) {
        ContentValues v = new ContentValues();
        v.put("ts", System.currentTimeMillis());
        v.put("direction", direction);
        v.put("count", count);
        v.put("result", result);
        getWritableDatabase().insert(LOG, null, v);
    }

    public List<SyncEntry> syncLog(int limit) {
        List<SyncEntry> out = new ArrayList<SyncEntry>();
        Cursor c = getReadableDatabase().query(LOG, null, null, null, null, null,
                "ts DESC", String.valueOf(limit));
        try {
            while (c.moveToNext()) {
                SyncEntry e = new SyncEntry();
                e.ts = c.getLong(c.getColumnIndexOrThrow("ts"));
                e.direction = c.getString(c.getColumnIndexOrThrow("direction"));
                e.count = c.getInt(c.getColumnIndexOrThrow("count"));
                e.result = c.getString(c.getColumnIndexOrThrow("result"));
                out.add(e);
            }
        } finally {
            c.close();
        }
        return out;
    }
}
