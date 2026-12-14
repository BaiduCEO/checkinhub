#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B站分享、听歌打卡与网易云响应格式兼容的单元测试。"""

import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from checkin import bilibili, netease, push


class BilibiliShareTest(unittest.TestCase):
    def _account(self):
        account = bilibili.BiliAccount.__new__(bilibili.BiliAccount)
        account.index = 1
        account.jct = "jct"
        account.dry_run = False
        account.notes = []
        account.recommendations = lambda: [{"id": 123, "title": "测试视频"}]
        return account

    def test_forbidden_retries_next_video(self):
        account = self._account()
        account.recommendations = lambda: [
            {"id": 123, "title": "测试视频"},
            {"id": 456, "title": "测试视频2"},
        ]
        calls = []

        def fake_api(method, url, **kwargs):
            calls.append((method, url, kwargs))
            return {"code": -403, "message": "账号异常"}

        account.api = fake_api
        with mock.patch.object(bilibili, "SHARE_ENABLED", True):
            account.share_video()

        share_calls = [call for call in calls if call[1] == bilibili.SHARE]
        # 首页 1 次 + 两个视频各分享 1 次，均不重试
        self.assertEqual(len(share_calls), 2)
        self.assertTrue(all(call[2].get("retry") == 0 for call in share_calls))
        self.assertIn("分享视频：风控拒绝，已跳过", account.notes)

    def test_duplicate_share_is_noted(self):
        account = self._account()
        account.api = lambda *a, **k: {"code": 71000, "message": "重复分享"}
        with mock.patch.object(bilibili, "SHARE_ENABLED", True):
            account.share_video()
        self.assertIn("分享视频：今日已分享过", account.notes)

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
        self.assertNotIn("免费听：今日已达上限", account.notes)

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
        self.assertNotIn("免费听：未领到（没有可用广告）", account.notes)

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
        # 任务中心接口默认返回空数据，具体用例需要时再覆盖
        account._task_request = lambda *a, **k: {"code": 200}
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


class NightlyStateTest(unittest.TestCase):
    """晚间补跑结果落盘，第二天中午的推送以独立一项展示。"""

    BEIJING = timezone(timedelta(hours=8))

    def test_save_and_read_yesterday_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state", "indie_night.json")
            with mock.patch.object(netease, "NIGHTLY_STATE", path), \
                 mock.patch.object(netease.time, "strftime", return_value="2026-12-13"):
                netease._save_nightly([
                    {"index": 1, "recommended": 4, "done": 4, "target": 4,
                     "amount": 600, "hit_limit": False},
                ])
            with mock.patch.object(push, "ROOT", tmp):
                note = push.nightly_note(datetime(2026, 12, 14, 12, 0, tzinfo=self.BEIJING))
                self.assertIn("昨日小众听歌晚间补跑", note)
                self.assertIn("账号1：昨日小众听歌晚间补跑：完成 4 次（+600 云贝）", note)
                # 当天和过期记录都不展示
                self.assertEqual(
                    push.nightly_note(datetime(2026, 12, 13, 12, 0, tzinfo=self.BEIJING)), "")
                self.assertEqual(
                    push.nightly_note(datetime(2026, 12, 15, 12, 0, tzinfo=self.BEIJING)), "")

    def test_build_summary_includes_nightly_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state", "indie_night.json")
            with mock.patch.object(netease, "NIGHTLY_STATE", path), \
                 mock.patch.object(netease.time, "strftime", return_value="2026-12-13"):
                netease._save_nightly([
                    {"index": 1, "recommended": 2, "done": 2, "target": 2, "amount": 300},
                ])
            result = push.Result(
                "netease", ran=True, ok=1,
                details=["账号1：小众听歌：推荐 2 首，完成 2/2 次（+300 云贝）"],
            )
            with mock.patch.object(push, "ROOT", tmp):
                _, body = push.build_summary(
                    [result], now=datetime(2026, 12, 14, 12, 0, tzinfo=self.BEIJING))
            self.assertIn("账号1：昨日小众听歌晚间补跑：完成 2 次（+300 云贝）", body)


class YunbeiExtraTest(unittest.TestCase):
    """A 组云贝任务：预约、连签抽奖、红心、关注、领奖与收益核对。"""

    def _account(self):
        account = netease.NeteaseAccount.__new__(netease.NeteaseAccount)
        account.index = 1
        account.notes = []
        account.failed = 0
        account.cookie = "MUSIC_U=u; __csrf=c"
        account.uid = 277222717
        return account

    def test_reserve_books_when_no_booking(self):
        account = self._account()
        calls = []
        state = {"type": "NO_PREV_NO_BOOK", "reqId": "r1", "currentAmount": 68}

        def fake(method, path, form=None, params=None, **kwargs):
            calls.append((method, path, form))
            if path.endswith("/reserve/info"):
                return {"code": 200, "data": dict(state)}
            if path.endswith("/reserve/booked"):
                state.update({"type": "NO_PREV_BOOKED", "currentAmount": 88})
                return {"code": 200}
            return {"code": 200}

        account._task_request = fake
        with mock.patch.object(netease.time, "sleep"):
            account.reserve()
        self.assertIn(("POST", "/new/yunbei/activity/reserve/booked", {"reqId": "r1"}), calls)
        self.assertIn("预约领云贝：已预约（明日 +88）", account.notes)

    def test_reserve_claims_previous_reward(self):
        account = self._account()
        state = {"type": "PREV_BOOKED_UNCLAIMED", "reqId": "r1", "currentAmount": 68}
        calls = []

        def fake(method, path, form=None, params=None, **kwargs):
            calls.append((method, path, form))
            if path.endswith("/reserve/info"):
                return {"code": 200, "data": dict(state)}
            if path.endswith("/reserve/reward/receive"):
                return {"code": 200}
            return {"code": 200}

        account._task_request = fake
        snapshots = [{"1": 10}, {"1": 10, "2": 68}]
        account._receipt_snapshot = lambda: snapshots.pop(0) if snapshots else {"1": 10, "2": 68}
        with mock.patch.object(netease.time, "sleep"):
            account.reserve()
        self.assertIn("预约奖励：+68 云贝", account.notes)

    def test_sign_lottery_claims_available_tier(self):
        account = self._account()
        calls = []

        def fake(method, path, form=None, params=None, **kwargs):
            if path.endswith("/sign/config"):
                return {"code": 200, "data": {"lotteryConfig": [
                    {"signDay": 3, "baseLotteryId": 1001, "baseLotteryStatus": 0},
                ]}}
            if path.endswith("/sign/lottery/get"):
                calls.append(form)
                return {"code": 200}
            return {"code": 200}

        account._task_request = fake
        snapshots = [{"a": 1}, {"a": 1, "b": 100}]
        account._receipt_snapshot = lambda: snapshots.pop(0) if snapshots else {"a": 1, "b": 100}
        with mock.patch.object(netease.time, "sleep"):
            account.sign_lottery()
        self.assertEqual(calls, [{"userLotteryId": "1001"}])
        self.assertIn("连签抽奖：+100 云贝（第 3 天档）", account.notes)

    def test_claim_skips_share_and_indie_tasks(self):
        account = self._account()
        rows = [
            {"taskId": 1, "taskName": "分享歌曲", "completed": True, "status": 100,
             "period": 1, "userTaskId": 11},
            {"taskId": 2, "taskName": "浏览会员中心", "completed": True, "status": 100,
             "period": 1, "userTaskId": 22},
            {"taskId": 3, "taskName": "红心歌曲", "completed": False, "status": 10,
             "period": 1, "userTaskId": 33},
        ]
        claimed = []
        account._task_rows = lambda: rows
        account._reward = lambda name, action: claimed.append(name) or 10
        account._claim()
        self.assertEqual(claimed, ["浏览会员中心领奖"])

    def test_like_song_rolls_back_after_reward(self):
        account = self._account()
        actions = []

        def fake(method, path, form=None, params=None, **kwargs):
            if path.endswith("/song/like/get"):
                return {"code": 200, "ids": [1, 2]}
            if path.endswith("/distribution/recommend/song"):
                return {"code": 200, "data": [{"songId": 3}]}
            if path.endswith("/song/detail"):
                return {"code": 200, "songs": [{"id": 3}]}
            if path.endswith("/song/like"):
                actions.append((form.get("trackId"), form.get("like")))
                return {"code": 200}
            return {"code": 200}

        account._task_request = fake
        account._task_by_name = lambda keyword: (
            {"taskId": 4, "taskName": "红心歌曲", "completed": False, "status": 10}
            if keyword == "红心" else None
        )
        account._wait_task = lambda task_id: True
        account._claim = lambda task_id=None, summarize=True: 10
        with mock.patch.object(netease.time, "sleep"):
            account.like_song()
        self.assertIn((3, "true"), actions)
        self.assertIn((3, "false"), actions)
        self.assertIn("红心歌曲：完成（+10 云贝）", account.notes)

    def test_follow_artist_rolls_back_after_reward(self):
        account = self._account()
        actions = []

        def fake(method, path, form=None, params=None, **kwargs):
            if path.endswith("/artist/sublist"):
                return {"code": 200, "data": [{"id": 190241}], "hasMore": False}
            if path.endswith("/artist/sub"):
                actions.append(("sub", form.get("artistId")))
                return {"code": 200}
            if path.endswith("/artist/unsub"):
                actions.append(("unsub", form.get("artistIds")))
                return {"code": 200}
            return {"code": 200}

        account._task_request = fake
        account._task_by_name = lambda keyword: (
            {"taskId": 5, "taskName": "关注歌手", "completed": False, "status": 10}
            if keyword == "关注" else None
        )
        account._wait_task = lambda task_id: True
        account._claim = lambda task_id=None, summarize=True: 10
        with mock.patch.object(netease.time, "sleep"):
            account.follow_artist()
        self.assertIn(("sub", 96242), actions)
        self.assertIn(("unsub", "[96242]"), actions)
        self.assertIn("关注歌手：完成（+10 云贝）", account.notes)

    def test_claim_skips_already_claimed_today(self):
        account = self._account()
        rows = [
            {"taskId": 2, "taskName": "浏览会员中心", "completed": True, "status": 100,
             "period": 1, "userTaskId": 22},
        ]
        claimed = []
        account._task_rows = lambda: rows
        account._load_claims = lambda: {"22"}
        account._save_claims = lambda claims: None
        account._reward = lambda name, action, skip_if=None: claimed.append(name) or 10
        account._claim()
        self.assertEqual(claimed, [])

    def test_chest_claims_when_ready(self):
        account = self._account()
        calls = []

        def fake(method, path, form=None, params=None, **kwargs):
            if path.endswith("/chest/detail/info"):
                return {"code": 200, "data": {
                    "reqUid": "u1", "limit": False, "countdownEnded": True,
                }}
            if path.endswith("/chest/receive"):
                calls.append(form)
                return {"code": 200}
            return {"code": 200}

        account._task_request = fake
        snapshots = [{"a": 1}, {"a": 1, "b": 100}]
        account._receipt_snapshot = lambda: snapshots.pop(0) if snapshots else {"a": 1, "b": 100}
        with mock.patch.object(netease.time, "sleep"):
            account.chest()
        self.assertEqual(calls, [{"reqUid": "u1"}])
        self.assertIn("开宝箱：+100 云贝", account.notes)

    def test_reserve_rewards_claims_list(self):
        account = self._account()
        calls = []

        def fake(method, path, form=None, params=None, **kwargs):
            if path.endswith("/reserve/reward/list"):
                return {"code": 200, "data": [{"reqId": "r1", "checkToken": "t1"}]}
            if path.endswith("/reserve/reward/receive"):
                calls.append(form)
                return {"code": 200}
            return {"code": 200}

        account._task_request = fake
        snapshots = [{"a": 1}, {"a": 1, "b": 68}]
        account._receipt_snapshot = lambda: snapshots.pop(0) if snapshots else {"a": 1, "b": 68}
        with mock.patch.object(netease.time, "sleep"):
            account.reserve_rewards()
        self.assertEqual(calls, [{"reqId": "r1", "checkToken": "t1"}])
        self.assertIn("预约奖励：+68 云贝", account.notes)

    def test_task_request_stops_after_ratelimit(self):
        account = self._account()
        account.task_blocked = True
        account.session = mock.Mock()
        self.assertEqual(account._task_request("GET", "/any"), {})
        account.session.request.assert_not_called()

    def test_member_center_contract_guard(self):
        account = self._account()
        account._task_by_name = lambda keyword: {
            "taskId": 6,
            "taskName": "浏览会员中心",
            "completed": False,
            "actionType": 1,
            "link": "https://music.163.com/g/vip-portal",
        }
        account.member_center()
        self.assertIn("浏览会员中心：任务契约变化，已跳过", account.notes)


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
