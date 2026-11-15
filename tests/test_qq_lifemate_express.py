"""qq_lifemate 表现力测试（切片 b/b+/三轨质检门）——概率契约/降级链/CQ 形态。

全部 mock 网络与合成（真 Edge-TTS/SAPI/GLM-4V 不在测试里跑）；概率用注入
rng 钉死。覆盖：
- 概率契约：VOICE_PROB=0.30 / STICKER_PROB=0.25 / 晓伊音色（拍板锚）；
- 三轨图库：base/user 优先于 cache；mood 子目录优先→轨根随机；全空不发；
- 视觉质检门：≥7 分发送+入 cache；<7 重搜后降级本地；解析失败默认 5；
  视觉链异常=0 分；
- send_voice：CQ:record file:/// 形态+发后焚文件；Edge 挂→SAPI 兜底形状；
- send_cq：owner 未配置→False；
- wake_once 集成：表现力异常不炸文字落账。
"""
import importlib.util
import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_SRC = os.path.join(PROJECT_ROOT, "agent_state", "plugins", "qq_lifemate")
if PLUGIN_SRC not in sys.path:
    sys.path.insert(0, PLUGIN_SRC)

import express  # noqa: E402
import waker  # noqa: E402
import shutil  # noqa: E402
from datetime import datetime  # noqa: E402
from unittest.mock import patch  # noqa: E402


class ProbContractTests(unittest.TestCase):
    def test_prob_constants(self):
        """M1 拍板锚：语音 30% / 表情 25% / 晓伊音色。"""
        self.assertEqual(express.VOICE_PROB, 0.30)
        self.assertEqual(express.STICKER_PROB, 0.25)
        self.assertEqual(express.EDGE_VOICE, "zh-CN-XiaoyiNeural")   # 晓伊（2026-10-27 换档）

    def test_three_tier_contract(self):
        """三轨制锚（2026-10-27 队长拍板）：轨序 base→user→cache+质检及格线 7。"""
        self.assertEqual(express.STICKER_TIERS, ("base", "user", "cache"))
        self.assertEqual(express.QA_THRESHOLD, 7)
        self.assertTrue(express.STICKER_API_ENABLED)


class FakeRng:
    """受控 rng：按脚本依次出值（Random(seed) 序列不可控，弃用）。"""

    def __init__(self, values):
        self._values = list(values)
        self._i = 0

    def random(self):
        v = self._values[min(self._i, len(self._values) - 1)]
        self._i += 1
        return v


class MaybeExpressTests(unittest.TestCase):
    def test_never_express_when_rng_always_one(self):
        """rng 恒 1.0：零附加。"""
        with patch.object(express, "send_voice", return_value=True) as v, \
             patch.object(express, "send_sticker", return_value=True) as s:
            acts = express.maybe_express("嗨", rng=FakeRng([1.0, 1.0]))
        self.assertEqual(acts, "")
        v.assert_not_called()
        s.assert_not_called()

    def test_always_express_when_rng_always_zero(self):
        """rng 恒 0：语音+表情都附加。"""
        with patch.object(express, "send_voice", return_value=True) as v, \
             patch.object(express, "send_sticker", return_value=True) as s:
            acts = express.maybe_express("嗨", rng=FakeRng([0.0, 0.0]))
        self.assertEqual(acts, "voice+sticker")
        v.assert_called_once_with("嗨")
        s.assert_called_once()

    def test_voice_fail_still_sticker(self):
        """语音失败静默：表情照走。"""
        with patch.object(express, "send_voice", return_value=False), \
             patch.object(express, "send_sticker", return_value=True) as s:
            acts = express.maybe_express("嗨", rng=FakeRng([0.0, 0.0]))
        self.assertEqual(acts, "sticker")
        s.assert_called_once()

    def test_allow_voice_false_never_sends_voice(self):
        """批144 复读机根治锚：allow_voice=False（文字已发场景）绝不发同文语音。"""
        with patch.object(express, "send_voice", return_value=True) as v, \
             patch.object(express, "send_sticker", return_value=True) as s:
            acts = express.maybe_express("嗨", rng=FakeRng([0.0, 0.0]),
                                         allow_voice=False)
        self.assertEqual(acts, "sticker")
        v.assert_not_called()
        s.assert_called_once()


class WakeVoiceOnlyTests(unittest.TestCase):
    """批144 双发复读机根治锚：主动唤醒语音优先二选一。"""

    def test_voice_success_skips_text(self):
        """语音通道成功 → send_qq 不调（绝不文字+同文语音两条）。"""
        tmp = tempfile.mkdtemp(prefix="lm_voice_wake_")
        waker.set_data_dir(tmp)
        try:
            with patch.dict(os.environ, {"XIAOJU3_TEST_MODE": "0"}), \
                 patch.object(waker, "generate_wake_text",
                              return_value=("主人今天过得怎么样呀，小橘有点想你了", None)), \
                 patch.object(express, "send_voice", return_value=True) as v, \
                 patch.object(waker, "send_qq", return_value=True) as sq:
                self.assertTrue(waker.wake_once(datetime(2026, 10, 27, 14, 0, 0)))
            v.assert_called_once()
            sq.assert_not_called()
        finally:
            waker.stop()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_voice_fail_falls_back_to_text(self):
        """语音失败 → 回落文字 send_qq（用户至少收到一条）。"""
        tmp = tempfile.mkdtemp(prefix="lm_voice_fb_")
        waker.set_data_dir(tmp)
        try:
            with patch.dict(os.environ, {"XIAOJU3_TEST_MODE": "0"}), \
                 patch.object(waker, "generate_wake_text",
                              return_value=("主人今天过得怎么样呀", None)), \
                 patch.object(express, "send_voice", return_value=False), \
                 patch.object(waker, "send_qq", return_value=True) as sq:
                self.assertTrue(waker.wake_once(datetime(2026, 10, 27, 14, 0, 0)))
            sq.assert_called_once()
        finally:
            waker.stop()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_voice_channel_no_extra_attachment(self):
        """语音通道成功后不再附加任何消息（语音即完整消息）。"""
        tmp = tempfile.mkdtemp(prefix="lm_voice_noatt_")
        waker.set_data_dir(tmp)
        try:
            with patch.dict(os.environ, {"XIAOJU3_TEST_MODE": "0"}), \
                 patch.object(waker, "generate_wake_text",
                              return_value=("主人今天过得怎么样呀", "想念")), \
                 patch.object(express, "send_voice", return_value=True), \
                 patch.object(express, "send_api_sticker", return_value=True) as st, \
                 patch.object(express, "maybe_express", wraps=express.maybe_express) as me, \
                 patch.object(waker, "send_qq", return_value=True):
                self.assertTrue(waker.wake_once(datetime(2026, 10, 27, 14, 0, 0)))
            st.assert_not_called()
            me.assert_not_called()
        finally:
            waker.stop()
            shutil.rmtree(tmp, ignore_errors=True)


class SendVoiceTests(unittest.TestCase):
    def test_cq_record_form_and_file_cleanup(self):
        """CQ:record file:/// 形态+发后焚文件。"""
        fake = os.path.join(tempfile.gettempdir(), "lm_voice_test.mp3")
        with open(fake, "wb") as f:
            f.write(b"x")
        with patch.object(express, "synthesize_speech", return_value=fake), \
             patch.object(express, "send_cq", return_value=True) as cq:
            self.assertTrue(express.send_voice("想你了"))
        msg = cq.call_args[0][0]
        self.assertTrue(msg.startswith("[CQ:record,file=file:///"))
        self.assertFalse(os.path.exists(fake))   # 发后焚

    def test_synth_fail_returns_false(self):
        with patch.object(express, "synthesize_speech", return_value=None):
            self.assertFalse(express.send_voice("嗨"))

    def test_synth_edge_fallback_sapi_shape(self):
        """Edge 失败→SAPI 兜底被调用（降级链形状；pyttsx3 假模块注入）。"""
        import types
        fake_pyttsx3 = types.ModuleType("pyttsx3")
        made = []

        class _FakeEngine:
            def save_to_file(self, text, path):
                made.append(path)
                import wave as _w
                with _w.open(path, "wb") as wf:   # 过质量门形态：1.5s/16kHz
                    wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(16000)
                    wf.writeframes(b"\x00\x00" * 24000)

            def runAndWait(self):
                pass

        fake_pyttsx3.init = lambda: _FakeEngine()

        import builtins
        real_import = builtins.__import__

        def _fake_import(name, *a, **kw):
            if name == "edge_tts":
                raise RuntimeError("断网（注入）")
            if name == "pyttsx3":
                return fake_pyttsx3
            return real_import(name, *a, **kw)

        with patch("builtins.__import__", side_effect=_fake_import):
            path = express.synthesize_speech("hello")
        self.assertTrue(path and path.endswith(".wav"))
        self.assertEqual(len(made), 1)


class SendStickerTests(unittest.TestCase):
    """三轨图库（base/user/cache）。"""

    def test_empty_gallery_false(self):
        tmp = tempfile.mkdtemp(prefix="lm_stk_empty_")
        with patch.object(express, "sticker_root", return_value=tmp):
            self.assertFalse(express.send_sticker("happy"))
        shutil.rmtree(tmp, ignore_errors=True)

    def test_mood_dir_preferred_then_cq_image(self):
        """cache/happy/ mood 子目录优先；CQ:image file:/// 形态。"""
        tmp = tempfile.mkdtemp(prefix="lm_stk_")
        happy = os.path.join(tmp, "cache", "happy")
        os.makedirs(happy)
        img = os.path.join(happy, "a.png")
        open(img, "wb").write(b"x")
        base_dir = os.path.join(tmp, "base")
        os.makedirs(base_dir)
        base_img = os.path.join(base_dir, "b.png")
        open(base_img, "wb").write(b"x")
        with patch.object(express, "sticker_root", return_value=tmp), \
             patch.object(express, "send_cq", return_value=True) as cq:
            self.assertTrue(express.send_sticker("happy"))
        # base 轨优先于 cache 轨
        self.assertIn("b.png", cq.call_args[0][0])
        self.assertTrue(cq.call_args[0][0].startswith("[CQ:image,file=file:///"))
        shutil.rmtree(tmp, ignore_errors=True)

    def test_cache_used_when_base_user_empty(self):
        """base/user 空：cache 轨可用。"""
        tmp = tempfile.mkdtemp(prefix="lm_stk_c_")
        cache_dir = os.path.join(tmp, "cache")
        os.makedirs(cache_dir)
        img = os.path.join(cache_dir, "c.png")
        open(img, "wb").write(b"x")
        with patch.object(express, "sticker_root", return_value=tmp), \
             patch.object(express, "send_cq", return_value=True) as cq:
            self.assertTrue(express.send_sticker("happy"))
        self.assertIn("c.png", cq.call_args[0][0])
        shutil.rmtree(tmp, ignore_errors=True)

    def test_unsorted_not_in_random_pool(self):
        """unsorted/ 不进发送池（待分类暂存）。"""
        tmp = tempfile.mkdtemp(prefix="lm_stk_u_")
        unsorted_dir = os.path.join(tmp, "unsorted")
        os.makedirs(unsorted_dir)
        open(os.path.join(unsorted_dir, "x.png"), "wb").write(b"x")
        with patch.object(express, "sticker_root", return_value=tmp), \
             patch.object(express, "send_cq", return_value=True) as cq:
            self.assertFalse(express.send_sticker("happy"))
        cq.assert_not_called()
        shutil.rmtree(tmp, ignore_errors=True)

    def test_fallback_to_tier_root_when_mood_missing(self):
        """mood 目录不存在：回退轨根随机。"""
        tmp = tempfile.mkdtemp(prefix="lm_stk_f_")
        user_dir = os.path.join(tmp, "user")
        os.makedirs(user_dir)
        img = os.path.join(user_dir, "b.png")
        open(img, "wb").write(b"x")
        with patch.object(express, "sticker_root", return_value=tmp), \
             patch.object(express, "send_cq", return_value=True) as cq:
            self.assertTrue(express.send_sticker("angry"))
        self.assertIn("b.png", cq.call_args[0][0])
        shutil.rmtree(tmp, ignore_errors=True)


class SearchStickerTests(unittest.TestCase):
    """表情搜索：双源降级。"""

    def _fake_resp(self, data):
        import types
        r = types.SimpleNamespace()
        r.json = lambda: {"code": 0, "data": data}
        return r

    def _fake_resp_muming(self, data):
        import types
        r = types.SimpleNamespace()
        r.json = lambda: {"code": 200, "data": data}
        return r

    def test_primary_source_hit(self):
        with patch("requests.get", return_value=self._fake_resp(
                [{"sticker_url": "https://biaoqing.gtimg.com/a.jpg"}])):
            url = express.search_sticker("开心", page=1)
        self.assertEqual(url, "https://biaoqing.gtimg.com/a.jpg")

    def test_fallback_to_muming(self):
        """主源异常→备选慕名 img_url。"""
        def _get(url, **kw):
            if "xcvts" in url:
                raise RuntimeError("主源挂")
            return self._fake_resp_muming([{"img_url": "https://gtimg.com/b.jpg"}])
        with patch("requests.get", side_effect=_get):
            url = express.search_sticker("开心")
        self.assertEqual(url, "https://gtimg.com/b.jpg")

    def test_both_down_none(self):
        with patch("requests.get", side_effect=RuntimeError("全挂")):
            self.assertIsNone(express.search_sticker("开心"))

    def test_empty_keyword_none(self):
        self.assertIsNone(express.search_sticker("  "))


class QaGateTests(unittest.TestCase):
    """视觉质检门（1-10 打分制，≥7 发送+入 cache）。"""

    def test_qa_score_parses_and_defaults(self):
        """qa_score：解析分数；解析失败默认 5（<7 拒）；视觉链异常=0。"""
        with patch("vision_tools.vision_ask_image", return_value="8 画风可爱清晰"):
            self.assertEqual(express.qa_score("x.img"), (8, "8 画风可爱清晰"))
        with patch("vision_tools.vision_ask_image", return_value="看不懂"):
            score, _ = express.qa_score("x.img")
            self.assertEqual(score, 5)
        with patch("vision_tools.vision_ask_image",
                   side_effect=RuntimeError("断网")):
            score, reason = express.qa_score("x.img")
            self.assertEqual(score, 0)
            self.assertIn("异常", reason)

    def test_send_api_sticker_qa_pass_sends_and_stashes(self):
        """质检 ≥7：URL 直发 CQ:image+沉淀 cache 轨。"""
        with patch.object(express, "search_sticker",
                          return_value="https://gtimg.com/x.jpg"), \
             patch.object(express, "_download_temp", return_value="t.img"), \
             patch.object(express, "qa_score", return_value=(8, "可爱清晰")), \
             patch.object(express, "send_cq", return_value=True) as cq, \
             patch.object(express, "stash_sticker") as st:
            self.assertTrue(express.send_api_sticker("开心", "happy"))
        msg = cq.call_args[0][0]
        self.assertEqual(msg, "[CQ:image,file=https://gtimg.com/x.jpg]")
        st.assert_called_once_with("https://gtimg.com/x.jpg", "happy",
                                   tier="cache")

    def test_send_api_sticker_qa_fail_retries_then_local(self):
        """质检不过：重搜 QA_FAIL_RETRY 次仍不过→降级本地图库，绝不发送。"""
        with patch.object(express, "search_sticker",
                          return_value="https://gtimg.com/bad.jpg") as se, \
             patch.object(express, "_download_temp", return_value="t.img"), \
             patch.object(express, "qa_score", return_value=(3, "古早包浆")), \
             patch.object(express, "send_cq", return_value=True) as cq, \
             patch.object(express, "send_sticker", return_value=True) as ls:
            self.assertTrue(express.send_api_sticker("开心", "happy"))
        self.assertEqual(se.call_count, express.QA_FAIL_RETRY + 1)
        cq.assert_not_called()   # 低分图绝不发送
        ls.assert_called_once_with("happy")

    def test_api_disabled_goes_local(self):
        """总开关关：直接走本地图库。"""
        with patch.object(express, "STICKER_API_ENABLED", False), \
             patch.object(express, "search_sticker") as se, \
             patch.object(express, "send_sticker", return_value=True) as ls:
            self.assertTrue(express.send_api_sticker("开心", "happy"))
        se.assert_not_called()
        ls.assert_called_once_with("happy")

    def test_stash_downloads_and_dedups(self):
        """沉淀：下载写 cache/<mood>/ + URL md5 去重。"""
        import hashlib
        import time
        tmp = tempfile.mkdtemp(prefix="lm_stash_")
        with patch.object(express, "sticker_root", return_value=tmp), \
             patch("requests.get") as g:
            g.return_value = type("R", (), {
                "status_code": 200, "content": b"imgbytes",
                "headers": {"content-type": "image/jpeg"}})()
            url = "https://gtimg.com/dup.jpg"
            express.stash_sticker(url, "happy", tier="cache")
            d = os.path.join(tmp, "cache", "happy")
            for _ in range(30):
                if os.path.isdir(d) and os.listdir(d):
                    break
                time.sleep(0.1)
            files = os.listdir(d)
            self.assertEqual(len(files), 1)
            expect = hashlib.md5(url.encode()).hexdigest()[:12] + ".jpg"
            self.assertEqual(files[0], expect)
            express.stash_sticker(url, "happy", tier="cache")
            time.sleep(0.4)
            self.assertEqual(len(os.listdir(d)), 1)   # 去重
        shutil.rmtree(tmp, ignore_errors=True)


class SendCqTests(unittest.TestCase):
    def test_no_owner_false(self):
        with patch.dict(os.environ, {"XIAOJU3_OWNER_QQ": "",
                                     "ONEBOT_API_URL": "http://127.0.0.1:3000"}):
            self.assertFalse(express.send_cq("[CQ:image,file=file:///x.png]"))


class WakeExpressIntegrationTests(unittest.TestCase):
    def test_express_crash_not_break_wake(self):
        """表现力异常不炸文字落账（文字是主消息）。"""
        tmp = tempfile.mkdtemp(prefix="lm_wake_x_")
        waker.set_data_dir(tmp)
        try:
            with patch.object(waker, "generate_wake_text",
                              return_value=("嗨", None)), \
                 patch.object(waker, "send_qq", return_value=True), \
                 patch("express.maybe_express", side_effect=RuntimeError("炸")):
                self.assertTrue(waker.wake_once(datetime(2026, 10, 27, 14, 0, 0)))
            db = waker._db()
            n = db.execute("SELECT COUNT(*) FROM chat_log").fetchone()[0]
            db.close()
            self.assertEqual(n, 1)
        finally:
            waker.stop()
            shutil.rmtree(tmp, ignore_errors=True)


class MoodPolarityAlignmentTests(unittest.TestCase):
    """2026-10-31 P1 情绪对齐回归网：『小橘想你了』落 neutral 疑惑盲盒
    （16:17 实锤『？（满脸疑惑）』猫图）——正文情绪与表情 mood 全链脱钩
    的根治锚：分类词表+标注映射+图库极性包+宁可不发四件。"""

    def test_detect_mood_missing_maps_to_miss(self):
        """想念/想你→miss（温情·脸红类）——不再恒落 neutral。"""
        self.assertEqual(express.detect_mood("主人~小橘想你了(´･ω･`)"), "miss")
        self.assertEqual(express.detect_mood("小橘好想主人呀"), "miss")
        self.assertEqual(express.detect_mood("贴贴蹭蹭"), "miss")

    def test_detect_mood_order_negative_first(self):
        """匹配顺序：负面先行——『不开心』不得误中 happy。"""
        self.assertEqual(express.detect_mood("主人今天不开心"), "sad")
        self.assertEqual(express.detect_mood("小橘好开心呀"), "happy")
        self.assertEqual(express.detect_mood("小橘生气了"), "angry")
        self.assertEqual(express.detect_mood("困困的，想睡觉"), "sleepy")
        self.assertEqual(express.detect_mood("害羞脸红了"), "shy")
        self.assertEqual(express.detect_mood("主人在忙吗？"), "confused")
        self.assertEqual(express.detect_mood("主人在干嘛呀"), "confused")  # 问句→问号类
        self.assertIsNone(express.detect_mood("主人记得喝水"))  # 无信号=不发

    def test_sticker_mood_kw_first_then_text(self):
        """标注词优先于正文；均无映射= None（宁可不发）。"""
        self.assertEqual(express.sticker_mood("疑问"), "confused")
        self.assertEqual(express.sticker_mood("想念"), "miss")
        self.assertIsNone(express.sticker_mood("忙"))
        self.assertEqual(express.sticker_mood("忙", "小橘想你了"), "miss")
        self.assertEqual(express.sticker_mood("猫猫"), "neutral")

    def test_stray_replies_polarity_aligned(self):
        """幽灵拦截话术极性锚：想念语义文字配温情类标注（旧版写死
        [表情:疑问]——图文对撞焊进代码，审查实锤）。"""
        for t in waker._STRAY_REPLIES:
            _, kw = waker.extract_sticker_keyword(t)
            self.assertIsNotNone(kw, t)
            self.assertEqual(express.sticker_mood(kw), "miss", t)

    def test_gallery_mood_packs_exist(self):
        """图库极性包锚：八大 mood 目录非空（stickers/ 为本地数据，缺库
        整体跳过——库在则每个情绪类必须有正确极性包，发错不如不发）。"""
        root = express.sticker_root()
        user_dir = os.path.join(root, "user")
        if not os.path.isdir(user_dir):
            self.skipTest("本地图库不存在（stickers/ 为不入库数据）")
        for sub in ("miss", "confused", "neutral", "happy", "angry",
                    "sad", "shy", "sleepy"):
            d = os.path.join(user_dir, sub)
            imgs = ([x for x in os.listdir(d)
                     if x.lower().endswith((".png", ".jpg", ".gif", ".webp"))]
                    if os.path.isdir(d) else [])
            self.assertTrue(imgs, f"user/{sub} 池空：{sub} 类无正确极性包")

    def test_send_sticker_no_mood_skips(self):
        """mood=None/空：宁可不发（不落轨根随机盲盒）。"""
        with patch.object(express, "send_cq", return_value=True) as cq:
            self.assertFalse(express.send_sticker(None))
            self.assertFalse(express.send_sticker(""))
        cq.assert_not_called()

    def test_send_api_sticker_unknown_mood_no_local_fallback(self):
        """mood 未知的 API 链：双源挂也不降级本地盲盒（宁可不发）。"""
        with patch.object(express, "search_sticker", return_value=None), \
             patch.object(express, "send_sticker", return_value=True) as ls:
            self.assertFalse(express.send_api_sticker("忙", mood=None))
        ls.assert_not_called()

    def test_clean_for_tts_bare_and_fullwidth_square(self):
        """TTS 清洗补丁锚：全角［］+裸形态（审查实测两 miss 形态——
        TTS 单用 clean_for_tts 时会漏念）。"""
        self.assertEqual(express.clean_for_tts("主人好吗［表情:忙］"),
                         "主人好吗")
        self.assertEqual(express.clean_for_tts("在忙吗表情：开心"), "在忙吗")
        self.assertEqual(express.clean_for_tts("小橘想你呀表情:忙"), "小橘想你呀")


class ThinStockReplenishTests(unittest.TestCase):
    """[批66 #359 后半] 缺货自动囤货引擎锚（THIN_STOCK=5 / user+cache 两层
    合计 / qa 闸只囤不发）。网络链全 mock（search_sticker/_download_temp/
    qa_score/stash_sticker 绝不真调 API/真下载）；图库用 tempfile 假
    sticker_root，不触真实 stickers/ 数据。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lm_thin_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _mk(self, tier, mood, n):
        """造 n 张假图（1 字节 .png，在 _list_images 扩展名口径内）。"""
        d = os.path.join(self.tmp, tier, mood)
        os.makedirs(d, exist_ok=True)
        for i in range(n):
            with open(os.path.join(d, f"img{i}.png"), "wb") as f:
                f.write(b"x")

    def _fake_random(self):
        """受控 random：choice 恒取序列首元素（补货 mood 与种子词均确定）。"""
        import types
        return types.SimpleNamespace(choice=lambda seq: seq[0])

    # ---------- thin_stock_moods：阈值判定 ----------

    def test_thin_stock_threshold_constant(self):
        """拍板锚：THIN_STOCK=5；种子 mood 三类（neutral/miss/sleepy）。"""
        self.assertEqual(express.THIN_STOCK, 5)
        self.assertEqual(tuple(express.MOOD_SEED_KEYWORDS),
                         ("neutral", "miss", "sleepy"))

    def test_thin_stock_user_cache_merged(self):
        """user+cache 两层合计：cache 1 张=缺；再补 user 1 张合计 2 仍缺。
        顺序不在契约内（assertCountEqual 防脆断）。"""
        self._mk("cache", "neutral", 1)
        with patch.object(express, "sticker_root", return_value=self.tmp):
            self.assertCountEqual(express.thin_stock_moods(),
                                  ["neutral", "miss", "sleepy"])
        self._mk("user", "neutral", 1)
        with patch.object(express, "sticker_root", return_value=self.tmp):
            self.assertIn("neutral", express.thin_stock_moods())

    def test_thin_stock_at_threshold_not_thin(self):
        """边界：两层合计恰=THIN_STOCK → 不缺货（n < 阈值才算缺）。"""
        self._mk("user", "neutral", 4)
        self._mk("cache", "neutral", 1)
        with patch.object(express, "sticker_root", return_value=self.tmp):
            self.assertNotIn("neutral", express.thin_stock_moods())

    def test_thin_stock_base_tier_counts_into_pool(self):
        """base 轨计入库存（锚实际行为：实现按 STICKER_TIERS 全三层合计，
        与函数 docstring『user+cache 两层』表述不一致——已上报 lead 裁定；
        实现与 pick_sticker 发送池同口径（全三层），功能自洽，且生产
        stickers/ 只有 user/ 层，无实际影响）。base 9 张计入 → 9+1+1=11
        ≥5 不缺货（若 base 不计则 2<5 应缺货）。"""
        self._mk("base", "neutral", 9)
        self._mk("user", "neutral", 1)
        self._mk("cache", "neutral", 1)
        with patch.object(express, "sticker_root", return_value=self.tmp):
            self.assertNotIn("neutral", express.thin_stock_moods())

    def test_thin_stock_counts_images_only(self):
        """图库口径：非图片扩展不计库存（4 图+1 杂物=仍缺货）。"""
        self._mk("cache", "neutral", 4)
        with open(os.path.join(self.tmp, "cache", "neutral", "note.txt"),
                  "wb") as f:
            f.write(b"x")
        with patch.object(express, "sticker_root", return_value=self.tmp):
            self.assertIn("neutral", express.thin_stock_moods())

    # ---------- replenish_thin_stock：全链 ----------

    def test_replenish_qa_pass_stashes_right_mood(self):
        """qa 过（≥7）：种子词搜图→stash 进 cache/<mood>（tier=cache），
        返回补货 mood；只囤货绝不发送（send_cq 零触）。"""
        self._mk("cache", "neutral", 1)
        with patch.object(express, "sticker_root", return_value=self.tmp), \
             patch.object(express, "random", self._fake_random()), \
             patch.object(express, "search_sticker",
                          return_value="https://gtimg.com/repl.jpg") as se, \
             patch.object(express, "_download_temp", return_value="t.img"), \
             patch.object(express, "qa_score", return_value=(8, "可爱清晰")), \
             patch.object(express, "stash_sticker") as st, \
             patch.object(express, "send_cq") as cq:
            mood = express.replenish_thin_stock()
        self.assertEqual(mood, "neutral")
        self.assertIn(se.call_args[0][0],
                      express.MOOD_SEED_KEYWORDS["neutral"])   # 种子词搜图
        st.assert_called_once_with("https://gtimg.com/repl.jpg", "neutral",
                                   tier="cache")
        cq.assert_not_called()

    def test_replenish_qa_fail_no_stash(self):
        """qa 不过（<7）：不沉淀不发送，返回 None（宁缺毋滥）。"""
        self._mk("cache", "miss", 4)
        with patch.object(express, "sticker_root", return_value=self.tmp), \
             patch.object(express, "random", self._fake_random()), \
             patch.object(express, "search_sticker",
                          return_value="https://gtimg.com/bad.jpg"), \
             patch.object(express, "_download_temp", return_value="t.img"), \
             patch.object(express, "qa_score", return_value=(3, "古早包浆")), \
             patch.object(express, "stash_sticker") as st, \
             patch.object(express, "send_cq") as cq:
            self.assertIsNone(express.replenish_thin_stock())
        st.assert_not_called()
        cq.assert_not_called()

    def test_replenish_search_down_returns_none(self):
        """双源挂（search_sticker=None）：放弃返回 None，不下载不沉淀。"""
        self._mk("cache", "neutral", 1)
        with patch.object(express, "sticker_root", return_value=self.tmp), \
             patch.object(express, "random", self._fake_random()), \
             patch.object(express, "search_sticker", return_value=None), \
             patch.object(express, "_download_temp") as dl, \
             patch.object(express, "stash_sticker") as st:
            self.assertIsNone(express.replenish_thin_stock())
        dl.assert_not_called()
        st.assert_not_called()

    def test_replenish_download_fail_returns_none(self):
        """临时件下载挂（None）：不打质检不沉淀，返回 None。"""
        self._mk("cache", "neutral", 1)
        with patch.object(express, "sticker_root", return_value=self.tmp), \
             patch.object(express, "random", self._fake_random()), \
             patch.object(express, "search_sticker",
                          return_value="https://gtimg.com/x.jpg"), \
             patch.object(express, "_download_temp", return_value=None), \
             patch.object(express, "qa_score") as qa, \
             patch.object(express, "stash_sticker") as st:
            self.assertIsNone(express.replenish_thin_stock())
        qa.assert_not_called()
        st.assert_not_called()

    def test_replenish_full_stock_no_action(self):
        """三 mood 全满仓（各=THIN_STOCK）：零搜图零下载零沉淀，返回 None。"""
        for m in express.MOOD_SEED_KEYWORDS:
            self._mk("cache", m, express.THIN_STOCK)
        with patch.object(express, "sticker_root", return_value=self.tmp), \
             patch.object(express, "search_sticker") as se, \
             patch.object(express, "_download_temp") as dl, \
             patch.object(express, "stash_sticker") as st:
            self.assertIsNone(express.replenish_thin_stock())
        se.assert_not_called()
        dl.assert_not_called()
        st.assert_not_called()

    def test_replenish_tmp_cleaned_up(self):
        """质检临时件发完即焚：qa 过/不过两路 finally 均不残留。"""
        self._mk("cache", "neutral", 1)
        probe = os.path.join(self.tmp, "qa_probe.img")
        with open(probe, "wb") as f:
            f.write(b"x")
        with patch.object(express, "sticker_root", return_value=self.tmp), \
             patch.object(express, "random", self._fake_random()), \
             patch.object(express, "search_sticker",
                          return_value="https://gtimg.com/x.jpg"), \
             patch.object(express, "_download_temp", return_value=probe), \
             patch.object(express, "qa_score", return_value=(8, "ok")), \
             patch.object(express, "stash_sticker"):
            express.replenish_thin_stock()
        self.assertFalse(os.path.exists(probe))          # 过检路焚件
        with open(probe, "wb") as f:
            f.write(b"x")
        with patch.object(express, "sticker_root", return_value=self.tmp), \
             patch.object(express, "random", self._fake_random()), \
             patch.object(express, "search_sticker",
                          return_value="https://gtimg.com/x.jpg"), \
             patch.object(express, "_download_temp", return_value=probe), \
             patch.object(express, "qa_score", return_value=(3, "bad")), \
             patch.object(express, "stash_sticker"):
            express.replenish_thin_stock()
        self.assertFalse(os.path.exists(probe))          # 不过检路也焚件


if __name__ == "__main__":
    unittest.main()


class BreakerPersistenceTests(unittest.TestCase):
    """2026-11-04 P0 复活事故修复锚：熔断账本落盘+跨进程共享。"""

    def test_breaker_persists_to_db(self):
        """放行记账必须落盘（旧内存账本=多进程各持一本，30min 冷却被
        进程分裂击穿——11:37/11:48 连发实锤）。"""
        import os, sys, importlib
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), 'agent_state', 'plugins', 'qq_lifemate'))
        import express
        express._reset_breaker_for_tests()
        # 用临时库路径替换（测试不触生产 memory.db）
        import tempfile, sqlite3
        tmpdb = os.path.join(tempfile.mkdtemp(), 'memory.db')
        express._breaker_db_path = lambda: tmpdb
        ok = express._send_circuit_breaker("[CQ:test] 落盘记账验证", proactive=True)
        self.assertTrue(ok)
        c = sqlite3.connect(tmpdb)
        ts = c.execute("SELECT v FROM meta WHERE k='cq_last_ts'").fetchone()
        fps = c.execute("SELECT COUNT(*) FROM meta WHERE k LIKE 'cq_fp_%'").fetchone()[0]
        c.close()
        self.assertIsNotNone(ts, "冷却时间戳必须落盘")
        self.assertGreater(fps, 0, "指纹必须落盘")

    def test_breaker_cross_process_cooldown(self):
        """跨进程冷却：新进程（模拟重启/僵尸）必须读到旧进程的账——
        30 分钟内第二条主动推送必须被拦。"""
        import os, sys, time
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), 'agent_state', 'plugins', 'qq_lifemate'))
        import express, tempfile, sqlite3
        tmpdb = os.path.join(tempfile.mkdtemp(), 'memory.db')
        express._breaker_db_path = lambda: tmpdb
        express._reset_breaker_for_tests()
        ok1 = express._send_circuit_breaker("[CQ:test,record] 首发A", proactive=True)
        self.assertTrue(ok1)
        # 模拟另一进程：清空内存态，只留落盘账
        express._LAST_SEND_TS = 0.0
        express._SEND_FINGERPRINTS.clear()
        ok2 = express._send_circuit_breaker("[CQ:test,record] 次发B", proactive=True)
        self.assertFalse(ok2, "30 分钟冷却必须跨进程生效（读落盘账）")

    def test_tts_quality_gate(self):
        """TTS 质量门：3 字节空壳 WAV 必须被拒（1 秒念 14 字事故根因）。"""
        import os, sys, tempfile
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), 'agent_state', 'plugins', 'qq_lifemate'))
        import express
        # 3 字节空文件
        tmp = os.path.join(tempfile.mkdtemp(), 'fake.wav')
        open(tmp, 'wb').write(b'RI!')
        self.assertFalse(express._audio_ok(tmp), "3 字节空壳必须被质量门拒收")
        # 正常 WAV（1.5 秒静音，16kHz 16bit 单声道=48000 字节）
        import wave, struct
        good = os.path.join(tempfile.mkdtemp(), 'good.wav')
        with wave.open(good, 'wb') as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(16000)
            wf.writeframes(b'\x00\x00' * 24000)   # 1.5s
        self.assertTrue(express._audio_ok(good), "正常 1.5s WAV 必须放行")

    def test_waker_leadership_single_instance(self):
        """领袖选举：第二个实例必须拿不到锁（让位）。"""
        import os, sys, tempfile
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), 'agent_state', 'plugins', 'qq_lifemate'))
        import waker
        # 用临时锁路径
        tmplock = os.path.join(tempfile.mkdtemp(), 'waker.lock')
        orig = waker._acquire_waker_leadership
        # 直接测试锁语义：同一文件两把 NBLCK
        import msvcrt
        f1 = open(tmplock, 'a+')
        msvcrt.locking(f1.fileno(), msvcrt.LK_NBLCK, 1)
        f2 = open(tmplock, 'a+')
        try:
            msvcrt.locking(f2.fileno(), msvcrt.LK_NBLCK, 1)
            second = True
        except OSError:
            second = False
        f1.close(); f2.close()
        self.assertFalse(second, "同文件第二把非阻塞锁必须失败（单实例语义）")
