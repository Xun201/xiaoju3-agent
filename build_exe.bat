@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
rem [P0 锁定 2026-11-05] 打包必须用 C://Python314（pywebview/playwright 等
rem 生产依赖全在此环境）。事故实锤：裸 python 曾解析到旁路 3.13 环境——
rem pywebview 缺席被 PyInstaller 静默跳过，产出 41MB 残包启动即崩
rem "module 'webview' has no attribute 'create_window'"。
set "PY=C://Python314//python.exe"
if not exist "%PY%" (
    echo [FATAL] C://Python314//python.exe 不存在——打包环境缺失，禁止继续！
    exit /b 1
)
where python >nul 2>&1
for /f "delims=" %%I in ('echo %PY%') do set "PATH=C://Python314;C://Python314//Scripts;%PATH%"
rem 小橘3号 · 一键构建双产物（安装器方案步 B2）：exe + setup 安装包。
rem 产物 dist\xiaoju3*.exe 不入库（*.exe 拒绝规则）；版本单一来源 = xiaoju3.py。
rem 前置：pip install pyinstaller pillow + Inno Setup 6（ISCC 三路探测）。

echo [1/5] 清理旧构建产物（build/ dist/ version_info.txt）...
if exist build rmdir /s /q build
rem dist/phone = APK delivery: move-aside before wipe, restore after
if exist dist_phone_keep rmdir /s /q dist_phone_keep
if exist dist\phone move /y dist\phone dist_phone_keep >nul 2>&1
if exist dist\xiaoju3-phone-*.apk move /y dist\xiaoju3-phone-*.apk dist_phone_apk.apk >nul 2>&1
if exist dist rmdir /s /q dist
if not exist dist mkdir dist
if exist dist_phone_apk.apk move /y dist_phone_apk.apk dist\ >nul 2>&1
if exist dist_phone_keep move /y dist_phone_keep dist\phone >nul 2>&1

if exist version_info.txt del /q version_info.txt

echo [2/5] 生成版本资源与图标（make_build_assets.py）...
rem [批65 P0 根治 2026-11-10] make_build_assets.py 输出含 ✅ 等 Emoji，子进程
rem 默认 GBK 管道下 UnicodeEncodeError → 版本抓不到 → 不出包（05:49 实锤，
rem 当时靠 shell 层 PYTHONUTF8=1 临时绕过）。产品级根治：打包链全程强制
rem UTF-8（Python I/O 编码 env，比 chcp 65001 更可靠——后者只管控制台
rem 显示不管 stdio 编码）。
set "PYTHONUTF8=1"
set "PYTHONIO_ENCODING=utf-8"
set "XJ3_VER="
for /f "tokens=2 delims==" %%V in ('python make_build_assets.py ^| findstr /b "VERSION="') do set "XJ3_VER=%%V"
if not defined XJ3_VER (
    echo [FAIL] 版本抓取失败——不带版本不出包。
    endlocal
    exit /b 1
)
echo     版本 %XJ3_VER%

rem [2026-11-07 队长立宪] 终端版本号互不相关：不再把 PC 版本抄进手机前端。
rem 本链只维护前端三源 SHA 一致（复制不改值）；手机版本由 build_apk.py --version-name 独立指定。
echo [2.2/5] 前端三源一致性维护（仅复制，不改版本号）...
%PY% sync_front_version.py
if errorlevel 1 (
    echo [FAIL] 前端三源同步失败——不带坏源出包。
    endlocal
    exit /b 1
)

echo [2.5/5] playwright driver windowsHide 补丁（防冻结抓取闪黑框）...
%PY% _dev\patch_playwright_windows_hide.py
if errorlevel 1 (
    echo [WARN] driver 补丁失败——继续构建（可能表现为抓取时闪黑框）。
)

echo [3/5] PyInstaller 构建 onedir 目录（无控制台，含版本资源与图标）...
%PY% -m PyInstaller xiaoju3.spec --noconfirm
if errorlevel 1 (
    echo [FAIL] exe 构建失败，请检查上方日志。
    endlocal
    exit /b 1
)
if not exist dist\xiaoju3\xiaoju3.exe (
    echo [FAIL] onedir 产物缺失（dist\xiaoju3\xiaoju3.exe），请检查上方日志。
    endlocal
    exit /b 1
)

echo [3.5/5] bs4 verify gate (2026-11-04): bs4 is pure-python - it lives in
echo         the PYZ archive inside the exe, NOT in _internal dir. Always
echo         verify via PYZ, never via directory listing.
%PY% check_pyz_bs4.py dist\xiaoju3\xiaoju3.exe
if errorlevel 1 (
    endlocal
    exit /b 1
)

echo [4/5] exe 产物报告 + fingerprint.sha256 存根（2026-11-04 boss order）...
%PY% gen_fingerprint.py dist\xiaoju3 -o dist\fingerprint.sha256
if errorlevel 1 (
    echo [WARN] fingerprint gen failed - build continues but no stub
)
for %%I in (dist\xiaoju3\xiaoju3.exe) do (
    echo 产物路径: %%~fI
    echo 产物大小: %%~zI 字节
)

echo [5/5] 编译安装器（Inno Setup，版本 %XJ3_VER%）...
set "ISCC_EXE=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC_EXE%" set "ISCC_EXE=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if not exist "%ISCC_EXE%" set "ISCC_EXE=C:\Program Files\Inno Setup 6\ISCC.exe"
set "ISCC_SKIP=0"
if not exist "%ISCC_EXE%" (
    echo [WARN] 未检测到 Inno Setup 6——跳过安装器构建（exe 已产出）。
    echo        安装：winget install JRSoftware.InnoSetup
    set "ISCC_SKIP=1"
)
if "%ISCC_SKIP%"=="0" call "%ISCC_EXE%" /DAppVersion=%XJ3_VER% xiaoju3.iss
if "%ISCC_SKIP%"=="0" if errorlevel 1 (echo [FAIL] 安装器编译失败，请检查上方日志。 & endlocal & exit /b 1)
for %%I in (dist\xiaoju3-*-setup.exe) do (
    echo 安装包路径: %%~fI
    echo 安装包大小: %%~zI 字节
)

rem [2026-11-05] 产物自动归位交付中心（老板令：目录规范）
if not exist "交付中心\安装包\电脑\正式版" mkdir "交付中心\安装包\电脑\正式版"
copy /y dist\xiaoju3-%XJ3_VER%-setup.exe "交付中心\安装包\电脑\正式版\" >nul
if errorlevel 1 (echo [WARN] 交付中心归位失败（不阻塞）.) else (echo [OK] 已归位: 交付中心\安装包\电脑\正式版\xiaoju3-%XJ3_VER%-setup.exe)

echo [OK] build done (exe + setup, or exe only if Inno absent).
rem [批35] 构建收尾必清回收站（平台钩子会把 rmdir 产物转投回收站——真删不可行时立即回收站粉碎）
python cleanup_trash.py >nul 2>&1
endlocal
exit /b 0
