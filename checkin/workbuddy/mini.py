#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小程序通道任务：Sequential_Tasks_1..7。

移植自 L0NE-6/WorkBuddy-Daily（MIT）的 mp 通道实现，按本地 Api 适配：
任务列表/接受必须带小程序头（X-Client-Platform: miniprogram），判据事件走
codebuddy.cn 的小程序埋点；对话类事件按上游实测的 45 秒真人节奏上报，
否则进度会被服务端整体回滚。

调用入口：run(api, log)，任务未下发时逐项跳过，不影响其他任务。
"""

from __future__ import annotations

import hashlib
import os
import random
import time
import uuid

import requests

from .client import Api

BASE = "https://www.workbuddy.cn"
CBDOMAIN = "https://www.codebuddy.cn"

MP_HEADER = {
    "X-Client-Platform": "miniprogram",
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 14; MicroMessenger/8.0.49 WeChat/0.8.0 "
        "MiniProgramEnv/android; wkbrowser xweb)"
    ),
}
MP_REPORT_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json",
    "X-Client-Product": "workbuddy-mp",
    "X-Client-Version": "2.4.0",
    "X-Client-Platform": "mp-weixin",
    "X-Platform": "wechatmp",
}

# 小程序对话判据的“真人节奏”：上游实测 45 秒间隔逐条上报才不会被判无效。
MP_CHAT_GAP = max(0.0, float(os.environ.get("WORKBUDDY_MP_GAP", "45") or 45))
WRITE_GAP = 1.5
MP_TARGET_WAIT_ROUNDS = 30
MP_TARGET_WAIT_SECONDS = 2.5
MP_EXPERT_CATEGORY = "16-BackToSchool"
MP_EXPERT_FALLBACK = {"WorkspaceBuilder": {"id": "WorkspaceBuilder", "name": "工作台搭建师"}}

TASKS = {
    "Sequential_Tasks_1": ("小程序对话", 1, True),
    "Sequential_Tasks_2": ("小程序专家对话", 1, False),
    "Sequential_Tasks_3": ("小程序对话5次", 5, True),
    "Sequential_Tasks_4": ("小程序定时任务", 1, False),
    "Sequential_Tasks_5": ("小程序GLM5.2", 1, True),
    "Sequential_Tasks_6": ("小程序对话10次", 10, True),
    "Sequential_Tasks_7": ("PC灵感功能", 1, False),
}


def _new_conversation_id() -> str:
    return str(uuid.uuid4())


def _new_message_id() -> str:
    """官方消息/请求级 ID：32 hex，前 48 bit 为毫秒时间戳。"""
    return "%012x%s" % (int(time.time() * 1000), uuid.uuid4().hex[:20])


def mp_machine_id(uid: str) -> str:
    digest = hashlib.md5(("mp:%s" % uid).encode()).hexdigest()
    return "%s-%s-%s-%s-%s" % (digest[:8], digest[8:12], digest[12:16], digest[16:20], digest[20:32])


def mp_base(uid: str, nick: str) -> dict:
    """小程序埋点公共指纹（对齐官方源码 2.4.0 口径）。"""
    return {
        "timestamp": int(time.time() * 1000),
        "ideType": "WorkBuddy_MP",
        "ideVersion": "2.4.0",
        "extName": "workbuddy-mp",
        "extVersion": "2.4.0",
        "product": "SaaS",
        "ideName": "wx_app_cloud",
        "platform": "mini_program",
        "source": "mini_program",
        "os": "android",
        "osVersion": "14",
        "arch": "arm64",
        "machineId": mp_machine_id(uid),
        "timezone": "Asia/Shanghai",
        "userId": uid,
        "userNickname": nick,
    }


def mp_chat_event(conv_id: str, activity_id: str | None = None) -> dict:
    conv_id = conv_id or _new_conversation_id()
    rid = _new_message_id()
    event = {
        "eventCode": "chat_request_send",
        "mode": "chat",
        "inputLength": 12,
        "isPlan": False,
        "isAutoExecuteTerminal": False,
        "isAutoModify": False,
        "codebaseEnable": False,
        "maxToken": 0,
        "maxSteps": 500,
        "temperature": 0,
        "maxRetries": 0,
        "mentionContexts": [],
        "knowledgeId": [],
        "knowledgeName": [],
        "codebaseId": "",
        "mentionContextCount": 0,
        "command": "",
        "recommendId": "",
        "skillId": "",
        "skillCount": 0,
        "totalCount": 0,
        "requestId": rid,
        "traceId": rid,
        "rootRequestId": rid,
        "parentConversationId": conv_id,
        "conversationId": conv_id,
        "messageId": "msg-" + rid[-8:],
        "agentName": "mp",
        "agentType": "main",
        "codebuddy.session_id": conv_id,
        "codebuddy.conversation_request_id": rid,
    }
    if activity_id:
        event["activityId"] = activity_id
    return event


def mp_model_chat_event(conv_id: str, model_id: str = "glm-5.2", model_name: str = "GLM-5.2") -> dict:
    event = mp_chat_event(conv_id)
    event["requestModelId"] = model_id
    event["requestModelName"] = model_name
    return event


def mp_mini_expert_event(uid: str, nick: str, expert_id: str, expert_name: str) -> dict:
    """Sequential_Tasks_2 判据：mp 指纹 expert_actual_use（不带 activityId/conversationId）。"""
    return {
        "eventCode": "expert_actual_use",
        "timestamp": int(time.time() * 1000),
        "reportDelay": 0,
        "ideName": "wx_app_cloud",
        "ideType": "WorkBuddy_MP",
        "extName": "workbuddy-mp",
        "extVersion": "2.2.8",
        "product": "SaaS",
        "source": "mini_program",
        "os": "android",
        "osVersion": "14",
        "arch": "arm64",
        "timezone": "Asia/Shanghai",
        "machineId": mp_machine_id(uid),
        "userId": uid,
        "id": expert_id,
        "name": expert_id,
        "expertTitle": expert_name,
        "type": "send_message",
        "characterCount": 12,
        "expertType": "agent",
    }


def mp_playbook_events(case_id: str = "01-ProductDesign", case_name: str = "产品设计") -> list[dict]:
    """Sequential_Tasks_7 判据：mp 指纹 playbook_cta_click + playbook_prompt_send。"""
    conv = _new_conversation_id()
    base = {
        "id": case_id,
        "name": case_name,
        "type": "document",
        "categoryId": "",
        "categoryName": "",
        "skills": "",
        "skillNames": "",
    }
    click = dict(base, eventCode="playbook_cta_click", source="discover", position=1, extVersion="2.2.8")
    send = dict(
        base,
        eventCode="playbook_prompt_send",
        source="discover",
        promptLength=96,
        isOfficial=1,
        conversationId=conv,
        extVersion="2.2.8",
    )
    return [click, send]


def mp_report(api: Api, events: list[dict]) -> int:
    """以小程序指纹向 codebuddy.cn /v2/report 批量上报（裸数组）。"""
    base = mp_base(api.uid, api.nick)
    payload = []
    for event in events:
        row = dict(base)
        row.update(event)
        payload.append(row)
    headers = dict(MP_REPORT_HEADERS)
    headers["Authorization"] = api.session.headers.get("Authorization", "")
    if api.uid:
        headers["X-User-Id"] = api.uid
    try:
        session = requests.Session()
        session.trust_env = False
        response = session.post(
            CBDOMAIN + "/v2/report", json=payload, headers=headers, timeout=20, verify=False
        )
        return response.status_code
    except Exception:
        return 0


def _mp_task_row(api: Api, code: str) -> dict | None:
    payload = api.get_json("/v2/activity/growth/tasks", headers=MP_HEADER, timeout=25)
    for task in (payload.get("data") or {}).get("tasks", []):
        if task.get("task_code") == code:
            return task
    return None


def _mp_prog(api: Api, code: str) -> tuple[str | None, int | None, int | None]:
    row = _mp_task_row(api, code)
    if row is None:
        return None, None, None
    progress = row.get("progress") or {}
    return row.get("accept_status", ""), progress.get("current"), progress.get("target")


def _mp_accept(api: Api, code: str, log) -> tuple[bool, str]:
    payload = api.post_json(
        "/v2/activity/growth/tasks/accept", json={"task_codes": [code]}, headers=MP_HEADER, timeout=20
    )
    results = (payload.get("data") or {}).get("results") or []
    status = str((results[0].get("status") or "")) if results else str(payload.get("msg") or "")
    message = str((results[0].get("message") or "")) if results else ""
    if status in ("accepted", "already_accepted"):
        return True, ""
    log("      accept %s: %s %s" % (code, status or "无返回", message[:50]))
    return False, message


def _mp_claim(api: Api, code: str, log) -> None:
    payload = api.post_json(
        "/activity/growth/tasks/%s/claim" % code, json={}, headers=MP_HEADER, timeout=20
    )
    data = payload.get("data") or {}
    if payload.get("code") in (0, 200, None) and payload:
        if data.get("already_claimed"):
            log("   领奖[%s]: 已领过" % code)
        else:
            log(
                "   领奖[%s]: +%s积分+%s能量"
                % (code, data.get("credit", "?"), data.get("energy", "?"))
            )
        return
    log("   领奖[%s]: %s" % (code, str(payload.get("msg") or "领取失败")[:50]))


def _wait_target(api: Api, code: str, label: str, log):
    for _ in range(MP_TARGET_WAIT_ROUNDS):
        time.sleep(MP_TARGET_WAIT_SECONDS)
        status, current, target = _mp_prog(api, code)
        if status in ("completed", "claimed"):
            return status, current, target
        if target is not None and target > 0:
            return status, current, target
    log("   %s: target 仍未下发，留待下一轮" % label)
    return None


def _mp_pick_expert(api: Api) -> tuple[str, str]:
    body = {
        "edition_mode": "all,domestic",
        "page": 1,
        "page_size": 20,
        "sort_by": "use_count",
        "sort_order": "desc",
        "categories": [MP_EXPERT_CATEGORY],
        "expert_type": "agent",
    }
    try:
        response = api.session.post(
            CBDOMAIN + "/v2/operation-platform/market/expert/list",
            json=body,
            timeout=20,
            verify=False,
        )
        for expert in ((response.json().get("data") or {}).get("experts") or []):
            expert_id = expert.get("expert_id")
            if not expert_id:
                continue
            display = expert.get("display_name_zh") or {}
            name = (display.get("zh") if isinstance(display, dict) else display) or expert_id
            return expert_id, name
    except Exception:
        pass
    for expert_id, info in MP_EXPERT_FALLBACK.items():
        return expert_id, info["name"]
    return "", ""


def _chat_events(activity_id: str | None = None):
    def factory(_index: int) -> list[dict]:
        return [mp_chat_event(_new_conversation_id(), activity_id=activity_id)]

    return factory


def _do_task(
    api: Api,
    code: str,
    label: str,
    log,
    events_fn,
    target: int,
    pace: bool = False,
) -> None:
    """小程序任务通用流程：查询 → accept → 判据上报 → 回读 → 领奖。"""
    row = _mp_task_row(api, code)
    if row is None:
        log("   %s: 小程序口径未下发该任务，跳过" % label)
        return
    if row.get("locked"):
        unlock = str(row.get("valid_start") or "见任务页")[:10]
        log("   %s: 未到上线时间（解锁 %s），跳过" % (label, unlock))
        return
    status = row.get("accept_status", "")
    progress = row.get("progress") or {}
    current, goal = progress.get("current"), progress.get("target")
    if status in ("completed", "claimed"):
        if status == "completed":
            _mp_claim(api, code, log)
        else:
            log("   %s: 已领取，跳过" % label)
        return
    if status == "not_accepted":
        accepted, message = _mp_accept(api, code, log)
        if not accepted:
            if "locked until" in message:
                log("   %s: 今日未解锁，下次运行自动推进" % label)
            else:
                log("   %s: accept 失败，跳过" % label)
            return
        time.sleep(WRITE_GAP)
        status, current, goal = _mp_prog(api, code)
        if status in ("completed", "claimed"):
            if status == "completed":
                _mp_claim(api, code, log)
            else:
                log("   %s: 已领取，跳过" % label)
            return
    if goal is None or goal <= 0:
        state = _wait_target(api, code, label, log)
        if state is None:
            return
        status, current, goal = state
        if status in ("completed", "claimed"):
            if status == "completed":
                _mp_claim(api, code, log)
            else:
                log("   %s: 已领取，跳过" % label)
            return
    current = current or 0
    if goal is None or goal <= 0:
        log("   %s: target 无效，跳过" % label)
        return
    need = max(1, goal - current)
    try:
        sent = 0
        for index in range(need):
            if pace and MP_CHAT_GAP > 0:
                time.sleep(MP_CHAT_GAP + random.uniform(0, min(10.0, MP_CHAT_GAP * 0.25)))
            events = events_fn(index)
            mp_report(api, events)
            sent += len(events)
            if index < need - 1 and not pace:
                time.sleep(WRITE_GAP)
        log("   %s: 判据已上报（%d 次 / %d 个事件，目标 %s）" % (label, need, sent, goal))
        time.sleep(2.5)
        status, current, goal = _mp_prog(api, code)
        if status in ("completed", "claimed"):
            log("   %s: 已完成 %s/%s" % (label, current, goal))
            if status == "completed":
                _mp_claim(api, code, log)
        else:
            log("   %s: %s %s/%s（服务端暂未关联）" % (label, status, current, goal))
    except Exception as exc:
        log("   %s: 失败 %s" % (label, str(exc)[:60]))


def t_sequential_tasks_1(api: Api, log) -> None:
    _do_task(api, "Sequential_Tasks_1", "小程序对话", log, _chat_events(), 1, pace=True)


def t_sequential_tasks_2(api: Api, log) -> None:
    expert_id, expert_name = _mp_pick_expert(api)

    def factory(_index: int) -> list[dict]:
        return [mp_mini_expert_event(api.uid, api.nick, expert_id, expert_name)]

    _do_task(api, "Sequential_Tasks_2", "小程序专家对话", log, factory, 1)


def t_sequential_tasks_3(api: Api, log) -> None:
    _do_task(api, "Sequential_Tasks_3", "小程序对话5次", log, _chat_events(), 5, pace=True)


def t_sequential_tasks_4(api: Api, log) -> None:
    def factory(_index: int) -> list[dict]:
        # 官方小程序源码口径：automated_task_create_suc，不带 schedule/rrule 对象
        return [
            {
                "eventCode": "automated_task_create_suc",
                "mode": "CLOUD",
                "name": "每日读书提醒",
                "source": "manually",
                "skills": "",
                "skillCount": 0,
                "scheduleType": "daily",
            }
        ]

    _do_task(api, "Sequential_Tasks_4", "小程序定时任务", log, factory, 1)


def t_sequential_tasks_5(api: Api, log) -> None:
    def factory(_index: int) -> list[dict]:
        return [mp_model_chat_event(_new_conversation_id())]

    _do_task(api, "Sequential_Tasks_5", "小程序GLM5.2", log, factory, 1, pace=True)


def t_sequential_tasks_6(api: Api, log) -> None:
    _do_task(api, "Sequential_Tasks_6", "小程序对话10次", log, _chat_events(), 10, pace=True)


def t_sequential_tasks_7(api: Api, log) -> None:
    def factory(_index: int) -> list[dict]:
        return mp_playbook_events()

    _do_task(api, "Sequential_Tasks_7", "PC灵感功能", log, factory, 1)


RUNNERS = (
    t_sequential_tasks_1,
    t_sequential_tasks_2,
    t_sequential_tasks_3,
    t_sequential_tasks_4,
    t_sequential_tasks_5,
    t_sequential_tasks_6,
    t_sequential_tasks_7,
)


def run(api: Api, log) -> None:
    """依次执行小程序任务；单项异常只记录，不中断后续任务。"""
    for runner in RUNNERS:
        try:
            runner(api, log)
        except Exception as exc:
            log("   小程序任务异常（%s）：%s" % (runner.__name__, str(exc)[:60]))
