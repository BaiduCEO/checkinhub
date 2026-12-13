#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WorkBuddy 平台入口。"""

from __future__ import annotations

from ..common import ConfigError, Result
from .auth import load_access_tokens, refresh_all
from .tasks import run_account


def run(logger=print, dry_run: bool = False, query_only: bool = False) -> Result:
    result = Result("workbuddy")
    tokens = load_access_tokens(logger)
    if not tokens:
        raise ConfigError("未配置 WORKBUDDY_REFRESH_TOKEN")

    result.ran = True
    for index, token in enumerate(tokens, 1):
        try:
            summary = run_account(index, token, query_only=query_only)
        except Exception as exc:
            result.failed += 1
            logger("  [账号%d] 异常：%s" % (index, exc))
            result.warn("账号%d：执行失败，若为登录问题请重新运行 Token 脚本更新 Secret" % index)
            continue
        if summary.get("auth_failed"):
            result.failed += 1
            result.warn("账号%d：登录已失效（HTTP 401），请重新登录 WorkBuddy 并更新 Token" % index)
            logger("  [账号%d] 登录已失效，需重新登录后更新 Token" % index)
            continue
        result.ok += 1
        result.detail(
            "账号%d：任务完成 %s/%s，等级 %s"
            % (index, summary.get("done", 0), summary.get("total", 0), summary.get("level", "?"))
        )
        groups = summary.get("credit_groups") or []
        for group in groups:
            if group.get("total") == "0":
                continue
            result.detail(
                "账号%d：%s 剩 %s/总 %s"
                % (index, group.get("name", "积分"), group.get("remain", "?"), group.get("total", "?"))
            )
        credits = summary.get("credits")
        if credits not in (None, "?"):
            result.detail(
                "账号%d：积分合计 %s，连签 %s 天"
                % (index, credits, summary.get("streak", "?"))
            )
        sign_credit = summary.get("sign_credit")
        if sign_credit not in (None, "?"):
            result.detail("账号%d：今日签到 +%s 积分" % (index, sign_credit))
        gain = summary.get("credit_gain")
        if gain is not None:
            activity = summary.get("activity_credit")
            if activity is not None:
                result.detail(
                    "账号%d：今日活动积分 %+d（积分净增 %+d）" % (index, activity, gain)
                )
            else:
                result.detail("账号%d：今日积分净增 %+d" % (index, gain))
        logger(
            "  [账号%d] 任务 %s/%s，等级 %s"
            % (index, summary.get("done", 0), summary.get("total", 0), summary.get("level", "?"))
        )
    return result


def refresh(logger=print) -> int:
    return refresh_all(logger)
