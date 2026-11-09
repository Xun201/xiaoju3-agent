# -*- coding: utf-8 -*-
"""history_backup.py — 会话历史覆写前自动备份链（2026-11-10 批63）。

背景（2026-11-09 22:52 生产事故）：生产 history_console.json 16144B/50 条
真实对话被覆写成 []，无任何留底、不可找回。brain.save_memory 此前
open('w') 直写零留底。本模块在覆写前对【非空旧内容】滚动快照，同类事故
从此最多损失"最近 KEEP 份快照之后"的增量。

设计（机箱原则：内聚进 save_memory 落盘链路，无外部脚本、无手工步骤）：
- 触发：仅当旧文件存在且旧内容为非空列表时快照；首次落盘/空旧内容零动作。
- 清空立即留底：新内容为空列表（/clear、误清、探针误伤）绕过指纹与节流，
  必产生一份快照——事故同款场景绝不空手。
- 指纹去重：旧内容指纹与最近一份快照相同 → 跳过（无信息量不落盘）。
- 节流：距最近快照 < THROTTLE_SECS 秒 → 跳过（滚动写入高频，逐笔快照
  无意义；清空通道不受节流约束）。
- 轮换：每份源文件只保留最近 KEEP=10 份快照，超出按 mtime 最旧真删
  （hard_delete.hard_remove 原生通道——回收站红线合规）。
- 原子落盘：tmp 写 → os.replace，不留半截快照。
- 失败静默：备份链任何异常只打警告，绝不阻断主落盘（备份是保险丝，
  不是新的单点）。

快照命名与位置：与源文件同目录 <原名>.snap-<yyyyMMdd-HHmmss-mmm>.json
（恢复 = 直接改名回原名或整份复制，零工具依赖）。

开关：env XIAOJU3_HISTORY_BACKUP=0 关闭（运维逃生门，缺省开）。
"""
import glob
import hashlib
import json
import os
import time

# 每份源文件保留的快照上限（超出轮换最旧）
KEEP = 10
# 同源文件两次快照的最小间隔（秒；清空通道不受限）
THROTTLE_SECS = 300


def _enabled():
    """运维开关：XIAOJU3_HISTORY_BACKUP=0/false/off 关闭，其余（含缺省）开。"""
    return str(os.environ.get("XIAOJU3_HISTORY_BACKUP", "1")).strip().lower() \
        not in ("0", "false", "off")


def _fingerprint(history):
    """内容指纹（键序无关）；序列化失败返回空串（按"无指纹"处理）。"""
    try:
        text = json.dumps(history, ensure_ascii=False, sort_keys=True)
    except Exception:
        return ""
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def _is_clearing(new_history):
    """清空判定：新内容是空列表（save_memory([], ...) 形态）。"""
    return isinstance(new_history, list) and len(new_history) == 0


def _snap_glob(filepath):
    """该源文件的快照通配路径（与源文件同目录）。"""
    directory = os.path.dirname(os.path.abspath(filepath)) or "."
    return os.path.join(directory, os.path.basename(filepath) + ".snap-*.json")


def _sorted_snaps(filepath):
    """该源文件的现存快照 [(path, mtime)]，按 mtime 旧→新；坏条目跳过。"""
    out = []
    for p in glob.glob(_snap_glob(filepath)):
        try:
            out.append((p, os.path.getmtime(p)))
        except OSError:
            pass
    out.sort(key=lambda x: x[1])
    return out


def _read_history_if_any(filepath):
    """读旧内容；缺失/损坏/非列表一律 None（无从备份不硬造）。"""
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else None
    except Exception:
        return None


def _write_snapshot(filepath, history, ts_tag):
    """原子写一份快照，返回快照路径（异常向上抛由调用方统一兜）。"""
    snap_path = os.path.join(
        os.path.dirname(os.path.abspath(filepath)) or ".",
        "%s.snap-%s.json" % (os.path.basename(filepath), ts_tag))
    tmp = snap_path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)
        os.replace(tmp, snap_path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)   # 半成品清理（极端：replace 前异常）
            except OSError:
                pass
    return snap_path


def _ts_tag():
    """快照时间戳：秒级 + 毫秒尾，同秒多次保存不互相覆盖。"""
    return "%s-%03d" % (time.strftime("%Y%m%d-%H%M%S"),
                        int((time.time() % 1) * 1000))


def _rotate_for(filepath, keep=KEEP):
    """轮换：每源文件只留最近 keep 份，超出按 mtime 最旧真删（回收站红线）。

    返回删除份数；删除走 hard_delete 原生通道，绝不转投回收站。"""
    snaps = _sorted_snaps(filepath)
    over = len(snaps) - max(1, int(keep))
    removed = 0
    for path, _mt in snaps[:max(0, over)]:
        try:
            from hard_delete import hard_remove   # 函数内导入：防循环依赖
            hard_remove(path)
            removed += 1
        except Exception:
            # 原生通道不可用（非 Windows 等）退回 os 层；仍失败则留下不挡主流程
            try:
                os.remove(path)
                removed += 1
            except OSError:
                pass
    return removed


def snapshot_before_save(filepath, new_history):
    """覆写前快照入口（brain.save_memory / xiaoju3.save_memory 前置接线）。

    语义：
    - 开关关闭 / 源文件不存在 / 旧内容缺失损坏或为空列表 → 零动作；
    - 清空（new_history 为空列表）→ 无条件立即快照（绕指纹/节流）；
    - 常规覆写 → 节流窗口内跳过；与最近快照同指纹跳过；否则快照+轮换。
    返回快照路径（未快照返回 None）；任何异常都不外抛——备份绝不挡落盘。
    """
    if not _enabled():
        return None
    try:
        if not filepath or not os.path.isfile(filepath):
            return None
        old = _read_history_if_any(filepath)
        if not old:               # 损坏/非列表/None：无从备份
            return None
        if len(old) == 0:         # 空旧内容：无信息量
            return None
        clearing = _is_clearing(new_history)
        snaps = _sorted_snaps(filepath)
        if not clearing and snaps:
            latest_path, latest_mtime = snaps[-1]
            if time.time() - latest_mtime < THROTTLE_SECS:
                return None       # 节流窗口：常规覆写跳过
            try:
                with open(latest_path, "r", encoding="utf-8") as f:
                    if _fingerprint(json.load(f)) == _fingerprint(old):
                        return None   # 与最近快照相同：无新信息
            except Exception:
                pass               # 快照读坏：按"需要新快照"处理
        snap_path = _write_snapshot(filepath, old, _ts_tag())
        _rotate_for(filepath)
        if clearing:
            print("💾 [history_backup] 检测到清空操作，旧内容已留底: %s"
                  % snap_path)
        return snap_path
    except Exception as e:
        print("⚠️ [history_backup] 快照失败（不影响本次落盘）: %s" % e)
        return None
