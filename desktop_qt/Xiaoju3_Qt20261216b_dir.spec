# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_all

ICON_PATH = os.path.join(SPECPATH, '..', 'assets', 'xiaoju3.ico')

datas = [(ICON_PATH, 'assets'), (os.path.join(SPECPATH, 'assets', 'pet_fox.jpg'), 'assets'), (os.path.join(SPECPATH, 'assets', 'pet_poses'), 'assets\pet_poses')]
# 0.0.51 LGPL 合规：edge-tts（LGPL-3.0）许可证说明文件随包分发
import glob as _glob
_lics = _glob.glob(os.path.join(SPECPATH, '..', '_dev', 'qt_p0', 'venv',
                                'Lib', 'site-packages', 'edge_tts*.dist-info',
                                'licenses', 'LICENSE'))
if _lics:
    datas.append((_lics[0], 'licenses'))
binaries = []
hiddenimports = ['tkinter', 'nacl', '_cffi_backend',
                 'edge_tts', 'PySide6.QtMultimedia',
                 'fx', 'fx.motion', 'fx.copy_flash', 'fx.fill_tristate',
                 'fx.split_action', 'fx.cooldown_ring',
                 'fx.accordion', 'fx.strike_label', 'fx.toast_stack',
                 'fx.radial_menu', 'fx.swipe_check', 'fx.safe_menu',
                 'fx.gooey_tabs', 'fx.firefly_dots', 'fx.formation_switch',
                 'fx.undo_strip', 'fx.grouped_todo',
                 'agent_state.mesh_scheduler', 'agent_state.mesh_registry']
tmp_ret = collect_all('tkinter')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

a = Analysis(
    [os.path.join(SPECPATH, 'run_qt.py')],
    pathex=[SPECPATH],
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
    name='小橘3号_Qt原生_20261216b_目录版',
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
    name='小橘3号_Qt原生_20261216b_目录版',
)
