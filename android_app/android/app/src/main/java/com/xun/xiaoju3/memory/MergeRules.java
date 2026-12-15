package com.xun.xiaoju3.memory;

/** 冲突裁决纯函数（第三根柱子）：按 id 对齐、updated_at 新者优先、
 *  删除用作废标记传播。零依赖——PC 上也能编译运行（规则单测用）。 */
public final class MergeRules {

    public static final String TAKE_REMOTE = "take_remote";
    public static final String KEEP_LOCAL = "keep_local";

    private MergeRules() { }

    /** localExists=false → 新条目，直接收。
     *  updated_at 同格式字符串字典序＝时间序（ISO/“YYYY-MM-DD HH:MM:SS”皆然）。
     *  任一方带作废标记 → 作废随更新晚的一方传播（不物理删）。 */
    public static String decide(boolean localExists, String localUpdatedAt, boolean localDeleted,
                                String remoteUpdatedAt, boolean remoteDeleted) {
        boolean remoteTombstone = remoteDeleted || tombstoneOnly(remoteUpdatedAt);
        boolean localTombstone = localDeleted;
        if (!localExists) {
            return TAKE_REMOTE;
        }
        if (localTombstone && remoteTombstone) {
            return KEEP_LOCAL;
        }
        int c = nz(remoteUpdatedAt).compareTo(nz(localUpdatedAt));
        if (c > 0) {
            return TAKE_REMOTE;   // 远端更新晚 → 谁新听谁
        }
        if (c < 0) {
            return KEEP_LOCAL;    // 本地更新晚 → 保本地（远端旧值不回灌）
        }
        // 时间相同：作废优先传播（删了不再复活），否则保本地
        return (remoteTombstone && !localTombstone) ? TAKE_REMOTE : KEEP_LOCAL;
    }

    /** updated_at 为空＝太旧未知 → 让远端覆盖（宁多勿丢）。 */
    private static String nz(String s) {
        return s == null ? "" : s;
    }

    private static boolean tombstoneOnly(String updatedAt) {
        return nz(updatedAt).isEmpty();
    }
}
