package com.xun.xiaoju3.memory;

import android.content.Context;

import java.util.List;

/** 同步编排（第三根柱子）：电脑→手机增量合并（MergeRules 裁决）＋台账落行。
 *  手机→电脑回传：接口位保留，落点待老板批准（现状＝电脑无可写落点，
 *  每次同步如实记 up=0 与原因，不假装同步成功）。 */
public final class MemorySync {

    public static final String ORIGIN_PC = "pc";

    private MemorySync() { }

    public static final class Result {
        public int pulled;      // 远端条目总数
        public int taken;       // 按 MergeRules 收下的
        public int kept;        // 保本地的
        public int up;          // 手机→电脑回传（0.0.3 恒 0：落点未批）
        public String upReason;
    }

    public interface Ui {
        void onDone(Result r);
    }

    /** 后台线程跑；结果经 cb 回 UI 线程。 */
    public static void run(final Context ctx, final String baseUrl, final Ui cb) {
        new Thread(new Runnable() {
            @Override
            public void run() {
                final Result r = runBlocking(ctx, baseUrl);
                if (cb != null) { cb.onDone(r); }
            }
        }, "xj3-mem-sync").start();
    }

    public static Result runBlocking(Context ctx, String baseUrl) {
        MemoryDb db = new MemoryDb(ctx);
        Result r = new Result();
        r.up = 0;
        r.upReason = "电脑端无可写落点（生产代码不可改），待老板批准独立 bank 后开通";
        try {
            List<MemoryApi.RemoteItem> items = MemoryApi.fetchList(baseUrl);
            r.pulled = items.size();
            int taken = 0;
            int kept = 0;
            for (MemoryApi.RemoteItem it : items) {
                MemoryDb.Row local = db.find(ORIGIN_PC, it.remoteId);
                String verdict = MergeRules.decide(
                        local != null,
                        local == null ? "" : local.updatedAt,
                        local != null && local.deleted,
                        it.updatedAt, it.deleted);
                if (MergeRules.TAKE_REMOTE.equals(verdict)) {
                    MemoryDb.Row row = new MemoryDb.Row();
                    row.origin = ORIGIN_PC;
                    row.remoteId = it.remoteId;
                    row.text = it.text;
                    row.ts = it.ts;
                    row.updatedAt = it.updatedAt;
                    row.tags = it.tags;
                    row.deleted = it.deleted;
                    db.upsert(row);
                    taken++;
                } else {
                    kept++;
                }
            }
            r.taken = taken;
            r.kept = kept;
            db.logSync("down", taken, "pulled=" + taken
                    + " taken=" + taken + " kept=" + kept
                    + " up=" + r.up + " upReason=" + r.upReason);
        } catch (Exception e) {
            r.taken = 0;
            r.kept = 0;
            db.logSync("down", 0, "FAILED " + e.getClass().getSimpleName()
                    + ": " + e.getMessage());
            r.upReason = "FAILED " + e.getMessage();
        }
        return r;
    }

    /** 台账样例（原文）——回执与调试用。手工拼 JSON（org.json.put 抛受检异常，此处无需）。 */
    public static String lastLogJson(Context ctx, int limit) {
        MemoryDb db = new MemoryDb(ctx);
        StringBuilder sb = new StringBuilder("[");
        List<MemoryDb.SyncEntry> log = db.syncLog(limit);
        for (int i = 0; i < log.size(); i++) {
            MemoryDb.SyncEntry e = log.get(i);
            if (i > 0) { sb.append(","); }
            sb.append("{\"ts\":").append(e.ts)
              .append(",\"direction\":\"").append(e.direction.replace("\"", "'"))
              .append("\",\"count\":").append(e.count)
              .append(",\"result\":\"").append(e.result.replace("\"", "'"))
              .append("\"}");
        }
        sb.append("]");
        return sb.toString();
    }
}
