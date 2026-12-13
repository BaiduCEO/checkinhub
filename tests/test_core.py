#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""核心纯函数单测：签名、环境解析、WBI。"""

import hashlib
import os
import sys
import time
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from checkin import bilibili, tieba  # noqa: E402
from checkin.common import Result, split_accounts  # noqa: E402
from checkin.push import BEIJING, build_summary  # noqa: E402
from checkin.workbuddy.auth import parse_env_tokens  # noqa: E402
from checkin.workbuddy.tasks import _as_int, _credit_delta  # noqa: E402


class TiebaSignatureTest(unittest.TestCase):
    def test_known_vector(self):
        self.assertEqual(tieba.signature({"a": "1", "b": "2"}), "42961B9881C2D7CB297E9498F9767789")

    def test_sorted_by_key(self):
        data = {"BDUSS": "x", "_client_type": "2"}
        expected = hashlib.md5(("BDUSS=x_client_type=2" + tieba.SIGN_KEY).encode("utf-8")).hexdigest().upper()
        self.assertEqual(tieba.signature(data), expected)

    def test_unicode_keyword(self):
        # 中文吧名按原始 UTF-8 参与签名
        signature = tieba.signature({"kw": "原神"})
        self.assertEqual(len(signature), 32)
        self.assertTrue(signature.isupper())


class EnvParseTest(unittest.TestCase):
    def test_workbuddy_phone_at_rt(self):
        rows = parse_env_tokens("13800000000:AT123:RT456\n13900000000:AT2")
        self.assertEqual(rows[0], ("13800000000", "AT123", "RT456"))
        self.assertEqual(rows[1], ("13900000000", "", "AT2"))

    def test_workbuddy_token_only(self):
        rows = parse_env_tokens("eyJhbGciOiJIUzI1NiJ9.payload.signature")
        self.assertEqual(rows[0][0], "")
        self.assertTrue(rows[0][1].startswith("eyJ"))

    def test_accounts_pipe(self):
        rows = split_accounts("a=b; c=d|123\n\n e=f|", 2)
        self.assertEqual(rows[0], ["a=b; c=d", "123"])
        self.assertEqual(rows[1], ["e=f", ""])

    def test_bilibili_account_formats(self):
        self.assertEqual(bilibili.parse_accounts("sess|jct"), [("sess", "jct")])
        self.assertEqual(bilibili.parse_accounts("SESSDATA=sess|bili_jct=jct"), [("sess", "jct")])
        self.assertEqual(
            bilibili.parse_accounts("buvid3=x; SESSDATA=sess; bili_jct=jct; DedeUserID=1"),
            [("sess", "jct")],
        )
        self.assertEqual(bilibili.parse_accounts("sess\nsess2|jct2"), [("sess2", "jct2")])


class SummaryTest(unittest.TestCase):
    def test_sections_and_warnings(self):
        results = [
            Result(
                "workbuddy",
                ran=True,
                ok=1,
                details=["账号1：任务完成 12/14，等级 5", "账号1：当前积分 1280，连签 7 天"],
            ),
            Result("tieba", ran=True, ok=15, details=["账号1：签到 12 个，今日已签 3 个"]),
            Result(
                "bilibili",
                ran=True,
                failed=1,
                details=["账号2：投币 5 枚，+50 经验"],
                warnings=["账号1：SESSDATA 或 bili_jct 已失效，请重新登录后更新 Secret"],
            ),
            Result("netease", skipped=True),
        ]
        title, body = build_summary(results, datetime(2026, 12, 2, 12, 30, tzinfo=BEIJING))
        self.assertLessEqual(len(title), 32)
        self.assertTrue(title.endswith("需处理"))
        self.assertIn("2026-12-02 12:30", body)

        # 需要处理必须排在所有平台前面
        self.assertLess(body.index("### 需要处理"), body.index("### WorkBuddy"))

        for heading in ("### WorkBuddy", "### 百度贴吧", "### B站", "### 网易云音乐"):
            self.assertIn(heading, body)
        self.assertIn("1. B站 账号1：SESSDATA 或 bili_jct 已失效", body)
        self.assertIn("账号2：投币 5 枚，+50 经验", body)
        self.assertIn("未配置，已跳过", body)

        # 不再出现笼统的成功/失败计数
        self.assertNotIn("成功 1，失败 0", body)
        for emoji in ("✅", "⚠️", "❌", "🎉"):
            self.assertNotIn(emoji, body)


class CreditFormatTest(unittest.TestCase):
    def test_round_to_integer(self):
        self.assertEqual(_as_int("859.52000188"), "860")
        self.assertEqual(_as_int("1500"), "1500")
        self.assertEqual(_as_int(0), "0")
        # 缺失或无法解析时显示"未知"，不能伪装成 0
        self.assertEqual(_as_int("?"), "未知")
        self.assertEqual(_as_int(None), "未知")
        self.assertEqual(_as_int(True), "未知")

    def test_credit_delta(self):
        self.assertEqual(_credit_delta("100", "860"), 760)
        self.assertEqual(_credit_delta("100", "50"), -50)
        self.assertEqual(_credit_delta("860", "860"), 0)
        # 任一值未知时不做猜测
        self.assertIsNone(_credit_delta("未知", "860"))
        self.assertIsNone(_credit_delta("860", None))
        self.assertIsNone(_credit_delta("?", "?"))


class WbiTest(unittest.TestCase):
    def test_signature_shape(self):
        original = time.time
        time.time = lambda: 1700000000
        try:
            query = bilibili.wbi_query(
                {"anchor_id": 1, "csrf": "jct", "web_location": 444.8},
                "7cd084941338484aae1ad9425b84077c",
                "4932caff0ff746eab6f01bf08b70ac45",
            )
        finally:
            time.time = original
        self.assertTrue(query.endswith("&w_rid=" + query.rsplit("w_rid=", 1)[1]))
        self.assertIn("wts=1700000000", query)
        self.assertIn("anchor_id=1", query)
        self.assertIn("web_location=444.8", query)
        w_rid = query.rsplit("w_rid=", 1)[1]
        self.assertEqual(len(w_rid), 32)


if __name__ == "__main__":
    unittest.main()
