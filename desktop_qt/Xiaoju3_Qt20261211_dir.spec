# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_all

# 图标与入口一律相对本 spec 所在目录（SPECPATH 由 PyInstaller 注入），零盘符。
ICON_PATH = os.path.join(SPECPATH, '..', 'assets', 'xiaoju3.ico')

datas = [(ICON_PATH, 'assets')]
binaries = []
hiddenimports = ['tkinter', 'nacl', '_cffi_backend']   # nacl/_cffi_backend=租约链 hitl_token 依赖（2026-12-13 补）
tmp_ret = collect_all('tkinter')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    [os.path.join(SPECPATH, 'run_qt.py')],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Xiaoju3_Qt20261211_dir',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[ICON_PATH],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Xiaoju3_Qt20261211_dir',
)
