#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""网易云每日任务：黑胶乐签、会员任务奖励、云贝签到、听歌打卡、免费听、可选小众听歌。

加解密由外部 api-enhanced 实例完成，本模块只做 HTTP 调度；小众听歌的 eapi
上报在本地用 cryptography 加密，不需要给 api-enhanced 加模块。
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import hmac
import json
import os
import random
import secrets
import struct
import time
import urllib.parse

from .common import ROOT, STATE_DIR, ConfigError, Result, env, make_session, split_accounts

SCROBBLE_LIMIT = 30
FREE_LISTEN_TARGET = int(env("NETEASE_FREE_LISTEN_MINUTES", "1440") or 1440)
FREE_LISTEN_ROUNDS = max(0, min(60, (FREE_LISTEN_TARGET + 29) // 30))
# 免费听：每次领取前先拉一条激励广告，按广告下发的 clickStayTime 停留，再带 reqUid 领取。
# 两次领取之间至少 15 秒（对齐官方客户端），避免连续空撞被反作弊拒绝。
FREE_LISTEN_INTERVAL = max(0, int(env("NETEASE_FREE_LISTEN_INTERVAL", "15") or 15))
FREE_LISTEN_AD_TYPE = '["400002_0"]'
FREE_LISTEN_STAY_DEFAULT = 6
# 云贝任务（听歌时长兑云贝等）：默认开启，领取所有「已完成」的任务。
# 设关键词后只领名称含该关键词的任务（例如「听」）。
YUNBEI_TASK_ENABLED = (env("NETEASE_YUNBEI_TASK", "1") or "1").strip().lower() not in ("0", "false", "off", "no")
YUNBEI_TASK_KEYWORD = env("NETEASE_YUNBEI_TASK_KEYWORD", "") or ""
# 会员任务奖励一键领取；没有会员或没有可领项时接口会返回非 0，按软失败处理。
VIP_REWARD_ENABLED = (env("NETEASE_VIP_REWARD", "1") or "1").strip().lower() not in ("0", "false", "off", "no")
# 小众听歌：默认关闭。每首约 150 云贝，单日最多 10 次；实测 35 秒间隔只计
# 3/9，180 秒间隔才正常计数，因此默认 5 次、间隔 180 秒。
INDIE_LISTEN_ENABLED = (env("NETEASE_INDIE_LISTEN", "0") or "0").strip().lower() not in ("0", "false", "off", "no")
INDIE_LISTEN_TIMES = max(0, min(10, int(env("NETEASE_INDIE_LISTEN_TIMES", "5") or 5)))
INDIE_LISTEN_INTERVAL = max(0, int(env("NETEASE_INDIE_LISTEN_INTERVAL", "180") or 180))
INDIE_LISTEN_AMOUNT = 150
# 晚间补跑结果落盘，第二天中午的推送把它作为单独一项展示（见 push.nightly_note）。
# 固定放主仓库的 state/ 目录，不随 CHECKIN_STATE_DIR 进私有状态仓库（内容不含凭据）。
NIGHTLY_STATE = os.path.join(ROOT, "state", "indie_night.json")

# 云贝任务中心的新版协议接口：普通 form POST 到 interface3 的 /api 路径，
# 依赖 Android 设备 Cookie 和 X-MUSIC-LOC-SITE，不走 api-enhanced 加密。
TASK_HOST = "https://interface3.music.163.com"
TASK_UA = "NeteaseMusic/9.6.22.261106194426(9006022);Dalvik/2.1.0 (Linux; U; Android 13; M2104K10AC Build/TP1A.220624.014)"
TASK_SITE = "300_rn-cloudshell-center@index"
TASK_RECEIPT_LIMIT = 100
# 读写请求分开限速：读 1.2 秒、写 3.2 秒，参考同类任务脚本的防风控做法。
TASK_READ_GAP = 1.2
TASK_WRITE_GAP = 3.2
YUNBEI_TASK_EXTRA = (env("NETEASE_YUNBEI_EXTRA", "1") or "1").strip().lower() not in ("0", "false", "off", "no")
# 红心/关注会临时改账号数据；每次都先快照再回滚，候选歌/歌手只用未收藏的。
LIKE_SONG_FALLBACK = (5264842, 347230, 536623304)
FOLLOW_ARTIST_FALLBACK = (190241, 96242, 166981, 2929453)
# 分享/小众/听歌类任务由现有 yunbei_tasks() 或小众听歌流程领取，统一领奖时跳过，避免重复提交。
CLAIM_SKIP_KEYWORDS = ("分享", "小众", "听歌")

# 易盾 / Aegis（新版 xeapi）协议常量。checkToken 由 ac.dun.163.com 下发 tid 后本地编码，
# 不需要浏览器或人工验证码；xeapi 握手用 X25519 + AES-GCM 双层加密。
AEGIS_STATIC_KEY = bytes.fromhex("ab1d5a430f6bb04a3f01e81ddd72bd916d5ce591248ac128714806d7f8fb1b84")
AEGIS_SIGN_KEY = b"mUHCwVNWJbunMqAHf5MImuirT6plvs6VSFW62MGHstFQxhBGdEoIhLItH3djc4+FB/OKty3+lL2rGeoFBpVe5g=="
AEGIS_MASK_KEY = bytes.fromhex("1f7df43c2030")
DUN_APP_KEY = b"7pNRBg3m2HgFFIuxSjcxnlGvyRGAnrBY"
DUN_PUBLIC_KEY = bytes.fromhex(
    "30818902818100b4bd599215c5b62e4efd19ecf5380f7b3c16fe805e2fcc6ca88d3827805f7ea910"
    "c608985a78019234231dd649d89a6ebf0d6f0980b4cf4554bb759b2f1ce7dbe30750adeca5626bd024"
    "91e12070803a7cac74f5a58053ab202533a5e16fdf82fd2e26699992a25dee91b8df9e4aed7120adb3"
    "aefc2d25f956fc001f753ffeb30203010001"
)
DUN_NONCE_ALPHABET = (
    b"0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    b"`~!@#$%^&*()-_=+|[]{};:'\",.<>/?"
)
EAPI_HOST = "https://interface3.music.163.com"
EAPI_KEY = b"e82ckenh8dichen8"
MOBILE_UA = "NeteaseMusic/9.1.65.2407291735(9016500);Dalvik/2.1.0"


def _cookie_value(cookie: str, name: str) -> str:
    for part in cookie.split(";"):
        key, _, value = part.strip().partition("=")
        if key == name:
            return value
    return ""


def _json_obj(value) -> dict:
    """字段可能是 JSON 字符串或 dict，统一成 dict。"""
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:  # noqa: BLE001 - 广告字段偶尔不是合法 JSON
            return {}
    return {}


def _pkcs7(data: bytes) -> bytes:
    pad = 16 - len(data) % 16
    return data + bytes([pad]) * pad


def _eapi_encrypt(url: str, payload: dict) -> str:
    """网易云 eapi：AES-ECB + MD5 摘要，返回 hex params。"""
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    message = "nobody%suse%smd5forencrypt" % (url, text)
    digest = hashlib.md5(message.encode()).hexdigest()
    data = "%s-36cd479b6b5-%s-36cd479b6b5-%s" % (url, text, digest)
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError as exc:  # pragma: no cover - 依赖缺失时给出明确提示
        raise RuntimeError("小众听歌需要 cryptography，请先安装 requirements.txt") from exc
    encryptor = Cipher(algorithms.AES(EAPI_KEY), modes.ECB()).encryptor()
    return (encryptor.update(_pkcs7(data.encode())) + encryptor.finalize()).hex()


def _error_detail(exc, cookie: str = "") -> str:
    """从失败响应里取 api-enhanced 的 msg（502 时这里才是真实异常），并抹掉可能出现的凭证。"""
    response = getattr(exc, "response", None)
    if response is None:
        return ""
    try:
        data = response.json()
    except Exception:  # noqa: BLE001 - 非 JSON 错误页时忽略
        return ""
    message = ""
    if isinstance(data, dict):
        message = str(data.get("msg") or data.get("message") or "")
    if not message:
        return ""
    # Actions 日志在公开仓库是公开的：带 cookie / MUSIC_U 的内容一律不打印。
    if cookie:
        message = message.replace(cookie, "***")
        music_u = _cookie_value(cookie, "MUSIC_U")
        if music_u:
            message = message.replace(music_u, "***")
    lowered = message.lower()
    if "cookie=" in lowered or "music_u" in lowered:
        return "：<错误信息含凭证，已隐藏>"
    return "：%s" % message[:160]


def _legacy_scrobble_ok(payload) -> bool:
    """旧 /scrobble 固定返回 code=200，真正的结果在 details.startplay/play 里。"""
    if not isinstance(payload, dict) or payload.get("code") not in (0, 200):
        return False
    details = payload.get("details") or {}
    for key in ("startplay", "play"):
        body = details.get(key)
        if isinstance(body, dict) and body.get("code") not in (0, 200, None):
            return False
    return True


class NeteaseAccount:
    def __init__(self, base: str, cookie: str, playlist_id: str, index: int):
        self.base = base.rstrip("/")
        self.cookie = cookie
        self.playlist_id = playlist_id
        self.index = index
        self.session = make_session()
        self.ok = 0
        self.failed = 0
        self.uid = 0
        self.notes: list[str] = []
        self.nightly_record: dict | None = None
        self._task_last = 0.0
        self.task_blocked = False

    def call(self, method: str, path: str, *, query_cookie: bool = False, label: str = "", soft: bool = False, quiet: bool = False, **kwargs) -> dict:
        url = self.base + path
        if query_cookie:
            params = dict(kwargs.pop("params", {}) or {})
            params["cookie"] = self.cookie
            kwargs["params"] = params
        else:
            body = dict(kwargs.pop("json", {}) or {})
            body["cookie"] = self.cookie
            kwargs["json"] = body
        payload = None
        for attempt in range(2):
            try:
                response = self.session.request(method, url, timeout=30, **kwargs)
                status = response.status_code
                # 临时实例偶发 502/503/504：退避后重试一次。
                if status in (502, 503, 504) and attempt == 0:
                    time.sleep(1.5)
                    continue
                response.raise_for_status()
                payload = response.json()
                break
            except Exception as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status in (502, 503, 504) and attempt == 0:
                    time.sleep(1.5)
                    continue
                if not soft:
                    self.failed += 1
                # 不要把 url / 异常原文打出来：query_cookie 模式下 URL 里带 MUSIC_U。
                reason = ("HTTP %s" % status) if status else type(exc).__name__
                detail = _error_detail(exc, self.cookie)
                print("  [账号%d] %s 请求失败：%s%s（%s）" % (
                    self.index, label or path, reason, detail, path), flush=True)
                return {}
        if isinstance(payload, dict):
            code = payload.get("code")
            has_error = bool(payload.get("error"))
        else:
            # 部分接口成功时直接返回 true / 字符串，没有 code 字段。
            code = None
            has_error = False
        if soft:
            pass
        elif code in (200, 0, None) and not has_error:
            self.ok += 1
        else:
            self.failed += 1
        if not quiet:
            print("  [账号%d] %s -> %s" % (self.index, label or path, summarize(payload)), flush=True)
        return payload

    def account_info(self) -> dict:
        payload = self.call("POST", "/user/account", label="账号信息")
        profile = (payload.get("profile") or payload.get("data") or {})
        if isinstance(profile, dict) and profile.get("nickname"):
            print("  [账号%d] 昵称：%s" % (self.index, profile["nickname"]), flush=True)
        account = payload.get("account") if isinstance(payload, dict) else None
        if isinstance(account, dict) and account.get("id"):
            self.uid = int(account["id"])
        elif isinstance(profile, dict):
            self.uid = int(profile.get("userId") or profile.get("id") or 0)
        return payload

    def vip_sign(self) -> None:
        payload = self.call("POST", "/vip/sign", label="黑胶乐签")
        self.notes.append("黑胶乐签：%s" % summarize(payload))

    def _growth_point(self) -> int | None:
        """读取当前会员成长值；接口不可用时返回 None。"""
        payload = self.call(
            "GET", "/vip/growthpoint", query_cookie=True, soft=True, quiet=True, label="成长值"
        )
        try:
            data = payload.get("data") if isinstance(payload, dict) else None
            return int(((data or {}).get("userLevel") or {})["growthPoint"])
        except (KeyError, TypeError, ValueError):
            return None

    def vip_reward(self) -> None:
        """一键领取会员成长值/等级任务奖励；没有可领项时静默跳过。"""
        if not VIP_REWARD_ENABLED:
            return
        before = self._growth_point()
        payload = self.call("POST", "/vip/growthpoint/getall", label="会员任务奖励", soft=True)
        if payload is True or (isinstance(payload, dict) and payload.get("code") in (200, 0)):
            gained = None
            if before is not None:
                after = self._growth_point()
                if after is not None:
                    gained = after - before
            if gained is not None and gained > 0:
                self.notes.append("会员任务奖励：已领取（+%d 成长值）" % gained)
            elif gained == 0:
                self.notes.append("会员任务奖励：今日已领过（+0 成长值）")
            else:
                self.notes.append("会员任务奖励：已领取（+成长值）")
        else:
            self.notes.append("会员任务奖励：%s（+0 成长值）" % summarize(payload))

    def yunbei_sign(self) -> None:
        sign = self.call("POST", "/yunbei/sign", query_cookie=True, label="云贝签到")
        self.notes.append("云贝签到：%s" % summarize(sign))

    def yunbei_tasks(self) -> None:
        """领取云贝任务里「已完成」的奖励（默认全部，可用关键词缩小范围）。

        注意：/yunbei/tasks/todo 只返回未完成任务，已完成的要从 /yunbei/tasks 里找。
        """
        if not YUNBEI_TASK_ENABLED:
            return
        payload = self.call(
            "GET",
            "/yunbei/tasks",
            query_cookie=True,
            soft=True,
            label="云贝任务",
        )
        tasks = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(tasks, list):
            self.notes.append("云贝任务：查询失败")
            return
        done = [t for t in tasks if isinstance(t, dict) and t.get("completed") and t.get("userTaskId")]
        if not done:
            print("  [账号%d] 云贝任务：%d 个任务，暂无已完成可领取" % (
                self.index, len(tasks)), flush=True)
            self._log_yunbei_stages(tasks)
            self.notes.append("云贝任务：暂无已完成可领取")
            return
        matched = [t for t in done if YUNBEI_TASK_KEYWORD in str(t.get("taskName") or "")]
        if not matched:
            names = "、".join(str(t.get("taskName") or "") for t in done[:6])
            print("  [账号%d] 云贝任务：已完成 %s，都不含关键词「%s」" % (
                self.index, names, YUNBEI_TASK_KEYWORD), flush=True)
            self.notes.append("云贝任务：已完成 %d 个，关键词未匹配" % len(done))
            return
        claimed = 0
        points = 0
        for task in matched:
            name = str(task.get("taskName") or "")
            body = {
                "userTaskId": task.get("userTaskId"),
                "depositCode": task.get("depositCode") or 0,
            }
            if task.get("period") is not None:
                body["period"] = task.get("period")
            result = self.call(
                "POST",
                "/yunbei/task/finish",
                query_cookie=True,
                soft=True,
                quiet=True,
                label="云贝领取 %s" % name,
                json=body,
            )
            ok = result is True or (
                isinstance(result, dict)
                and result.get("code") in (0, 200)
                and result.get("data") is not False
            )
            if ok:
                claimed += 1
                points += int(task.get("taskPoint") or 0)
                print("  [账号%d] 云贝领取[%s] 成功 +%s 云贝" % (
                    self.index, name, task.get("taskPoint") or 0), flush=True)
            else:
                detail = result
                if isinstance(result, dict):
                    detail = result.get("message") or result.get("msg") or ("code=%s" % result.get("code"))
                    detail = "%s | 原始：%s" % (detail, json.dumps(result, ensure_ascii=False)[:260])
                print("  [账号%d] 云贝领取[%s] 失败：%s" % (
                    self.index, name, str(detail)[:320]), flush=True)
            time.sleep(0.5)
        if claimed:
            self.notes.append("云贝任务：领取 %d 个 +%d 云贝" % (claimed, points))
        else:
            self.notes.append("云贝任务：%d 个已完成但领取失败" % len(matched))

    def _log_yunbei_stages(self, tasks: list) -> None:
        """把云贝任务名、完成状态和阶梯状态打到日志，方便确认哪些档位可领。"""
        print("  [账号%d] 云贝全量：%d 个任务" % (self.index, len(tasks)), flush=True)
        for task in tasks:
            if not isinstance(task, dict):
                continue
            name = str(task.get("taskName") or "")
            stages = task.get("taskPointDetail")
            has = "阶梯%d档" % len(stages) if isinstance(stages, list) and stages else "无阶梯"
            print("    %s | %s | userTaskId=%s | status=%s | completed=%s" % (
                name, has, task.get("userTaskId"),
                task.get("status"), task.get("completed")), flush=True)
            if not isinstance(stages, list) or not stages:
                continue
            parts = []
            for stage in stages:
                if not isinstance(stage, dict):
                    continue
                parts.append("门槛%s/%s云贝/status=%s/uid=%s" % (
                    stage.get("sumTarget"), stage.get("worth"),
                    stage.get("status"), stage.get("userMissionId")))
            print("  [账号%d] 云贝阶梯[%s] userTaskId=%s：%s" % (
                self.index, name, task.get("userTaskId"), "；".join(parts)), flush=True)

    def scrobble(self) -> None:
        if not self.playlist_id:
            print("  [账号%d] 未配置歌单 ID，跳过听歌打卡" % self.index, flush=True)
            return
        payload = self.call(
            "GET",
            "/playlist/detail",
            query_cookie=True,
            label="歌单详情",
            params={"id": self.playlist_id},
        )
        playlist = payload.get("playlist") or {}
        tracks = playlist.get("tracks") or playlist.get("trackIds") or []
        tracks = tracks[:SCROBBLE_LIMIT]
        if not tracks:
            print("  [账号%d] 歌单为空，跳过听歌打卡" % self.index, flush=True)
            return
        played = 0
        failed = 0
        total = 0
        pending: list[dict] = []
        v1_blocked = False
        streak = 0
        for track in tracks:
            song_id = track.get("id")
            if not song_id:
                continue
            total += 1
            params = {"id": song_id, "sourceid": self.playlist_id, "time": 61}
            if track.get("name"):
                params["name"] = track["name"]
            if track.get("dt"):
                params["total"] = int(track["dt"] // 1000)
            if v1_blocked:
                pending.append(params)
                failed += 1
                continue
            payload = {}
            for attempt in range(2):
                payload = self.call(
                    "GET",
                    "/scrobble/v1",
                    query_cookie=True,
                    label="听歌上报 %s" % song_id,
                    params=params,
                    soft=True,
                )
                if payload:
                    break
                if attempt == 0:
                    time.sleep(1.0)
            if payload:
                played += 1
                streak = 0
            else:
                failed += 1
                pending.append(params)
                streak += 1
                if streak >= 3:
                    # v1 的 502 是 api-enhanced 上传 clientlog3 失败（机房 IP 常被拦），
                    # 连续失败就别再逐首撞，剩下的统一交给旧接口补报。
                    v1_blocked = True
                    print("  [账号%d] 听歌打卡：v1 连续 3 首失败，剩余改用旧接口补报" % self.index, flush=True)
            time.sleep(0.2)

        # 旧 /scrobble 走 interface.music.163.com 的 eapi weblog，和 clientlog3 不是同一条
        # 链路；一条被机房 IP 拦住时，另一条通常还能通。
        recovered = 0
        if pending:
            for params in pending:
                payload = self.call(
                    "GET",
                    "/scrobble",
                    query_cookie=True,
                    label="听歌上报(旧接口) %s" % params.get("id"),
                    params=params,
                    soft=True,
                )
                if _legacy_scrobble_ok(payload):
                    recovered += 1
                time.sleep(0.2)
            if recovered:
                played += recovered
                failed -= recovered

        print("  [账号%d] 听歌打卡上报成功 %d/%d 首%s" % (
            self.index, played, total,
            "（旧接口补报 %d 首）" % recovered if recovered else ""), flush=True)
        if played:
            self.notes.append("听歌打卡：%d/%d 首" % (played, total))
        if failed:
            # 逐首失败不单独计 30 项，汇总成一条，避免汇总里刷屏。
            self.failed += 1
            self.notes.append("听歌打卡：%d 首上报失败" % failed)

    def _free_listen_state(self) -> dict:
        payload = self.call(
            "GET",
            "/ad/listening/rights",
            query_cookie=True,
            soft=True,
            quiet=True,
            label="免费听状态",
            params={"timestamp": int(time.time() * 1000)},
        )
        data = payload.get("data") if isinstance(payload, dict) else None
        return data if isinstance(data, dict) else {}

    def _free_listen_ad(self) -> dict:
        """拉一条激励广告，解析出领取免费听需要的参数。"""
        payload = self.call(
            "GET",
            "/ad/get",
            query_cookie=True,
            soft=True,
            quiet=True,
            label="免费听广告",
            params={"type_ids": FREE_LISTEN_AD_TYPE},
        )
        ads = payload.get("ads") if isinstance(payload, dict) else None
        if not isinstance(ads, dict) or not ads:
            return {}
        ad = next(iter(ads.values()))
        if not isinstance(ad, dict):
            return {}
        ext = _json_obj(ad.get("extJson"))
        cfg = _json_obj(ad.get("generalRightsInfo"))
        context = ext.get("contextInfo") or ad.get("showContext") or {}
        if not isinstance(context, dict):
            context = _json_obj(context)
        extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else {}
        req_uid = (context or {}).get("req_id") or extra.get("reqId") or ""
        if not req_uid or not context:
            # 没有 req_id / contextInfo 时不要硬凑：api-enhanced 会自己去拉另一条广告，
            # 拿到的是别的 reqUid 的上下文，服务端照样拒绝。
            return {}
        out = {
            "reqUid": req_uid,
            "creativeType": ad.get("creativeType"),
            "generalRightsInfo": ad.get("generalRightsInfo")
            if isinstance(ad.get("generalRightsInfo"), str)
            else json.dumps(cfg, ensure_ascii=False, separators=(",", ":")),
            "contextInfo": json.dumps(context, ensure_ascii=False, separators=(",", ":")) if context else "",
            "clickStayTime": int(cfg.get("clickStayTime") or FREE_LISTEN_STAY_DEFAULT),
        }
        for key in (
            "rightsGainMethod", "rightsGainDuration", "rightsGainType", "source",
            "extraRightsType", "extraRightsGainMethod", "extraRightsGainDuration",
            "nextRightsGainDuration", "rightsExtJson", "gainMethodStep",
        ):
            if key in cfg:
                out[key] = cfg[key]
        return out

    def _free_listen_gain(self, ad: dict) -> tuple[bool, int, str]:
        """按广告下发的参数领取一次，返回 (是否成功, 实际毫秒, 服务端消息)。"""
        stay = int(ad.get("clickStayTime") or FREE_LISTEN_STAY_DEFAULT)
        # 广告下发的单位是秒；万一给了毫秒值也别真睡几十分钟。
        stay = min(max(stay, 1), 15)
        exposed = int(time.time() * 1000)
        time.sleep(stay)
        body = {
            "reqUid": ad.get("reqUid") or "",
            "rightsGainMethod": int(ad.get("rightsGainMethod") or 4),
            "exposureTime": exposed,
            "clickTime": exposed + stay * 1000,
        }
        if ad.get("creativeType") is not None:
            body["creativeType"] = int(ad["creativeType"])
        if ad.get("generalRightsInfo"):
            body["generalRightsInfo"] = ad["generalRightsInfo"]
        if ad.get("contextInfo"):
            body["contextInfo"] = ad["contextInfo"]
        if self.uid:
            body["uid"] = self.uid
        for key in (
            "rightsGainDuration", "rightsGainType", "source", "extraRightsType",
            "extraRightsGainMethod", "extraRightsGainDuration", "nextRightsGainDuration",
            "rightsExtJson", "gainMethodStep",
        ):
            if ad.get(key) is not None:
                body[key] = ad[key]
        payload = self.call(
            "POST",
            "/ad/listening/rights/gain",
            soft=True,
            quiet=True,
            label="免费听领取",
            json=body,
        )
        upstream = payload.get("data") if isinstance(payload, dict) else {}
        upstream = upstream if isinstance(upstream, dict) else {}
        inner = upstream.get("data") if isinstance(upstream.get("data"), dict) else {}
        flag = inner.get("gainFlag")
        message = str(upstream.get("message") or inner.get("showContent") or "")
        duration = inner.get("gainRightsDuration") or upstream.get("gainRightsDuration") or 0
        try:
            duration = int(duration)
        except (TypeError, ValueError):
            duration = 0
        ok = flag is True or (flag is None and "处理成功" in message)
        return ok, duration, message[:60]

    def free_listen(self) -> None:
        if FREE_LISTEN_ROUNDS <= 0:
            return
        state = self._free_listen_state()
        if state.get("rightsUpperLimit"):
            print("  [账号%d] 免费听：今日已达上限，跳过" % self.index, flush=True)
            self.notes.append("免费听：今日已达上限")
            return
        gained = 0
        gained_ms = 0
        failed = 0
        reason = ""
        for round_no in range(FREE_LISTEN_ROUNDS):
            ad = self._free_listen_ad()
            if not ad or not ad.get("reqUid"):
                reason = "没有可用广告"
                print("  [账号%d] 免费听：%s，停止（本轮已领 %d 次）" % (
                    self.index, reason, gained), flush=True)
                break
            ok, duration, message = self._free_listen_gain(ad)
            if not ok:
                failed += 1
                reason = message or "服务端拒绝"
                print("  [账号%d] 免费听：领取被拒（%s），停止" % (self.index, reason), flush=True)
                break
            gained += 1
            if duration <= 0:
                duration = int(ad.get("rightsGainDuration") or 0)
            gained_ms += duration
            print("  [账号%d] 免费听：领取成功 +%d 分钟" % (
                self.index, round(duration / 60000) if duration else 0), flush=True)
            if round_no + 1 < FREE_LISTEN_ROUNDS:
                time.sleep(FREE_LISTEN_INTERVAL)
        remaining = self._free_listen_state().get("rightsRemainingTime")
        if gained:
            note = "免费听：成功 %d 次 +%d 分钟" % (
                gained, round(gained_ms / 60000) if gained_ms else 0)
            if isinstance(remaining, (int, float)) and remaining > 0:
                note += "（剩余 %d 分钟）" % round(remaining / 60000)
            self.notes.append(note)
        else:
            self.notes.append("免费听：未领到（%s）" % (reason or "无可用广告"))
        if failed:
            self.failed += 1
            self.notes.append("免费听：%d 次被服务端拒绝" % failed)

    def _device_id(self) -> str:
        override = env("NETEASE_DEVICE_ID")
        if override:
            return override
        # 固定到账号，保证多次上报使用同一设备身份
        return hashlib.md5(self.cookie.encode("utf-8")).hexdigest().upper()[:32]

    # ── 云贝任务中心（新版协议接口） ──────────────────────────────────────
    def _task_cookie(self) -> str:
        music_u = _cookie_value(self.cookie, "MUSIC_U")
        csrf = _cookie_value(self.cookie, "__csrf")
        device = self._device_id()
        return (
            "MUSIC_U=%s; __csrf=%s; os=android; appver=9.6.22; osver=13; "
            "deviceId=%s; sDeviceId=%s; channel=netease; mobilename=M2104K10AC; "
            "resolution=1080x1920; buildver=261106194426"
            % (music_u, csrf, device, device)
        )

    def _task_request(self, method: str, path: str, form: dict | None = None,
                      params: dict | None = None, soft: bool = True,
                      quiet: bool = False, label: str = "") -> dict:
        """直接调用任务中心的 /api 协议接口（Android 设备 Cookie + 站点头）。

        读写请求分开限速（读 1.2s / 写 3.2s），遇到 429/405/2012 本轮停止云贝任务。
        """
        if self.task_blocked:
            return {}
        gap = TASK_WRITE_GAP if method.upper() == "POST" else TASK_READ_GAP
        wait = gap - (time.monotonic() - self._task_last)
        if wait > 0:
            time.sleep(wait)
        self._task_last = time.monotonic()
        url = TASK_HOST + "/api" + path
        try:
            response = self.session.request(
                method,
                url,
                data=form,
                params=params,
                headers={
                    "Cookie": self._task_cookie(),
                    "User-Agent": TASK_UA,
                    "Referer": "https://music.163.com/",
                    "X-MUSIC-LOC-SITE": TASK_SITE,
                },
                timeout=30,
            )
            payload = response.json()
        except Exception as exc:  # noqa: BLE001 - 协议接口失败按软失败处理
            if not soft:
                self.failed += 1
            if not quiet:
                print("  [账号%d] %s 请求失败：%s（%s）" % (
                    self.index, label or path, type(exc).__name__, path), flush=True)
            return {}
        code = payload.get("code") if isinstance(payload, dict) else None
        if code in (429, 405, 2012):
            self.task_blocked = True
            print("  [账号%d] %s -> 限流 code=%s，本轮停止云贝任务" % (
                self.index, label or path, code), flush=True)
            return payload
        if code not in (200, 0):
            if not soft:
                self.failed += 1
            if not quiet:
                message = payload.get("message") or payload.get("msg") or ""
                print("  [账号%d] %s -> code=%s %s" % (
                    self.index, label or path, code, str(message)[:60]), flush=True)
            return payload
        if not quiet:
            print("  [账号%d] %s -> 成功" % (self.index, label or path), flush=True)
        return payload

    def _task_eapi(self, path: str, form: dict, quiet: bool = False, label: str = "") -> dict:
        """普通 eapi 请求（AES-ECB 表单），用于只有 eapi 通道的任务接口。"""
        if self.task_blocked:
            return {}
        wait = TASK_WRITE_GAP - (time.monotonic() - self._task_last)
        if wait > 0:
            time.sleep(wait)
        self._task_last = time.monotonic()
        data = _legacy_form("/api" + path, form)
        try:
            response = self.session.post(
                TASK_HOST + "/eapi" + path,
                data=data,
                headers={
                    "Cookie": self._task_cookie(),
                    "User-Agent": TASK_UA,
                    "Referer": "https://music.163.com/",
                    "X-MUSIC-LOC-SITE": TASK_SITE,
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                timeout=30,
            )
            payload = _decode_protocol_response(response.content)
        except Exception as exc:  # noqa: BLE001 - 按软失败处理
            if not quiet:
                print("  [账号%d] %s 请求失败：%s" % (
                    self.index, label or path, type(exc).__name__), flush=True)
            return {}
        code = payload.get("code")
        if code in (429, 405, 2012):
            self.task_blocked = True
            print("  [账号%d] %s -> 限流 code=%s，本轮停止云贝任务" % (
                self.index, label or path, code), flush=True)
            return payload
        if not quiet:
            if code in (200, 0):
                print("  [账号%d] %s -> 成功" % (self.index, label or path), flush=True)
            else:
                print("  [账号%d] %s -> code=%s %s" % (
                    self.index, label or path, code,
                    str(payload.get("message") or "")[:60]), flush=True)
        return payload

    def _task_data(self, path: str, params: dict | None = None, quiet: bool = True) -> dict:
        payload = self._task_request("GET", path, params=params, quiet=quiet)
        data = payload.get("data") if isinstance(payload, dict) else None
        return data if isinstance(data, dict) else {}

    def _task_rows(self) -> list[dict]:
        """拉取任务中心全部任务（响应是嵌套结构，按 taskId/taskName 递归收集）。"""
        payload = self._task_request("GET", "/new/yunbei/task/list/all", quiet=True)
        rows: list[dict] = []
        stack = [payload]
        seen: set[tuple] = set()
        while stack:
            obj = stack.pop()
            if isinstance(obj, dict):
                if obj.get("taskId") and obj.get("taskName"):
                    key = (obj.get("taskId"), obj.get("userTaskId"))
                    if key not in seen:
                        seen.add(key)
                        rows.append(obj)
                stack.extend(obj.values())
            elif isinstance(obj, list):
                stack.extend(obj)
        return rows

    def _task_by_name(self, keyword: str) -> dict | None:
        return next(
            (row for row in self._task_rows() if keyword in str(row.get("taskName") or "")),
            None,
        )

    def _receipt_snapshot(self) -> dict[str, int]:
        """云贝流水快照：id -> 变动值，用于核对任务是否真的到账。"""
        payload = self._task_request(
            "GET",
            "/new/yunbei/point/receipt",
            params={"limit": TASK_RECEIPT_LIMIT, "offset": 0, "total": "false", "userId": -1},
            quiet=True,
        )
        data = payload.get("data") if isinstance(payload, dict) else None
        rows = data.get("list") if isinstance(data, dict) else data
        result: dict[str, int] = {}
        for row in rows or []:
            if isinstance(row, dict) and row.get("id"):
                try:
                    result[str(row["id"])] = int(row.get("pointCost") or 0)
                except (TypeError, ValueError):
                    continue
        return result

    def _reward(self, name: str, action, skip_if=None) -> int:
        """执行动作并用流水前后差值确认到账金额；返回云贝数，未到账返回 0。"""
        before = self._receipt_snapshot()
        error = ""
        body = None
        self.last_reward_ok = False
        try:
            body = action()
        except Exception as exc:  # noqa: BLE001 - 网络异常交给上层汇总
            error = type(exc).__name__
        if skip_if is not None and skip_if(body):
            self.last_reward_ok = True
            return 0
        amount = 0
        for delay in (1, 2, 3):
            time.sleep(delay)
            after = self._receipt_snapshot()
            fresh = {rid: value for rid, value in after.items() if rid not in before}
            amount = sum(fresh.values())
            if amount:
                break
        if isinstance(body, dict) and body.get("code") in (200, 0):
            self.last_reward_ok = True
        if amount:
            print("  [账号%d] %s：到账 +%d 云贝" % (self.index, name, amount), flush=True)
        elif error:
            print("  [账号%d] %s：请求失败（%s）" % (self.index, name, error), flush=True)
        else:
            print("  [账号%d] %s：暂未核对到新增流水" % (self.index, name), flush=True)
        return amount

    def _claims_file(self) -> str:
        return os.path.join(STATE_DIR, "yunbei_claims.json")

    def _load_claims(self) -> set[str]:
        """读取当天已领取的任务记录；日期变化自动清空。"""
        try:
            with open(self._claims_file(), "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return set()
        if not isinstance(data, dict) or data.get("date") != time.strftime("%Y-%m-%d"):
            return set()
        return {str(item) for item in data.get("claims") or []}

    def _save_claims(self, claims: set[str]) -> None:
        try:
            os.makedirs(STATE_DIR, exist_ok=True)
            with open(self._claims_file(), "w", encoding="utf-8") as handle:
                json.dump(
                    {"date": time.strftime("%Y-%m-%d"), "claims": sorted(claims)},
                    handle,
                    ensure_ascii=False,
                )
        except OSError:
            pass

    def _claim(self, task_id: int | str | None = None, summarize: bool = True) -> int:
        """领取已完成任务的奖励（status=100 且 completed=true 才提交）。

        当天已提交过的 userTaskId 记录在 state/yunbei_claims.json，避免重复请求。
        """
        claims = self._load_claims()
        total = 0
        count = 0
        for row in self._task_rows():
            if task_id is not None and str(row.get("taskId")) != str(task_id):
                continue
            if task_id is None and any(
                keyword in str(row.get("taskName") or "") for keyword in CLAIM_SKIP_KEYWORDS
            ):
                continue
            if row.get("completed") is not True or row.get("status") != 100:
                continue
            user_task_id = row.get("userTaskId")
            period = row.get("period")
            if not user_task_id or period is None:
                continue
            if str(user_task_id) in claims:
                continue
            form = {
                "period": period,
                "userTaskId": user_task_id,
                "depositCode": row.get("depositCode") or "",
            }
            form_label = str(row.get("taskName") or "任务")
            amount = self._reward(
                form_label + "领奖",
                lambda form=form: self._task_request("POST", "/usertool/task/point/receive", form),
            )
            if getattr(self, "last_reward_ok", False):
                claims.add(str(user_task_id))
            total += amount
            if amount:
                count += 1
        self._save_claims(claims)
        if summarize:
            if count:
                self.notes.append("云贝任务领奖：领取 %d 项 +%d 云贝" % (count, total))
            else:
                print("  [账号%d] 云贝任务领奖：暂无已完成" % self.index, flush=True)
        return total

    def _wait_task(self, task_id: int | str, attempts: int = 4) -> bool:
        for delay in (1, 2, 3, 4)[:attempts]:
            time.sleep(delay)
            row = next(
                (r for r in self._task_rows() if str(r.get("taskId")) == str(task_id)),
                None,
            )
            if row and row.get("completed") is True:
                return True
        return False

    def reserve(self) -> None:
        """预约领云贝：今天预约、明天领奖；状态由 info 返回的 type 决定。"""
        data = self._task_data("/new/yunbei/activity/reserve/info")
        state = data.get("type")
        if state == "PREV_BOOKED_UNCLAIMED":
            req_id = data.get("reqId") or ""
            if not req_id:
                self.notes.append("预约领云贝：可领奖但缺少 reqId，待核验")
                return
            amount = self._reward(
                "预约奖励",
                lambda: self._task_request(
                    "POST", "/new/yunbei/activity/reserve/reward/receive", {"reqId": req_id}
                ),
            )
            data = self._task_data("/new/yunbei/activity/reserve/info")
            state = data.get("type")
            if amount:
                self.notes.append("预约奖励：+%d 云贝" % amount)
        if state in ("PREV_CLAIMED_BOOKED", "NO_PREV_BOOKED"):
            tomorrow = data.get("currentAmount")
            tail = "（明日 +%s）" % tomorrow if isinstance(tomorrow, int) else ""
            print("  [账号%d] 预约领云贝：今日已预约%s" % (self.index, tail), flush=True)
            self.notes.append("预约领云贝：今日已预约%s" % tail)
            return
        if state not in ("PREV_CLAIMED_NO_BOOKED", "NO_PREV_NO_BOOK"):
            self.notes.append("预约领云贝：状态 %s 不可预约" % state)
            return
        req_id = data.get("reqId") or ""
        if not req_id:
            self.notes.append("预约领云贝：缺少 reqId，待核验")
            return
        self._task_request(
            "POST", "/new/yunbei/activity/reserve/booked", {"reqId": req_id}, label="预约登记"
        )
        after = self._task_data("/new/yunbei/activity/reserve/info")
        if after.get("type") in ("PREV_CLAIMED_BOOKED", "NO_PREV_BOOKED"):
            tomorrow = after.get("currentAmount")
            tail = "（明日 +%s）" % tomorrow if isinstance(tomorrow, int) else ""
            print("  [账号%d] 预约领云贝：已预约%s" % (self.index, tail), flush=True)
            self.notes.append("预约领云贝：已预约%s" % tail)
        else:
            self.notes.append("预约领云贝：提交后状态未确认（%s）" % after.get("type"))

    def reserve_rewards(self) -> None:
        """预约奖励列表：逐条领取（带 checkToken），补全 info 只返回当前一条的情况。"""
        payload = self._task_request("GET", "/new/yunbei/activity/reserve/reward/list", quiet=True)
        data = payload.get("data") if isinstance(payload, dict) else None
        rows = data.get("list") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            return
        for row in rows:
            if not isinstance(row, dict):
                continue
            req_id = row.get("reqId")
            if not req_id:
                continue
            token = row.get("checkToken") or ""
            amount = self._reward(
                "预约奖励",
                lambda rid=req_id, tok=token: self._task_request(
                    "POST",
                    "/new/yunbei/activity/reserve/reward/receive",
                    {"reqId": rid, "checkToken": tok},
                ),
            )
            if amount:
                self.notes.append("预约奖励：+%d 云贝" % amount)

    def chest(self) -> None:
        """开宝箱：detail/info 拿到 reqUid 且倒计时结束后领取。"""
        data = self._task_data("/new/yunbei/treasure/chest/detail/info")
        req_uid = data.get("reqUid")
        if not req_uid:
            print("  [账号%d] 开宝箱：今日无宝箱" % self.index, flush=True)
            return
        if data.get("limit"):
            print("  [账号%d] 开宝箱：今日已领过" % self.index, flush=True)
            return
        if not data.get("countdownEnded"):
            print("  [账号%d] 开宝箱：未到领取时间" % self.index, flush=True)
            return
        amount = self._reward(
            "开宝箱",
            lambda: self._task_request(
                "POST", "/new/yunbei/treasure/chest/receive", {"reqUid": req_uid}
            ),
            skip_if=lambda body: isinstance(body, dict) and body.get("code") == 2004,
        )
        if amount:
            self.notes.append("开宝箱：+%d 云贝" % amount)

    def sign_lottery(self) -> None:
        """云贝连签档奖励：遍历有 id 的档位逐个尝试，已领会返回 data=false，按流水确认新到账。"""
        data = self._task_data("/pointmall/user/sign/config")
        claimed = 0
        for row in data.get("lotteryConfig") or []:
            if not isinstance(row, dict):
                continue
            lottery_id = row.get("baseLotteryId")
            if not lottery_id:
                continue
            amount = self._reward(
                "连签抽奖",
                lambda lid=lottery_id: self._task_request(
                    "POST", "/pointmall/user/sign/lottery/get", {"userLotteryId": str(lid)}
                ),
                skip_if=lambda body: isinstance(body, dict) and body.get("data") is False,
            )
            if amount:
                claimed += 1
                self.notes.append("连签抽奖：+%d 云贝（第 %s 天档）" % (amount, row.get("signDay")))
        if not claimed:
            print("  [账号%d] 连签抽奖：今日无可领" % self.index, flush=True)

    def _liked_ids(self) -> set[int]:
        payload = self._task_request("GET", "/song/like/get", quiet=True)
        ids = payload.get("ids") if isinstance(payload, dict) else None
        if not isinstance(ids, list):
            raise RuntimeError("无法确认原始红心列表")
        return {int(song_id) for song_id in ids if song_id}

    def like_song(self) -> None:
        """红心歌曲任务：快照原红心列表 → 红心一首候选 → 领奖 → 取消红心。"""
        row = self._task_by_name("红心")
        if not row:
            print("  [账号%d] 红心歌曲：今日无任务" % self.index, flush=True)
            return
        if row.get("completed") is True:
            amount = self._claim(row.get("taskId"), summarize=False)
            if amount:
                self.notes.append("红心歌曲：已领奖（+%d 云贝）" % amount)
            else:
                print("  [账号%d] 红心歌曲：已领奖（无新增流水）" % self.index, flush=True)
            return
        if row.get("status") not in (0, 10):
            print("  [账号%d] 红心歌曲：任务不可做（status=%s）" % (
                self.index, row.get("status")), flush=True)
            return
        original = self._liked_ids()
        candidates: list[int] = []
        recommend = self._task_request(
            "GET",
            "/ad/power/yunbei/distribution/recommend/song",
            params={"offset": 0, "limit": 3},
            quiet=True,
        )
        rows = recommend.get("data") if isinstance(recommend, dict) else None
        if isinstance(rows, list):
            candidates.extend(
                int(item["songId"]) for item in rows
                if isinstance(item, dict) and item.get("songId")
            )
        candidates.extend(LIKE_SONG_FALLBACK)
        song_id = next((sid for sid in dict.fromkeys(candidates) if sid not in original), None)
        if not song_id:
            self.notes.append("红心歌曲：没有可用的未收藏歌曲")
            return
        detail = self._task_request("GET", "/song/detail", params={"ids": json.dumps([song_id])}, quiet=True)
        if not detail.get("songs"):
            self.notes.append("红心歌曲：候选歌曲不可用")
            return
        like = self._task_request(
            "POST", "/song/like", {"trackId": song_id, "like": "true", "time": "3"}, quiet=True
        )
        if like.get("code") == 401:
            self.notes.append("红心歌曲：歌曲返回 401，已跳过")
            return
        try:
            if not self._wait_task(row.get("taskId")):
                self.notes.append("红心歌曲：任务进度未确认")
                return
            amount = self._claim(row.get("taskId"), summarize=False)
            if amount:
                self.notes.append("红心歌曲：完成（+%d 云贝）" % amount)
            else:
                print("  [账号%d] 红心歌曲：完成（无新增流水）" % self.index, flush=True)
        finally:
            self._task_request(
                "POST", "/song/like", {"trackId": song_id, "like": "false", "time": "3"}, quiet=True
            )

    def _artist_ids(self) -> set[int]:
        result: set[int] = set()
        for offset in range(0, 5000, 500):
            payload = self._task_request(
                "GET", "/artist/sublist", params={"offset": offset, "limit": 500}, quiet=True
            )
            rows = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(rows, list):
                raise RuntimeError("无法确认原始关注列表")
            result.update(int(item["id"]) for item in rows if isinstance(item, dict) and item.get("id"))
            if payload.get("hasMore") is False or len(rows) < 500:
                return result
        raise RuntimeError("关注列表过大")

    def follow_artist(self) -> None:
        """关注歌手任务：快照原关注列表 → 关注一位未关注歌手 → 领奖 → 取消关注。"""
        row = self._task_by_name("关注")
        if not row:
            print("  [账号%d] 关注歌手：今日无任务" % self.index, flush=True)
            return
        if row.get("completed") is True:
            amount = self._claim(row.get("taskId"), summarize=False)
            if amount:
                self.notes.append("关注歌手：已领奖（+%d 云贝）" % amount)
            else:
                print("  [账号%d] 关注歌手：已领奖（无新增流水）" % self.index, flush=True)
            return
        if row.get("status") not in (0, 10):
            print("  [账号%d] 关注歌手：任务不可做（status=%s）" % (
                self.index, row.get("status")), flush=True)
            return
        original = self._artist_ids()
        artist_id = next((aid for aid in FOLLOW_ARTIST_FALLBACK if aid not in original), None)
        if not artist_id:
            self.notes.append("关注歌手：候选歌手已全部关注")
            return
        self._task_request("POST", "/artist/sub", {"artistId": artist_id, "op": "1"}, quiet=True)
        try:
            if not self._wait_task(row.get("taskId")):
                self.notes.append("关注歌手：任务进度未确认")
                return
            amount = self._claim(row.get("taskId"), summarize=False)
            if amount:
                self.notes.append("关注歌手：完成（+%d 云贝）" % amount)
            else:
                print("  [账号%d] 关注歌手：完成（无新增流水）" % self.index, flush=True)
        finally:
            self._task_request(
                "POST", "/artist/unsub", {"artistIds": json.dumps([artist_id])}, quiet=True
            )

    def _fresh_token(self) -> str:
        """向易盾申请 tid，再本地编码成 X-antiCheatToken。"""
        material = json.dumps(
            {"source": "round8", "purpose": "lottery-draw-v2", "uid": self.uid},
            separators=(",", ":"),
        ).encode()
        fields = _token_fields(material)
        response = self.session.post(
            "https://ac.dun.163.com/v2/m/b",
            data={"d": json.dumps(fields, separators=(",", ":"))},
            headers={"User-Agent": TASK_UA},
            timeout=(10, 20),
            allow_redirects=False,
        )
        payload = response.json()
        result = payload.get("result") if isinstance(payload, dict) else None
        tid = result.get("tid") if isinstance(result, dict) else None
        if not isinstance(tid, str) or len(tid) != 32:
            raise RuntimeError("checkToken 响应缺少 tid")
        return _check_token(tid)

    def member_center(self) -> None:
        """浏览会员中心（暂不启用）：服务端风控常返回「风险行为」，当前流程不调用。

        保留实现便于风控放松后恢复；需要时在 run() 里加回 self.member_center()。
        """
        row = self._task_by_name("浏览会员中心")
        if not row:
            return
        if row.get("completed") is True:
            if self._claim(row.get("taskId"), summarize=False):
                self.notes.append("浏览会员中心：已领奖")
            return
        if row.get("actionType") != 666:
            self.notes.append("浏览会员中心：任务契约变化，已跳过")
            return
        page = str(row.get("link") or "")
        if not page.startswith("https://music.163.com/g/vip-portal"):
            self.notes.append("浏览会员中心：入口不是已验证路径，已跳过")
            return
        try:
            response = self.session.get(
                page,
                headers={
                    "User-Agent": TASK_UA,
                    "Cookie": self._task_cookie(),
                    "Referer": "https://music.163.com/",
                },
                timeout=20,
                allow_redirects=False,
            )
            response.raise_for_status()
        except Exception:  # noqa: BLE001 - 页面打不开就不上报
            self.notes.append("浏览会员中心：页面访问失败，未上报")
            return
        print("  [账号%d] 浏览会员中心：停留 15s..." % self.index, flush=True)
        time.sleep(15)
        try:
            token = self._fresh_token()
        except Exception:  # noqa: BLE001 - 拿不到 checkToken 也尝试一次
            token = ""
        result = self._task_eapi(
            "/yunbei/click/task",
            {
                "taskId": row.get("taskId"),
                "type": "feizhu",
                "subAction": row.get("subAction") or "",
                "checkToken": token,
            },
            quiet=True,
            label="会员中心上报",
        )
        if not isinstance(result, dict) or result.get("code") != 200:
            message = str((result or {}).get("message") or "") if isinstance(result, dict) else ""
            if "风险" in message:
                self.notes.append("浏览会员中心：风控拒绝，已跳过")
            else:
                self.notes.append("浏览会员中心：上报失败（%s）" % (message or "无响应"))
            return
        if not self._wait_task(row.get("taskId")):
            self.notes.append("浏览会员中心：任务进度未确认")
            return
        amount = self._claim(row.get("taskId"), summarize=False)
        self.notes.append("浏览会员中心：完成%s" % ("（+%d 云贝）" % amount if amount else ""))

    def receipt_summary(self) -> None:
        """汇总当天云贝流水（分页核对），作为一条收益备注。"""
        today = time.strftime("%Y-%m-%d")
        total = 0
        offset = 0
        pages = 0
        while pages < 100:
            payload = self._task_request(
                "GET",
                "/new/yunbei/point/receipt",
                params={"limit": TASK_RECEIPT_LIMIT, "offset": offset, "total": "false", "userId": -1},
                quiet=True,
            )
            data = payload.get("data") if isinstance(payload, dict) else None
            rows = data.get("list") if isinstance(data, dict) else data
            if not isinstance(rows, list) or not rows:
                break
            pages += 1
            for row in rows:
                if not isinstance(row, dict):
                    continue
                if str(row.get("date") or "") != today:
                    continue
                try:
                    total += int(row.get("pointCost") or 0)
                except (TypeError, ValueError):
                    continue
            has_more = payload.get("hasmore")
            if has_more is None and isinstance(data, dict):
                has_more = data.get("hasmore")
            if not has_more or len(rows) < TASK_RECEIPT_LIMIT:
                break
            offset += TASK_RECEIPT_LIMIT
        if pages:
            print("  [账号%d] 云贝流水：今日 +%d 云贝（%d 页）" % (self.index, total, pages), flush=True)
            self.notes.append("云贝流水：今日 +%d 云贝（已核对 %d 页）" % (total, pages))

    def _album_id(self, song_id) -> int | None:
        payload = self.call(
            "GET",
            "/song/detail",
            query_cookie=True,
            soft=True,
            label="歌曲详情",
            params={"ids": str(song_id)},
        )
        songs = payload.get("songs") if isinstance(payload, dict) else None
        if not songs:
            return None
        return (songs[0].get("al") or {}).get("id")

    def _eapi_listen(self, song_id, album_id) -> bool:
        csrf = _cookie_value(self.cookie, "__csrf")
        music_u = _cookie_value(self.cookie, "MUSIC_U")
        device = self._device_id()
        buildver = str(int(time.time()))
        header = {
            "osver": "16",
            "deviceId": device,
            "os": "android",
            "appver": "9.1.65",
            "versioncode": "140",
            "mobilename": "Pixel",
            "buildver": buildver,
            "resolution": "1080x1920",
            "__csrf": csrf,
            "channel": "netease",
            "requestId": "%d_%d" % (int(time.time() * 1000), random.randint(0, 9999)),
        }
        payload = {
            "header": header,
            "songId": str(song_id),
            "albumId": str(album_id),
            "scene": 1,
        }
        params = _eapi_encrypt("/api/vipmall/interest/trialsong/listen", payload)
        cookie = (
            "MUSIC_U=%s; __csrf=%s; os=android; appver=9.1.65; osver=16; "
            "deviceId=%s; channel=netease; mobilename=Pixel; resolution=1080x1920; buildver=%s"
            % (music_u, csrf, device, buildver)
        )
        try:
            response = self.session.post(
                EAPI_HOST + "/eapi/vipmall/interest/trialsong/listen",
                data={"params": params},
                headers={
                    "Cookie": cookie,
                    "User-Agent": MOBILE_UA,
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                timeout=30,
            )
            result = response.json()
        except Exception as exc:
            self.failed += 1
            print("  [账号%d] 小众听歌上报失败：%s（/trialsong/listen）" % (self.index, type(exc).__name__), flush=True)
            return False
        code = result.get("code") if isinstance(result, dict) else None
        print("  [账号%d] 小众听歌上报 -> code=%s" % (self.index, code), flush=True)
        if code != 200:
            self.failed += 1
            return False
        return True

    def indie_listen(self, nightly: bool = False) -> None:
        """探索小众歌曲听歌任务（默认关闭）。

        每首：模拟播放 31 秒 → 申请云贝分配 → 冷却 → eapi 上报。实测 35 秒
        间隔只计 3/9，180 秒间隔才正常计数，因此默认 5 次、间隔 180 秒。

        服务端每次下发的推荐歌单长度不固定（常见 4-10 首），第一次拉到几首
        就做几首；单日上限 10 首。想补足可以晚上再跑一次，歌单会重新轮换。
        """
        if not INDIE_LISTEN_ENABLED or INDIE_LISTEN_TIMES <= 0:
            return
        payload = self.call(
            "POST",
            "/yunbei/task/recommend/song",
            soft=True,
            label="小众听歌推荐",
            json={"offset": 0, "limit": 10},
        )
        songs = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(songs, list) or not songs:
            print("  [账号%d] 小众听歌：获取推荐失败，跳过" % self.index, flush=True)
            self.notes.append("小众听歌：获取推荐失败")
            if nightly:
                self.nightly_record = {
                    "index": self.index, "recommended": 0, "done": 0,
                    "target": 0, "amount": 0, "hit_limit": False,
                    "error": "获取推荐失败",
                }
            return
        # 服务端每次下发的推荐歌单长度不固定（常见 4-10 首），当天做满即止；
        # 第一次拉到几首就做几首，所以实际完成数会少于每日上限 10 首。
        recommended = len(songs)
        # 任务中心自己的计数（times）能反映今天已经做过几首，补跑时据此判断剩余额度。
        status = self._task_request("GET", "/ad/power/yunbei/distribution/list", quiet=True)
        status_data = status.get("data") if isinstance(status, dict) else None
        done_today = status_data.get("times") if isinstance(status_data, dict) else None
        if isinstance(done_today, int):
            print("  [账号%d] 小众听歌：今日已做 %d/10 首" % (self.index, done_today), flush=True)
            if done_today >= 10:
                self.notes.append("小众听歌：今日已完成 10 首")
                if nightly:
                    self.nightly_record = {
                        "index": self.index, "recommended": recommended, "done": 0,
                        "target": 0, "amount": 0, "hit_limit": True,
                    }
                return
            target = min(recommended, INDIE_LISTEN_TIMES, 10 - done_today)
        else:
            target = min(recommended, INDIE_LISTEN_TIMES)
        print("  [账号%d] 小众听歌：本次推荐 %d 首（每日上限 %d 首）" % (
            self.index, recommended, INDIE_LISTEN_TIMES), flush=True)
        done = 0
        hit_limit = False
        start_day = time.strftime("%Y-%m-%d")
        for song in songs:
            if time.strftime("%Y-%m-%d") != start_day:
                print("  [账号%d] 小众听歌：已跨日，停止本轮" % self.index, flush=True)
                break
            if done >= target:
                break
            song_id = song.get("songId")
            if not song_id:
                continue
            album_id = self._album_id(song_id)
            if not album_id:
                continue
            if done > 0 and INDIE_LISTEN_INTERVAL > 0:
                print("  [账号%d] 小众听歌：冷却 %ds..." % (self.index, INDIE_LISTEN_INTERVAL), flush=True)
                time.sleep(INDIE_LISTEN_INTERVAL)
            print("  [账号%d] 小众听歌：模拟播放 31s..." % self.index, flush=True)
            time.sleep(31)
            create = self.call(
                "POST",
                "/yunbei/task/finish/v1",
                soft=True,
                label="小众听歌凭证",
                json={"yunbeiAmount": INDIE_LISTEN_AMOUNT},
            )
            if isinstance(create, dict) and create.get("code") == 400:
                hit_limit = True
                print("  [账号%d] 小众听歌：今日已达上限" % self.index, flush=True)
                break
            if not create:
                print("  [账号%d] 小众听歌：申请凭证失败，停止" % self.index, flush=True)
                break
            time.sleep(2 + random.randint(0, 3))
            if not self._eapi_listen(song_id, album_id):
                continue
            done += 1
            print("  [账号%d] 小众听歌：完成 %d/%d（推荐 %d 首）" % (
                self.index, done, target, recommended), flush=True)
        if done:
            note = "小众听歌：推荐 %d 首，完成 %d/%d 次（+%d 云贝）" % (
                recommended, done, target, done * INDIE_LISTEN_AMOUNT)
            if hit_limit:
                note += "，已达每日上限"
            self.notes.append(note)
        elif hit_limit:
            self.notes.append("小众听歌：今日已达上限（推荐 %d 首）" % recommended)
        else:
            self.notes.append("小众听歌：推荐 %d 首，本次未完成" % recommended)
        if nightly:
            self.nightly_record = {
                "index": self.index,
                "recommended": recommended,
                "done": done,
                "target": target,
                "amount": done * INDIE_LISTEN_AMOUNT,
                "hit_limit": hit_limit,
            }

    def run(self) -> bool:
        """执行全部任务；返回 False 表示 Cookie 已失效。"""
        payload = self.account_info()
        if not isinstance(payload, dict) or not (payload.get("account") or payload.get("profile")):
            return False
        self.vip_sign()
        self.vip_reward()
        self.yunbei_sign()
        self.scrobble()
        self.yunbei_tasks()
        if YUNBEI_TASK_EXTRA:
            self.reserve()
            self.reserve_rewards()
            self.sign_lottery()
            self.chest()
            self.like_song()
            self.follow_artist()
            self._claim()
        self.free_listen()
        self.indie_listen()
        if YUNBEI_TASK_EXTRA:
            # 流水核对放在最后，能覆盖小众听歌等后置任务的收益
            self.receipt_summary()
        return True

    def run_indie_only(self) -> bool:
        """只补跑小众听歌（晚上补跑用）；返回 False 表示 Cookie 已失效。"""
        payload = self.account_info()
        if not isinstance(payload, dict) or not (payload.get("account") or payload.get("profile")):
            return False
        self.indie_listen(nightly=True)
        return True


def summarize(payload) -> str:
    if not isinstance(payload, dict):
        return str(payload)[:60]
    if not payload:
        return "请求失败"
    code = payload.get("code")
    if code in (0, 200, None) and not payload.get("error"):
        data = payload.get("data")
        if isinstance(data, dict):
            for key in ("msg", "message", "point", "yunbei", "amount"):
                if key in data:
                    return "成功 %s=%s" % (key, data[key])
        return "成功"
    message = payload.get("message") or payload.get("msg") or payload.get("error") or ""
    return "code=%s %s" % (code, str(message)[:40])


def _check_token(tid: str, timestamp: int | None = None, nonce: int | None = None) -> str:
    """易盾 X-antiCheatToken：用 ac.dun.163.com 下发的 tid 生成请求头值。"""
    timestamp = int(time.time() * 1000) if timestamp is None else timestamp
    nonce = (secrets.randbits(64) | 9223372036854775808) if nonce is None else nonce
    ts = struct.pack(">Q", timestamp)
    rnd = struct.pack(">Q", nonce)
    mixed = bytearray()
    for a, b in zip(ts, rnd):
        for shift in (4, 0):
            mixed.append(
                sum(
                    ((b >> shift + j & 1) << 2 * j) | ((a >> shift + j & 1) << 2 * j + 1)
                    for j in range(4)
                )
            )
    digest = hashlib.md5(bytes(mixed) + DUN_APP_KEY).digest()[:8]
    value = base64.b64encode(digest + mixed).decode("ascii")
    plain = json.dumps({"r": 5, "d": tid, "b": value}, separators=(",", ":")).replace("/", "\\/").encode()
    return bytes((-(byte ^ AEGIS_MASK_KEY[i % 6]) & 255 for i, byte in enumerate(plain))).hex()


def _token_fields(material: bytes, key: bytes | None = None) -> dict:
    """易盾上报体：AES-ECB 加密 material，RSA 加密随机 key。"""
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.serialization import load_der_public_key

    key = key or bytes(secrets.choice(DUN_NONCE_ALPHABET) for _ in range(16))
    public_key = load_der_public_key(DUN_PUBLIC_KEY)
    encrypted = public_key.encrypt(key, padding.PKCS1v15())
    encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    content = encryptor.update(_pkcs7(material)) + encryptor.finalize()
    return {
        "rk": base64.b64encode(encrypted).decode(),
        "rdata": base64.b64encode(content).decode(),
    }


def _legacy_form(path: str, fields: dict) -> dict:
    """标准 eapi 表单，用于 Aegis 引导请求。"""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    text = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.md5(("nobody" + path + "use" + text + "md5forencrypt").encode()).hexdigest()
    plain = (path + "-36cd479b6b5-" + text + "-36cd479b6b5-" + digest).encode()
    encryptor = Cipher(algorithms.AES(EAPI_KEY), modes.ECB()).encryptor()
    return {"params": (encryptor.update(_pkcs7(plain)) + encryptor.finalize()).hex().upper()}


def _decode_protocol_response(raw: bytes) -> dict:
    """xeapi 响应可能是明文、AES-ECB 或 gzip 压缩。"""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    candidates = [raw]
    try:
        decryptor = Cipher(algorithms.AES(EAPI_KEY), modes.ECB()).decryptor()
        plain = decryptor.update(raw) + decryptor.finalize()
        pad = plain[-1] if plain else 0
        if 0 < pad <= 16 and plain.endswith(bytes([pad]) * pad):
            candidates.append(plain[:-pad])
    except Exception:  # noqa: BLE001 - 非加密响应
        pass
    for candidate in candidates:
        payloads = [candidate]
        if candidate.startswith(b"\x1f\x8b"):
            try:
                payloads.append(gzip.decompress(candidate))
            except Exception:  # noqa: BLE001
                continue
        for payload in payloads:
            try:
                body = json.loads(payload.decode("utf-8"))
            except (ValueError, UnicodeError):
                continue
            if isinstance(body, dict):
                return body
    raise RuntimeError("协议响应无法解析")


class _AegisSession:
    """新版 xeapi 通道：X25519 握手 + AES-GCM/AES-ECB 双层信封。"""

    def __init__(self, account: "NeteaseAccount"):
        self.account = account
        cookies = {
            part.strip().split("=", 1)[0]: part.strip().split("=", 1)[1]
            for part in account._task_cookie().split(";")
            if "=" in part
        }
        device = cookies.get("deviceId", "")
        self.headers = {
            "x-music-u": cookies.get("MUSIC_U", ""),
            "x-deviceid": device,
            "x-sdeviceid": cookies.get("sDeviceId") or device,
            "x-os": "android",
            "x-osver": cookies.get("osver", "13"),
            "x-appver": cookies.get("appver", "9.6.22"),
            "x-buildver": cookies.get("buildver", "261106194426"),
            "User-Agent": TASK_UA,
            "x-aeapi": "true",
            "Accept-Encoding": "identity",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        self.sid = ""
        self.outer = b""
        self.peer = b""
        self.version = ""
        self.sk = ""
        self.ready = False

    def _transport(self, wire_path: str, form: dict, encrypted: bool = False) -> dict:
        headers = dict(self.headers)
        if encrypted:
            headers["X-Client-Enc-State"] = "ENCRYPTED"
        response = self.account.session.post(
            TASK_HOST + wire_path,
            params={"e_r": "true"},
            data=form,
            headers=headers,
            timeout=25,
            allow_redirects=False,
        )
        sid = response.headers.get("x-encr-ssid", "")
        key = response.headers.get("x-encr-sskey", "")
        if bool(sid) != bool(key):
            # 半会话只有在内容变化时才是错误；与当前会话一致时忽略。
            changed = (sid and sid != self.sid) or (key and key.encode() != self.outer)
            if changed:
                raise RuntimeError("Aegis 收到变化的半会话")
        elif sid and key:
            self.sid, self.outer = sid, key.encode()
        if response.status_code != 200:
            raise RuntimeError("xeapi HTTP %s" % response.status_code)
        body = _decode_protocol_response(response.content)
        if body.get("code") not in (200, 0):
            raise RuntimeError("xeapi code=%s" % body.get("code"))
        return body

    def _bootstrap(self) -> None:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        nonce = "".join(str(secrets.randbelow(10)) for _ in range(16))
        stamp = str(int(time.time() * 1000))
        signature = base64.b64encode(
            hmac.new(AEGIS_SIGN_KEY, (stamp + nonce).encode(), hashlib.sha256).digest()
        ).decode()
        form = {
            "currentKeyVersion": "",
            "timestamp": stamp,
            "nonce": nonce,
            "signature": signature,
            "requestType": "active",
            "t1": "",
            "t2": "",
            "os": self.headers["x-os"],
            "appVersion": self.headers["x-appver"],
            "deviceId": self.headers["x-deviceid"],
            "uid": str(self.account.uid),
            "header": "{}",
            "e_r": True,
        }
        data = self._transport("/eapi/bsr/sk/get", _legacy_form("/api/bsr/sk/get", form)).get("data") or {}
        expected = base64.b64encode(
            hmac.new(
                AEGIS_SIGN_KEY,
                (str(data.get("timestamp", "")) + nonce).encode(),
                hashlib.sha256,
            ).digest()
        ).decode()
        if not hmac.compare_digest(expected, str(data.get("signature") or "")):
            raise RuntimeError("Aegis 公钥文档签名不符")
        decryptor = Cipher(algorithms.AES(AEGIS_STATIC_KEY), modes.ECB()).decryptor()
        plain = decryptor.update(base64.b64decode(data["encryptedData"])) + decryptor.finalize()
        pad = plain[-1] if plain else 0
        if not 0 < pad <= 16:
            raise RuntimeError("Aegis 公钥文档填充异常")
        doc = json.loads(plain[:-pad].decode("utf-8"))
        self.peer = base64.b64decode(doc["publicKey"])
        self.version = doc["version"]
        self.sk = doc["sk"]
        if len(self.peer) != 32 or not self.version or not self.sk:
            raise RuntimeError("Aegis 公钥文档无效")
        self.outer = secrets.token_bytes(16)
        self.sid = ""
        self._transport("/xeapi/ad/listening/coin/center/coin/info", self._envelope({}), encrypted=True)
        self.ready = True

    def _envelope(self, form: dict) -> dict:
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        content = json.dumps(
            {"content": urllib.parse.urlencode(form), "queryString": "e_r=true"},
            separators=(",", ":"),
        ).encode()
        encryptor = Cipher(algorithms.AES(AEGIS_STATIC_KEY), modes.ECB()).encryptor()
        first = encryptor.update(_pkcs7(content)) + encryptor.finalize()
        prefix = secrets.token_bytes(16)
        mixed = bytes(value ^ prefix[i & 15] for i, value in enumerate(first))
        rotation = (prefix[0] & 15) % len(mixed)
        encryptor = Cipher(algorithms.AES(self.outer), modes.ECB()).encryptor()
        c = encryptor.update(_pkcs7(prefix + mixed[rotation:] + mixed[:rotation])) + encryptor.finalize()
        private = X25519PrivateKey.generate()
        pub = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        shared = private.exchange(X25519PublicKey.from_public_bytes(self.peer))
        prk = hmac.new(bytes(32), shared, hashlib.sha256).digest()
        key = hmac.new(prk, pub + b"\x01", hashlib.sha256).digest()[:16]
        nonce = secrets.token_bytes(12)
        sealed = AESGCM(key).encrypt(
            nonce, base64.b64encode(self.outer) + b"|android|" + self.sk.encode(), None
        )
        encryptor = Cipher(algorithms.AES(AEGIS_STATIC_KEY), modes.ECB()).encryptor()
        r = encryptor.update(_pkcs7((self.version + "|" + self.sid).encode())) + encryptor.finalize()
        return {
            "C": base64.urlsafe_b64encode(c).rstrip(b"=").decode(),
            "S": base64.b64encode(pub + nonce + sealed).decode(),
            "R": base64.b64encode(r).decode(),
        }

    def call(self, path: str, form: dict) -> dict:
        if not self.ready:
            self._bootstrap()
        return self._transport("/xeapi" + path, self._envelope(form), encrypted=True)


def _save_nightly(records: list[dict]) -> None:
    """把晚间补跑结果写到主仓库 state/indie_night.json，供第二天中午的推送引用。"""
    if not records:
        return
    try:
        os.makedirs(os.path.dirname(NIGHTLY_STATE), exist_ok=True)
        with open(NIGHTLY_STATE, "w", encoding="utf-8") as handle:
            json.dump(
                {"date": time.strftime("%Y-%m-%d"), "accounts": records},
                handle,
                ensure_ascii=False,
            )
    except OSError as exc:
        print("  [!] 保存晚间补跑结果失败：%s" % type(exc).__name__, flush=True)


def run(logger=print, dry_run: bool = False, indie_only: bool = False) -> Result:
    result = Result("netease")
    base = env("NETEASE_API_BASE")
    accounts = split_accounts(env("NETEASE_ACCOUNTS"), 2)
    accounts = [row for row in accounts if row[0]]
    if not base or not accounts:
        raise ConfigError("未配置 NETEASE_API_BASE 或 NETEASE_ACCOUNTS")

    result.ran = True
    nightly_records: list[dict] = []
    for index, (cookie, playlist_id) in enumerate(accounts, 1):
        if "MUSIC_U=" not in cookie:
            logger("  [账号%d] Cookie 缺少 MUSIC_U，跳过" % index)
            result.failed += 1
            result.warn("账号%d：Cookie 缺少 MUSIC_U，请重新复制" % index)
            continue
        account = NeteaseAccount(base, cookie, playlist_id, index)
        authed = True
        try:
            authed = account.run_indie_only() if indie_only else account.run()
        except Exception as exc:
            account.failed += 1
            logger("  [账号%d] 异常：%s" % (index, type(exc).__name__))
        if not authed:
            result.warn("账号%d：MUSIC_U 已失效，请重新登录网易云后更新 Secret" % index)
        result.ok += account.ok
        result.failed += account.failed
        for note in account.notes:
            result.detail("账号%d：%s" % (index, note))
        if not account.notes:
            result.detail("账号%d：任务完成" % index)
        if indie_only and account.nightly_record:
            nightly_records.append(account.nightly_record)
    if indie_only:
        _save_nightly(nightly_records)
    return result
