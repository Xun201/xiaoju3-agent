# -*- coding: utf-8 -*-
r"""轻桌宠（0.0.65 甲案 → 0.0.69 状态联动 → 0.0.71 小鲸鱼交互批）：
老板钦定立绘（assets\pet_fox.jpg，白底转透明）作待机；老板过目的 5 张姿势图
（assets\pet_poses\，RGBA 透明 PNG）接真实状态信号：老板发消息=思考(think)、
云端干活=敲键盘(typing)、回复到=招手(wave)、出错=气泡＋轻按压 Q 弹（0.0.71
起不再抖动）、到期/提醒=开心跳(jump)、无交互=睡觉(sleep)。
小鲸鱼交互第一批（学 MeteorNOX/DeepSeek-Balance-Whale-Widget MIT 的做法，
代码与素材零搬运，按行为在 Qt 重写）：
  ①按压 Q 弹：按下轻微缩到 0.94（脚底锚点），点击松手回弹；拖动起步即回正
  ②点按推进泡泡队列：内容=真实数据（今日到期数/简报状态）＋随机语句，
    点一下推进一行，走完收起、下次从第 1 行重来；4 秒自消不变
  ③拖拽四边吸附（顶部默认关）：距左右/底边缘 24px 内吸附；贴左整体水平
    镜像翻转（带动画，猫本体翻转、红点/z z 不翻）；吸附位写回 desk_pet_pos_v1
＋头顶红点＋气泡（WA_TransparentForMouseEvents 全穿透）＋点击呼出主窗今天页
＋右键菜单。动画一律 QVariantAnimation 保引用防 GC。notify() 只许主线程调。
素材查找：env XJ3_PET_IMG / XJ3_PET_POSE_DIR → 冻结包 _internal/assets →
源码 assets → .scratch 开发态原件。全部只读。
离屏预览：python desk_pet.py --preview → .scratch\desk_pet_preview3.png
"""
import math
import os
import random
import sys
import time

from PySide6.QtCore import (QPoint, QRect, QEasingCurve, Qt, QVariantAnimation,
                            QTimer)
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QWidget

def _pet_img_path():
    """钦定立绘查找：env → 冻结包 assets → 源码 assets → 开发态原件。"""
    env = os.environ.get("XJ3_PET_IMG")
    if env and os.path.isfile(env):
        return env
    cands = []
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        cands += [os.path.join(exe_dir, "_internal", "assets", "pet_fox.jpg"),
                  os.path.join(exe_dir, "assets", "pet_fox.jpg")]
    mod_dir = os.path.dirname(os.path.abspath(__file__))
    cands += [os.path.join(mod_dir, "assets", "pet_fox.jpg"),
              os.path.join(mod_dir, os.pardir, ".scratch", "pet_src",
                           "pet_clean_783.jpg")]
    for c in cands:
        if os.path.isfile(c):
            return c
    return cands[-1]


def _pose_dir():
    r"""5 张姿势图目录查找：env → 冻结包 → 源码 assets\pet_poses →
    开发态 .scratch\pet_gen_ark_v2（老板 v2 原件）。"""
    env = os.environ.get("XJ3_PET_POSE_DIR")
    cands = []
    if env:
        cands.append(env)
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        cands += [os.path.join(exe_dir, "_internal", "assets", "pet_poses"),
                  os.path.join(exe_dir, "assets", "pet_poses")]
    mod_dir = os.path.dirname(os.path.abspath(__file__))
    cands += [os.path.join(mod_dir, "assets", "pet_poses"),
              os.path.join(mod_dir, os.pardir, ".scratch", "pet_gen_ark_v2")]
    for c in cands:
        if os.path.isfile(os.path.join(c, "wave.png")):
            return c
    return cands[-1]


ASSET_DIR = os.environ.get(
    "XJ3_PET_ASSET_DIR", r"C:\Users\Xun\Pictures\orangepi_3B")
PET_IMG = _pet_img_path()
POSE_DIR = _pose_dir()
POSE_NAMES = ("think", "typing", "wave", "jump", "sleep")
POSE_FILES = {k: os.path.join(POSE_DIR, k + ".png") for k in POSE_NAMES}
PET_H = 150          # 小人显示高（px）
STATE_WAVE_S = 2.5   # 招手持续秒
STATE_JUMP_S = 2.2   # 开心跳持续秒
SLEEP_AFTER_S = 480  # 无交互多久进睡觉态
BUBBLE_S = 4.0       # 气泡显示秒
BUBBLE_MAX = 50      # 气泡字数上限
SNAP_PX = 24         # 四边吸附阈值（逻辑像素；顶部吸附按小鲸鱼默认=关）
PRESS_SCALE = 0.94   # 按压 Q 弹的收缩比例


class _Bubble(QWidget):
    """≤50 字中文气泡：无边框不抢焦点（WA_ShowWithoutActivating +
    WA_TransparentForMouseEvents——鼠标事件全穿透，绝不挡桌宠点击/拖拽），
    4 秒自消。"""
    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.Tool
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._text = ""
        self._hide_t = QTimer(self)
        self._hide_t.setSingleShot(True)
        self._hide_t.timeout.connect(self.hide)

    def popup(self, pet, text, secs=BUBBLE_S):
        text = str(text or "").strip()[:BUBBLE_MAX]
        if not text:
            return
        self._text = text
        fm = self.fontMetrics()
        w = 240
        lines = max(1, -(-fm.horizontalAdvance(text) // max(1, w - 20)))
        h = lines * (fm.height() + 4) + 16
        self.resize(w, h)
        g = pet.mapToGlobal(QPoint(pet.width() // 2 - w // 2, -h - 6))
        scr = QApplication.primaryScreen().availableGeometry()
        g.setX(max(scr.left() + 2, min(g.x(), scr.right() - w - 2)))
        g.setY(max(scr.top() + 2, g.y()))
        self.move(g)
        self.show()
        self.update()
        self._hide_t.start(int(secs * 1000))

    def text(self):
        return self._text

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#2f3540"), 1))
        p.setBrush(QColor("#22262e"))
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)
        p.setPen(QColor("#e8ecf3"))
        p.drawText(self.rect().adjusted(10, 7, -10, -7),
                   Qt.TextFlag.TextWordWrap, self._text)


class DeskPet(QWidget):
    """轻桌宠窗：可拖动、点击呼出主窗＋推进泡泡队列、右键菜单。数据经回调取。
    notify(kind, text) 供主窗接真实聊天信号（只许主线程调）。"""

    def __init__(self, on_open=None, get_status=None, on_move=None,
                 cache=None, get_billing=None, on_warn_settings=None,
                 parent=None):
        super().__init__(parent,
                         Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.Tool
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._on_open = on_open
        self._get_status = get_status
        self._on_move = on_move
        self._get_billing = get_billing
        self._on_warn_settings = on_warn_settings
        self._cache = cache if isinstance(cache, dict) else {}
        self._state = "idle"          # idle/think/typing/wave/jump/sleep
        self._busy = None             # None | 'think' | 'typing'（持续态）
        self._transient_until = 0.0   # wave/jump 瞬态结束时刻
        self._last_touch = time.time()
        self._last_celebrate = 0.0    # 到期提醒去抖
        self._red = False
        self._last_due = -1
        self._jump_v = 0.0            # 弹跳相位
        self._scale_v = 1.0           # 按压 Q 弹缩放（1=原大）
        self._flip_v = 0.0            # 镜像相位（0=正常，1=水平镜像）
        self._flipped = False         # 当前是否贴左镜像态
        self._bubble = None
        self._queue = []              # 点按推进泡泡队列（真实数据行）
        self._qi = None               # 当前推进到第几行；None=已收起
        self._phrases = ("在呢，随时叫我", "有到期会跳给你看",
                         "点我一下，回今天页", "简报好了会冒泡")
        self._pm = self._load_pixmaps()
        _wmax = max([pm.width() for pm in self._pm.values()
                     if pm is not None and not pm.isNull()] or [PET_H])
        self.resize(_wmax, PET_H + 18)
        pos = self._cache.get("desk_pet_pos_v1")
        if isinstance(pos, list) and len(pos) == 2:
            self.move(int(pos[0]), int(pos[1]))
        else:
            scr = QApplication.primaryScreen().availableGeometry()
            self.move(scr.right() - self.width() - 8,
                      scr.bottom() - self.height() - 8)
        # 贴左恢复镜像态（0.0.71 吸附位由 desk_pet_pos_v1 沿用）
        av = QApplication.primaryScreen().availableGeometry()
        if self.x() - av.left() <= SNAP_PX:
            self._flipped = True
            self._flip_v = 1.0
        # ---- 动画：QVariantAnimation（父对象=self，另存引用防 GC）----
        # 0.0.72：待机/思考/敲键盘不再自动上下浮、招手不再左右摆（老板令
        # 「他还在上下抖」）——自动浮动全删；动画只剩用户/事件触发的
        # 按压 Q 弹、开心跳弹跳、镜像翻转
        self._bounce = None
        self._scale_anim = None
        self._flip_anim = None
        # 动画/轮询定时器（只在本窗，轻量）
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start(1000)
        self._poll = QTimer(self)
        self._poll.timeout.connect(self._refresh_red)
        self._poll.start(60000)
        self._refresh_red()

    # ---- 素材 ----
    def _load_pixmaps(self):
        pm = {"idle": self._load_base()}
        for key in POSE_NAMES:
            pm[key] = self._load_pose(POSE_FILES.get(key) or "")
        return pm

    def _scaled(self, img):
        w = int(img.width() * PET_H / max(1, img.height()))
        return img.scaled(w, PET_H,
                          Qt.AspectRatioMode.KeepAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)

    def _load_base(self):
        """钦定 JPG 立绘：白底→透明（洪泛保白细节）。"""
        img = QImage(PET_IMG)
        if img.isNull():
            return QPixmap()
        img = self._scaled(img).convertToFormat(
            QImage.Format.Format_ARGB32)
        return QPixmap.fromImage(self._white_to_alpha(img))

    def _load_pose(self, path):
        """姿势 PNG：自带 alpha 直接用（不过白底洪泛——会吃掉贴边白色细节）；
        万一源不是透明图再走洪泛兜底。"""
        if not path or not os.path.isfile(path):
            return QPixmap()
        img = QImage(path)
        if img.isNull():
            return QPixmap()
        img = self._scaled(img)
        if not img.hasAlphaChannel():
            img = img.convertToFormat(QImage.Format.Format_ARGB32)
            img = self._white_to_alpha(img)
        return QPixmap.fromImage(img)

    @staticmethod
    def _white_to_alpha(img):
        """白底→透明：只删「与画布边缘连通的近白区」（洪泛），保住图内
        白色细节（如尾巴尖）。阈值 224（JPEG 压缩噪声上限）。"""
        out = QImage(img)
        w, h = out.width(), out.height()
        from collections import deque

        def near_white(x, y):
            c = out.pixelColor(x, y)
            return min(c.red(), c.green(), c.blue()) >= 224

        bg = [[False] * w for _ in range(h)]
        dq = deque()
        for x in range(w):
            for y in (0, h - 1):
                if not bg[y][x] and near_white(x, y):
                    bg[y][x] = True
                    dq.append((x, y))
        for y in range(h):
            for x in (0, w - 1):
                if not bg[y][x] and near_white(x, y):
                    bg[y][x] = True
                    dq.append((x, y))
        while dq:
            x, y = dq.popleft()
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= nx < w and 0 <= ny < h and not bg[ny][nx] \
                        and near_white(nx, ny):
                    bg[ny][nx] = True
                    dq.append((nx, ny))
        for y in range(h):
            for x in range(w):
                if bg[y][x]:
                    c = out.pixelColor(x, y)
                    c.setAlpha(0)
                    out.setPixelColor(x, y, c)
        return out

    # ---- 状态机 ----
    def notify(self, kind, text=None):
        """真实信号入口（只许主线程）：think/typing=持续态；done=招手；
        error=气泡＋轻按压 Q 弹（0.0.71 起不再抖动）；celebrate=开心跳＋气泡。"""
        now = time.time()
        self._last_touch = now
        if kind in ("think", "typing"):
            self._busy = kind
            self._set_state(kind)
        elif kind == "done":
            self._busy = None
            self._transient("wave", STATE_WAVE_S)
            if text:
                self._bubble_show(text)   # 0.0.74：本轮消耗气泡随招手同出
        elif kind == "error":
            self._press_q_pulse()
            self._bubble_show(text or "出错了，点重试再发一次")
        elif kind == "celebrate":
            self._transient("jump", STATE_JUMP_S)
            self._start_bounce()
            if text:
                self._bubble_show(text)

    def _set_state(self, st):
        if self._state != st:
            self._state = st
            self.update()

    def _transient(self, st, secs):
        self._set_state(st)
        self._transient_until = time.time() + secs

    def _bubble_show(self, text):
        text = str(text or "").strip()[:BUBBLE_MAX]
        if not text:
            return
        if self._bubble is None:
            self._bubble = _Bubble()
        self._bubble.popup(self, text, BUBBLE_S)

    def _bubble_hide(self):
        if self._bubble is not None:
            self._bubble.hide()

    # ---- 泡泡队列（0.0.71 小鲸鱼式点按推进；内容=真实数据，拿不到写暂无）----
    def _build_queue(self):
        st = self._get_status() if self._get_status else {}
        st = st if isinstance(st, dict) else {}
        due = st.get("due")
        brief = st.get("brief_unread")
        q = ["今天到期 %d 件" % int(due) if due is not None else "今天到期 暂无"]
        if brief is None:
            q.append("简报：暂无")
        else:
            q.append("简报：今日未读" if brief else "简报：今日已读")
        # 0.0.74 小鲸鱼记账模块行：余额/今日已用/峰谷（真实数据，没拉到=暂无）
        b = self._get_billing() if self._get_billing else None
        if isinstance(b, dict) and b:
            if b.get("balance"):
                q.append("余额 %s" % b["balance"])
            if b.get("used"):
                q.append("今日已用 %s" % b["used"])
            if b.get("peak"):
                q.append("峰谷：%s" % b["peak"])
        q.append(random.choice(self._phrases))
        return q

    def _queue_advance(self):
        """点一下推进一行；走完收起，下次从第 1 行重来（小鲸鱼同款语义）。"""
        if self._qi is None or self._qi >= len(self._queue):
            self._queue = self._build_queue()
            self._qi = 0
        else:
            self._qi += 1
            if self._qi >= len(self._queue):
                self._bubble_hide()   # 最后一项再点＝收起
                self._qi = None
                return
        self._bubble_show(self._queue[self._qi])

    # ---- 缩放（按压 Q 弹）----
    def _scale_to(self, target, dur, ease=None, on_done=None):
        a = QVariantAnimation(self)
        a.setStartValue(self._scale_v)
        a.setEndValue(target)
        a.setDuration(dur)
        if ease is not None:
            a.setEasingCurve(ease)
        a.valueChanged.connect(self._on_scale)
        a.finished.connect(lambda: self._scale_done(a, target, on_done))
        a.start()
        self._scale_anim = a   # 保引用防 GC

    def _on_scale(self, v):
        self._scale_v = float(v)
        self.update()

    def _scale_done(self, a, target, on_done):
        self._scale_v = target
        a.deleteLater()
        if self._scale_anim is a:
            self._scale_anim = None
        self.update()
        if on_done is not None:
            on_done()

    def _press_q_pulse(self):
        """轻按压 Q 弹（出错反馈用）：缩到 0.94 再 Q 弹回 1.0。"""
        self._scale_to(PRESS_SCALE, 140, QEasingCurve.Type.OutCubic,
                       on_done=lambda: self._scale_to(
                           1.0, 420, QEasingCurve.Type.OutBounce))

    # ---- 镜像翻转（贴左吸附；带动画）----
    def _start_flip(self, mirrored):
        a = QVariantAnimation(self)
        a.setStartValue(self._flip_v)
        a.setEndValue(1.0 if mirrored else 0.0)
        a.setDuration(260)
        a.valueChanged.connect(self._on_flip)
        a.finished.connect(lambda: self._flip_done(a))
        a.start()
        self._flip_anim = a   # 保引用防 GC

    def _on_flip(self, v):
        self._flip_v = float(v)
        self.update()

    def _flip_done(self, a):
        a.deleteLater()
        if self._flip_anim is a:
            self._flip_anim = None
        self.update()

    # ---- 呼吸/弹跳 ----
    def _start_bounce(self):
        a = QVariantAnimation(self)
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.setDuration(600)
        a.setEasingCurve(QEasingCurve.Type.OutBounce)
        a.valueChanged.connect(self._on_bounce)
        a.finished.connect(self._end_bounce)
        a.start()
        self._bounce = a   # 保引用防 GC

    def _on_bounce(self, v):
        self._jump_v = float(v)
        self.update()

    def _end_bounce(self):
        self._jump_v = 0.0
        a = getattr(self, "_bounce", None)
        if a is not None:
            a.deleteLater()
            self._bounce = None
        self.update()

    def _on_tick(self):
        now = time.time()
        if self._state in ("wave", "jump") and now >= self._transient_until:
            self._state = self._busy or "idle"
            self.update()
        if (self._state == "idle" and not self._busy
                and now - self._last_touch >= SLEEP_AFTER_S):
            self._state = "sleep"
            self.update()

    def _refresh_red(self):
        st = self._get_status() if self._get_status else {}
        n = int(st.get("due", 0)) if isinstance(st, dict) else 0
        red = n > 0 or bool(st.get("brief_unread")) if isinstance(st, dict) \
            else False
        if n > self._last_due and n > 0 \
                and time.time() - self._last_celebrate >= 20:
            # 到期数变多＝开心跳＋气泡（轻提醒，20 秒去抖）
            self._last_celebrate = time.time()
            self.notify("celebrate", "今天有 %d 件到期" % n)
        self._last_due = n
        if self._red != red or self._state in ("wave", "jump"):
            self._red = red
            self.update()

    # ---- 交互 ----
    DRAG_THRESHOLD2 = 16   # 位移²阈值＝4 逻辑像素才进拖动

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_gpos = e.globalPosition().toPoint()
            self._drag_off = self._press_gpos - self.pos()
            self._moved = False
            self._last_touch = time.time()
            if self._state == "sleep":
                self._state = self._busy or "idle"
            self._scale_to(PRESS_SCALE, 140,
                           QEasingCurve.Type.OutCubic)   # 按压 Q 弹收缩

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton and hasattr(self, "_drag_off"):
            gp = e.globalPosition().toPoint()
            if not self._moved:
                d = gp - self._press_gpos
                if d.x() * d.x() + d.y() * d.y() < self.DRAG_THRESHOLD2:
                    return   # 阈值内抖动仍算点击，窗口不动
                self._moved = True
                self._scale_to(1.0, 120)   # 拖动起步＝回正
            self.move(gp - self._drag_off)

    def _apply_snap(self):
        """拖动松手吸附：距左右/底边 24px 内吸附；贴左镜像（顶部=关）。
        返回是否发生位置变化。"""
        av = QApplication.primaryScreen().availableGeometry()
        x, y = self.x(), self.y()
        changed = False
        flipped = self._flipped
        if x - av.left() <= SNAP_PX:
            nx = av.left() + 2
            if nx != x:
                x, changed = nx, True
            flipped = True
        elif av.right() - (x + self.width()) <= SNAP_PX:
            nx = av.right() - self.width() - 2
            if nx != x:
                x, changed = nx, True
            flipped = False
        if av.bottom() - (y + self.height()) <= SNAP_PX:
            ny = av.bottom() - self.height()
            if ny != y:
                y, changed = ny, True
        self._flipped = flipped
        if abs(self._flip_v - (1.0 if flipped else 0.0)) > 0.01:
            self._start_flip(flipped)
        if changed:
            self.move(x, y)
        return changed

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._last_touch = time.time()
            if not getattr(self, "_moved", False):
                # 点击＝推进泡泡队列＋Q 弹回弹＋呼出主窗今天页
                self._queue_advance()
                self._scale_to(1.0, 420, QEasingCurve.Type.OutBounce)
                if self._on_open:
                    st = self._get_status() if self._get_status else {}
                    self._on_open(int(st.get("tab", 4)) if isinstance(st, dict)
                                  else 4)
            else:
                self._apply_snap()
                self._scale_to(1.0, 160)
                self._on_move(self.x(), self.y())

    def enterEvent(self, e):
        self._last_touch = time.time()
        if self._state == "sleep":
            self._state = self._busy or "idle"
            self.update()

    def contextMenuEvent(self, e):
        m = QMenu(self)
        m.setStyleSheet(
            "QMenu { background:#22262e; border:1px solid #2f3540; }"
            "QMenu::item { padding:5px 14px; color:#c9ced8; }"
            "QMenu::item:selected { background:#2f6fed; color:#ffffff; }")
        m.addAction("显示主窗", lambda: self._on_open(0) if self._on_open
                    else None)
        if self._on_warn_settings:
            m.addAction("余额提醒设置", self._on_warn_settings)
        m.addAction("隐藏桌宠", self.hide)
        m.addAction("退出桌宠", self.close)
        m.exec(e.globalPos())

    # ---- 绘制 ----
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pm = self._pm.get(self._state) or self._pm.get("idle")
        if pm is not None and not pm.isNull():
            if self._state == "sleep":
                p.setOpacity(0.45)
            # 0.0.72：待机/思考/敲键盘静止不浮动、招手静止不左右摆
            # （自动浮动全删——老板令「他还在上下抖」）；开心跳仍弹
            dy = 0
            dx = 0
            if self._state == "jump":
                dy = -int(9.0 * self._jump_v)
            dw, dh = pm.width(), pm.height()
            sx = (1.0 - 2.0 * self._flip_v) * self._scale_v
            sy = self._scale_v
            cx0 = self.width() - dw + dx + dw / 2.0
            feet = (self.height() - 18 - dh) // 2 + dy + dh
            # 缩放/镜像围绕脚底中心（cx0, feet）——小鲸鱼同款脚底锚点
            p.translate(cx0, feet)
            p.scale(sx, sy)
            p.translate(-cx0, -feet)
            p.drawPixmap(int(self.width() - dw + dx), int(feet - dh), pm)
            p.resetTransform()
            p.setOpacity(1.0)
        if self._state == "sleep":
            p.setPen(QPen(QColor("#9aa7bd")))
            f = p.font()
            f.setPointSize(10)
            p.setFont(f)
            p.drawText(QRect(2, 2, 40, 18), Qt.AlignmentFlag.AlignLeft, "z z")
        if self._red:
            r = 6
            cx = self.width() - r - 6
            cy = 6
            p.setBrush(QColor("#ef5f5b"))
            p.setPen(QPen(QColor("#ffffff"), 1))
            p.drawEllipse(QPoint(cx, cy), r, r)


def _preview():
    r"""离屏预览：六态并排渲染到 .scratch\desk_pet_preview3.png（无窗口）。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv)
    states = (("待机", "idle"), ("思考", "think"), ("敲键盘", "typing"),
              ("招手", "wave"), ("开心跳", "jump"), ("睡觉", "sleep"))
    pets = []
    for label, st in states:
        d = DeskPet()
        d._state = st
        d._red = (label == "待机")
        pets.append((label, d))
    W = sum(((p._pm.get(p._state) or QPixmap()).width() or PET_H) + 50
            for _l, p in pets) + 40
    H = PET_H + 70
    canvas = QPixmap(W, H)
    canvas.fill(QColor("#1b1e24"))
    p = QPainter(canvas)
    x = 20
    f = p.font()
    f.setPointSize(10)
    p.setFont(f)
    for label, d in pets:
        p.setPen(QColor("#9aa7bd"))
        p.drawText(QRect(x, 6, 160, 16), Qt.AlignmentFlag.AlignLeft, label)
        pm = d._pm.get(d._state)
        if pm is not None and not pm.isNull():
            p.drawPixmap(x + 10, 28, pm)
        if d._red:
            p.setBrush(QColor("#ef5f5b"))
            p.setPen(QPen(QColor("#ffffff"), 1))
            p.drawEllipse(QPoint(x + 10 + pm.width() - 8, 34), 6, 6)
        x += (pm.width() if pm is not None else 160) + 30
    p.end()
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(
        __file__))), ".scratch", "desk_pet_preview3.png")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    canvas.save(out, "PNG")
    print("preview:", out, os.path.getsize(out), "B")


if __name__ == "__main__":
    if "--preview" in sys.argv:
        _preview()
    else:
        print("用法：--preview（离屏渲染六态预览图）")
