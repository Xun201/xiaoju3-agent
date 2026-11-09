# -*- coding: utf-8 -*-
"""构建资产生成器（安装器方案步 B1）：版本资源 + exe 图标。

build_exe.bat 调用；也可独立运行（python make_build_assets.py）。产物：
- version_info.txt    PyInstaller 版本资源（版本号抓自 xiaoju3.py 的
                      XIAOJU3_VERSION——单一事实源；抓取失败退出码 1，
                      不带版本出包）
- assets/xiaoju3.ico  exe/安装器图标（源 assets/pet/normal_half.png 方形
                      中心裁切 + 圆角透明；现素材为 JPG 字节占位，
                      真透明 PNG 落地后重跑本脚本即换）

version_info.txt 为构建中间产物（gitignore），不入仓库。
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
VERSION_RE = re.compile(r'XIAOJU3_VERSION\s*=\s*"([^"]+)"')


def grab_version():
    """从 xiaoju3.py 抓版本号（单一事实源）；抓不到退出码 1。"""
    with open(os.path.join(HERE, "xiaoju3.py"), encoding="utf-8") as f:
        m = VERSION_RE.search(f.read())
    if not m:
        print("❌ 未能从 xiaoju3.py 抓取 XIAOJU3_VERSION——不带版本不出包。",
              file=sys.stderr)
        sys.exit(1)
    return m.group(1)


def version_tuple(version):
    """'1.0.0' → (1, 0, 0, 0)（VSVersionInfo 需四段整数）。"""
    parts = [int(x) for x in version.split(".") if x.strip().isdigit()]
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts[:4])


def write_version_info(version):
    """生成 version_info.txt（PyInstaller VSVersionInfo 格式，
    中文语言块 080404b0 / Translation 2052-1200）。"""
    filevers = version_tuple(version)
    content = (
        "# UTF-8\n"
        "VSVersionInfo(\n"
        "  ffi=FixedFileInfo(\n"
        f"    filevers={filevers},\n"
        f"    prodvers={filevers},\n"
        "    mask=0x3f,\n"
        "    flags=0x0,\n"
        "    OS=0x40004,\n"
        "    fileType=0x1,\n"
        "    subtype=0x0,\n"
        "    date=(0, 0)\n"
        "  ),\n"
        "  kids=[\n"
        "    StringFileInfo(\n"
        "      [\n"
        "      StringTable('080404b0', [\n"
        "        StringStruct('CompanyName', 'XUN'),\n"
        "        StringStruct('FileDescription', '小橘3号 · 家庭私人 AI 智能体'),\n"
        f"        StringStruct('FileVersion', '{version}'),\n"
        "        StringStruct('InternalName', 'xiaoju3'),\n"
        "        StringStruct('LegalCopyright', 'Copyright (C) 2026 XUN'),\n"
        "        StringStruct('OriginalFilename', 'xiaoju3.exe'),\n"
        "        StringStruct('ProductName', '小橘3号'),\n"
        f"        StringStruct('ProductVersion', '{version}')])\n"
        "      ]),\n"
        "    VarFileInfo([VarStruct('Translation', [2052, 1200])])\n"
        "  ]\n"
        ")\n"
    )
    out = os.path.join(HERE, "version_info.txt")
    with open(out, "w", encoding="utf-8") as f:
        f.write(content)
    return out


def make_icon():
    """生成 assets/xiaoju3.ico（死命令批 2026-11-04：源换 mipmap 狐狸前景层
    ——真机 v1.2.2.7 验收过的无气泡立绘，替代旧 pet/normal_half 占位图）：
    alpha bbox 裁本体（丢 adaptive 白护栏）→ 中心方形 → 6% 边距 → 多尺寸
    （16/24/32/48/64/128/256）。源缺席时回退旧路径（构建不炸）。"""
    from PIL import Image

    fg = os.path.join(HERE, "android_app", "android", "app", "src",
                      "main", "res", "mipmap-xxxhdpi",
                      "ic_launcher_foreground.png")
    out = os.path.join(HERE, "assets", "xiaoju3.ico")
    if os.path.isfile(fg):
        img = Image.open(fg).convert("RGBA")
        bbox = img.split()[3].getbbox()
        box = img.crop(bbox)
        side = min(box.size)
        left = (box.width - side) // 2
        top = (box.height - side) // 2
        sq = box.crop((left, top, left + side, top + side))
        pad = int(side * 0.06)
        canvas = Image.new("RGBA", (side + pad * 2, side + pad * 2),
                           (0, 0, 0, 0))
        canvas.paste(sq, (pad, pad))
        canvas.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                                (64, 64), (128, 128), (256, 256)])
        return out
    # 回退：旧占位源（前景层缺席时不炸构建）
    from PIL import ImageDraw
    src = Image.open(os.path.join(HERE, "assets", "pet",
                                  "normal_half.png")).convert("RGB")
    side = min(src.size)
    left = (src.width - side) // 2
    top = (src.height - side) // 2
    square = src.crop((left, top, left + side, top + side)).resize(
        (256, 256), Image.LANCZOS)
    mask = Image.new("L", square.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 255, 255), radius=48,
                                           fill=255)
    square.putalpha(mask)
    square.save(out, sizes=[(16, 16), (32, 32), (48, 48), (64, 64),
                            (128, 128), (256, 256)])
    return out


def main():
    # [批65 P0 根治 2026-11-10] 机器可读行（VERSION=）最先直写 stdout
    # buffer——Emoji print 在 GBK 管道下 UnicodeEncodeError 会连坐整个
    # 进程 rc=1，机器行必须抢在所有人类可读输出之前落管（05:49 实锤：
    # ✅ print 排在前面导致 VERSION= 永远出不来）。human 行统一 try 包裹，
    # 编码炸降级 ASCII 输出，绝不阻断 VERSION= 与 rc=0。
    version = grab_version()
    info_path = write_version_info(version)
    _machine_line = f"VERSION={version}"
    try:
        sys.stdout.buffer.write((_machine_line + "\n").encode("utf-8"))
        sys.stdout.buffer.flush()
    except Exception:
        print(_machine_line)   # buffer 不可用时的兜底（形态不变）
    icon_path = make_icon()
    for human_line in (
            f"✅ version_info.txt 已生成（版本 {version}）：{info_path}",
            f"✅ assets/xiaoju3.ico 已生成：{icon_path}"
            f"（{os.path.getsize(icon_path)} 字节）",
            f"VERSION={version}"):
        try:
            print(human_line)
        except UnicodeEncodeError:
            print(human_line.encode("ascii", "replace").decode("ascii"))


if __name__ == "__main__":
    main()
