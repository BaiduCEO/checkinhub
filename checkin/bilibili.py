#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bilibili 每日任务：大会员签到/经验/权益、粉丝牌点亮、银瓜子换币、主站观看心跳、分享。"""

from __future__ import annotations

import hashlib
import re
import time
from urllib.parse import quote

import requests

from .common import ConfigError, Result, UA_PC, env, make_session, parse_lines

NAV = "https://api.bilibili.com/x/web-interface/nav"
SPI = "https://api.bilibili.com/x/frontend/finger/spi"
PGC_SIGN = "https://api.bilibili.com/pgc/activity/score/task/sign"
VIP_EXP = "https://api.bilibili.com/x/vip/experience/add"
VIP_PRIVILEGE = "https://api.bilibili.com/x/vip/privilege/my"
VIP_RECEIVE = "https://api.bilibili.com/x/vip/privilege/receive"
MANGA_REWARD = "https://manga.bilibili.com/twirp/user.v1.User/GetVipReward"
MEDAL_PANEL = "https://api.live.bilibili.com/xlive/app-ucenter/v1/fansMedal/panel"
LIKE_REPORT = "https://api.live.bilibili.com/xlive/app-ucenter/v1/like_info_v3/like/likeReportV3"
EXCHANGE_STATUS = "https://api.live.bilibili.com/pay/v1/Exchange/getStatus"
SILVER2COIN = "https://api.live.bilibili.com/pay/v1/Exchange/silver2coin"
RCMD = "https://api.bilibili.com/x/web-interface/index/top/rcmd"
HEARTBEAT = "https://api.bilibili.com/x/report/web/heartbeat"
COIN_STATUS = "https://api.bilibili.com/x/web-interface/archive/coins"
COIN_ADD = "https://api.bilibili.com/x/web-interface/coin/add"
COIN_EXP = "https://api.bilibili.com/x/web-interface/coin/today/exp"
SHARE = "https://api.bilibili.com/x/web-interface/share/add"

WBI_MIXIN = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
]

DELAY = max(0, int(env("BILIBILI_DELAY_MS", "2000") or 2000)) / 1000.0
MAX_LIGHT = int(env("BILIBILI_MAX_LIGHT", "40") or 40)
# 每日投币上限（枚）；到 6 级后不再投币
COIN_MAX = max(0, int(env("BILIBILI_COIN_MAX", "5") or 5))
COIN_STOP_LEVEL = 6
# 分享视频：该接口对非浏览器调用普遍返回 -403（账号级风控），只尝试一次、不重试；
# 收益是日常任务的经验，设 BILIBILI_SHARE=0 可关闭。
SHARE_ENABLED = (env("BILIBILI_SHARE", "1") or "1").strip().lower() not in ("0", "false", "off", "no")


def wbi_query(params: dict, img_key: str, sub_key: str) -> str:
    """WBI 签名：mixin 重排取 32 位，query 按 key 排序，w_rid=md5(query+mixin)。"""
    raw = img_key + sub_key
    mixin = "".join(raw[i] for i in WBI_MIXIN if i < len(raw))[:32]
    payload = dict(params)
    payload["wts"] = int(time.time())
    query = "&".join(
        "%s=%s" % (quote(str(key), safe=""), quote(str(value), safe=""))
        for key, value in sorted(payload.items())
    )
    return query + "&w_rid=" + hashlib.md5((query + mixin).encode("utf-8")).hexdigest()


def request(session: requests.Session, method: str, url: str, retry: int = 2, **kwargs) -> dict:
    for attempt in range(retry + 1):
        try:
            response = session.request(method, url, timeout=15, **kwargs)
            response.raise_for_status()
            return response.json()
        except Exception:
            if attempt >= retry:
                return {}
            time.sleep(1.0 + attempt)
    return {}


class BiliAccount:
    def __init__(self, sessdata: str, jct: str, index: int, dry_run: bool):
        self.index = index
        self.sessdata = sessdata
        self.jct = jct
        self.dry_run = dry_run
        self.mid = 0
        self.vip = False
        self.level = 0
        self.coins = 0
        self.buvid3 = ""
        self.img_key = ""
        self.sub_key = ""
        self._rcmd: list[dict] | None = None
        self.notes: list[str] = []
        self.session = make_session()
        self.cookie = "SESSDATA=%s; bili_jct=%s" % (sessdata, jct)

    def headers(self, referer: str = "https://www.bilibili.com/") -> dict:
        cookie = self.cookie
        if self.buvid3:
            cookie += "; buvid3=" + self.buvid3
        return {
            "User-Agent": UA_PC,
            "Referer": referer,
            "Origin": referer.rstrip("/"),
            "Cookie": cookie,
        }

    def api(self, method: str, url: str, referer: str = "https://www.bilibili.com/", **kwargs) -> dict:
        kwargs.setdefault("headers", self.headers(referer))
        data = request(self.session, method, url, **kwargs)
        time.sleep(DELAY)
        return data

    def bootstrap(self) -> bool:
        data = self.api("GET", NAV)
        if data.get("code") != 0 or not (data.get("data") or {}).get("isLogin"):
            print("  [账号%d] Cookie 无效或未登录（code=%s）" % (self.index, data.get("code")), flush=True)
            return False
        info = data["data"]
        self.mid = int(info.get("mid") or 0)
        self.vip = info.get("vipStatus") == 1
        self.level = int((info.get("level_info") or {}).get("current_level") or 0)
        wbi = info.get("wbi_img") or {}
        self.img_key = str(wbi.get("img_url", "")).rsplit("/", 1)[-1].split(".")[0]
        self.sub_key = str(wbi.get("sub_url", "")).rsplit("/", 1)[-1].split(".")[0]
        spi = self.api("GET", SPI)
        self.buvid3 = str((spi.get("data") or {}).get("b_3", ""))
        print(
            "  [账号%d] 登录成功 mid=%s 大会员=%s" % (self.index, self.mid, "是" if self.vip else "否"),
            flush=True,
        )
        return True

    def vip_privilege(self) -> None:
        if not self.vip:
            return
        # 漫画大会员礼包
        if not self.dry_run:
            self.api("POST", MANGA_REWARD, referer="https://manga.bilibili.com/", json={"reason_id": 1})
        data = self.api("GET", VIP_PRIVILEGE)
        for item in (data.get("data") or {}).get("list") or []:
            if item.get("recive_state") != 1:
                continue
            if self.dry_run:
                continue
            url = "%s?type=%s&platform=web&csrf=%s" % (VIP_RECEIVE, item.get("type"), self.jct)
            self.api("POST", url)
        print("  [账号%d] 大会员权益检查完成" % self.index, flush=True)

    def vip_misc(self) -> None:
        if not self.vip:
            return
        if not self.dry_run:
            sign = self.api("POST", PGC_SIGN, data={"csrf": self.jct})
            exp = self.api("POST", VIP_EXP, data={"csrf": self.jct})
            print(
                "  [账号%d] 大会员签到=%s 经验包=%s"
                % (self.index, describe(sign), describe(exp)),
                flush=True,
            )
            self.notes.append("大会员签到：%s，经验包：%s" % (describe(sign), describe(exp)))

    def medal_light(self) -> int:
        medals: list[dict] = []
        page = 1
        while page <= 20:
            data = self.api(
                "GET",
                MEDAL_PANEL,
                referer="https://live.bilibili.com/",
                params={"page": page, "page_size": 50},
            )
            payload = data.get("data") or {}
            batch = list(payload.get("list") or []) + list(payload.get("special_list") or [])
            if not batch:
                break
            medals.extend(batch)
            if len(batch) < 50:
                break
            page += 1

        targets = [
            medal
            for medal in medals
            if (medal.get("medal") or {}).get("is_lighted") == 0
            and (medal.get("room_info") or {}).get("living_status") == 1
        ]
        targets.sort(key=lambda item: (item.get("medal") or {}).get("level", 0))
        targets = targets[:MAX_LIGHT]
        if not targets:
            print("  [账号%d] 无需点亮的粉丝牌（未开播或已点亮）" % self.index, flush=True)
            self.notes.append("粉丝牌：今日无需点亮")
            return 0
        if self.dry_run:
            print("  [账号%d] [dry-run] 待点亮 %d 枚" % (self.index, len(targets)), flush=True)
            self.notes.append("粉丝牌：待点亮 %d 枚（dry-run）" % len(targets))
            return 0

        lit = 0
        for medal in targets:
            medal_info = medal.get("medal") or {}
            room_info = medal.get("room_info") or {}
            query = wbi_query(
                {
                    "anchor_id": medal_info.get("target_id"),
                    "click_time": 30,
                    "csrf": self.jct,
                    "room_id": room_info.get("room_id"),
                    "uid": self.mid,
                    "web_location": 444.8,
                },
                self.img_key,
                self.sub_key,
            )
            data = self.api("POST", LIKE_REPORT + "?" + query, referer="https://live.bilibili.com/")
            if data.get("code") == 0:
                lit += 1
                print(
                    "  [账号%d] 点亮 %s (Lv%s)" % (self.index, medal_info.get("medal_name", "?"), medal_info.get("level")),
                    flush=True,
                )
            else:
                print(
                    "  [账号%d] 点亮失败 %s code=%s" % (self.index, medal_info.get("medal_name", "?"), data.get("code")),
                    flush=True,
                )
        print("  [账号%d] 粉丝牌点亮 %d/%d（+亲密度）" % (self.index, lit, len(targets)), flush=True)
        self.notes.append("粉丝牌点亮 %d/%d 枚（+亲密度）" % (lit, len(targets)))
        return lit

    def silver_to_coin(self) -> None:
        status = (self.api("GET", EXCHANGE_STATUS, referer="https://live.bilibili.com/").get("data") or {})
        left = int(status.get("silver_2_coin_left") or 0)
        silver = int(status.get("silver") or 0)
        if left <= 0 or silver < 700:
            return
        if self.dry_run:
            return
        data = self.api(
            "POST",
            "%s?csrf=%s&platform=web" % (SILVER2COIN, self.jct),
            referer="https://live.bilibili.com/",
        )
        if data.get("code") == 0:
            print("  [账号%d] 银瓜子换硬币：成功（+1 硬币，余%s，今日可换%s次）" % (self.index, silver, left), flush=True)
            self.notes.append("银瓜子换硬币：成功（+1 硬币）")
        else:
            print("  [账号%d] 银瓜子换硬币：%s（+0 硬币，余%s，今日可换%s次）" % (self.index, describe(data), silver, left), flush=True)
            self.notes.append("银瓜子换硬币：%s（+0 硬币）" % describe(data))

    def recommendations(self) -> list[dict]:
        """首页推荐列表，缓存一次供观看与投币共用。"""
        if self._rcmd is None:
            # ps 超过 12 会被风控返回 -400
            data = self.api("GET", RCMD, params={"ps": 12})
            items = (data.get("data") or {}).get("item") or []
            self._rcmd = [item for item in items if isinstance(item, dict)]
        return self._rcmd

    def watch_video(self) -> None:
        items = self.recommendations()
        if not items:
            return
        item = items[0]
        aid = item.get("id")
        cid = item.get("cid")
        if not aid or not cid or self.dry_run:
            return
        beat = self.api(
            "POST",
            HEARTBEAT,
            data={
                "aid": aid,
                "cid": cid,
                "mid": self.mid,
                "start_ts": int(time.time()),
                "played_time": 0,
                "realtime": 0,
                "type": 3,
                "play_type": 1,
                "dt": 2,
                "csrf": self.jct,
            },
            referer="https://www.bilibili.com/video/av%s" % aid,
        )
        if beat.get("code") == 0:
            print("  [账号%d] 主站观看：成功（+5 经验）" % self.index, flush=True)
            self.notes.append("观看视频：成功（+5 经验）")
        else:
            print("  [账号%d] 主站观看：%s（+0 经验）" % (self.index, describe(beat)), flush=True)
            self.notes.append("观看视频：%s（+0 经验）" % describe(beat))

    def share_video(self) -> None:
        """分享首页推荐视频。

        实测 -403 多为临时风控：先像正常浏览一样打开首页拿到 buvid/b_nut，
        再分享；失败时换下一个推荐视频重试一次。71000 表示今天已分享过。
        """
        if not SHARE_ENABLED:
            return
        items = self.recommendations()
        if not items:
            print("  [账号%d] 无推荐视频，跳过分享" % self.index, flush=True)
            self.notes.append("分享：暂无推荐视频（+0 经验）")
            return
        if self.dry_run:
            return
        try:
            self.api("GET", "https://www.bilibili.com/", referer="https://www.bilibili.com/")
        except Exception:  # noqa: BLE001 - 首页打不开也继续尝试分享
            pass
        for item in items[:2]:
            aid = item.get("id")
            title = str(item.get("title") or "").strip()
            if not aid:
                continue
            data = self.api(
                "POST",
                SHARE,
                data={"aid": aid, "csrf": self.jct},
                referer="https://www.bilibili.com/video/av%s" % aid,
                retry=0,
            )
            code = data.get("code")
            if code == 0:
                print("  [账号%d] 分享成功：%s（+5 经验）" % (self.index, title or aid), flush=True)
                self.notes.append("分享视频：成功（+5 经验）")
                return
            if code == 71000:
                print("  [账号%d] 分享：今日已分享过" % self.index, flush=True)
                self.notes.append("分享视频：今日已分享过")
                return
            if code == -403:
                print("  [账号%d] 分享被风控拒绝（-403），换视频重试" % self.index, flush=True)
                continue
            print("  [账号%d] 分享失败：%s" % (self.index, describe(data)), flush=True)
            self.notes.append("分享视频：%s" % describe(data))
            return
        print("  [账号%d] 分享仍被风控拒绝，跳过当日分享" % self.index, flush=True)
        self.notes.append("分享视频：风控拒绝，已跳过")

    def coin_videos(self) -> None:
        """首页推荐视频投币，每天最多 COIN_MAX 枚；账号 6 级后停止。"""
        if COIN_MAX <= 0:
            return
        if self.level >= COIN_STOP_LEVEL:
            print("  [账号%d] 已 %d 级，不再自动投币（+0 经验）" % (self.index, self.level), flush=True)
            self.notes.append("投币：已 %d 级，不再自动投币（+0 经验）" % self.level)
            return
        # 投币经验每天上限 50（每枚 10 经验），已投过则只补差额
        raw_exp = self.api("GET", COIN_EXP).get("data")
        today_exp = int(raw_exp) if isinstance(raw_exp, (int, float)) else 0
        limit = min(COIN_MAX, max(0, (50 - today_exp) // 10))
        if limit <= 0:
            print("  [账号%d] 今日投币经验已满（%s/50），跳过（+0 经验）" % (self.index, today_exp), flush=True)
            self.notes.append("投币：今日经验已满（%s/50，+0 经验）" % today_exp)
            return
        items = self.recommendations()
        if not items:
            print("  [账号%d] 无推荐视频，跳过投币（+0 经验）" % self.index, flush=True)
            self.notes.append("投币：暂无推荐视频（+0 经验）")
            return

        for item in items:
            if self.coins >= limit:
                break
            bvid = item.get("bvid")
            if not bvid:
                continue
            # 已投过币的视频跳过；multiply 为已投枚数
            status = self.api("GET", COIN_STATUS, params={"bvid": bvid})
            if int((status.get("data") or {}).get("multiply") or 0) > 0:
                continue
            if self.dry_run:
                self.coins += 1
                print("  [账号%d] [dry-run] 将投币 %s" % (self.index, bvid), flush=True)
                continue
            payload = self.api(
                "POST",
                COIN_ADD,
                data={"bvid": bvid, "multiply": 1, "select_like": 0, "csrf": self.jct},
                referer="https://www.bilibili.com/video/" + bvid,
            )
            code = payload.get("code")
            if code == 0:
                self.coins += 1
                print("  [账号%d] 投币 %s (+10经验)" % (self.index, bvid), flush=True)
            elif code == 34005:
                print("  [账号%d] 今日投币已达上限，停止" % self.index, flush=True)
                break
            elif code == -111:
                print("  [账号%d] csrf 校验失败，检查 bili_jct" % self.index, flush=True)
                break
            else:
                print(
                    "  [账号%d] 投币失败 %s code=%s %s"
                    % (self.index, bvid, code, str(payload.get("message", ""))[:24]),
                    flush=True,
                )
        print(
            "  [账号%d] 本次投币 %d 枚（今日经验 %s/50，等级 %d）"
            % (self.index, self.coins, today_exp + self.coins * 10, self.level),
            flush=True,
        )
        if self.coins:
            self.notes.append("投币：%d 枚（+%d 经验）" % (self.coins, self.coins * 10))

    def run(self) -> int:
        if not self.bootstrap():
            return 1
        self.vip_privilege()
        self.vip_misc()
        self.medal_light()
        self.silver_to_coin()
        self.watch_video()
        self.share_video()
        self.coin_videos()
        return 0


def describe(payload: dict) -> str:
    code = payload.get("code")
    if code == 0:
        return "成功"
    if code in (69198, 69801, 69818):
        return "今日已完成"
    message = payload.get("message") or payload.get("msg") or ""
    if not payload:
        return "请求失败"
    return "code=%s %s" % (code, message[:30])


def parse_accounts(raw: str) -> list[tuple[str, str]]:
    """兼容三种写法：

    - SESSDATA值|bili_jct值
    - SESSDATA=值; bili_jct=值
    - 完整 Cookie 字符串（自动提取两个字段）
    """
    accounts: list[tuple[str, str]] = []
    for line in parse_lines(raw):
        if "|" not in line and "SESSDATA=" in line:
            sess = re.search(r"(?:^|;\s*)SESSDATA=([^;]+)", line)
            jct = re.search(r"(?:^|;\s*)bili_jct=([^;]+)", line, re.IGNORECASE)
            if sess:
                accounts.append((sess.group(1).strip(), jct.group(1).strip() if jct else ""))
            continue
        parts = [part.strip() for part in line.split("|")]
        sessdata = parts[0]
        jct = parts[1] if len(parts) > 1 else ""
        for prefix in ("SESSDATA=", "sessdata="):
            if sessdata.startswith(prefix):
                sessdata = sessdata[len(prefix):]
        for prefix in ("bili_jct=", "BILI_JCT="):
            if jct.startswith(prefix):
                jct = jct[len(prefix):]
        accounts.append((sessdata.strip(), jct.strip()))
    return [(sessdata, jct) for sessdata, jct in accounts if sessdata and jct]


def run(logger=print, dry_run: bool = False) -> Result:
    result = Result("bilibili")
    accounts = parse_accounts(env("BILIBILI_ACCOUNTS"))
    if not accounts:
        raise ConfigError("未配置 BILIBILI_ACCOUNTS")

    result.ran = True
    for index, (sessdata, jct) in enumerate(accounts, 1):
        account = BiliAccount(sessdata, jct, index, dry_run)
        try:
            if account.run() == 0:
                result.ok += 1
                for note in account.notes:
                    result.detail("账号%d：%s" % (index, note))
                if not account.notes:
                    result.detail("账号%d：任务完成" % index)
            else:
                result.failed += 1
                result.warn("账号%d：SESSDATA 或 bili_jct 已失效，请重新登录后更新 Secret" % index)
        except Exception as exc:
            result.failed += 1
            logger("  [账号%d] 异常：%s" % (index, exc))
            result.detail("账号%d：执行异常" % index)
    return result
