# -*- coding: utf-8 -*-
"""批58 一句话自动派发·规则层测试（mesh_intent）。

覆盖：传感器一族/相对时间提醒/绝对时间提醒/推送/未接住诚实回执/
循环任务不接/空指令。时间解析用注入 now 的纯函数边界测试。"""

import time
import unittest

from agent_state.mesh_intent import (
    parse_intent,
    _parse_relative_seconds,
    _parse_absolute_epoch,
    _strip_remind_prefix,
)


class SensorRulesTests(unittest.TestCase):
    def test_temp_keywords(self):
        for text in ("看下屋里温度", "香橙派几度了", "热不热", "体温多少"):
            tasks, reply = parse_intent(text)
            self.assertEqual(len(tasks), 1, text)
            self.assertEqual(tasks[0]["cap"], "sensor.poll", text)
            self.assertIn("体温", reply, text)

    def test_load_and_mem_share_one_poll(self):
        for text in ("负载怎么样", "卡不卡", "内存还剩多少", "状态怎么样"):
            tasks, _ = parse_intent(text)
            self.assertEqual(tasks[0]["cap"], "sensor.poll", text)
            self.assertEqual(tasks[0]["payload"], {})

    def test_sensor_poll_payload_empty(self):
        tasks, _ = parse_intent("温度")
        self.assertEqual(tasks[0]["payload"], {})


class RelativeReminderTests(unittest.TestCase):
    def test_minutes(self):
        tasks, reply = parse_intent("30分钟后提醒我喝水")
        self.assertEqual(tasks[0]["cap"], "timer.cron")
        cron_ts = tasks[0]["payload"]["cron_ts"]
        self.assertAlmostEqual(cron_ts - time.time(), 1800, delta=5)
        self.assertIn("喝水", tasks[0]["payload"]["text"])
        self.assertIn("30 分钟", reply)
        self.assertIn("喝水", reply)

    def test_hours_and_half(self):
        self.assertEqual(_parse_relative_seconds("2个半小时后"), 9000)
        self.assertEqual(_parse_relative_seconds("1小时后"), 3600)
        self.assertEqual(_parse_relative_seconds("90秒钟后"), 90)

    def test_no_time_no_dispatch(self):
        tasks, reply = parse_intent("提醒我喝水")
        self.assertEqual(tasks, [])
        self.assertIn("没看懂时间", reply)

    def test_strip_prefix(self):
        self.assertEqual(_strip_remind_prefix("提醒我，三点开会"), "三点开会")


class AbsoluteReminderTests(unittest.TestCase):
    def test_evening_adds_12h(self):
        now = time.mktime((2026, 11, 8, 9, 0, 0, 0, 0, -1))
        epoch = _parse_absolute_epoch("下午3点提醒我开会", now=now)
        lt = time.localtime(epoch)
        self.assertEqual((lt.tm_hour, lt.tm_min), (15, 0))
        self.assertEqual(lt.tm_mday, 8)

    def test_past_time_rolls_to_tomorrow(self):
        now = time.mktime((2026, 11, 8, 18, 0, 0, 0, 0, -1))
        epoch = _parse_absolute_epoch("今天下午3点提醒我", now=now)
        lt = time.localtime(epoch)
        self.assertEqual(lt.tm_mday, 9)
        self.assertEqual(lt.tm_hour, 15)

    def test_tomorrow(self):
        now = time.mktime((2026, 11, 8, 20, 0, 0, 0, 0, -1))
        epoch = _parse_absolute_epoch("明天8点半提醒我", now=now)
        lt = time.localtime(epoch)
        self.assertEqual((lt.tm_mday, lt.tm_hour, lt.tm_min), (9, 8, 30))

    def test_task_carries_text(self):
        tasks, _ = parse_intent("明天8点提醒我开会")
        self.assertIn("开会", tasks[0]["payload"]["text"])


class NotifyTests(unittest.TestCase):
    def test_push(self):
        tasks, reply = parse_intent("推送：晚饭好了")
        self.assertEqual(tasks[0]["cap"], "notify.push")
        self.assertIn("晚饭好了", tasks[0]["payload"]["text"])
        self.assertIn("晚饭好了", reply)


class HonestUnlearnedTests(unittest.TestCase):
    def test_unknown_sentence(self):
        tasks, reply = parse_intent("帮我写个周报")
        self.assertEqual(tasks, [])
        self.assertIn("还没学会", reply)
        self.assertIn("不装懂", reply)

    def test_recurring_not_supported(self):
        tasks, reply = parse_intent("每天8点提醒我喝水")
        self.assertEqual(tasks, [])
        self.assertIn("循环", reply)

    def test_empty(self):
        tasks, reply = parse_intent("")
        self.assertEqual(tasks, [])
        self.assertTrue(reply)


if __name__ == "__main__":
    unittest.main()


class TimerDeadlineTests(unittest.TestCase):
    """批61：timer.cron deadline 必须覆盖等待时长（防 5 分钟默认判死重派）。"""

    def test_relative_reminder_deadline_covers_wait(self):
        tasks, _ = parse_intent("10分钟后提醒我喝水")
        self.assertEqual(len(tasks), 1)
        t = tasks[0]
        self.assertEqual(t["cap"], "timer.cron")
        wait = t["payload"]["cron_ts"] - time.time()
        self.assertGreaterEqual(t["deadline"], wait + 60)

    def test_absolute_reminder_deadline_covers_wait(self):
        tasks, _ = parse_intent("明天8点提醒我开会")
        self.assertEqual(len(tasks), 1)
        t = tasks[0]
        wait = t["payload"]["cron_ts"] - time.time()
        self.assertGreaterEqual(t["deadline"], wait + 60)

    def test_sensor_task_has_no_deadline_override(self):
        tasks, _ = parse_intent("看下香橙派温度")
        self.assertNotIn("deadline", tasks[0])
