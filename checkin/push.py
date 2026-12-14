#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日汇总推送：支持 Qmsg酱(QQ) 与 Server酱(微信)，可同时配置。

只发送统计结果和需要处理的问题，不包含任何 Cookie、Token 或账号密码。
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone

import requests

from .common import ROOT, TIMEOUT, Result, env

SERVERCHAN_URL = "https://sctapi.ftqq.com/%s.send"
QMSG_URL = "https://qmsg.zendee.cn/v3/jsend/%s"
BEIJING = timezone(timedelta(hours=8))

PLATFORM_NAMES = {
    "workbuddy": "WorkBuddy",
    "tieba": "百度贴吧",
    "bilibili": "B站",
    "netease": "网易云音乐",
}


def nightly_note(now: datetime | None = None) -> str:
    """读取昨晚的小众听歌补跑记录；只有补跑发生在昨天时才返回摘要。"""
    now = now or datetime.now(BEIJING)
    path = os.path.join(ROOT, "state", "indie_night.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    if str(data.get("date") or "") != yesterday:
        return ""
    parts = []
    for row in data.get("accounts") or []:
        if not isinstance(row, dict):
            continue
        index = row.get("index")
        done = int(row.get("done") or 0)
        amount = int(row.get("amount") or 0)
        prefix = "账号%s：昨日小众听歌晚间补跑：" % index
        if row.get("error"):
            parts.append(prefix + str(row["error"]))
        elif done:
            parts.append(prefix + "完成 %d 次（+%d 云贝）" % (done, amount))
        elif row.get("hit_limit"):
            parts.append(prefix + "今日已达上限")
        else:
            parts.append(prefix + "未完成")
    return "；".join(parts)


def enabled() -> bool:
    """配置了任一推送渠道，并且本次运行被标记为需要推送时才发送。"""
    if not (env("QMSG_KEY") or env("SERVERCHAN_SENDKEY")):
        return False
    return env("CHECKIN_PUSH").lower() in ("1", "true", "yes", "on")


def build_summary(results: list[Result], now: datetime | None = None) -> tuple[str, str]:
    """生成 (标题, Markdown 正文)。标题控制在 Server酱的 32 字以内。"""
    now = now or datetime.now(BEIJING)
    issues = [
        (PLATFORM_NAMES.get(result.platform, result.platform), warning)
        for result in results
        for warning in result.warnings
    ]
    title = "CheckinHub 每日汇总 %s%s" % (now.strftime("%m-%d"), " 需处理" if issues else "")
    heading = "## CheckinHub 每日汇总%s" % ("（需要处理）" if issues else "")

    lines = [
        heading,
        "",
        "时间：%s（北京时间）" % now.strftime("%Y-%m-%d %H:%M"),
        "",
    ]

    if issues:
        lines.append("### 需要处理")
        lines.append("")
        for index, (name, warning) in enumerate(issues, 1):
            lines.append("%d. %s %s" % (index, name, warning))
        lines.append("")
        lines.append("---")
        lines.append("")

    for result in results:
        lines.append("### %s" % PLATFORM_NAMES.get(result.platform, result.platform))
        lines.append("")
        if result.skipped:
            lines.append("- 未配置，已跳过")
        elif result.details:
            for detail in result.details:
                lines.append("- %s" % detail)
            if result.platform == "netease":
                note = nightly_note(now)
                if note:
                    lines.append("- %s" % note)
            if result.failed and not result.warnings:
                lines.append("- 有 %d 项失败，详见运行日志" % result.failed)
        elif result.failed:
            lines.append(
                "- 有 %d 项失败，%s"
                % (result.failed, "见上方需要处理" if result.warnings else "详见运行日志")
            )
        else:
            lines.append("- 已完成")
        lines.append("")

    lines.append("由 CheckinHub 自动发送")
    return title, "\n".join(lines)


def _strip_for_qmsg(text: str) -> str:
    """Qmsg 会拒绝含 URL / IPv4 / 连续长数字的消息，这里做体检清洗。

    - 去掉 Markdown 标记（#、-、---）
    - 去掉 URL 与 IPv4
    - 把 5 位及以上的连续数字串改成中间加空格，规避「连续数字」检测
      （主要针对手机号/QQ号/订单号这类；年份、积分、时间等短数字保留，可读性更好）。
    """
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "", text)
    text = re.sub(r"(?m)^\s*#{1,6}\s*", "", text)
    text = re.sub(r"(?m)^\s*-{3,}\s*$", "", text)
    text = re.sub(r"(?m)^\s*-\s*", "· ", text)
    text = re.sub(r"\d{5,}", lambda m: " ".join(m.group(0)), text)
    lines = [ln.rstrip() for ln in text.splitlines()]
    out: list[str] = []
    for ln in lines:
        if ln.strip() == "" and out and out[-1].strip() == "":
            continue
        out.append(ln)
    return "\n".join(out).strip()


def send_qmsg(title: str, body: str) -> bool:
    """通过 Qmsg酱 推送到 QQ 单聊。成功标志 success === true。"""
    key = env("QMSG_KEY")
    if not key:
        return False
    content = "%s\n%s" % (title, _strip_for_qmsg(body))
    try:
        response = requests.post(
            QMSG_URL % key,
            json={"msg": content},
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        print("Qmsg 推送失败：%s" % exc, flush=True)
        return False
    if payload.get("success") is True:
        print("已推送 Qmsg(QQ)：%s" % title, flush=True)
        return True
    print(
        "Qmsg 推送失败：%s" % (payload.get("message") or payload),
        flush=True,
    )
    return False


def send_serverchan(title: str, body: str) -> bool:
    """通过 Server酱 推送到微信。成功标志 code === 0。"""
    key = env("SERVERCHAN_SENDKEY")
    if not key:
        return False
    try:
        response = requests.post(
            SERVERCHAN_URL % key,
            data={"title": title, "desp": body},
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        print("Server酱推送失败：%s" % exc, flush=True)
        return False
    if payload.get("code") == 0:
        print("已推送 Server酱：%s" % title, flush=True)
        return True
    print(
        "Server酱推送失败：code=%s %s" % (payload.get("code"), payload.get("message", "")),
        flush=True,
    )
    return False


def send(title: str, body: str) -> bool:
    """向所有已配置的渠道推送；只要有一个成功即视为成功。"""
    ok = False
    if env("QMSG_KEY"):
        ok = send_qmsg(title, body) or ok
    if env("SERVERCHAN_SENDKEY"):
        ok = send_serverchan(title, body) or ok
    return ok


def push_daily(results: list[Result], force: bool = False) -> bool:
    """推送每日汇总；没有任何平台实际运行时直接跳过。"""
    if not any(result.ran for result in results):
        return False
    if not force and not enabled():
        return False
    if not (env("QMSG_KEY") or env("SERVERCHAN_SENDKEY")):
        print("未配置 QMSG_KEY 或 SERVERCHAN_SENDKEY，跳过推送", flush=True)
        return False
    title, body = build_summary(results)
    return send(title, body)
