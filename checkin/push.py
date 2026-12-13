#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Server酱每日汇总推送。

只发送统计结果和需要处理的问题，不包含任何 Cookie、Token 或账号密码。
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

import requests

from .common import ROOT, TIMEOUT, Result, env

SERVERCHAN_URL = "https://sctapi.ftqq.com/%s.send"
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
        target = int(row.get("target") or 0)
        amount = int(row.get("amount") or 0)
        if row.get("error"):
            parts.append("账号%s %s" % (index, row["error"]))
        elif done:
            parts.append("账号%s 完成 %d/%d 次（+%d 云贝）" % (index, done, target, amount))
        elif row.get("hit_limit"):
            parts.append("账号%s 今日已达上限" % index)
        else:
            parts.append("账号%s 未完成" % index)
    if not parts:
        return ""
    return "昨日小众听歌晚间补跑：" + "；".join(parts)


def enabled() -> bool:
    """配置了 SendKey，并且本次运行被标记为需要推送时才发送。"""
    if not env("SERVERCHAN_SENDKEY"):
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


def send(title: str, body: str) -> bool:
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


def push_daily(results: list[Result], force: bool = False) -> bool:
    """推送每日汇总；没有任何平台实际运行时直接跳过。"""
    if not any(result.ran for result in results):
        return False
    if not force and not enabled():
        return False
    if not env("SERVERCHAN_SENDKEY"):
        print("未配置 SERVERCHAN_SENDKEY，跳过推送", flush=True)
        return False
    title, body = build_summary(results)
    return send(title, body)
