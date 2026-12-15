# -*- mode: python ; coding: utf-8 -*-
"""小橘3号 · PyInstaller 打包规格（方案 docs/EXE_PACKAGING_PLAN.md 步 4，§4）。

- 入口 desktop_launcher.py（onefile，console=False 即 -w 无控制台）；
  spawn-self 三角色已由 argv 标志在代码层分流（步 2），spec 无需额外处理：
  desktop_launcher 顶层 import xiaoju3_dashboard（全链收录），分流分支内
  延迟 import xiaoju3_launcher——两者均被静态分析收录进 PYZ。
- datas 只放"运行期只读"资源（资源根 _MEIPASS 口径，步 1b 双根）：
  assets/、前端三件套、.env.example。plugins 不进 datas——插件为静态
  import（main.py from plugins.xxx import），列 hiddenimports 进 PYZ
  （对方案 §4 的一处实施修正）。
- playwright 收录（2026-10-04 拍板②方案 A）：lib + driver 进包（实测
  107.5MB），待办提取/链接日志的 DeepSeek 分享页抓取在冻结形态可用；
  Chromium 浏览器**不打包**（ms-playwright 缓存实测 705.6MB，远超拍板
  体积带）——运行期走目标机 ms-playwright 用户缓存目录（LOCALAPPDATA
  下；无缓存机器触发 link_logger 既有优雅降级文案，需自备浏览器缓存
  或设 PLAYWRIGHT_BROWSERS_PATH 环境变量指向缓存目录）。
- 产物 dist/xiaoju3.exe 不入库（*.exe 拒绝规则，b8507dc 口径）。
"""

from PyInstaller.utils.hooks import collect_all
import glob as _glob
import os as _os
import sys as _sys

# playwright lib+driver 收录（无官方 hook，hooks-contrib 2026.8 零命中；
# collect_all 覆盖包数据 + driver 二进制 + 全部子模块）
pw_datas, pw_binaries, pw_hiddenimports = collect_all('playwright')

# yt-dlp 收录（#351 一期 video_ingest 外部插件依赖；官方配方 collect_all——
# yt_dlp 内部 extractor 惰性动态 import，静态分析漏致 frozen import 崩）
ytdlp_datas, ytdlp_binaries, ytdlp_hiddenimports = collect_all('yt_dlp')

# py_mini_racer 原生库收录（akshare 巨潮接口 JS 加密依赖，2026-10-28 夜）：
# PyInstaller 只收 Python 模块不收 mini_racer.dll/icudtl.dat 数据文件——
# 生产 frozen 扫描报 LibNotFoundError 实锤。构建环境缺包=空表不炸
# （工具侧诚实降级为依赖提示，不炸构建）。
try:
    import py_mini_racer as _pmr
    import os as _os
    _mr_dir = _os.path.dirname(_pmr.__file__)
    _mr_datas = [(_os.path.join(_mr_dir, _f), "py_mini_racer")
                 for _f in _os.listdir(_mr_dir)
                 if _f.endswith((".dll", ".dat"))]
except Exception:
    _mr_datas = []

a = Analysis(
    ['desktop_launcher.py'],
pathex=[],
binaries=pw_binaries + ytdlp_binaries,
datas=[
    ('assets', 'assets'),              # 桌宠素材（pet/normal_half|full）；内部素材清单已移到 docs/，不随包
    # OCR 预热双件（v2.3.0 发版批）：launcher 冻结态 importlib 挂载（不进
    # PYZ——data 落 _MEIPASS，spec_from_file_location 直读）
    ('_dev/ocr_warmup.py', '_dev'),
    ('_dev/ocr_local.py', '_dev'),
    # 云中继一键部署的两份程序文件（批204：部署时上传到用户自己的服务器；
    # relay_deploy.relay_cloud_file 按 _MEIPASS/_dev/relay 解析，必须在磁盘）──
    ('_dev/relay/server.py', '_dev/relay'),
    ('_dev/relay/auth.py', '_dev/relay'),
    ('index.html', '.'),               # 前端三件套（dashboard 从资源根直读）
    ('xj3_network_core.js', '.'),      # 双端共享网络核心（排雷批唯一实现）
    ('console.js', '.'),
    ('favicon_32.png', '.'),           # 控制台 favicon（批131 全端图标，index.html 引用）
    ('favicon_192.png', '.'),          # apple-touch-icon 192（批131）
    ('desktop-pet.js', '.'),
    ('mobile.html', '.'),              # 移动端三件套（MA1 骨架，/console/mobile.html）
    ('mobile.css', '.'),
    ('.env.example', '.'),             # 首启配置模板（数据根引导用）
    ('mood_rules.json', '.'),          # #271① M1 规则表（缺它 frozen 静默回退最小词表——20261010 真机实锤）
    ('mood_tone.json', '.'),           # #271① M2 语气映射表（缺它 M2 静默失效）
    ('persona_expressions.json', '.'), # #271 批3 模式表现表（缺它 mode_suffix 空串路径=静默失效，mood_tone 同类教训）
    ('settings_tiers.json', '.'),      # #264 B1 分档表（缺它面板 items 全空——20261010 晚真机实锤，与上述两文件同类教训）
    # 记忆链路两个实体脚本（2026-11-25 治根）：memory_buffer.daily_tick 用
    # venv python 以子进程拉起 hindsight_batch_import.py，全靠 os.path.exists 判在不在。
    # 只在 PYZ 里没用——子进程要的是磁盘上的真文件，缺了就永远刷
    # 「直灌脚本缺失，跳过」，记忆全卡在池子里进不了库（实测 11-10→11-25 断 15 天）。
    ('hindsight_batch_import.py', '.'),  # 直灌脚本（import 同目录 memory_buffer，必须同落 _internal 根）
    ('memory_buffer.py', '.'),           # 缓存池模块（直灌脚本子进程 import 用）
    ('bge_embed_service.py', '.'),       # A 案嵌入微服务脚本（2026-12-02 卡点4）：
                                         # bge_service_client 用发现的 Hindsight venv python
                                         # 子进程拉起——必须在磁盘（datas），只在 PYZ 等于没有
] + pw_datas + ytdlp_datas + _mr_datas + [
    # ── Tcl/Tk 9 脚本库 zip（UI 三期截图遮罩 tkinter 运行依赖，2026-10-26）：
    #    Tk9 新 zipfs 布局——PyInstaller 6.22 hook 只收 DLL/_tkinter.pyd 不收
    #    lib*.zip（实锤：dist 全查无 init.tcl/zip），缺它 tk.Tk() 报 Can't
    #    find a usable init.tcl。zip 放 DLL 同目录（_internal 根）=Tcl9
    #    相邻自动挂载口径；glob 版本无关（tcl9.x 升级免改 spec）──
] + [
    (_p, '.') for _p in
    _glob.glob(_os.path.join(_sys.prefix, 'tcl', 'libtcl*.zip'))
    + _glob.glob(_os.path.join(_sys.prefix, 'tcl', 'libtk*.zip'))
],
    hiddenimports=[
        # ── 系统托盘（P0 批 2026-11-04：xiaoju3_launcher 延迟 import，静态
        #    分析可见；显式声明双保险防 excludes 变动。pystray 主链+Win32
        #    兜底（ctypes 系统库零收录负担），图标 assets/xiaoju3.ico 已在 datas）──
        'tray_icon',
    'hindsight_tray',   # 2026-11-30 托盘角色（--hindsight-tray 动态 import）
        'pystray',
        # ── 退出原因埋点（2026-11-22）：launcher 各退出路径在函数体内
        #    import exit_trace，显式声明防静态分析漏收（漏收=冻结态静默失效）──
        'exit_trace',
        # ── 批145 自动更新器（dashboard 函数内懒 import updater；显式双保险
        #    防 onedir 静态分析漏收）+ nacl（updater ed25519 验签依赖）──
        'updater',
        'nacl',
        # ── OCR 预热（v2.3.0 发版批）：launcher 冻结态经 importlib 挂载
        #    warmup——脚本与 ocr_local 模块以 data 形态随包（_dev/ocr_*.py），
        #    spec datas 段已含（见 datas 清单 _dev 条目）──
        # ── yt-dlp（#351 video_ingest 插件依赖，collect_all 全子模块）──
        'yt_dlp',
        # ── pypdf（UI 三期上传/知识摄取 PDF 解析：doc_ingest._extract_text
        #    函数内动态 import，静态分析不可见——2026-10-26 实补）──
                # ── 批107 P1 止血：三插件运行时依赖显式声明（原靠 import 图碰巧拉到，
        #    生产 PYZ 实锤 faster_whisper/sounddevice/akshare MISSING——换机静默缺
        #    语音转写/录音/选股三插件）；pandas/lxml 同类隐患一并显式化 ──
        'faster_whisper',
        'sounddevice',
        # 'akshare',  # 批108 挂起（2026-11-12 老板令）：选股项目挂起，移出打包
        'pandas',
        'lxml',
'pypdf',
        # ── #222 后悔药快照钩子（2026-11-05 老板令「接通快照钩子」）：
        #    dashboard serve() 在测试版分支延迟 import，静态分析可能漏，
        #    显式收进 PYZ；模块自身缺 psycopg2 时借 Hindsight venv 跑快照 ──
        'test_build_tools',
        # ── tkinter（UI 三期截图划选遮罩，screenshot_ask 消费；曾进 excludes
        #    致 frozen No module named 'tkinter'——移出排除+显式声明双保险，
        #    hook 自动收 tcl/tk 支持树）──
        'tkinter',
        # ── 底层 C 扩展显式收集（2.0.0 构建实锤：pyi_rth_multiprocessing
        #    运行时钩子需要 _socket，自动收集漏致启动崩 No module named
        #    '_socket'——2026-10-17 用户拍板显式列 + 主入口兜底 import）──
        '_socket',
        'socket',
        '_multiprocessing',
        # ── pywebview Windows 后端链（6.x 默认 WinForms + WebView2 via pythonnet）──
        'webview',
        'webview.platforms.winforms',
        'webview.platforms.edgechromium',
        'webview.platforms.mshtml',
        'clr',                              # pythonnet（WebView2 绑定）
        # ── pywin32 / wmi（温度读取、Windows API）──
        'wmi',
        'win32api',
        'win32con',
        'win32com',
        'win32com.client',
        # ── 第三方直接依赖 ──
        'psutil',
        'psutil._pswindows',
        'edge_tts',
        'pyttsx3',   # qq_lifemate SAPI 离线语音兜底（#354 切片 b）
        'openai',
        'bs4',
        'flask_cors',
        'requests',
        # ── 项目主链与延迟导入模块（显式列防漏收）──
        'paths',
        # ── 批106 安装体检进本体（机箱原则）：desktop_launcher --install-check
        #    与 dashboard /api/selfcheck 消费；install_gate 只读门禁 stdlib
        #    依赖（argparse/struct/winreg），函数内 import 静态可见性差，显式列
        'install_selfcheck',
        'install_gate',
        'xiaoju3',
        'xiaoju3_launcher',                 # spawn-self launcher 角色入口
        'xiaoju3_dashboard',
        'main',
        'brain',
        'prompts',
        'tools',
        'permission',
        'home_tools',
        'heartbeat',
        'migration',
        'emoji_manager',
        'run_link_log',
        'search_tools',
        'vision_tools',
        'android_ui_tools',
        'adb_tools',
        'auth_lv4',
        'file_tools',                      # file 域包（插件乐高化 P0，2026-11-05）：
                                          # tool_registry handler 字符串动态引用
                                          # "file_tools:tool_*"，静态分析不可见，
                                          # 必须显式列（desktop_tools 同款铁律）
        'web_tools',                       # web 域包（P1）：同上铁律
        'ha_tools',                        # ha 域包（P1）：同上铁律
        'todo_tools',                      # todo 域包（P1）：同上铁律
        'android_tools',                   # android 域包（P2）：adb+视觉五工具
                                          # （回退链），同上铁律——漏列=
                                          # exe 内 ❌ 处理器加载失败
        'memory_tools',                    # memory 域包（P3）：read_core_memory
        'system_tools',                    # system 域包（P4）：pip 白名单/
                                          # 防注入/Timer 自杀，同上铁律
        'intent_router',
        'web_sanitize',
        'hardware_profiler',
        'agent_state.state_manager',
        # ── mesh 多端脊柱（M1/M2，2026-11-06）：注册表+仲裁器经 dashboard
        #    延迟 import——静态分析不可见，显式列（同 tunnel_client 铁律）──
        'agent_state.mesh_registry',
        'agent_state.mesh_scheduler',
        'agent_state.lease_manager',   # [批97] M7-B 租约认领（dashboard 延迟 import，静态不可见显式列）
        'agent_state.identity_manager',   # [批45] 身份ID 体系（main 延迟 import）
        'collab_hub',                      # AI 协作总线（2026-10-30）
        # ── PC 隧道守护客户端（M2 任务①，2026-11-01）：tunnel_client 在
        #    工作线程内延迟 import aiohttp、relay_crypto 动态经 relay_crypto
        #    名字引用——静态分析对延迟/动态不可见，必须显式列（动态引用插件
        #    铁律同源）。aiohttp 官方 hook 全收；nacl 显式列绑定链防漏 ──
        'tunnel_client',
        'relay_crypto',
        'secret_vault',                    # #373 凭据管理器渠道（2026-11-10）：
        'archive_scheduler',               # 批T18 归档调度器（函数内延迟 import，动态引用铁律）
                                           # tunnel_client 解析链/读分支函数内
                                           # 延迟 import——显式列防漏（同铁律）
        'aiohttp',
        'nacl',
        'nacl.bindings',
        'nacl.public',
        'nacl.utils',
        'nacl.exceptions',
        # ── plugins 包（静态 import，进 PYZ 而非 datas）──
        'plugins.accounting',
        'plugins.batch_logger',
        'plugins.context_manager',
        'plugins.ebook_export',
        'plugins.help_menu',
        'plugins.link_logger',
        'plugins.qq_send_image',
        'plugins.todo_extractor',
        'plugins.todo_aging',    # heartbeat 函数内 lazy import（modulegraph 可扫，显式列保险）
        # ── 心跳链两个 lazy 监控模块（2026-11-05 补）：
        #    deps_watchdog（本地依赖看门狗）+ cert_monitor（P1 中继证书监控）
        #    都是 heartbeat() 函数内 import，静态分析可扫但不保证；显式列入
        #    PYZ，防 frozen 态 ImportError 被 except 吞掉=监控静默失效。
        'deps_watchdog',
        'cert_monitor',
        'plugins.todo_text',     # #261：intent_router 字符串动态引用（importlib 对静态分析不可见，必须显式列）
        'plugins.todo_query',    # todo_query 意图（查待办直达）：intent_router 字符串动态引用，同上铁律
        # ── 桌面技能 DA1（2026-10-31）：desktop_tools 经 tool_registry
        #    "desktop_tools:handler" 动态引用，必须显式列（同上铁律）。
        #    合规批：pynput(LGPLv3) 按队长最高红线移除，录制层=自研 ctypes
        #    LL 钩子零依赖；在包库全部 MIT/Apache/BSD，无强传染协议 ──
        'desktop_tools',
        # ── 批204（在家直连中继）：lan_relay 被 dashboard 端点内延迟导入，
        #    静态分析不可见——必须显式列（desktop_tools 同款铁律） ──
        'lan_relay',
        'uiautomation',
        'comtypes',
        'comtypes.client',
        'comtypes.stream',
        'pyautogui',
        'pyscreeze',
        'pygetwindow',
        'pymsgbox',
        'pytweening',
        'mouseinfo',
        'pyrect',
        'pyperclip',
        # [M6 2026-11-10] 灵魂包/云备份/总线同步模块：目前由 CLI/后续接线使用，
        # 静态分析看不到 → 显式进包（AGENTS「动态引用必须补 hiddenimports」）。
        'soul_pack',
        'webdav_client',
        'sync_collab_bus',
        'secret_loader',
        # [批82 2026-11-10] Argon2id 入包（老板拍板）：soul_pack 主 KDF 依赖，
        # argon2.low_level 是 C 扩展（_argon2_cffi_bindings），必须显式收
        'argon2',
        'argon2.low_level',
        '_argon2_cffi_bindings',
    ] + pw_hiddenimports + ytdlp_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # tkinter 于 2026-10-26 移出排除并入 hiddenimports：UI 三期截图
        # 划选（screenshot_ask.tkinter）首个消费方——排除态下 frozen 报
        # No module named 'tkinter' 实锤
        'pytest',
        'IPython',
        # 批149：scipy/sklearn 是批147 pip 装 openwakeword 时带入用户 site
        # 的传递依赖——主链 pandas/matplotlib 条件 import 曾只产 missing
        # 警告，环境里真装了 scipy 后被整包收集（65MB 误膨胀）。主程序
        # 零 scipy 调用（grep 实锚），排除=体积还原。
        'scipy',
        'sklearn',
        'openwakeword',
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,                  # onedir：二进制/数据由 COLLECT 落盘
    name='xiaoju3',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    console=False,                          # -w 无控制台（桌面窗口即主入口）
    version='version_info.txt',             # 步 B1：bat 预生成（版本抓自 xiaoju3.py）
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='assets/xiaoju3.ico',              # 步 B1：make_build_assets.py 生成（源 pet/normal_half.png）
)

# onedir 收集（2026-10-07 冷启动根治拍板）：产物 dist\xiaoju3\（exe + _internal\），
# 三进程共享同一份磁盘文件、零解压——替代 onefile 的每次启动三进程×186MB 解压
# （_MEI 临时目录实测残留 46 个/8.3GB，且冷启动 83s 大头）。回滚：revert 本段
# 恢复 onefile 形态（paths.py 双根对两种形态均兼容，PyInstaller 6 onedir 亦设 _MEIPASS）。
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='xiaoju3',
)
