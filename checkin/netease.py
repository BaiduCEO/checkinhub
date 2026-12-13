#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""网易云每日任务：黑胶乐签、会员任务奖励、云贝签到、听歌打卡、免费听、可选小众听歌。

加解密由外部 api-enhanced 实例完成，本模块只做 HTTP 调度；小众听歌的 eapi
上报在本地用 cryptography 加密，不需要给 api-enhanced 加模块。
"""

from __future__ import annotations

import hashlib
import json
import random
import time

from .common import ConfigError, Result, env, make_session, split_accounts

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

    def indie_listen(self) -> None:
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
            return
        # 服务端每次下发的推荐歌单长度不固定（常见 4-10 首），当天做满即止；
        # 第一次拉到几首就做几首，所以实际完成数会少于每日上限 10 首。
        recommended = len(songs)
        target = min(recommended, INDIE_LISTEN_TIMES)
        print("  [账号%d] 小众听歌：本次推荐 %d 首（每日上限 %d 首）" % (
            self.index, recommended, INDIE_LISTEN_TIMES), flush=True)
        done = 0
        hit_limit = False
        for song in songs:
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
        self.free_listen()
        self.indie_listen()
        return True

    def run_indie_only(self) -> bool:
        """只补跑小众听歌（晚上补跑用）；返回 False 表示 Cookie 已失效。"""
        payload = self.account_info()
        if not isinstance(payload, dict) or not (payload.get("account") or payload.get("profile")):
            return False
        self.indie_listen()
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


def run(logger=print, dry_run: bool = False, indie_only: bool = False) -> Result:
    result = Result("netease")
    base = env("NETEASE_API_BASE")
    accounts = split_accounts(env("NETEASE_ACCOUNTS"), 2)
    accounts = [row for row in accounts if row[0]]
    if not base or not accounts:
        raise ConfigError("未配置 NETEASE_API_BASE 或 NETEASE_ACCOUNTS")

    result.ran = True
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
    return result
