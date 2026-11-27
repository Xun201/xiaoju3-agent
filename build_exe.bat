@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
rem [batch83] TEMP/TMP to F drive (boss order: C was filled by tmp)
if not exist F:\Temp mkdir F:\Temp 2>nul
if exist F:\Temp (
set "TEMP=F:\Temp"
set "TMP=F:\Temp"
) else (
rem 批185 换机兜底：F 盘不存在时用系统 TEMP，不再写死
)
rem [P0 閿佸畾 2026-11-05] 鎵撳寘蹇呴』鐢?C://Python314锛坧ywebview/playwright 绛?
rem 鐢熶骇渚濊禆鍏ㄥ湪姝ょ幆澧冿級銆備簨鏁呭疄閿わ細瑁?python 鏇捐В鏋愬埌鏃佽矾 3.13 鐜鈥斺€?
rem pywebview 缂哄腑琚?PyInstaller 闈欓粯璺宠繃锛屼骇鍑?41MB 娈嬪寘鍚姩鍗冲穿
rem "module 'webview' has no attribute 'create_window'"銆?
set "PY=C://Python314//python.exe"
if not exist "%PY%" (
    echo [FATAL] C://Python314//python.exe 涓嶅瓨鍦ㄢ€斺€旀墦鍖呯幆澧冪己澶憋紝绂佹缁х画锛?
    exit /b 1
)
where python >nul 2>&1
for /f "delims=" %%I in ('echo %PY%') do set "PATH=C://Python314;C://Python314//Scripts;%PATH%"
rem 灏忔3鍙?路 涓€閿瀯寤哄弻浜х墿锛堝畨瑁呭櫒鏂规姝?B2锛夛細exe + setup 瀹夎鍖呫€?
rem 浜х墿 dist\xiaoju3*.exe 涓嶅叆搴擄紙*.exe 鎷掔粷瑙勫垯锛夛紱鐗堟湰鍗曚竴鏉ユ簮 = xiaoju3.py銆?
rem 鍓嶇疆锛歱ip install pyinstaller pillow + Inno Setup 6锛圛SCC 涓夎矾鎺㈡祴锛夈€?

echo [1/5] 娓呯悊鏃ф瀯寤轰骇鐗╋紙build/ dist/ version_info.txt锛?..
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

echo [2/5] 鐢熸垚鐗堟湰璧勬簮涓庡浘鏍囷紙make_build_assets.py锛?..
rem [鎵?5 P0 鏍规不 2026-11-10] make_build_assets.py 杈撳嚭鍚?鉁?绛?Emoji锛屽瓙杩涚▼
rem 榛樿 GBK 绠￠亾涓?UnicodeEncodeError 鈫?鐗堟湰鎶撲笉鍒?鈫?涓嶅嚭鍖咃紙05:49 瀹為敜锛?
rem 褰撴椂闈?shell 灞?PYTHONUTF8=1 涓存椂缁曡繃锛夈€備骇鍝佺骇鏍规不锛氭墦鍖呴摼鍏ㄧ▼寮哄埗
rem UTF-8锛圥ython I/O 缂栫爜 env锛屾瘮 chcp 65001 鏇村彲闈犫€斺€斿悗鑰呭彧绠℃帶鍒跺彴
rem 鏄剧ず涓嶇 stdio 缂栫爜锛夈€?
set "PYTHONUTF8=1"
set "PYTHONIO_ENCODING=utf-8"
set "XJ3_VER="
for /f "tokens=2 delims==" %%V in ('python make_build_assets.py ^| findstr /b "VERSION="') do set "XJ3_VER=%%V"
if not defined XJ3_VER (
    echo [FAIL] 鐗堟湰鎶撳彇澶辫触鈥斺€斾笉甯︾増鏈笉鍑哄寘銆?
    endlocal
    exit /b 1
)
echo     鐗堟湰 %XJ3_VER%

rem [2026-11-07 闃熼暱绔嬪] 缁堢鐗堟湰鍙蜂簰涓嶇浉鍏筹細涓嶅啀鎶?PC 鐗堟湰鎶勮繘鎵嬫満鍓嶇銆?
rem 鏈摼鍙淮鎶ゅ墠绔笁婧?SHA 涓€鑷达紙澶嶅埗涓嶆敼鍊硷級锛涙墜鏈虹増鏈敱 build_apk.py --version-name 鐙珛鎸囧畾銆?
echo [2.2/5] 鍓嶇涓夋簮涓€鑷存€х淮鎶わ紙浠呭鍒讹紝涓嶆敼鐗堟湰鍙凤級...
%PY% sync_front_version.py
if errorlevel 1 (
    echo [FAIL] 鍓嶇涓夋簮鍚屾澶辫触鈥斺€斾笉甯﹀潖婧愬嚭鍖呫€?
    endlocal
    exit /b 1
)

echo [2.5/5] playwright driver windowsHide 琛ヤ竵锛堥槻鍐荤粨鎶撳彇闂粦妗嗭級...
%PY% _dev\patch_playwright_windows_hide.py
if errorlevel 1 (
    echo [WARN] driver 琛ヤ竵澶辫触鈥斺€旂户缁瀯寤猴紙鍙兘琛ㄧ幇涓烘姄鍙栨椂闂粦妗嗭級銆?
)

echo [3/5] PyInstaller 鏋勫缓 onedir 鐩綍锛堟棤鎺у埗鍙帮紝鍚増鏈祫婧愪笌鍥炬爣锛?..
%PY% -m PyInstaller xiaoju3.spec --noconfirm
if errorlevel 1 (
    echo [FAIL] exe 鏋勫缓澶辫触锛岃妫€鏌ヤ笂鏂规棩蹇椼€?
    endlocal
    exit /b 1
)
if not exist dist\xiaoju3\xiaoju3.exe (
    echo [FAIL] onedir 浜х墿缂哄け锛坉ist\xiaoju3\xiaoju3.exe锛夛紝璇锋鏌ヤ笂鏂规棩蹇椼€?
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

echo [3.6/5] package hygiene gate (2026-11-23): internal docs / secrets / red-line copy must not ship.
%PY% check_package_clean.py dist\xiaoju3
if errorlevel 1 (
    endlocal
    exit /b 1
)

echo [4/5] exe 浜х墿鎶ュ憡 + fingerprint.sha256 瀛樻牴锛?026-11-04 boss order锛?..
%PY% gen_fingerprint.py dist\xiaoju3 -o dist\fingerprint.sha256
if errorlevel 1 (
    echo [WARN] fingerprint gen failed - build continues but no stub
)
for %%I in (dist\xiaoju3\xiaoju3.exe) do (
    echo 浜х墿璺緞: %%~fI
    echo 浜х墿澶у皬: %%~zI 瀛楄妭
)

echo [5/5] 缂栬瘧瀹夎鍣紙Inno Setup锛岀増鏈?%XJ3_VER%锛?..
set "ISCC_EXE=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC_EXE%" set "ISCC_EXE=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if not exist "%ISCC_EXE%" set "ISCC_EXE=C:\Program Files\Inno Setup 6\ISCC.exe"
set "ISCC_SKIP=0"
if not exist "%ISCC_EXE%" (
    echo [WARN] 鏈娴嬪埌 Inno Setup 6鈥斺€旇烦杩囧畨瑁呭櫒鏋勫缓锛坋xe 宸蹭骇鍑猴級銆?
    echo        瀹夎锛歸inget install JRSoftware.InnoSetup
    set "ISCC_SKIP=1"
)
if "%ISCC_SKIP%"=="0" call "%ISCC_EXE%" /DAppVersion=%XJ3_VER% xiaoju3.iss
if "%ISCC_SKIP%"=="0" if errorlevel 1 (echo [FAIL] 瀹夎鍣ㄧ紪璇戝け璐ワ紝璇锋鏌ヤ笂鏂规棩蹇椼€?& endlocal & exit /b 1)
for %%I in (dist\xiaoju3-*-setup.exe) do (
    echo 瀹夎鍖呰矾寰? %%~fI
    echo 瀹夎鍖呭ぇ灏? %%~zI 瀛楄妭
)

rem [2026-11-05] auto-deliver setup.exe to jiaofu center (boss order).
rem [batch82 2026-11-10] copy errorlevel is NOT reliable (silent fail on
rem CJK paths). Verify by if-not-exist after copy; missing = fail build.
if not exist "交付中心\安装包\电脑\正式版" mkdir "交付中心\安装包\电脑\正式版"
copy /y dist\xiaoju3-%XJ3_VER%-setup.exe "交付中心\安装包\电脑\正式版\" >nul
if not exist "交付中心\安装包\电脑\正式版\xiaoju3-%XJ3_VER%-setup.exe" goto DELIVER_FAIL
python -X utf8 -c "print('[OK] delivered and verified: jiaofu/电脑/正式版/xiaoju3-%XJ3_VER%-setup.exe')"
goto DELIVER_DONE
:DELIVER_FAIL
python -X utf8 -c "print('[FAIL] deliver verify failed - build aborted')"
endlocal
exit /b 1
:DELIVER_DONE

echo [OK] build done (exe + setup, or exe only if Inno absent).
rem [M6 2026-11-10] 协作总线单向同步：仓库 _dev -> 安装目录 xiaoju3_data\collab（生产不读仓库 Markdown）
python sync_collab_bus.py >nul 2>&1
rem [鎵?5] 鏋勫缓鏀跺熬蹇呮竻鍥炴敹绔欙紙骞冲彴閽╁瓙浼氭妸 rmdir 浜х墿杞姇鍥炴敹绔欌€斺€旂湡鍒犱笉鍙鏃剁珛鍗冲洖鏀剁珯绮夌锛?
python cleanup_trash.py >nul 2>&1
endlocal
exit /b 0
