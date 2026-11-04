# -*- coding: utf-8 -*-
"""小橘3号 · 本地 OCR 模块（Xiaomi-OCR-0 via Ollama）。

设计：
  收到图片 → 本地 Ollama OCR 提取文字 → 结果交 DeepSeek 做后续处理。
  降级链：Ollama 不可用/模型不存在/超时 → 返回 None → 调用方回退现有逻辑。

用法：
  from ocr_local import extract_text
  text = extract_text("screenshot.png")
  if text is None:
      # 回退到现有处理方式（如 GLM-4V）
      ...

零第三方依赖（urllib 直调 Ollama REST API，不装 ollama SDK）。

MS3 加固批（2026-11-04 队长令：不批拉模型，但把超时/重试逻辑先夯实）：
  ①分级超时：探测 3s / OCR 推理 30s（慢图/大图不拖死调用方）；
  ②空回复重试：模型偶发空输出（显存紧张/图过糊）→ 1 次重试（退避 2s），
    仍空=诚实 None（不把""当成功——调用方降级链依赖 None 语义）；
  ③大图前置拒绝：>8MB 图不走 base64（4 倍膨胀≈32MB 请求体，本地推理
    也会 OOM）→ 直接 None 由调用方降级（压缩接线是后续批）；
  ④结果合理性护栏：OCR 输出>20000 字符=模型幻觉/复读——当失败处理；
  ⑤单飞闸：同一进程内并发的 extract_text 共享一个闸——Ollama 单槽跑
    大模型时并发请求只会排队超时，闸内快速失败保护调用方不堆雪球。
"""
import base64
import json
import os
import threading
import time
import urllib.request

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
OCR_MODEL = os.environ.get("OLLAMA_OCR_MODEL", "richardyoung/xiaomi-ocr-0")
TIMEOUT = int(os.environ.get("OCR_TIMEOUT", "30"))
RETRY_EMPTY = int(os.environ.get("OCR_RETRY_EMPTY", "1"))      # 空回复重试次数
MAX_IMAGE_BYTES = int(os.environ.get("OCR_MAX_IMAGE_BYTES",
                                     str(8 * 1024 * 1024)))   # 8MB 前置拒绝
MAX_RESULT_CHARS = 20000                                       # 幻觉护栏

_SINGLEFLIGHT_LOCK = threading.Lock()   # 单飞闸：同一时刻只放一个 OCR 请求


def ocr_available():
    """检查 Ollama 服务 + OCR 模型是否可用（轻量探测，3s 超时）。"""
    try:
        req = urllib.request.Request(f"{OLLAMA_URL}/api/tags")
        with urllib.request.urlopen(req, timeout=3) as r:
            models = json.loads(r.read()).get("models", [])
        return any(OCR_MODEL in m.get("name", "") for m in models)
    except Exception:
        return False


def _ocr_once(img_b64):
    """单次 OCR 调用。返回 str / ''（空输出）/ None（硬失败：网络/JSON/护栏）。"""
    payload = json.dumps({
        "model": OCR_MODEL,
        "messages": [{
            "role": "user",
            "content": "提取这张图片中的所有文字（包括表格内容）。只输出文字内容本身，不要添加任何解释。",
            "images": [img_b64],
        }],
        "stream": False,
    }).encode("utf-8")

    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            body = json.loads(r.read())
        content = body.get("message", {}).get("content", "")
        content = content.strip()
        if len(content) > MAX_RESULT_CHARS:   # ④幻觉护栏：超长复读当失败
            return None
        return content
    except (OSError, json.JSONDecodeError, KeyError, ValueError):
        return None


def extract_text(image_path):
    """从图片提取文字。返回 str（成功）/ None（失败——调用方降级）。

    支持格式：png/jpg/jpeg/bmp/tiff/webp（Ollama base64 编码传图）。
    单飞闸内执行：闸被占=另一 OCR 在途，快速 None（调用方降级，
    不排队堆积超时雪球）。
    """
    if not os.path.isfile(image_path):
        return None
    if os.path.getsize(image_path) > MAX_IMAGE_BYTES:   # ③大图前置拒绝
        return None
    if not _SINGLEFLIGHT_LOCK.acquire(blocking=False):  # ⑤单飞闸
        return None
    try:
        try:
            with open(image_path, "rb") as f:
                img_b64 = base64.b64encode(f.read()).decode("ascii")
        except OSError:
            return None

        for attempt in range(RETRY_EMPTY + 1):
            result = _ocr_once(img_b64)
            if result is None:
                return None          # 硬失败不重试（网络/护栏）
            if result:
                return result        # 真文字
            # 空输出：退避后重试一次（②空回复重试）
            if attempt < RETRY_EMPTY:
                time.sleep(2)
        return None                  # 重试仍空=诚实 None
    finally:
        _SINGLEFLIGHT_LOCK.release()
