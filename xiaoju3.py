#!/usr/bin/env python3
import _socket  # noqa: E402  (#2.0 鎵撳寘鍏滃簳锛氬己鍒?PyInstaller 鏀堕泦搴曞眰 C 鎵╁睍鈥斺€攕pec hiddenimports 鍙屼繚闄?
"""灏忔3鍙?路 缁堢 CLI 涓庣粺涓€閰嶇疆婧愩€?
鎸夈€婃灦鏋勮璁℃枃妗ｃ€嬄?.6锛氭湰鍦?浜戠鍦板潃涓庢ā鍨嬨€佽蹇嗕笂闄愩€佸伐浣滃尯绛夐厤缃?缁熶竴瀹氫箟浜庢湰鏂囦欢椤堕儴锛汣LOUD_KEY 绛夊瘑閽ョ粡鐜鍙橀噺浠庨殧绂诲尯 .env 璇诲彇锛?涓嶅叆浠撳簱銆侰LI 浜や簰鍏ㄩ儴浣嶄簬 `if __name__ == "__main__":` 鍐咃紝淇濊瘉鍏朵粬
妯″潡 `from xiaoju3 import ...` 鏃堕浂鍓綔鐢ㄣ€?"""
import os
import re
import shutil

import paths  # 鍙屾牴璺緞閿氾紙docs/EXE_PACKAGING_PLAN.md 搂1锛夛細鏁版嵁鏍?鍙啓鎸佷箙锛岄潪 frozen 涓庨」鐩牴鍚屽€?
# ---------------------------------------------------------------------------
# .env 鍔犺浇鍣紙stdlib 鏋佺畝瀹炵幇锛夛細椤圭洰鏍?.env 涓?KEY=VALUE 娉ㄥ叆鐜鍙橀噺锛?# 宸插瓨鍦ㄧ殑鐜鍙橀噺浼樺厛锛屼笉琚鐩栥€?# ---------------------------------------------------------------------------


# 鏁忔劅閰嶇疆闅旂鍖猴細.env 缁熶竴鏀惧湪鏁版嵁鏍圭殑 xiaoju3_data/ 涓嬶紙涓?Linux 绔竴鑷达級锛?# 璺緞鍩轰簬鍙屾牴鐨?DATA_ROOT 鎺ㄥ锛堥潪 frozen 鍗抽」鐩牴锛夛紝Windows / Linux 閫氱敤锛?# 涓嶅啓姝讳换浣曠粷瀵硅矾寰勩€?ENV_FILE = os.path.join(paths.DATA_ROOT,
                        "xiaoju3_data", ".env")
# 杩佺Щ鏈熷吋瀹癸細鏃х増鎶?.env 鏀惧湪椤圭洰鏍癸紝瀛樺湪鏃朵粛鍙鍙栵紙骞舵彁绀鸿縼绉伙級
_LEGACY_ENV_FILE = os.path.join(paths.DATA_ROOT, ".env")

# .env 鍐欏叆鐧藉悕鍗曪紙瀹夎鍣ㄦ柟妗堟 A2锛夛細涓?.env.example 閿泦涓ユ牸涓€鑷达紙tests/
# test_first_run.py 闃叉紓绉婚敋閿佸畾锛夛紝瓒婄晫閿竴寰嬫嫆缁濃€斺€旈槻浠绘剰閰嶇疆瑕嗙洊銆?# 閿泦鏉ユ簮锛?env.example 瀹炴祴 39 閿紙2026-10-03锛夛紱澧炲垹 .env.example 閿椂
# 蹇呴』鍚屾鏈泦鍚堬紙娴嬭瘯浼氱孩锛夈€?ENV_WRITE_ALLOWLIST = frozenset({
    "DEEPSEEK_API_KEY", "LOCAL_URL", "LOCAL_PROBE_URL", "LOCAL_MODEL",
    "CLOUD_URL", "CLOUD_MODEL", "WEB_API_KEY", "HA_URL", "HA_TOKEN",
    "VISION_MODEL", "VISION_KEY", "VISION_API_URL", "TOOL_FUSE_LIMIT",
    "LOCAL_GENERATE_TIMEOUT", "XIAOJU3_ACCOUNT_BOOK", "XIAOJU3_MODEL_ROUTE",
    "XIAOJU3_TOTP_SECRET", "XIAOJU3_REGISTER_PASSWORD", "PEER_DEVICE_URL",
    "XIAOJU3_PEERS", "XIAOJU3_HUMIDITY_THRESHOLD", "XIAOJU3_BIOMETRIC_SIM",
    "XIAOJU3_SOUL_TOKEN", "XIAOJU3_SOUL_CORE",
    "XIAOJU3_WATCH", "SEARCH_ENGINE", "SERPER_API_KEY", "TAVILY_API_KEY",
    "USER_CITY", "USER_DISTRICT", "XIAOJU3_PERSONALITY", "NAPCAT_DIR",
    "DANGER_ENTITIES", "CHILD_LOCK_ENABLED", "DEVICE_TIER",
    "LOCAL_MODEL_SMALL", "XIAOJU3_CREATOR_DEVICE", "XIAOJU3_OWNER_QQ",
    "ONEBOT_API_URL", "ONEBOT_TOKEN", "TTS_VOICE", "XIAOJU3_OWNER_NICKNAME",
    # #264 B2c 鍓嶇疆鎵╁锛堢敤鎴锋媿鏉匡級锛氫簲琛屼负寮€鍏?蹇冭烦/涓婁笅鏂囧弬鏁?瀵嗛挜椤佃ˉ褰?    # 锛圢APCAT_TOKEN 鍕樿锛欱2c 渚﹀療瀹為敜鍏跺師涓嶅湪鐧藉悕鍗曪紝闈?宸插湪"锛?    "XIAOJU3_MOOD_ENABLED", "XIAOJU3_MOOD_TONE", "XIAOJU3_MOOD_SLEEP",
    "XIAOJU3_RELATIONSHIP_ENABLED", "XIAOJU3_TRACE_ENABLED",
    "HEARTBEAT_INTERVAL", "MAX_MESSAGES", "WORKSPACE", "NAPCAT_TOKEN",
    "XIAOJU3_PROACTIVE_ENABLED",
    # S2锛?026-11-05锛夛細Hindsight 涓枃 RAG 鍙娉ㄥ叆 + 璁板繂寮傛缂撳啿姹犮€?    # 涓?.env.example 鍙屽悜闃叉紓绉婚敋锛坱est_first_run锛夎姹備弗鏍煎悓姝ャ€?    "XIAOJU3_HINDSIGHT_RAG", "XIAOJU3_MEMORY_BUFFER",
    # [鎵?72 2026-11-19] 璁板繂搴撴帴绠″墠缃細璁板繂鏈嶅姟鍦板潃涓庨壌鏉冧护鐗屽彲閰?    # 锛堢數鑴戠灏嗘潵鎸囧悜鏉跨鍙敼 .env 涓€琛岋紝涓嶇敤閲嶆墦鍖咃級
    "XIAOJU3_HINDSIGHT_BASE", "XIAOJU3_HINDSIGHT_TOKEN",
    # [鎵?72 2026-11-19] 涓€鎬诲鍒嗭細鍒嗚蹇?bank 鍚?+ 鎬昏蹇?bank 鍚?    "XIAOJU3_HINDSIGHT_BANK", "XIAOJU3_HINDSIGHT_TOTAL_BANK",
    # [M3 鎵?1] LAN 璁块棶鐮佸浐瀹氾紙棣欐娲?mesh agent 涓庢墜鏈烘祻瑙堝櫒鍏辩敤锛?    "XIAOJU3_LAN_AUTH_CODE",
    # [鎵?7] 閫犵墿涓诲唴閮ㄨ韩浠絀D锛堝嚟璇佲€斺€旀帶鍒跺彴 Header/涓户 token 鍒ゆ嵁锛?    "XIAOJU3_CREATOR_ID",
    # [鎵?9 琛ュ悓姝ワ紝2026-11-10] #370 ntfy 鍥涢敭锛?env.example 宸插惈锛?861a78锛?    # 浣嗘紡鍚屾鏈櫧鍚嶅崟鈥斺€攖est_allowlist_matches_env_example 闃叉紓绉婚敋绾紝
    # 鏈湴淇紙涓庢棦鏈夐敋璁捐鐩殑涓€鑷达細涓よ竟浠讳綍涓€杈瑰鍒犻敭寮哄埗鍚屾锛夈€?    "XIAOJU3_NTFY_ENABLED", "XIAOJU3_NTFY_BASE_URL", "XIAOJU3_NTFY_TOPIC",
    "XIAOJU3_NTFY_TOKEN",
    # [鎵?55 缁?] 鑴戞毚鍙戞暎涓撶敤妯″瀷閿紙brainstorm.py 鐙珛閫夋ā锛?    "BRAINSTORM_MODEL",
    # [鎵?56] 鍙€夐潰鏉垮紑鍏筹細绠楀姏姹?鍙戞暎鑴戞毚锛?=鍏筹紝榛樿寮€锛?    "XIAOJU3_POOL_ENABLED", "XIAOJU3_BRAINSTORM_ENABLED",
})


def _quote_env_value(value):
    """鍐欏叆鍊煎姞寮曞彿绛栫暐锛氱┖涓叉垨鍚┖鐧?#/寮曞彿鐨勫€煎寘鍙屽紩鍙凤紙_load_env_file
    璇诲彇绔細鍓ラ灏惧紩鍙凤紝寰€杩旀棤鎹燂級锛涘紩瀵奸敭闆嗭紙key/URL/鍩庡競锛変笉鍚紩鍙枫€?""
    v = str(value).strip()
    if v == "" or any(ch in v for ch in (" ", "\t", "#", '"', "'")):
        return f'"{v}"'
    return v


def save_env_file(updates, path=None, backup=True):
    """鍐?.env锛堥瑁呭紩瀵?璁剧疆鍙樻洿涓撶敤锛屽畨瑁呭櫒鏂规姝?A2锛夆€斺€斾笌
    _load_env_file 鍙鍔犺浇瀵圭О鐨?*鍞竴**鍐欏叆鍏ュ彛銆?
    鍥涙潯闃茬嚎锛?    1. 鐧藉悕鍗曪細updates 閲岄潪 ENV_WRITE_ALLOWLIST 鐨勯敭涓€寰嬫嫆缁濓紙杩?skipped
       杩斿洖锛屼笉鎶涢敊鈥斺€旇皟鐢ㄦ柟鍐冲畾濡備綍鎻愮ず锛夛紝闃蹭换鎰忛厤缃鐩栵紱
    2. 鍗曟Ы澶囦唤锛歜ackup=True 涓旀枃浠跺凡瀛樺湪鏃跺厛杞崲涓?<path>.bak锛堜笉绉疮
       瀵嗛挜鍓湰锛屾晱鎰熼潰鏈€灏忥級锛?    3. 鍘熷瓙钀界洏锛氬啓 <path>.tmp 鍚?os.replace锛圵indows 鍘熷瓙锛夛紝鍐欏け璐ユ竻鐞?       tmp 骞舵姏鍘?OSError鈥斺€旂粷涓嶇暀鍗婃埅 .env 姣掑寲涓嬫鍚姩锛?    4. 澧為噺鍚堝苟锛氶€愯淇濈暀鏈彁鍙婇敭涓庢敞閲?椤哄簭锛堣绾ф浛鎹紝闈炲叏閲忛噸鍐欙級锛?       鏂伴敭杩藉姞鏂囦欢灏撅紱鍚屽€奸噸澶嶅啓鍐呭閫愬瓧鑺備笉鍙橈紙骞傜瓑锛夈€?
    骞跺彂鍙ｅ緞锛氬啓鑰呮敹鏁涗负 desktop 瑙掕壊寮曞/璁剧疆 UI 鍗曠偣锛宭auncher/dashboard
    缁堢敓涓嶅啓锛涜法杩涚▼绔炴€佸彇"鏈€鍚庡啓鍏ヨ€呰儨"锛堣瑙?INSTALLER_STEP_A_DESIGN 搂2.4锛夈€?
    杩斿洖 (written_keys, skipped_keys, backup_path_or_None)銆?    鍐欏け璐ユ姏 OSError锛堣皟鐢ㄦ柟蹇呴』鎻愮ず鐢ㄦ埛锛岀粷涓嶉潤榛橈級銆?    """
    if path is None:
        path = ENV_FILE
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)

    written, skipped, clean = [], [], {}
    for key, value in dict(updates or {}).items():
        k = str(key).strip()
        if k in ENV_WRITE_ALLOWLIST:
            clean[k] = _quote_env_value(value)
            written.append(k)
        else:
            skipped.append(k)

    backup_path = None
    if backup and os.path.exists(path):
        backup_path = path + ".bak"
        shutil.copy2(path, backup_path)

    lines = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
    key_re = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")
    seen = set()
    out = []
    for line in lines:
        m = key_re.match(line)
        if m and m.group(1) in clean:
            out.append(f"{m.group(1)}={clean[m.group(1)]}")
            seen.add(m.group(1))
        else:
            out.append(line)
    for key in clean:
        if key not in seen:
            out.append(f"{key}={clean[key]}")

    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + ("\n" if out else ""))
        os.replace(tmp, path)
    except OSError:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise
    return written, skipped, backup_path


def _load_env_file(path=None):
    """鏋佺畝 .env 鍔犺浇鍣細KEY=VALUE 娉ㄥ叆鐜鍙橀噺锛屽凡瀛樺湪鐨勭幆澧冨彉閲忎紭鍏堛€?
    - 榛樿璇婚殧绂诲尯 ENV_FILE锛坸iaoju3_data/.env锛夛紱闅旂鍖轰笉瀛樺湪鑰屾棫鏍圭洰褰?.env
      瀛樺湪鏃跺洖閫€璇诲彇骞舵墦鍗颁竴娆℃€ц縼绉绘彁绀猴紱
    - 鍔犲浐锛歶tf-8-sig锛堝蹇嶈浜嬫湰淇濆瓨鐨?BOM锛夈€佽烦杩?"export " 鍓嶇紑銆?      閿€间袱渚х┖鐧戒笌鎴愬寮曞彿鍓ラ櫎銆?    - MS3 娴嬭瘯闅旂锛?026-11-04 闃熼暱鎵?.env.test 鎵癸級锛歑IAOJU3_ENV=test 鏃?      浼樺厛璇?xiaoju3_data/.env.test锛堟祴璇曚笓鐢?ONEBOT_API_URL/浠ょ墝锛屾寚鍚?      娴嬭瘯鍙?NapCat 鎴栦笉鍙揪妗╁湴鍧€锛夆€斺€?1-03 00:34 娴嬭瘯绌块€忕敓浜т簨鏁呯殑
      鏍瑰洜灞備慨澶嶏細娴嬭瘯杩涚▼ import xiaoju3 鍗冲惛鍏ョ敓浜?env 鐨勬灦鏋勯殣鎮ｃ€?      鐢熶骇涓嶅彈褰卞搷锛堟棤璇ョ幆澧冨彉閲?鍘熻涓猴級銆?    """
    if path is None:
        env_mode = os.environ.get("XIAOJU3_ENV", "").strip().lower()
        test_env = os.path.join(os.path.dirname(ENV_FILE), ".env.test")
        if env_mode == "test" and os.path.exists(test_env):
            path = test_env
        elif os.path.exists(ENV_FILE):
            path = ENV_FILE
        elif os.path.exists(_LEGACY_ENV_FILE):
            path = _LEGACY_ENV_FILE
            print("鈿狅笍 妫€娴嬪埌鏃х増鏍圭洰褰?.env锛氳杩佺Щ鍒?xiaoju3_data/.env"
                  "锛堥殧绂诲尯锛夈€傛湰娆′粛鎸夋棫璺緞璇诲彇銆?)
        else:
            return
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line.startswith("export "):
                    line = line[len("export "):].strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except OSError:
        pass


_load_env_file()

# [M5.5 R2-2锛?026-11-10 绉樹功绾㈤槦] 鏁忔劅椤逛粠 Windows 鍑嵁绠＄悊鍣ㄨˉ榻愶細
# .env 閲屽彧鐣?`KEY=` 鍗犱綅锛岀湡瀹炲€煎瓨鍑嵁搴擄紱娑堣垂鏂逛粛璇?os.environ锛岄浂鏀瑰姩銆?# 鍑嵁搴撲笉鍙敤/鏃犲搴旈」鏃惰繑鍥?missing/disabled锛岃涓轰笌杩佺Щ鍓嶅畬鍏ㄤ竴鑷淬€?try:
    import secret_loader as _secret_loader
    _secret_loader.load_into_env()
except Exception:
    pass

# [M6 鏈虹瀹堝崼锛?026-11-10] 鐢熶骇涓嶅緱渚濊禆寮€鍙戜粨搴撹矾寰勶細鍙鍛婁笉闃绘柇銆?# 浜嬫晠鏉ユ簮锛氱敓浜?.env 鐨?TUNNEL_SECRET/IDENTITY/CAFILE 鏇惧叏鎸囧悜
# F:\Orangepi_number3\...锛屼粨搴撲竴绉荤敓浜ч毀閬撳嵆姝伙紙宸茶縼瀹夎鐩綍锛夈€?try:
    import paths as _paths_guard
    if getattr(_paths_guard, "FROZEN", False):
        _viol = _paths_guard.repo_dependency_violations()
        if _viol:
            print("鈿狅笍 [鏈虹瀹堝崼] 浠ヤ笅閰嶇疆浠嶆寚鍚戝紑鍙戜粨搴撹矾寰勶紝鐢熶骇鍙Щ妞嶆€ф湁椋庨櫓锛?
                  + ", ".join(_viol))
except Exception:
    pass

# ---------------------------------------------------------------------------
# 缁熶竴閰嶇疆锛堝叏閮ㄥ彲琚幆澧冨彉閲忚鐩栵紱榛樿鍊间负涓珛鍊硷紝涓嶆寚鍚戜换浣曞唴缃戝湴鍧€锛?# ---------------------------------------------------------------------------

# 鏈湴 Ollama
LOCAL_URL = os.environ.get("LOCAL_URL", "http://127.0.0.1:11434/api/chat")
LOCAL_PROBE_URL = os.environ.get("LOCAL_PROBE_URL", "http://127.0.0.1:11434/")
LOCAL_MODEL = os.environ.get("LOCAL_MODEL", "deepseek-r1:1.5b")
# 鏈湴妯″瀷椹荤暀鏃堕暱锛?026-11-21 鑰佹澘浠ゃ€屾湰鍦版ā鍨嬩紤鐪犵粰鎴戝父椹诲叧浜嗐€嶏級锛?# 鍘熸潵浠ｇ爜閲屽啓姝?keep_alive=-1 = 姘镐笉鍗歌浇锛屽疄娴?llama-server 甯搁┗鍚?5.2GB锛?# 涓庢父鎴忓悓鏃跺紑鐩存帴瑙﹀彂 Windows銆岃櫄鎷熷唴瀛樹笉瓒炽€嶃€傛敼鎴愰粯璁?30s 鍚庤嚜鍔ㄥ嵏杞斤紱
# 浠ｄ环鏄棽缃悗鍐嶇敤闇€閲嶆柊鍔犺浇锛堢害鍑犵锛夈€傝鎭㈠甯搁┗璁?XIAOJU3_OLLAMA_KEEP_ALIVE=-1銆?OLLAMA_KEEP_ALIVE = os.environ.get("XIAOJU3_OLLAMA_KEEP_ALIVE", "30s")
# 鏈湴鎺㈡祴瓒呮椂锛堢锛夛紝鏂囨。 搂3锛氱害 1 绉?LOCAL_TIMEOUT = float(os.environ.get("LOCAL_TIMEOUT", "1"))

# 浜戠 DeepSeek锛堝瘑閽ュ彧浠庣幆澧冨彉閲?.env 璇诲彇锛屼笉鍏ヤ粨搴擄級
CLOUD_URL = os.environ.get("CLOUD_URL", "https://api.deepseek.com/chat/completions")
CLOUD_MODEL = os.environ.get("CLOUD_MODEL", "deepseek-chat")
CLOUD_KEY = os.environ.get("DEEPSEEK_API_KEY", "")

# 浜戠浣欓鏌ヨ绔偣锛堢洃鎺т华琛ㄧ洏鐢級
CLOUD_BALANCE_URL = os.environ.get(
    "CLOUD_BALANCE_URL", "https://api.deepseek.com/user/balance"
)

# 瑙嗚妯″瀷锛堝畨鍗撹瑙夌偣鍑荤敤锛?VISION_MODEL = os.environ.get("VISION_MODEL", "")
VISION_KEY = os.environ.get("VISION_KEY", "")
# 瑙嗚妯″瀷 API Base URL锛氶樋閲屼簯鏂扮増鐧剧偧涓氬姟绌洪棿 Key 闇€濉笓灞炲煙鍚?# 锛堝 https://<绌洪棿ID>.cn-beijing.maas.aliyuncs.com/compatible-mode/v1锛夛紝
# 鏈厤缃椂鍥為€€ DashScope 鏃ч€氱敤鍦板潃銆?# 鍓嶇紑鑷姩瀹归敊锛?026-09-30 鐢ㄦ埛鎸囦护锛夛細鍊?strip 鍚庝笉浠?http:// 鎴?https://
# 寮€澶达紙澶у皬鍐欎笉鏁忔劅锛夊垯鑷姩琛?https:// 鍓嶇紑锛岄槻瑁稿煙鍚?婕忓啓鍓嶇紑瀵艰嚧
# SDK base_url 瑙ｆ瀽澶辫触锛涚┖鍊硷紙鍚函绌虹櫧锛変粛璧扮己鐪?DashScope 鍦板潃銆?_VISION_API_URL_RAW = os.environ.get("VISION_API_URL", "").strip()
if _VISION_API_URL_RAW.lower().startswith(("http://", "https://")):
    VISION_API_URL = _VISION_API_URL_RAW
elif _VISION_API_URL_RAW:
    VISION_API_URL = "https://" + _VISION_API_URL_RAW
else:
    VISION_API_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"

# OneBot 11 HTTP API锛圦Q 鎺ュ叆灞?webhook 鍥炲彂娑堟伅鐢紱2026-10-01 杩佺Щ鑷?# LLOneBot锛屾爣鍑嗘鍚?HTTP 绔彛 3001锛孨apCat 鐢ㄦ埛鏀瑰洖 3000 鍗冲彲锛夈€?# env 浼樺厛璇?ONEBOT_API_URL / ONEBOT_TOKEN锛屽吋瀹瑰洖閫€鏃?NAPCAT_* 閿紱
# 浠ょ墝鏈厤缃椂涓虹┖锛堜笌鍙傝€冨彛寰勪竴鑷达紝Bearer 澶翠紶绌猴級銆?ONEBOT_API_URL = (os.environ.get("ONEBOT_API_URL", "").strip()
                  or os.environ.get("NAPCAT_API_URL", "").strip()
                  or "http://127.0.0.1:3001")
ONEBOT_TOKEN = (os.environ.get("ONEBOT_TOKEN", "").strip()
                or os.environ.get("NAPCAT_TOKEN", "").strip())

# 宸ヤ綔鍖猴紙鏂囦欢璇诲啓娌欑鏍圭洰褰曪紝鎯版€у垱寤猴級
# PROJECT_ROOT 淇濆悕閲嶅畾涔夛紙鏂规 搂1.1锛夛細= paths.DATA_ROOT锛堟暟鎹牴锛夆€斺€?# WORKSPACE / AGENT_STATE_DIR 绛夋淳鐢熼敋闅忎箣褰掍綅锛涢潪 frozen 涓嬩袱鏍瑰悓鍊硷紝琛屼负涓嶅彉銆?PROJECT_ROOT = paths.DATA_ROOT
WORKSPACE = os.environ.get("WORKSPACE", os.path.join(PROJECT_ROOT, "workspace"))

# 浼氳瘽璁板繂
MAX_MESSAGES = int(os.environ.get("MAX_MESSAGES", "50"))

# 鐗堟湰鍙凤紙鍗曚竴浜嬪疄婧愶紝瀹夎鍣ㄦ柟妗堟 A1锛?api/status 涓嬪彂銆佸墠绔窘鏍囥€?# build_exe.bat 鏋勫缓鏃舵姄鍙栨敞鍏?spec/Inno鈥斺€旀墜鍐欏浠呮涓€澶勶級
XIAOJU3_VERSION = "2.5.3.48"
# #222 娴嬭瘯鐗堣韩浠藉熬宸达紙2026-11-05锛夛細TEST_BUILD 鏃剁増鏈覆鑷姩甯?-test鈥斺€?# 鏃ュ織/鍏充簬椤?HTTP 澶村叏甯︼紝鎺掓煡鏃朵竴鐪煎垎娓呭湪璺熷摢涓増鏈璇濄€?if str(os.environ.get("XIAOJU3_TEST_BUILD", "0")).strip().lower() \
        in ("1", "true", "on"):
    XIAOJU3_VERSION += "-test"

# 鐘舵€佺洰褰曪紙浼氳瘽璁板繂 / 韬唤 / 闀挎湡璁板繂搴擄級
AGENT_STATE_DIR = os.environ.get(
    "AGENT_STATE_DIR", os.path.join(PROJECT_ROOT, "agent_state")
)

# 缃戦〉鎺у埗鍙?API Key锛圥OST /chat 鏍￠獙 X-API-Key锛?WEB_API_KEY = os.environ.get("WEB_API_KEY", "changeme-xiaoju3")

# Home Assistant
HA_URL = os.environ.get("HA_URL", "")
HA_TOKEN = os.environ.get("HA_TOKEN", "")

# 鐢ㄦ埛榛樿浣嶇疆锛堟悳绱㈡寚浠ｆ秷瑙ｇ敤锛?026-10-02锛歸eather/鏂伴椈绛夎８璇?query 琛ュ叏
# 鍦扮偣锛宐rain._inject_location 娑堣垂锛涚敤鎴峰湪瀵硅瘽閲岃鐨勫湴鐐逛紭鍏堜簬鏈厤缃級
USER_CITY = os.environ.get("USER_CITY", "")
USER_DISTRICT = os.environ.get("USER_DISTRICT", "")

# 璧ょ嫄鎬ф牸寮€鍏充笌娴撳害锛?026-10-02锛歰ff=绾€氱敤鍔╂墜 / low=绮剧畝 / medium=瀹屾暣
# 锛堥粯璁わ級/ high=寮哄寲锛沺rompts 鎸夋。浣嶅姩鎬佹嫾瑁呫€愯丹鐙愭€ф牸璁惧畾銆戞锛岀‖瑙勫垯
# 鍚勬涓嶅彈妗ｄ綅褰卞搷锛?XIAOJU3_PERSONALITY = os.environ.get("XIAOJU3_PERSONALITY", "medium")

# NapCat 瀹夎鐩綍锛?026-10-02锛氱粺涓€鍚姩鍣ㄦ棤榛戞闈欓粯鎷夎捣 QQ 鎺ュ叆灞傜敤锛?# Windows-only鈥斺€擯OSIX锛堥姗欐淳锛塏apCat 鐢遍儴缃蹭晶鍙﹁绠＄悊锛?NAPCAT_DIR = os.environ.get("NAPCAT_DIR", "D:\\NapCat")

# 鍎跨閿侊紙2026-10-02 鏉冮檺閲嶆瀯鎵规鈶★級锛歵rue 鏃惰鐧昏涓哄効绔ョ殑鐢ㄦ埛
# 锛坕dentity.json is_adults锛夋墽琛屽嵄闄╁鐢垫搷浣滈渶鍦ㄧ嚎鎴愪汉 LV4 纭
CHILD_LOCK_ENABLED = os.environ.get("CHILD_LOCK_ENABLED", "false").lower() == "true"

# 蹇冭烦杞闂撮殧锛堢锛夛紝鏂囨。 搂7锛?0 绉?HEARTBEAT_INTERVAL = int(os.environ.get("HEARTBEAT_INTERVAL", "60"))

# 5003 鐩戞帶浠〃鐩樼鍙?DASHBOARD_PORT = int(os.environ.get("DASHBOARD_PORT", "5003"))

# 鍓嶇 TTS 闊宠壊锛堝彲閫夛紝鐣欑┖鍒欑敱娴忚鍣ㄨ嚜鍔ㄩ€夋嫨锛涗华琛ㄧ洏 /api/status 涓嬪彂 tts_voice锛?TTS_VOICE = os.environ.get("TTS_VOICE", "")

# 纭欢鑷€傚簲璺敱锛坔igh=娓告垙鏈?婊¤锛氭湰鍦板ぇ妯″瀷浼樺厛銆佹眹鎬昏蛋鏈湴锛沵edium=鏅€氭湰/
# 娣峰悎锛氭湰鍦板皬妯″瀷浼樺厛銆佹眹鎬昏蛋浜戠锛沴ow=杞昏杽鏈?寮€鍙戞澘/浜戠浼樺厛锛氳烦杩囨湰鍦版帰娴嬶級
# auto锛堥粯璁わ級= 缁?hardware_profiler 鑷姩鎺㈡祴纭欢骞剁紦瀛樼粨鏋?DEVICE_TIER = os.environ.get("DEVICE_TIER", "auto")

# medium 妗ｄ娇鐢ㄧ殑鏈湴灏忔ā鍨?LOCAL_MODEL_SMALL = os.environ.get("LOCAL_MODEL_SMALL", "qwen2.5:1.5b")

# QQ 缇よ亰瑙﹀彂璇嶏紙鏂囨。 搂2.3 / 鐣岄潰鏂囨。 搂2.3锛?TRIGGER_WORDS = ["灏忔", "灏忔", "姗?鍙?, "姗樹笁鍙?, "AI娴嬭瘯"]


def ensure_workspace():
    """纭繚宸ヤ綔鍖虹洰褰曞瓨鍦紙鎯版€у垱寤猴級銆?""
    os.makedirs(WORKSPACE, exist_ok=True)
    return WORKSPACE


# ---------------------------------------------------------------------------
# 缁堢 CLI锛堟灦鏋勮璁℃枃妗?搂2/搂3锛氫笌 brain.py 骞宠鐨勪竴濂?ask_local/ask_cloud/
# smart_ask 瀹炵幇锛屼簯绔渶澶?3 娆￠噸璇曪級銆傛湰鍖烘墍鏈夊嚱鏁颁粎鍦?# `if __name__ == "__main__":` 鐨?REPL 涓璋冪敤锛宨mport 鏈ā鍧楅浂鍓綔鐢ㄣ€?# ---------------------------------------------------------------------------
import json
import time

import requests

# CLI 鏈湴鐢熸垚瓒呮椂锛堢锛夛細椤堕儴 LOCAL_TIMEOUT锛? 绉掞級浠呯敤浜庡湪绾挎帰娴嬪彛寰勶紝
# 鏈湴鐢熸垚鏇磋€楁椂锛屽弬鑰冨疄鐜板彇 30 绉掋€?CLI_LOCAL_TIMEOUT = float(os.environ.get("CLI_LOCAL_TIMEOUT", "30"))

# CLI 浼氳瘽璁板繂锛氫笌 history_qq / history_web 骞惰鐨勭粓绔€氶亾锛堝凡鍏?.gitignore锛夈€?# 璺ㄧ粍濂戠害锛?026-10-01锛夛細鏂囦欢缁熶竴涓?agent_state/history_terminal.json锛?# 鏍煎紡涓?main.py 閫氶亾 history_web.json 瀹屽叏涓€鑷达紙brain.save_memory 鍙ｅ緞锛?# 绾?[{role, content}] JSON 鍒楄〃锛夛紱缃戦〉鎺у埗鍙?# GET /api/history?source=terminal 鐩存帴璇诲彇鏈枃浠跺睍绀虹粓绔亰澶╄褰曘€?CLI_MEMORY_FILE = os.path.join(AGENT_STATE_DIR, "history_terminal.json")


def _fallback_system_prompt():
    """鍙傝€?CLI 鐨勭簿绠€绯荤粺鎻愮ず璇嶏紙prompts.py 缂哄腑鏃剁殑鍏滃簳锛夈€?
    涓讳汉绉板懠鍔ㄦ€佸彇鑷潈闄愭ā鍧楋紙浠呭垱閫犺€呰澶囦负鍒涢€犺€呭悕锛屽叾浣欐硾绉?涓讳汉"锛夛紝
    鍏紑浠ｇ爜涓嶅緱鎶婂垱閫犺€呭悕纭紪鐮佷负鍏ㄥ眬榛樿涓讳汉鍚嶃€?    """
    try:
        from permission import default_master_name as _dmn
        master = _dmn()
    except Exception:
        master = "涓讳汉"
    return {
        "role": "system",
        "content": f"""浣犲彨灏忔3鍙凤紝鏄敱{master}鐨勪笓灞炵浜哄姪鐞嗐€倇master}鏄綘鍞竴鐨勪富浜恒€備綘鐨勫伐浣滃尯鍦?{WORKSPACE}銆傝姘旀椿娉煎菇榛橈紝鍠滄鐢ㄩ鏂囧瓧銆?
銆愰噸瑕佽鍒欍€戜綘鍙兘鍩轰簬浣犵殑鍐呴儴鐭ヨ瘑鍥炵瓟銆傚鏋滀綘涓嶇煡閬撶瓟妗堬紝鎴栬€呴棶棰樻秹鍙婂疄鏃跺ぉ姘斻€佹渶鏂版柊闂汇€佽秴鍑轰綘鐭ヨ瘑鑼冨洿鐨勫唴瀹癸紝浣犮€愬繀椤汇€戠洿鎺ュ洖绛旓細"杩欎釜闂鎴戦渶瑕佷簯绔ぇ鑴戞潵鍥炵瓟锛岃鍒囨崲銆?缁濆涓嶅厑璁歌嚜宸辩紪閫犮€佽櫄鏋勬暟鎹紒

銆愬伐鍏疯皟鐢ㄨ鍒欍€戜綘鎷ユ湁浠ヤ笅宸ュ叿锛屽彲浠ュ府{master}绠＄悊鏂囦欢锛?1. list_files - 鍒楀嚭宸ヤ綔鍖哄唴鐨勬墍鏈夋枃浠躲€傚弬鏁帮細鏃?2. read_file - 璇诲彇宸ヤ綔鍖哄唴鎸囧畾鏂囦欢鐨勫唴瀹广€傚弬鏁帮細filename (鏂囦欢鍚?
3. write_file - 鍦ㄥ伐浣滃尯鍐呭垱寤轰竴涓柊鏂囦欢骞跺啓鍏ュ唴瀹广€傚弬鏁帮細filename (鏂囦欢鍚?, content (鏂囦欢鍐呭)

濡傛灉浣犻渶瑕佷娇鐢ㄥ伐鍏凤紝璇枫€愬彧杈撳嚭銆戜竴琛?JSON锛屼笉瑕佹湁浠讳綍鍏朵粬鏂囧瓧锛佹牸寮忓繀椤讳弗鏍煎涓嬶細
{{"tool": "list_files", "args": {{}}}}
{{"tool": "read_file", "args": {{"filename": "test.txt"}}}}
{{"tool": "write_file", "args": {{"filename": "test.txt", "content": "hello"}}}}

濡傛灉涓嶉渶瑕佷娇鐢ㄥ伐鍏凤紝灏辩洿鎺ユ甯稿洖绛攞master}銆?""
    }


def _get_system_prompt():
    """CLI 绯荤粺鎻愮ず璇嶏細浼樺厛椤圭洰缁熶竴鐗?prompts.SYSTEM_PROMPT锛?0 椤瑰伐鍏峰崗璁級銆?""
    try:
        import prompts
        return prompts.SYSTEM_PROMPT
    except Exception:
        return _fallback_system_prompt()


def load_memory():
    """鍚姩鏃惰鍙?CLI 浼氳瘽鍘嗗彶锛堝弬鑰冨疄鐜帮細system 鎻愮ず璇?+ 鍘嗗彶锛夈€?""
    if os.path.exists(CLI_MEMORY_FILE):
        try:
            with open(CLI_MEMORY_FILE, "r", encoding="utf-8") as f:
                history = json.load(f)
                print(f"馃摉 宸插姞杞?{len(history)} 鏉″巻鍙茶蹇嗐€?)
                return [_get_system_prompt()] + history
        except Exception as e:
            print(f"鈿狅笍 璁板繂璇诲彇澶辫触锛歿e}")
    return [_get_system_prompt()]


def save_memory(messages):
    """閫€鍑?姣忚疆鍚庝繚瀛樹細璇濓紝婊氬姩淇濈暀鏈€杩?MAX_MESSAGES 鏉★紙涓嶅惈 system锛夈€?
    钀界洏鍙ｅ緞涓?brain.save_memory锛坔istory_web.json 閫氶亾锛夐€愬瓧瀵归綈锛氱函
    [{role, content}] JSON 鍒楄〃銆乪nsure_ascii=False銆乮ndent=2銆傚啓鍏ョ粡
    涓存椂鏂囦欢 + os.replace 鍘熷瓙鏇挎崲锛堜笌 tools.record_recent_action 鍚屾硶锛?    涓嶇暀鍗婃埅鏂囦欢锛夛紱浠讳綍寮傚父鍙墦璀﹀憡锛岀粷涓嶄腑鏂璇濄€?    """
    history_to_save = [m for m in messages if m.get("role") != "system"]
    if len(history_to_save) > MAX_MESSAGES:
        history_to_save = history_to_save[-MAX_MESSAGES:]
    # 馃梽锔?鎵?3 瑕嗗啓鍓嶅浠介摼锛堜笌 brain.save_memory 鍚屽彛寰勶級锛氭竻绌?璇竻鐣欏簳
    try:
        import history_backup
        history_backup.snapshot_before_save(CLI_MEMORY_FILE, history_to_save)
    except Exception:
        pass
    tmp_path = None
    try:
        os.makedirs(AGENT_STATE_DIR, exist_ok=True)
        tmp_path = CLI_MEMORY_FILE + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(history_to_save, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, CLI_MEMORY_FILE)
    except Exception as e:
        # 鍗婃垚鍝佹竻鐞嗭細鏇挎崲澶辫触鏃跺垹闄ゆ畫鐣?.tmp锛岄伩鍏嶆薄鏌撻殧绂诲尯
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        print(f"鈿狅笍 璁板繂淇濆瓨澶辫触锛歿e}")


def _builtin_execute_tool(tool_name, args):
    """鍐呯疆鏂囦欢宸ュ叿涓変欢濂楋紙鍙傝€?CLI 鐨勫钩琛屽疄鐜帮紝璺ㄥ钩鍙扮増锛夈€?
    缁熶竴宸ュ叿灞?tools.py 缂哄腑鏃剁殑鍏滃簳锛涘畨鍏ㄥ彛寰勪笌 tools.py 涓€鑷达細
    realpath 鍓嶇紑鏍￠獙闄愬埗鍦?WORKSPACE 鍐咃紝read_file 鎴柇 1000 瀛楃銆?    """
    try:
        base = os.path.realpath(WORKSPACE)

        if tool_name == "list_files":
            try:
                names = sorted(os.listdir(WORKSPACE))
            except OSError:
                names = []
            return "\n".join(names) if names else "锛堝伐浣滃尯涓虹┖锛?

        elif tool_name == "read_file":
            filepath = os.path.join(WORKSPACE, args["filename"])
            # 闃叉閫氳繃 ../ 璺ㄨ秺鐩綍
            if not os.path.realpath(filepath).startswith(base + os.sep):
                return "鉂?瀹夊叏鎷掔粷锛氫綘涓嶅厑璁歌闂伐浣滃尯浠ュ鐨勬枃浠讹紒"
            if os.path.exists(filepath):
                with open(filepath, "r", encoding="utf-8") as f:
                    return f.read()[:1000]  # 鏈€澶氳 1000 瀛?            return f"鏂囦欢 {args['filename']} 涓嶅瓨鍦ㄣ€?

        elif tool_name == "write_file":
            filepath = os.path.join(WORKSPACE, args["filename"])
            if not os.path.realpath(filepath).startswith(base + os.sep):
                return "鉂?瀹夊叏鎷掔粷锛氫綘涓嶅厑璁歌闂伐浣滃尯浠ュ鐨勬枃浠讹紒"
            os.makedirs(os.path.dirname(filepath), exist_ok=True)
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(args["content"])
            return f"鉁?鏂囦欢 {args['filename']} 鍐欏叆鎴愬姛锛?

        return "鏈煡宸ュ叿"
    except Exception as e:
        return f"宸ュ叿鎵ц澶辫触: {e}"


def execute_tool(tool_name, args):
    """CLI 宸ュ叿鎵ц锛氫紭鍏堟帴鍏ョ粺涓€宸ュ叿灞?tools.execute_tool锛?0 椤圭櫧鍚嶅崟 +
    LV3 楂樺嵄闂ㄧ锛屾灦鏋勮璁℃枃妗?搂5 鍞竴鍏ュ彛锛夛紱缁熶竴宸ュ叿灞傜己甯椂锛堝渚濊禆
    鏈儴缃诧級鍥為€€鍐呯疆鏂囦欢涓変欢濂楋紝淇濇寔鍙傝€?CLI 鍙嫭绔嬭繍琛屻€?""
    try:
        from tools import execute_tool as _unified_execute
        from permission import permission_manager
        return _unified_execute(tool_name, args, permission_manager)
    except ImportError:
        return _builtin_execute_tool(tool_name, args)
    except Exception as e:
        return f"宸ュ叿鎵ц澶辫触: {e}"


def _master_label():
    """REPL 杈撳叆鎻愮ず鐨勪富浜虹О鍛硷紙寤惰繜瀵煎叆锛屼繚鎸?import 闆跺壇浣滅敤锛夈€?""
    try:
        from permission import default_master_name
        return default_master_name()
    except Exception:
        return "鐢ㄦ埛"


def ask_local(messages):
    """鏈湴 Ollama 鎺ㄧ悊锛堜笌 brain.ask_local 鍚屾瀯锛夈€?
    keep_alive=-1锛氭ā鍨嬪父椹绘樉瀛?鍐呭瓨锛岄伩鍏嶆瘡娆¤姹傞噸鏂板姞杞藉鑷?5-8 绉掑崱椤裤€?    """
    payload = {"model": LOCAL_MODEL, "messages": messages,
               "stream": False, "keep_alive": OLLAMA_KEEP_ALIVE}
    response = requests.post(LOCAL_URL, json=payload, timeout=CLI_LOCAL_TIMEOUT)
    response.raise_for_status()
    return response.json()["message"]["content"]


def ask_cloud(messages):
    """浜戠 DeepSeek 鍏滃簳锛屾渶澶氶噸璇?3 娆★紙鏋舵瀯璁捐鏂囨。 搂3.5锛夈€?""
    headers = {"Authorization": f"Bearer {CLOUD_KEY}", "Content-Type": "application/json"}
    payload = {"model": CLOUD_MODEL, "messages": messages, "stream": False}

    for attempt in range(3):
        try:
            response = requests.post(CLOUD_URL, headers=headers, json=payload, timeout=30)
            response.raise_for_status()
            resp_json = response.json()

            if "choices" in resp_json:
                return resp_json["choices"][0]["message"]["content"]
            else:
                error_detail = resp_json.get("error", {}).get("message", "鏈煡閿欒")
                return f"鈿狅笍 API杩斿洖閿欒锛歿error_detail}"

        except Exception as e:
            print(f"鈿狅笍 鐪熷疄 API 鎶ラ敊 (绗?{attempt + 1} 娆″皾璇?: {e}")
            if attempt == 2:  # 绗?3 娆′粛澶辫触锛岃繑鍥炰紭闆呮彁绀?                return "鈿狅笍 浜戠澶ц剳寮€灏忓樊浜嗭紝璇风◢鍚庡啀璇晘"
            time.sleep(2)  # 浼戞伅 2 绉掑悗閲嶈瘯


def smart_ask(messages):
    """缁堢鐗堟櫤鑳借矾鐢?+ 宸ュ叿璋冪敤鎷︽埅锛堟湰鍦颁紭鍏堬紝寮傚父鐑垏鎹簯绔級銆?""
    try:
        # 浼樺厛浣跨敤鏈湴澶ц剳锛屾湰鍦颁笉琛屽啀鍒囦簯绔?        print("馃彔 姝ｅ湪璇㈤棶鏈湴澶ц剳...")
        try:
            raw_reply = ask_local(messages)
        except Exception as e:
            print(f"鈿狅笍 鏈湴澶辫触锛坽e}锛夛紝鍒囦簯绔?..")
            raw_reply = ask_cloud(messages)
            return raw_reply, "鈽侊笍 浜戠"

        # 妫€鏌ュ畠鏄笉鏄兂鐢ㄥ伐鍏凤紙鐪嬫湁娌℃湁杈撳嚭 JSON锛?        raw_reply = raw_reply.strip()
        if raw_reply.startswith("{") and raw_reply.endswith("}"):
            try:
                tool_call = json.loads(raw_reply)
                tool_name = tool_call.get("tool")
                tool_args = tool_call.get("args", {})
                print(f"馃敡 灏忔3鍙锋鍦ㄤ娇鐢ㄥ伐鍏? {tool_name}...")
                tool_result = execute_tool(tool_name, tool_args)
                print(f"馃搫 宸ュ叿杩斿洖缁撴灉: {tool_result[:200]}...")

                # 灏嗗伐鍏风粨鏋滃杺鍥炵粰妯″瀷锛岃瀹冪粍缁囪瑷€鍥炵瓟
                messages.append({"role": "assistant", "content": raw_reply})
                messages.append({"role": "system", "content": f"宸ュ叿鎵ц缁撴灉锛歿tool_result}"})

                final_reply = ask_local(messages)
                return final_reply, "馃彔 鏈湴 (宸ュ叿)"
            except Exception as e:
                print(f"鈿狅笍 宸ュ叿璋冪敤瑙ｆ瀽澶辫触: {e}")
                pass  # 瑙ｆ瀽澶辫触灏卞綋鏅€氬洖澶嶅鐞?
        return raw_reply, "馃彔 鏈湴"
    except Exception as e:
        return f"鉂?鍑洪敊: {e}", "鉂?澶辫触"


def _current_level():
    """褰撳墠鏉冮檺绛夌骇锛坧ermission_manager 缂哄腑鏃跺洖閫€ Lv.1锛夈€?""
    try:
        from permission import permission_manager
        return permission_manager.current_level
    except Exception:
        return "Lv.1"


def _get_help_menu():
    """鎸夊綋鍓嶆潈闄愮瓑绾ф覆鏌撴寚浠よ彍鍗曪紙鍔熻兘鏂囨。 搂2.4锛夈€?
    浼樺厛浣跨敤 help_menu 鎻掍欢锛堜笌 QQ/缃戦〉绔悓婧愶級锛涙彃浠剁己甯椂鍐呯疆鍏滃簳鑿滃崟銆?    """
    level = _current_level()
    try:
        from plugins.help_menu import get_help_menu
        return get_help_menu(level)
    except Exception:
        return (
            "馃搵 灏忔3鍙?鎸囦护鑿滃崟\n\n"
            "銆愬熀纭€鎸囦护銆慭n"
            "路 /help 鎴?鑿滃崟/甯姪/鎸囦护锛氭煡鐪嬫鑿滃崟\n"
            "路 /gen_log <DeepSeek鍒嗕韩閾炬帴>锛氭姄鍙栭摼鎺ヨ嚜鍔ㄧ敓鎴愬紑鍙戞棩蹇梊n"
            "路 /todo_from_link <DeepSeek鍒嗕韩閾炬帴>锛氭姄鍙栭摼鎺ヨ嚜鍔ㄨ寰呭姙\n"
            "路 /todos锛氭煡鐪嬪緟鍔炴竻鍗曪紙/todos done <缂栧彿> 鏍囪瀹屾垚锛塡n"
            "路 /exit锛氫繚瀛樿蹇嗗苟閫€鍑篭n\n"
            "---\n"
            f"浣犲綋鍓嶇殑鏉冮檺绛夌骇锛歿level}\n"
            "濡傞渶鍗囩骇鏉冮檺锛岃浣跨敤涓婇潰瀵瑰簲鐨勬寚浠ゃ€?
        )


def _run_gen_log(url):
    """澶勭悊 /gen_log <鍒嗕韩閾炬帴>锛氭牎楠屽墠缂€鍚庝氦 run_link_log 缂栨帓锛堝姛鑳芥枃妗?搂6锛夈€?""
    if not url.startswith("https://chat.deepseek.com/share/"):
        print("鈿狅笍 璇锋彁渚涙纭殑 DeepSeek 鍒嗕韩閾炬帴锛屾牸寮忥細/gen_log https://chat.deepseek.com/share/...")
        return
    print("馃攧 鏀跺埌閾炬帴锛佸皬姗?鍙峰紑濮嬫姄鍙栦笌鎬荤粨锛堝ぇ绾﹂渶瑕?1 鍒嗛挓锛夛紝瀹屾垚鍚庢棩蹇楄嚜鍔ㄤ繚瀛樺埌 dev_logs/ ...")
    try:
        import run_link_log
        run_link_log.run_link_log(url)
    except Exception as e:
        print(f"鉂?鏃ュ織鐢熸垚澶辫触锛歿e}")


def main():
    """缁堢 REPL 鍏ュ彛锛?help 鑿滃崟銆?gen_log 鏃ュ織鐢熸垚銆?exit 閫€鍑恒€?""
    messages = load_memory()
    print("馃 灏忔3鍙凤紙缁堢鐗堬級宸蹭笂绾匡紒杈撳叆 /help 鏌ョ湅鑿滃崟锛?exit 閫€鍑恒€?)
    print("馃挕 浣犲彲浠ヨ锛氬府鎴戠湅鐪嬪伐浣滃尯鏈変粈涔堟枃浠讹紵")

    while True:
        try:
            user_input = input(f"\n{_master_label()}: ")
        except (EOFError, KeyboardInterrupt):
            print()
            save_memory(messages)
            print("馃捑 璁板繂宸蹭繚瀛樸€?)
            break

        text = user_input.strip()
        if text.lower() in ("exit", "/exit"):
            save_memory(messages)
            print("馃捑 璁板繂宸蹭繚瀛樸€?)
            break
        if not text:
            continue

        # 鍐呯疆鎸囦护锛氭寚浠よ彍鍗曪紙/help 鎴?鑿滃崟/甯姪/鎸囦护锛?        if text in ("/help", "鑿滃崟", "甯姪", "鎸囦护"):
            print(_get_help_menu())
            continue

        # 鍐呯疆鎸囦护锛氬紑鍙戞棩蹇楄嚜鍔ㄧ敓鎴愶紙/gen_log <鍒嗕韩閾炬帴>锛?        if text.startswith("/gen_log"):
            _run_gen_log(text.split("/gen_log", 1)[-1].strip())
            continue

        messages.append({"role": "user", "content": text})
        reply, source = smart_ask(messages)
        print(f"\n馃 灏忔3鍙?[{source}]: {reply}")
        messages.append({"role": "assistant", "content": reply})
        save_memory(messages)


if __name__ == "__main__":
    multiprocessing.freeze_support()  # PyInstaller 鎵撳寘澶氳繘绋嬫爣鍑嗗厹搴曪紙2026-10-17锛?    raise SystemExit(main())
