#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B站分享、听歌打卡与网易云响应格式兼容的单元测试。"""

import io
import json
import unittest
from unittest import mock

from checkin import bilibili, netease


class BilibiliShareTest(unittest.TestCase):
    def _account(self):
        account = bilibili.BiliAccount.__new__(bilibili.BiliAccount)
        account.index = 1
        account.jct = "jct"
        account.dry_run = False
        account.notes = []
        account.recommendations = lambda: [{"id": 123, "title": "测试视频"}]
        return account

    def test_forbidden_is_skipped_once(self):
        account = self._account()
        calls = []

        def fake_api(method, url, **kwargs):
            calls.append((method, url, kwargs))
            return {"code": -403, "message": "账号异常"}

        account.api = fake_api
        with mock.patch.object(bilibili, "SHARE_ENABLED", True):
            account.share_video()

        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2].get("retry"), 0)
        self.assertIn("分享视频：风控拒绝，已跳过（+0 经验）", account.notes)

    def test_disabled_does_not_call_api(self):
        account = self._account()
        calls = []
        account.api = lambda *a, **k: calls.append(a) or {"code": 0}
        with mock.patch.object(bilibili, "SHARE_ENABLED", False):
            account.share_video()
        self.assertEqual(calls, [])

    def test_success_note(self):
        account = self._account()
        account.api = lambda *a, **k: {"code": 0}
        with mock.patch.object(bilibili, "SHARE_ENABLED", True):
            account.share_video()
        self.assertIn("分享视频：成功（+5 经验）", account.notes)


class _FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            error = RuntimeError("HTTP %s" % self.status_code)
            error.response = self
            raise error
        return None

    def json(self):
        return self._payload


class _FakeSession:
    def __init__(self, payload):
        self._payload = payload

    def request(self, *args, **kwargs):
        return _FakeResponse(self._payload)


class _SequenceSession:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = 0

    def request(self, *args, **kwargs):
        self.calls += 1
        return self._responses.pop(0)


class NeteaseCallTest(unittest.TestCase):
    def _account(self, payload):
        account = netease.NeteaseAccount.__new__(netease.NeteaseAccount)
        account.base = "http://127.0.0.1:3000"
        account.cookie = "MUSIC_U=x"
        account.index = 1
        account.ok = 0
        account.failed = 0
        account.session = _FakeSession(payload)
        return account

    def test_non_dict_success_payload(self):
        account = self._account(True)
        payload = account.call("POST", "/yunbei/task/finish/v1", json={"yunbeiAmount": 150})
        self.assertIs(payload, True)
        self.assertEqual((account.ok, account.failed), (1, 0))

    def test_soft_failure_does_not_count(self):
        account = self._account({"code": 400, "message": "单日完成任务数已达上限"})
        account.call("POST", "/yunbei/task/finish/v1", soft=True)
        self.assertEqual((account.ok, account.failed), (0, 0))


class NeteaseRetryTest(unittest.TestCase):
    def _account(self, responses):
        account = netease.NeteaseAccount.__new__(netease.NeteaseAccount)
        account.base = "http://127.0.0.1:3000"
        account.cookie = "MUSIC_U=x"
        account.index = 1
        account.ok = 0
        account.failed = 0
        account.session = _SequenceSession(responses)
        return account

    def test_retries_once_on_502(self):
        account = self._account(
            [
                _FakeResponse({"msg": "bad gateway"}, 502),
                _FakeResponse({"code": 200}),
            ]
        )
        with mock.patch.object(netease.time, "sleep"):
            payload = account.call("POST", "/x")
        self.assertEqual(payload, {"code": 200})
        self.assertEqual(account.session.calls, 2)
        self.assertEqual(account.failed, 0)

    def test_gives_up_after_retry(self):
        account = self._account(
            [
                _FakeResponse({"msg": "bad gateway"}, 502),
                _FakeResponse({"msg": "bad gateway"}, 502),
            ]
        )
        with mock.patch.object(netease.time, "sleep"):
            payload = account.call("POST", "/x")
        self.assertEqual(payload, {})
        self.assertEqual(account.session.calls, 2)
        self.assertEqual(account.failed, 1)


class NeteaseScrobbleTest(unittest.TestCase):
    def _account(self):
        account = netease.NeteaseAccount.__new__(netease.NeteaseAccount)
        account.index = 1
        account.notes = []
        account.failed = 0
        account.playlist_id = "100"
        return account

    def test_retries_once_and_counts_success(self):
        account = self._account()
        track = {"id": 1, "name": "song", "dt": 60000}
        responses = iter(
            [
                {"playlist": {"tracks": [track]}},
                {},
                {"code": 200},
            ]
        )
        calls = []

        def fake_call(method, path, **kwargs):
            calls.append((path, kwargs.get("params")))
            return next(responses)

        account.call = fake_call
        with mock.patch.object(netease.time, "sleep"):
            account.scrobble()

        self.assertIn("听歌打卡：1/1 首", account.notes)
        self.assertEqual(account.failed, 0)
        params = calls[1][1]
        self.assertEqual(params.get("name"), "song")
        self.assertEqual(params.get("total"), 60)

    def test_failure_is_aggregated_into_one_note(self):
        account = self._account()

        def fake_call(method, path, **kwargs):
            if path == "/playlist/detail":
                return {"playlist": {"tracks": [{"id": 1}, {"id": 2}]}}
            return {}

        account.call = fake_call
        with mock.patch.object(netease.time, "sleep"):
            account.scrobble()

        self.assertIn("听歌打卡：2 首上报失败", account.notes)
        self.assertEqual(account.failed, 1)

    def test_falls_back_to_legacy_when_v1_fails(self):
        account = self._account()
        calls = []

        def fake_call(method, path, **kwargs):
            calls.append(path)
            if path == "/playlist/detail":
                return {"playlist": {"tracks": [{"id": 1}]}}
            if path == "/scrobble/v1":
                return {}
            return {"code": 200, "details": {"startplay": {"code": 200}, "play": {"code": 200}}}

        account.call = fake_call
        with mock.patch.object(netease.time, "sleep"):
            account.scrobble()

        self.assertEqual(calls.count("/scrobble/v1"), 2)
        self.assertEqual(calls.count("/scrobble"), 1)
        self.assertIn("听歌打卡：1/1 首", account.notes)
        self.assertEqual(account.failed, 0)

    def test_stops_v1_after_three_consecutive_failures(self):
        account = self._account()
        calls = []
        tracks = [{"id": i} for i in range(1, 6)]

        def fake_call(method, path, **kwargs):
            calls.append(path)
            if path == "/playlist/detail":
                return {"playlist": {"tracks": tracks}}
            if path == "/scrobble/v1":
                return {}
            return {"code": 200, "details": {"startplay": {"code": 200}, "play": {"code": 200}}}

        account.call = fake_call
        with mock.patch.object(netease.time, "sleep"):
            account.scrobble()

        # 前 3 首各试 2 次后熔断，剩下 2 首直接走旧接口
        self.assertEqual(calls.count("/scrobble/v1"), 6)
        self.assertEqual(calls.count("/scrobble"), 5)
        self.assertIn("听歌打卡：5/5 首", account.notes)


class NeteaseFreeListenTest(unittest.TestCase):
    def _account(self):
        account = netease.NeteaseAccount.__new__(netease.NeteaseAccount)
        account.index = 1
        account.notes = []
        account.failed = 0
        account.uid = 123
        return account

    def test_skips_when_daily_upper_limit(self):
        account = self._account()
        calls = []

        def fake_call(method, path, **kwargs):
            calls.append(path)
            return {"code": 200, "data": {"rightsUpperLimit": True}}

        account.call = fake_call
        account.free_listen()

        self.assertEqual(calls, ["/ad/listening/rights"])
        self.assertIn("免费听：今日已达上限", account.notes)

    def test_stops_when_no_ad(self):
        account = self._account()
        calls = []

        def fake_call(method, path, **kwargs):
            calls.append(path)
            if path == "/ad/listening/rights":
                return {"code": 200, "data": {"rightsUpperLimit": False}}
            return {"code": 200, "ads": {}}

        account.call = fake_call
        account.free_listen()

        self.assertNotIn("/ad/listening/rights/gain", calls)
        self.assertIn("免费听：未领到（没有可用广告）", account.notes)

    def test_counts_actual_duration_and_stops_on_rejection(self):
        account = self._account()
        calls = []
        gain_bodies = []
        ads_left = {"n": 2}

        def fake_call(method, path, **kwargs):
            calls.append(path)
            if path == "/ad/listening/rights":
                return {"code": 200, "data": {"rightsUpperLimit": False}}
            if path == "/ad/get":
                if ads_left["n"] <= 0:
                    return {"code": 200, "ads": {}}
                ads_left["n"] -= 1
                return {
                    "code": 200,
                    "ads": {
                        "400002_0": {
                            "extJson": json.dumps({"contextInfo": {"req_id": "r1"}}),
                            "generalRightsInfo": json.dumps(
                                {"rightsGainMethod": 4, "clickStayTime": 6, "rightsGainDuration": 1800000}
                            ),
                            "creativeType": 36,
                        }
                    },
                    "extra": {"reqId": "r1"},
                }
            if path == "/ad/listening/rights/gain":
                gain_bodies.append(kwargs.get("json"))
                if len(gain_bodies) == 1:
                    return {
                        "code": 200,
                        "data": {
                            "code": 200,
                            "message": "处理成功",
                            "data": {"gainFlag": True, "gainRightsDuration": 1800000},
                        },
                    }
                return {
                    "code": 200,
                    "data": {
                        "code": 200,
                        "message": "权益下发失败，请联系客服处理",
                        "data": {"gainFlag": False},
                    },
                }
            return {}

        account.call = fake_call
        with mock.patch.object(netease.time, "sleep"):
            account.free_listen()

        self.assertEqual(calls.count("/ad/listening/rights/gain"), 2)
        self.assertEqual(gain_bodies[0]["reqUid"], "r1")
        self.assertEqual(gain_bodies[0]["rightsGainMethod"], 4)
        self.assertEqual(gain_bodies[0]["uid"], 123)
        self.assertLess(gain_bodies[0]["exposureTime"], gain_bodies[0]["clickTime"])
        self.assertIn("免费听：成功 1 次 +30 分钟", account.notes)
        self.assertIn("免费听：1 次被服务端拒绝", account.notes)
        self.assertEqual(account.failed, 1)


class NeteaseYunbeiTaskTest(unittest.TestCase):
    def _account(self):
        account = netease.NeteaseAccount.__new__(netease.NeteaseAccount)
        account.index = 1
        account.notes = []
        account.failed = 0
        return account

    def test_claims_completed_matching_task(self):
        account = self._account()
        calls = []

        def fake_call(method, path, **kwargs):
            calls.append((path, kwargs.get("json")))
            if path == "/yunbei/tasks":
                return {
                    "code": 200,
                    "data": [
                        {
                            "taskName": "听音乐30分钟",
                            "taskPoint": 25,
                            "userTaskId": 111,
                            "period": 1,
                            "completed": True,
                        },
                        {
                            "taskName": "发布图文笔记",
                            "taskPoint": 300,
                            "userTaskId": 0,
                            "completed": False,
                        },
                    ],
                }
            if path == "/yunbei/task/finish":
                return {"code": 200, "data": True}
            return {}

        account.call = fake_call
        with mock.patch.object(netease.time, "sleep"):
            account.yunbei_tasks()

        finish = [c for c in calls if c[0] == "/yunbei/task/finish"]
        self.assertEqual(len(finish), 1)
        self.assertEqual(finish[0][1]["userTaskId"], 111)
        self.assertEqual(finish[0][1]["depositCode"], 0)
        self.assertIn("云贝任务：领取 1 个 +25 云贝", account.notes)

    def test_keyword_mismatch_does_not_claim(self):
        account = self._account()
        calls = []

        def fake_call(method, path, **kwargs):
            calls.append(path)
            return {
                "code": 200,
                "data": [
                    {"taskName": "发布图文笔记", "taskPoint": 300, "userTaskId": 222, "completed": True}
                ],
            }

        account.call = fake_call
        with mock.patch.object(netease, "YUNBEI_TASK_KEYWORD", "听"):
            account.yunbei_tasks()

        self.assertNotIn("/yunbei/task/finish", calls)
        self.assertIn("云贝任务：已完成 1 个，关键词未匹配", account.notes)


class NeteaseIndieTest(unittest.TestCase):
    def _account(self):
        account = netease.NeteaseAccount.__new__(netease.NeteaseAccount)
        account.index = 1
        account.notes = []
        account.failed = 0
        account.cookie = "MUSIC_U=u; __csrf=c"
        return account

    def test_disabled_does_nothing(self):
        account = self._account()
        calls = []
        account.call = lambda *a, **k: calls.append(a) or {}
        with mock.patch.object(netease, "INDIE_LISTEN_ENABLED", False):
            account.indie_listen()
        self.assertEqual(calls, [])

    def test_runs_configured_times(self):
        account = self._account()
        calls = []

        def fake_call(method, path, **kwargs):
            calls.append(path)
            if path.endswith("/recommend/song"):
                return {"data": [{"songId": 1}, {"songId": 2}, {"songId": 3}]}
            if path.endswith("/song/detail"):
                return {"songs": [{"al": {"id": 99}}]}
            return True

        account.call = fake_call
        listened = []
        account._eapi_listen = lambda sid, aid: listened.append((sid, aid)) or True
        with mock.patch.object(netease, "INDIE_LISTEN_ENABLED", True), \
             mock.patch.object(netease, "INDIE_LISTEN_TIMES", 2), \
             mock.patch.object(netease, "INDIE_LISTEN_INTERVAL", 0), \
             mock.patch.object(netease.time, "sleep"):
            account.indie_listen()

        self.assertEqual(len(listened), 2)
        self.assertIn("小众听歌：推荐 3 首，完成 2/2 次（+300 云贝）", account.notes)

    def test_completes_all_when_list_shorter_than_target(self):
        """服务端下发的歌单不足每日次数时，做完整份歌单即止，并在备注里写明推荐数。"""
        account = self._account()
        listened = []

        def fake_call(method, path, **kwargs):
            if path.endswith("/recommend/song"):
                return {"data": [{"songId": 11}, {"songId": 12}]}
            if path.endswith("/song/detail"):
                return {"songs": [{"al": {"id": 7}}]}
            return True

        account.call = fake_call
        account._eapi_listen = lambda sid, aid: listened.append(sid) or True
        with mock.patch.object(netease, "INDIE_LISTEN_ENABLED", True), \
             mock.patch.object(netease, "INDIE_LISTEN_TIMES", 10), \
             mock.patch.object(netease, "INDIE_LISTEN_INTERVAL", 0), \
             mock.patch.object(netease.time, "sleep"):
            account.indie_listen()

        self.assertEqual(len(listened), 2)
        self.assertIn("小众听歌：推荐 2 首，完成 2/2 次（+300 云贝）", account.notes)

    def test_stops_on_daily_limit(self):
        account = self._account()

        def fake_call(method, path, **kwargs):
            if path.endswith("/recommend/song"):
                return {"data": [{"songId": 1}]}
            if path.endswith("/song/detail"):
                return {"songs": [{"al": {"id": 99}}]}
            return {"code": 400}

        account.call = fake_call
        account._eapi_listen = lambda *a: self.fail("达到上限后不应再上报")
        with mock.patch.object(netease, "INDIE_LISTEN_ENABLED", True), \
             mock.patch.object(netease, "INDIE_LISTEN_TIMES", 1), \
             mock.patch.object(netease.time, "sleep"):
            account.indie_listen()

        self.assertIn("小众听歌：今日已达上限（推荐 1 首）", account.notes)


class EapiEncryptTest(unittest.TestCase):
    def test_encrypt_shape(self):
        out = netease._eapi_encrypt("/api/vipmall/interest/trialsong/listen", {"a": 1})
        self.assertIsInstance(out, str)
        self.assertEqual(len(out) % 32, 0)
        self.assertNotEqual(out, netease._eapi_encrypt("/api/x", {"a": 1}))


class _BoomSession:
    def request(self, *args, **kwargs):
        raise RuntimeError(
            "502 for url: http://127.0.0.1:3000/scrobble/v1?cookie=MUSIC_U%3Dsecret-value"
        )


class NeteaseLogSafetyTest(unittest.TestCase):
    def test_error_log_does_not_leak_cookie(self):
        account = netease.NeteaseAccount.__new__(netease.NeteaseAccount)
        account.base = "http://127.0.0.1:3000"
        account.cookie = "MUSIC_U=secret-value; __csrf=csrf-value"
        account.index = 1
        account.ok = 0
        account.failed = 0
        account.session = _BoomSession()

        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            payload = account.call("GET", "/scrobble/v1", query_cookie=True)

        self.assertEqual(payload, {})
        output = buf.getvalue()
        self.assertNotIn("MUSIC_U", output)
        self.assertNotIn("secret-value", output)
        self.assertNotIn("csrf-value", output)


if __name__ == "__main__":
    unittest.main()
