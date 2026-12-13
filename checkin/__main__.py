#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""命令行入口：python -m checkin [all|workbuddy|tieba|bilibili|netease]"""

from __future__ import annotations

import argparse
import os
import sys

from . import bilibili, netease, push, tieba
from .common import STATE_DIR, ConfigError, Result, banner, env, setup_stdout
from .workbuddy import refresh as workbuddy_refresh
from .workbuddy import run as workbuddy_run

PLATFORMS = ("workbuddy", "tieba", "bilibili", "netease")


def configured(platform: str) -> bool:
    if platform == "workbuddy":
        return bool(env("WORKBUDDY_REFRESH_TOKEN")) or os.path.exists(
            os.path.join(STATE_DIR, "workbuddy_tokens.json")
        )
    if platform == "tieba":
        return bool(env("TIEBA_BDUSS"))
    if platform == "bilibili":
        return bool(env("BILIBILI_ACCOUNTS"))
    if platform == "netease":
        return bool(env("NETEASE_API_BASE")) and bool(env("NETEASE_ACCOUNTS"))
    return False


def show_status() -> None:
    print("平台配置状态：", flush=True)
    for platform in PLATFORMS:
        print("  %-10s %s" % (platform, "已配置" if configured(platform) else "未配置（将跳过）"), flush=True)


def run_platform(platform: str, dry_run: bool, query_only: bool, indie_only: bool = False) -> Result:
    if platform == "workbuddy":
        return workbuddy_run(dry_run=dry_run, query_only=query_only)
    if platform == "tieba":
        return tieba.run(dry_run=dry_run)
    if platform == "bilibili":
        return bilibili.run(dry_run=dry_run)
    if platform == "netease":
        return netease.run(dry_run=dry_run, indie_only=indie_only)
    raise ValueError("未知平台: %s" % platform)


def main(argv: list[str] | None = None) -> int:
    setup_stdout()
    parser = argparse.ArgumentParser(description="CheckinHub 多平台每日签到")
    parser.add_argument(
        "platforms",
        nargs="*",
        default=["all"],
        help="all / workbuddy / tieba / bilibili / netease，支持逗号分隔",
    )
    parser.add_argument("--list", action="store_true", help="只显示配置状态")
    parser.add_argument("--dry-run", action="store_true", help="只读任务，不发送写请求")
    parser.add_argument("--query", action="store_true", help="WorkBuddy 只查询，不做任务")
    parser.add_argument("--refresh", action="store_true", help="只刷新 WorkBuddy Token")
    parser.add_argument("--indie-only", action="store_true", help="网易云只跑小众听歌补跑，不跑其他任务")
    parser.add_argument("--no-push", action="store_true", help="本次不发送 Server酱推送")
    parser.add_argument("--push", action="store_true", help="强制发送 Server酱每日汇总")
    args = parser.parse_args(argv)

    if args.list:
        show_status()
        return 0

    if args.refresh:
        banner("WorkBuddy Token 续期")
        updated = workbuddy_refresh()
        print("已续期 %d 个账号" % updated if updated else "没有可续期的账号", flush=True)
        return 0

    selected: list[str] = []
    for raw in args.platforms:
        for name in (part.strip() for part in raw.split(",") if part.strip()):
            if name == "all":
                selected = list(PLATFORMS)
                break
            if name not in PLATFORMS:
                parser.error("未知平台: %s" % name)
            if name not in selected:
                selected.append(name)
        if selected == list(PLATFORMS):
            break

    results: list[Result] = []
    for platform in selected:
        banner("▶ %s" % platform)
        if not configured(platform):
            print("未配置，跳过", flush=True)
            results.append(Result(platform, skipped=True))
            continue
        try:
            results.append(run_platform(platform, args.dry_run, args.query, args.indie_only))
        except ConfigError as exc:
            print("未配置，跳过（%s）" % exc, flush=True)
            results.append(Result(platform, skipped=True))
        except Exception as exc:
            print("%s 执行失败：%s" % (platform, exc), flush=True)
            failed = Result(platform, ran=True, failed=1)
            results.append(failed)

    banner("汇总")
    exit_code = 0
    for result in results:
        if result.skipped:
            print("  %-10s 跳过" % result.platform, flush=True)
            continue
        print("  %-10s 成功 %d / 失败 %d" % (result.platform, result.ok, result.failed), flush=True)
        for line in result.details:
            print("    - %s" % line, flush=True)
        if result.ran and result.ok == 0 and result.failed > 0:
            exit_code = 1

    # 昨晚的晚间补跑结果作为汇总里的独立一项展示
    if any(result.platform == "netease" and result.ran for result in results):
        note = push.nightly_note()
        if note:
            print("  %s" % note, flush=True)

    # 只读查询（--query）不推送每日汇总；显式 --push 时除外；晚上补跑用 --no-push 静默
    if not args.dry_run and not args.no_push and (not args.query or args.push):
        push.push_daily(results, force=args.push)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
