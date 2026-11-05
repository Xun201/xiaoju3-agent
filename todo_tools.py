# -*- coding: utf-8 -*-
"""小橘3号 · todo 域工具包（extract_todos；待办提取后台受理）。

插件乐高化 P1 批。dispatch="domain" 协议（同 file_tools 先例）。

⚠️ mock 锚硬约束（P0 排雷同源）：tests/test_tools.py 与 test_todo_extractor
mock.patch 目标是 **tools.todo_extractor.* / tools.threading.Thread**——
本域包顶部以与 tools.py 完全相同的 import 形态持有 todo_extractor /
threading / _run_extract_job，且 dispatch 时 tools 命名空间的绑定与域包
共享同一模块对象（from X import Y 绑定函数引用），patch 生效语义不变。
"""
import threading

from plugins import todo_extractor
from plugins.link_logger import LinkFetchError, validate_share_url


def _run_extract_job(url):
    """待办提取后台线程体（方案 A）：结果只进 todos 库与 _LAST_JOB，
    受理回复早已发出；线程内任何异常仅落日志，不影响已完成应答。

    （从 tools.py 逐行随迁——P0 同款纪律：语义零变更。）"""
    try:
        result = todo_extractor.extract_todos_from_url_sync(url)
        if result.get("empty_page"):
            # #262：失效/空内容页（extractor 跳过提炼直接标记），日志明确
            # 留痕，不伪装成正常完成
            print(f"⚠️ [待办提取] 链接已失效或内容为空: {url}")
        print(f"✅ [待办提取] 完成: {url} "
              f"新增 {result.get('inserted', 0)} 条（跳过 {result.get('skipped', 0)}）")
    except Exception as e:
        print(f"⚠️ [待办提取] 后台报错: {e}")


def tool_extract_todos(args, permission_manager=None, credentials=None,
                       ctx=None):
    """待办提取（Lv.2 集合门在入口；后台线程执行、立即受理——
    docs/TODO_EXTRACT_DESIGN.md §4 方案 A：抓取 30-180 秒绝不阻塞
    /api/chat 同步链路，完成感知走控制台待办卡片轮询与 /todos）。"""
    url = str(args.get("url") or "").strip()
    if not url:
        return "❌ 缺少参数：需要提供 url（DeepSeek 分享链接）"
    try:
        validate_share_url(url)   # 非法链接起线程前就拒，不碰浏览器
    except LinkFetchError as e:
        return str(e)
    if todo_extractor.check_recent_url(url):
        return "⚠️ 这条链接 24 小时内已提取过，发 /todos 或看左侧待办面板即可。"
    todo_extractor.mark_url(url)   # 受理即登记；失败由 unmark 放线重试
    threading.Thread(target=_run_extract_job, args=(url,),
                     daemon=True).start()
    return ("🔄 已受理！正在后台阅读链接并提炼待办（约 1 分钟），"
            "完成后会出现在左侧待办面板。")
