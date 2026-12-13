#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WorkBuddy 成长中心任务：云端任务、互动玩法、领奖。"""

from __future__ import annotations

import datetime
import json
import re
import time
import uuid
from urllib.parse import parse_qs, urlparse

from . import mini
from .client import (
    BASE,
    LIB_DOC_URL,
    QQ_TPL,
    THEME_KEY,
    Api,
    extract_name,
    get_normal_experts,
    get_team_experts,
)

# ---------- 查询 ----------


def _as_int(value) -> str:
    """把 859.52000188 这类数值取整成 860；缺失或无法解析时返回"未知"，不要伪装成 0。"""
    if value is None or isinstance(value, bool):
        return "未知"
    try:
        return str(int(round(float(value))))
    except (TypeError, ValueError):
        return "未知"


def _credit_delta(before, after) -> int | None:
    """两次积分合计的净变化；任一值未知时返回 None。"""
    try:
        return int(after) - int(before)
    except (TypeError, ValueError):
        return None


def query_credits(api: Api) -> dict:
    """查询积分。优先用 CreditGroups（带官方分类名），兼容只有 Packages 的旧响应。"""
    payload = api.post_json("/billing/meter/get-user-resource-summary", json={}, timeout=20)
    data = payload.get("data") or {}
    groups: list[dict] = []
    for group in data.get("CreditGroups") or []:
        groups.append(
            {
                "name": str(group.get("Name") or group.get("Kind") or "积分"),
                "remain": _as_int(group.get("CycleRemainCapacity")),
                "total": _as_int(group.get("CycleTotalCapacity")),
            }
        )
    if not groups:
        for package in data.get("Packages") or []:
            groups.append(
                {
                    "name": str(package.get("CapacityUnit") or "积分"),
                    "remain": _as_int(package.get("CycleRemainCapacity")),
                    "total": _as_int(package.get("CycleTotalCapacity")),
                }
            )
    visible = [group for group in groups if group["total"] != "0"] or groups
    text = "；".join("%s %s/%s" % (g["name"], g["remain"], g["total"]) for g in visible) or "无套餐数据"
    return {
        "text": text,
        "paid": data.get("IsPaidUser"),
        "groups": groups,
        "total": _as_int(data.get("TotalCredits")),
    }


def query_usage(api: Api) -> str:
    payload = api.post_json("/billing/meter/get-user-resource", json={}, timeout=20)
    data = ((payload.get("data") or {}).get("Response") or {}).get("Data") or {}
    if not data:
        return "用量数据延迟2-3小时"
    return "资源%s项/总用量%s" % (data.get("TotalCount", "?"), data.get("TotalDosage", "?"))


# ---------- 基础任务 ----------


def t_sign(api: Api, log) -> dict:
    payload = api.post_json("/v2/billing/meter/daily-checkin", json={}, timeout=20)
    if payload.get("code") in (0, 200):
        data = payload.get("data") or {}
        log("  签到成功 +%s积分 连签%s天" % (data.get("credit", "?"), data.get("streak_days", "?")))
        return data
    if api.last_status == 401:
        log("  签到失败：登录已失效（HTTP 401）")
        return {}
    if not payload:
        log("  签到未确认：接口无响应（HTTP %s）" % (api.last_status or "未知"))
        return {}
    log("  签到: %s" % (str(payload.get("msg", ""))[:40] or "已签到"))
    return {}


def t_accept_all(api: Api, log) -> None:
    todo = [task.get("task_code") for task in api.tasks() if task.get("accept_status") == "not_accepted"]
    if todo:
        api.post_json("/v2/activity/growth/tasks/accept", json={"task_codes": todo}, timeout=20)
        log("  已接受任务: %s" % ",".join(todo))


def t_team_3(api: Api, log) -> None:
    """召唤 3 次专家团：真实团队对话 + 遥测。"""
    teams = get_team_experts(10)
    if not teams:
        return
    for round_index in range(3):
        status, current, target = api.prog("Expert_team_use_3")
        if status in ("completed", "claimed") or (current or 0) >= (target or 3):
            break
        team = teams[round_index % len(teams)]
        prompt = "你好，请简单介绍一下你们团队能帮我做什么，回答OK即可"
        request_id = str(uuid.uuid4())
        message_id = "cmb-" + str(uuid.uuid4())
        growth = [
            {
                "eventCode": "ExpertActualUse",
                "id": team["id"],
                "extra": {
                    "name": team["name"],
                    "expertTitle": team.get("profession", ""),
                    "type": team.get("industryId", "") or "",
                    "expertType": "team",
                    "source": "builtin",
                    "version": "",
                    "cost": 8,
                    "characterCount": len(prompt),
                    "requestId": request_id,
                    "messageId": message_id,
                    "requestModelId": "glm-5.2",
                    "requestModelName": "GLM-5.2",
                },
                "expertType": "team",
            }
        ]
        meta = {
            "codebuddy.ai": {
                "growthEvent": json.dumps(growth, ensure_ascii=False),
                "promptRequestId": request_id,
                "clientSendTime": int(time.time() * 1000),
                "userId": api.uid,
                "mode": "craft",
                "model": "glm-5.2",
                "expertId": team["id"],
                "expert": {"id": team["id"], "name": team["name"], "profession": team.get("profession", ""), "prompt": prompt[:50]},
                "tags": ["expert:" + team["id"]],
            }
        }
        conversation_id, _ = api.webchat("team", prompt, meta)
        api.report(
            [
                {
                    "eventCode": "expert_actual_use",
                    "id": team["id"],
                    "name": team["name"],
                    "expertTitle": team.get("profession", ""),
                    "type": team.get("industryId", "") or "",
                    "expertType": "team",
                    "source": "builtin",
                    "version": "",
                    "cost": 8,
                    "characterCount": len(prompt),
                    "conversationId": conversation_id,
                    "requestId": request_id,
                    "messageId": message_id,
                    "requestModelId": "glm-5.2",
                    "requestModelName": "GLM-5.2",
                }
            ]
        )
        time.sleep(5)
    status, current, target = api.prog("Expert_team_use_3")
    log("   召唤3次专家团: %s %s/%s" % (status, current, target))


def t_buddy_apps(api: Api, log) -> None:
    for task in ("Buddy_App", "Buddy_App_QQ"):
        status, _, _ = api.prog(task)
        if status in ("completed", "claimed"):
            continue
        now = int(time.time() * 1000)
        api.report(
            [
                {"eventCode": "buddyapp_discover_click", "timestamp": now},
                {
                    "eventCode": "buddyapp_enter_click",
                    "timestamp": now + 60,
                    "elementId": QQ_TPL,
                    "elementName": "企鹅教师助手",
                    "position": "sidebar-switcher-trigger",
                    "isFirstPage": "1",
                },
                {"eventCode": "buddyapp_show", "timestamp": now + 120, "elementId": QQ_TPL, "elementName": "企鹅教师助手"},
            ]
        )
        time.sleep(6)
    log("   发现应用/企鹅教师助手: %s / %s" % (api.prog("Buddy_App")[0], api.prog("Buddy_App_QQ")[0]))


def t_theme(api: Api, log) -> None:
    status, _, _ = api.prog("Hp_Appearance")
    if status in ("completed", "claimed"):
        return
    payload = api.post_json(
        "/portal/user-asset/appearance/set",
        json={"kind": "theme", "resource_key": THEME_KEY},
        timeout=20,
    )
    if payload.get("code") == 0:
        time.sleep(2)
        api.report(
            [
                {
                    "eventCode": "appearance_skin_apply",
                    "action": "apply",
                    "source": "settings_close",
                    "id": THEME_KEY,
                    "vipLevel": "free",
                    "series": "craft",
                    "type": "personal",
                }
            ]
        )
        time.sleep(6)
    log("   和平精英主题: %s" % api.prog("Hp_Appearance")[0])


def t_library(api: Api, log) -> None:
    status, _, _ = api.prog("Library_read")
    if status in ("completed", "claimed"):
        return
    api.report(
        [
            {
                "eventCode": "web_element_click",
                "pageURL": LIB_DOC_URL,
                "elementId": "library_doc_intro_click",
                "elementName": "WorkBuddy资料库介绍",
                "enterpriseId": "",
            }
        ]
    )
    time.sleep(6)
    log("   体验资料库: %s" % api.prog("Library_read")[0])


def t_chat_n(api: Api, log, code: str, times: int, prompts: list[str]) -> None:
    for index in range(times):
        status, current, target = api.prog(code)
        if status in ("completed", "claimed") or (current or 0) >= (target or times):
            break
        prompt = prompts[index % len(prompts)]
        conversation_id, text = api.webchat(code, prompt)
        if text:
            events, _ = api.chat_events(conversation_id, prompt, text)
            api.report(events)
        time.sleep(4)
    status, current, target = api.prog(code)
    log("   %s: %s %s/%s" % (code, status, current, target))


def t_black_cat(api: Api, log) -> None:
    hour = time.localtime().tm_hour
    status, current, target = api.prog("black_cat")
    if status in ("completed", "claimed"):
        return
    if not (hour >= 23 or hour < 8):
        log("   夜猫子: 仅23:00-08:00计数，当前%d点，跳过" % hour)
        return
    need = (target or 3) - (current or 0)
    prompts = ["今天天气怎么样？", "1+1等于几？", "讲个笑话"]
    for index in range(max(0, need)):
        conversation_id, text = api.webchat("night", prompts[index % len(prompts)])
        if text:
            events, _ = api.chat_events(conversation_id, "聊天", text)
            api.report(events)
        time.sleep(5)
        status, _, _ = api.prog("black_cat")
        if status in ("completed", "claimed"):
            break
    status, current, target = api.prog("black_cat")
    log("   夜猫子: %s %s/%s" % (status, current, target))


def t_expert_5(api: Api, log) -> None:
    experts = get_normal_experts(20)
    for index in range(5):
        status, current, target = api.prog("expert_5")
        if status in ("completed", "claimed") or (current or 0) >= (target or 5):
            break
        expert = (
            experts[index % len(experts)]
            if experts
            else {"id": "expert-" + str(uuid.uuid4())[:8], "name": "Expert", "profession": ""}
        )
        api.report(
            [
                {
                    "eventCode": "expert_summoned",
                    "id": expert["id"],
                    "name": expert["name"],
                    "type": "agent",
                    "expertTitle": expert.get("profession", ""),
                    "expertType": "agent",
                },
                {
                    "eventCode": "expert_actual_use",
                    "id": expert["id"],
                    "name": expert["name"],
                    "type": expert.get("industryId", "") or "",
                    "expertType": "agent",
                    "source": "builtin",
                    "version": "",
                    "cost": 5,
                    "characterCount": 30,
                    "requestId": str(uuid.uuid4()),
                    "messageId": "cmb-" + str(uuid.uuid4()),
                    "requestModelId": "glm-5.2",
                    "requestModelName": "GLM-5.2",
                },
            ]
        )
        time.sleep(3)
    status, current, target = api.prog("expert_5")
    log("   召唤5次专家: %s %s/%s" % (status, current, target))


def t_template_5(api: Api, log) -> None:
    scenes = [
        {"id": "01-ProductDesign", "name": "产品设计"},
        {"id": "02-Marketing", "name": "营销文案"},
        {"id": "03-DataAnalysis", "name": "数据分析"},
        {"id": "04-CodeReview", "name": "代码审查"},
        {"id": "05-Report", "name": "报告撰写"},
    ]
    for scene in scenes:
        status, current, target = api.prog("template_5")
        if status in ("completed", "claimed") or (current or 0) >= (target or 5):
            break
        template_id = scene["id"]
        api.report(
            [
                {
                    "eventCode": "agent_task_created",
                    "source": "CLOUD",
                    "name": "",
                    "mode": "craft",
                    "requestModelId": "default",
                    "action": template_id,
                    "has_template": True,
                    "template_id": template_id,
                    "template_name": scene["name"],
                },
                {
                    "eventCode": "agent_task_created_with_template",
                    "templateId": template_id,
                    "templateName": scene["name"],
                    "isCustomModel": True,
                    "id": template_id,
                    "name": scene["name"],
                },
                {
                    "eventCode": "playbook_prompt_send",
                    "ext1": str(uuid.uuid4()),
                    "requestId": str(uuid.uuid4()),
                    "id": template_id,
                    "name": scene["name"],
                    "type": "other",
                    "promptLength": 30,
                    "isOfficial": 1,
                    "source": "growth-center",
                },
            ]
        )
        time.sleep(2)
    status, current, target = api.prog("template_5")
    log("   使用5个模板: %s %s/%s" % (status, current, target))


def t_canvas_automation(api: Api, log) -> None:
    if api.prog("create_canvas")[0] not in ("completed", "claimed"):
        api.report(
            [
                {"eventCode": "agent_task_created", "source": "CLOUD", "name": "", "mode": "craft", "requestModelId": "default", "task_mode": "design"},
                {"eventCode": "wbx_design_canvas_task_create"},
            ]
        )
        time.sleep(3)
    if api.prog("automation_1")[0] not in ("completed", "claimed"):
        api.report(
            [
                {
                    "eventCode": "agent_task_created",
                    "source": "CLOUD",
                    "name": "",
                    "mode": "craft",
                    "requestModelId": "default",
                    "task_mode": "automation",
                    "isAutomationBackground": True,
                },
                {"eventCode": "automated_task_create_suc", "action": "create"},
                {"eventCode": "automated_task_execute", "action": "execute"},
            ]
        )
        time.sleep(3)
    if api.prog("playbook_prompt")[0] not in ("completed", "claimed"):
        api.report(
            [
                {
                    "eventCode": "playbook_prompt_send",
                    "ext1": str(uuid.uuid4()),
                    "requestId": str(uuid.uuid4()),
                    "id": "01-ProductDesign",
                    "name": "产品设计",
                    "type": "other",
                    "promptLength": 30,
                    "isOfficial": 1,
                    "source": "growth-center",
                }
            ]
        )
        time.sleep(3)
    log(
        "   设计/自动化/灵感: %s / %s / %s"
        % (api.prog("create_canvas")[0], api.prog("automation_1")[0], api.prog("playbook_prompt")[0])
    )


def t_glm52(api: Api, log) -> None:
    t_chat_n(api, log, "Model_chat_GLM5.2", 1, ["你好，请介绍一下你自己"])
    t_chat_n(api, log, "chat_5", 5, ["你好", "今天天气怎么样？", "1+1等于几？", "Python是什么？", "推荐一本好书"])


# ---------- 互动玩法 ----------


def t_lottery(api: Api, log) -> None:
    payload = api.get_json("/v2/activity/growth/lottery/chances", timeout=20)
    data = payload.get("data") or {}
    chances = data.get("balance", data.get("chances", data.get("remaining", 0))) or 0
    if chances <= 0:
        log("  抽奖: 无次数")
        return
    won = []
    for index in range(int(chances)):
        if index > 0:
            time.sleep(2)
        result = api.post_json(
            "/v2/activity/growth/lottery/draw",
            json={"client_token": "draw-" + str(uuid.uuid4())},
            timeout=20,
        )
        if result.get("code") == 0:
            data = result.get("data") or {}
            won.append(str(data.get("prize_name", data.get("name", "?"))))
        else:
            log("  抽奖失败: %s" % str(result.get("msg", ""))[:40])
            break
    log("  抽奖: %s" % ("、".join(won) if won else "无结果"))


def t_blindbox(api: Api, log) -> None:
    quota = (api.get_json("/v2/activity/growth/buddy/quota", timeout=20).get("data") or {})
    affordable = quota.get("affordable", 0) or 0
    if affordable <= 0:
        log("  盲盒: 能量不足 (%s/10)" % quota.get("balance", "?"))
        return
    got = []
    for _ in range(min(affordable, 5)):
        result = api.post_json("/v2/activity/growth/buddy/open", json={"count": 1}, timeout=20)
        if result.get("code") != 0:
            break
        results = (result.get("data") or {}).get("results") or []
        if results:
            item = results[0]
            instance = item.get("instance", {})
            template = item.get("template", {})
            got.append("%s(%s)" % (instance.get("name", template.get("name", "?")), instance.get("rarity", template.get("rarity", ""))))
        time.sleep(1.5)
    log("  盲盒: %s" % ("、".join(got) if got else "开启失败"))


def t_buddy_info(api: Api, log) -> None:
    payload = api.get_json("/v2/activity/growth/buddy/info", timeout=20)
    if payload.get("code") == 0:
        buddy = (payload.get("data") or {}).get("buddy") or (payload.get("data") or {})
        log(
            "  Buddy: %s (%s)%s"
            % (
                buddy.get("name", "?"),
                buddy.get("rarity", ""),
                ", " + buddy.get("personality") if buddy.get("personality") else "",
            )
        )


def t_travel(api: Api, log) -> None:
    visible = (api.get_json("/v2/activity/growth/buddy/visible", timeout=20).get("data") or {})
    if visible and (not visible.get("buddy_visible", True) or not visible.get("has_buddy", True)):
        log("  旅行: 无Buddy，跳过")
        return
    payload = api.get_json("/v2/activity/growth/buddy/travel/status", timeout=20)
    if payload.get("code") != 0:
        log("  旅行: 状态获取失败")
        return
    data = payload.get("data") or {}
    state = data.get("state", "idle")
    if state == "arrived":
        result = api.post_json("/v2/activity/growth/buddy/travel/claim", json={}, timeout=20)
        if result.get("code") == 0:
            log("  旅行: 领取礼物 +%s积分" % (result.get("data") or {}).get("reward_credit", 0))
        else:
            log("  旅行: 领取失败 %s" % str(result.get("msg", ""))[:40])
        return
    if state == "traveling":
        remain = max(0, (data.get("arrive_at", 0) - data.get("server_now", 0)) // 60)
        log("  旅行: 旅行中，约%s分钟后到达" % remain)
        return
    if data.get("daily_limit_reached"):
        log("  旅行: 今日次数已用尽")
        return
    config = api.get_json("/v2/activity/growth/buddy/travel/config", timeout=20)
    locations = (config.get("data") or {}).get("locations") or []
    if not locations:
        log("  旅行: 无目的地")
        return
    result = api.post_json(
        "/v2/activity/growth/buddy/travel/depart",
        json={"location_id": locations[0].get("id")},
        timeout=20,
    )
    if result.get("code") == 0:
        data = result.get("data") or {}
        remain = max(0, (data.get("arrive_at", 0) - data.get("server_now", 0)) // 3600)
        log("  旅行: 已出发，约%s小时后到达" % remain)
    else:
        log("  旅行: 出发失败 %s" % str(result.get("msg", ""))[:40])


def t_redeem(api: Api, log, streak_days=None) -> None:
    tiers = [("7d", 7, "入门"), ("14d", 14, "进阶"), ("28d", 28, "巅峰")]
    for tier, need, label in tiers:
        if streak_days is not None and streak_days < need:
            continue
        result = api.post_json(
            "/v2/activity/growth/redeem",
            json={"tier": tier, "client_token": "redeem-" + tier + "-" + str(uuid.uuid4())},
            timeout=20,
        )
        code = result.get("code", -1)
        if code == 0:
            data = result.get("data") or {}
            log(
                "  兑换%s档: +%s积分 +%s能量 +%s抽奖"
                % (label, data.get("credit_granted", 0), data.get("energy_granted", 0), data.get("chances_granted", 0))
            )
        elif code == 409:
            log("  兑换%s档: 已兑换过" % label)


def t_badges(api: Api, log) -> None:
    data = api.get_json("/v2/activity/growth/badges", timeout=20).get("data") or {}
    badges = data.get("badges", data.get("list", []))
    earned = sum(1 for badge in badges if isinstance(badge, dict) and badge.get("earned"))
    log("  徽章: %s个" % earned)


def t_gift_compensation(api: Api, log) -> None:
    gift = api.post_json("/billing/meter/claim-gift", json={}, timeout=15)
    if gift.get("code") == 0:
        log("  新手礼包: +%s积分" % (gift.get("data") or {}).get("credit", "?"))
    compensation = api.post_json("/billing/meter/claim-compensation", json={}, timeout=15)
    if compensation.get("code") == 0:
        log("  补偿领取: +%s积分" % (compensation.get("data") or {}).get("credit", "?"))


def t_makeup(api: Api, log) -> None:
    cells = (api.get_json("/v2/activity/growth/heatmap", timeout=20).get("data") or {}).get("cells") or []
    streak = (api.get_json("/v2/activity/growth/streak", timeout=20).get("data") or {}).get("makeup_cards") or {}
    balance = streak.get("balance", 0) or 0
    yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    missed = None
    for cell in cells:
        if str(cell.get("date", ""))[:10] == yesterday and not cell.get("score", 0):
            missed = yesterday
            break
    if missed and balance > 0:
        result = api.post_json(
            "/v2/activity/growth/makeup-cards/use",
            json={"target_date": missed},
            timeout=20,
        )
        log("  补签%s: %s" % (missed, "成功，连签保住" if result.get("code") == 0 else str(result.get("msg", ""))[:40]))
    elif missed:
        log("  昨日(%s)漏签但无补签卡" % missed)
    else:
        log("  无漏签，无需补签")


def t_first_buddy(api: Api, log) -> None:
    if api.prog("first_buddy")[0] in ("completed", "claimed"):
        return
    result = api.post_json("/v2/activity/growth/buddy/first", json={}, timeout=20)
    log("  首只Buddy: %s" % ("成功" if result.get("code") == 0 else str(result.get("msg", ""))[:40]))


# ---------- 指定专家体验 ----------

EXPERT_EXPERIENCE_TASKS = {
    "Expert_lighthouse": {"id": "ex_2cvvUZQhDyeJ", "name": "腾讯轻量云专家", "version": "1.0.2"},
    "WorkBuddy_Valorant": {"id": "ex_xQHHD1u5Jkua", "name": "无畏契约拼豆专家", "version": "1.2.1"},
    "expert_use_maidehao": {"id": "ex_GDl31WahyIH0", "name": "卖得好", "profession": "中国电商运营专家", "version": "1.0.1"},
    "expert_use_douyinyin": {"id": "ex_FbY5nlWTqDod", "name": "斗音音", "profession": "抖音策略师", "version": "1.0.2"},
    "expert_use_shangjia_xuanchuan": {"id": "ex_Weo3x2EZuSDm", "name": "商家宣传设计师", "profession": "商家宣传页与海报设计师", "version": "1.6.0"},
    "expert_use_bowangwang": {"id": "ex_WZY136wV5aMt", "name": "播旺旺", "profession": "直播电商教练", "version": "1.0.2"},
}


def experience_expert_id(value) -> str:
    if not isinstance(value, str):
        return ""
    try:
        parsed = urlparse(value.strip())
        if parsed.fragment or parsed.username or parsed.password:
            return ""
        if parsed.scheme == "workbuddy" and parsed.netloc == "experts" and parsed.path in ("", "/"):
            ids = parse_qs(parsed.query).get("expertId", [])
            return ids[0] if len(ids) == 1 and re.fullmatch(r"ex_[A-Za-z0-9]{6,64}", ids[0]) else ""
        if parsed.scheme not in ("https", "http"):
            return ""
        host = (parsed.hostname or "").lower().rstrip(".")
        if not any(host == domain or host.endswith("." + domain) for domain in ("workbuddy.cn", "codebuddy.cn", "tencent.com")):
            return ""
        links = parse_qs(parsed.query).get("deeplink", [])
        if len(links) == 1 and links[0].startswith("workbuddy://experts"):
            return experience_expert_id(links[0])
    except (ValueError, TypeError):
        pass
    return ""


def experience_task_available(task: dict, now: float | None = None) -> tuple[bool, str]:
    if task.get("accept_status") in ("completed", "claimed"):
        return False, "已完成"
    if task.get("locked"):
        return False, "尚未解锁"
    now = time.time() if now is None else now
    for field, is_end in (("valid_start", False), ("valid_end", True)):
        raw = task.get(field)
        if raw in (None, ""):
            continue
        try:
            value = str(raw).strip()
            if isinstance(raw, (int, float)) or value.replace(".", "", 1).isdigit():
                timestamp = float(raw)
                if timestamp <= 0:
                    continue
                if timestamp > 1e11:
                    timestamp /= 1000
            else:
                date = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
                if date.tzinfo is None:
                    date = date.replace(tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
                if len(value) == 10 and is_end:
                    date += datetime.timedelta(days=1)
                timestamp = date.timestamp()
            if not is_end and now < timestamp:
                return False, "尚未开放"
            if is_end and now >= timestamp:
                return False, "活动已结束"
        except (ValueError, TypeError, OverflowError):
            return False, "活动时间格式无法识别"
    return True, ""


def resolve_experience_expert(api: Api, task: dict) -> dict | None:
    code = task.get("task_code", "")
    spec = dict(EXPERT_EXPERIENCE_TASKS.get(code) or {})
    official_id = experience_expert_id(task.get("jump_url"))
    if official_id:
        spec["id"] = official_id
        spec["version"] = ""
    keyword = spec.get("profession") or spec.get("name") or str(task.get("title") or "")
    expected = spec.get("id", "")
    matches = {}
    for page in range(1, 4):
        try:
            response = api.session.post(
                "https://www.codebuddy.cn/v2/operation-platform/market/expert/list",
                json={"page": page, "page_size": 20, "keyword": keyword},
                timeout=20,
                verify=False,
            )
            response.raise_for_status()
            payload = response.json()
        except Exception:
            break
        if payload.get("code") not in (0, None):
            break
        data = payload.get("data") or {}
        rows = data.get("experts") or data.get("items") or []
        if not isinstance(rows, list):
            break
        for row in rows:
            if not isinstance(row, dict):
                continue
            expert_id = row.get("expert_id") or row.get("source_id") or row.get("id")
            name = extract_name(row.get("display_name_zh") or row.get("displayName") or row.get("name") or "")
            profession = extract_name(row.get("profession_zh") or row.get("profession") or "")
            meta = row.get("_meta") or {}
            version = str(row.get("version") or (meta.get("version") if isinstance(meta, dict) else "") or "")
            candidate = {"id": expert_id, "name": name or keyword, "profession": profession or keyword, "version": version}
            if expected and expert_id == expected:
                spec.update(candidate)
                return spec
            if not expected and keyword and keyword in (name, profession):
                matches[expert_id] = candidate
        if len(rows) < 20:
            break
    if not expected and len(matches) == 1:
        spec.update(next(iter(matches.values())))
    if not re.fullmatch(r"ex_[A-Za-z0-9]{6,64}", str(spec.get("id") or "")):
        return None
    spec.setdefault("name", keyword)
    spec.setdefault("profession", keyword)
    spec.setdefault("version", "")
    return spec


def experience_expert_chat(api: Api, expert: dict) -> dict | None:
    prompt = "请结合你的专长，给初次使用者三条具体建议，每条一句话。"
    model = "glm-5.2"
    try:
        response = api.session.post(
            BASE + "/console/webchat/conversations",
            json={"name": "expert-experience-" + uuid.uuid4().hex[:8]},
            timeout=20,
            verify=False,
        )
        response.raise_for_status()
        body = response.json()
    except Exception:
        return None
    if body.get("code") not in (0, None):
        return None
    conversation_id = (body.get("data") or {}).get("conversationId")
    if not isinstance(conversation_id, str) or not conversation_id:
        return None
    growth = [
        {
            "eventCode": "ExpertActualUse",
            "id": expert["id"],
            "expertType": "agent",
            "extra": {
                "name": expert["name"],
                "expertTitle": expert.get("profession", ""),
                "expertType": "agent",
                "source": "builtin",
                "version": expert["version"],
                "characterCount": len(prompt),
            },
        }
    ]
    request_id = str(uuid.uuid4())
    meta = {
        "codebuddy.ai": {
            "growthEvent": json.dumps(growth, ensure_ascii=False),
            "promptRequestId": request_id,
            "clientSendTime": int(time.time() * 1000),
            "userId": api.uid,
            "mode": "LOCAL",
            "model": model,
            "expertId": expert["id"],
            "expert": {"id": expert["id"], "name": expert["name"], "prompt": prompt},
            "tags": ["expert:" + expert["id"]],
        }
    }
    payload = {
        "messages": [{"role": "user", "content": prompt}],
        "model": model,
        "stream": True,
        "conversationId": conversation_id,
        "_meta": meta,
    }
    headers = dict(api.session.headers)
    headers["Accept"] = "text/event-stream"
    text = ""
    message_id = ""
    finished = False
    try:
        with api.session.post(
            BASE + "/console/chat/completions",
            json=payload,
            headers=headers,
            stream=True,
            timeout=90,
            verify=False,
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines(decode_unicode=True):
                if not line or not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if raw in ("[DONE]", "[完成]", "[✅完成]"):
                    finished = True
                    break
                try:
                    chunk = json.loads(raw)
                except (ValueError, TypeError):
                    continue
                if not isinstance(chunk, dict):
                    continue
                if chunk.get("error") or chunk.get("code") not in (0, None):
                    return None
                if isinstance(chunk.get("id"), str) and chunk["id"]:
                    message_id = message_id or chunk["id"]
                for choice in chunk.get("choices") or []:
                    delta = (choice.get("delta") or {}).get("content")
                    if isinstance(delta, str):
                        text += delta
                    if choice.get("finish_reason") in ("stop", "length"):
                        finished = True
    except Exception:
        return None
    if not (finished and text.strip() and message_id):
        return None
    return {
        "conversationId": conversation_id,
        "messageId": message_id,
        "requestId": request_id,
        "text": text,
        "prompt": prompt,
        "model": model,
    }


def t_expert_experience_tasks(api: Api, log) -> None:
    tasks = api.tasks()
    if not tasks:
        log("   专家体验: 无法读取任务列表，跳过")
        return
    for task in tasks:
        code = task.get("task_code", "")
        if code not in EXPERT_EXPERIENCE_TASKS and not code.startswith("expert_use_"):
            continue
        try:
            available, reason = experience_task_available(task)
            if not available:
                log("   专家体验[%s]: %s，跳过" % (code, reason))
                continue
            status = api.prog(code)[0]
            if status in ("completed", "claimed"):
                continue
            if status in (None, "not_accepted"):
                accepted = api.post_json(
                    "/v2/activity/growth/tasks/accept",
                    json={"task_codes": [code]},
                    timeout=20,
                )
                if accepted.get("code") not in (0, None):
                    log("   专家体验[%s]: 接受任务失败，跳过" % code)
                    continue
                status = api.prog(code)[0]
            if status in (None, "not_accepted"):
                log("   专家体验[%s]: 登记状态未确认，跳过" % code)
                continue
            expert = resolve_experience_expert(api, task)
            if not expert:
                log("   专家体验[%s]: 无法确认专家 ID，保留人工处理" % code)
                continue
            chat = experience_expert_chat(api, expert)
            if not chat:
                log("   专家体验[%s]: 无完整对话或服务端消息 ID，不上报" % code)
                continue
            api.report(
                [
                    {
                        "eventCode": "expert_actual_use",
                        "id": expert["id"],
                        "name": expert["name"],
                        "expertTitle": expert.get("profession", ""),
                        "type": "",
                        "expertType": "agent",
                        "source": "builtin",
                        "version": expert["version"],
                        "mode": "LOCAL",
                        "characterCount": len(chat["prompt"]),
                        "conversationId": chat["conversationId"],
                        "requestId": chat["messageId"],
                        "messageId": chat["messageId"],
                        "requestModelId": chat["model"],
                        "requestModelName": chat["model"],
                    }
                ]
            )
            for delay in (2, 4, 6):
                time.sleep(delay)
                status, current, target = api.prog(code)
                if status in ("completed", "claimed"):
                    log("   专家体验[%s]: %s %s/%s，后续统一领奖" % (code, status, current, target))
                    break
            else:
                log("   专家体验[%s]: 对话已完成，服务端尚未确认达标" % code)
        except Exception as exc:
            log("   专家体验[%s]: %s，继续其他任务" % (code, type(exc).__name__))


def t_unknown_tasks(api: Api, log) -> None:
    known = {
        "create_canvas", "playbook_prompt", "RichMeow_Chat", "Library_read", "Expert_lighthouse",
        "Expert_Philanthropy", "Hp_Appearance", "Buddy_App", "Buddy_App_QQ", "Model_chat_GLM5.2",
        "black_cat", "Expert_team_use_3", "first_buddy", "chat_5", "skill_1", "expert_5",
        "template_5", "automation_1", "workstation_expert",
    }
    known.update(EXPERT_EXPERIENCE_TASKS)
    known.update(mini.TASKS)
    for task in api.tasks():
        code = task.get("task_code", "")
        status = task.get("accept_status", "")
        if code in known or code.startswith("expert_use_") or status in ("claimed", "completed"):
            continue
        description = str(task.get("task_desc", ""))[:50]
        title = task.get("title", "")
        if "subscribe" in code.lower() or "公众号" in title + description:
            log("  新任务需手动: %s %s (%s) — 需微信扫码关注公众号" % (code, title, description))
        elif "donat" in code.lower() or "捐款" in description or "公益" in title:
            log("  新任务需手动: %s %s (%s) — 涉及真实捐款" % (code, title, description))
        else:
            log("  未覆盖新任务: %s %s (%s) — 请反馈更新脚本" % (code, title, description))


# ---------- 单账号全流程 ----------


def run_account(index: int, token: str, query_only: bool = False) -> dict:
    api = Api(token)
    tag = "账号%d" % index

    def log(message: str) -> None:
        print("[%s][%s] %s" % (time.strftime("%H:%M:%S"), tag, message), flush=True)

    summary = {
        "index": index,
        "done": 0,
        "total": 0,
        "rest": [],
        "level": "?",
        "energy": "?",
        "streak": "?",
        "credits": "?",
    }
    log("")
    log("昵称: %s" % api.nick)

    profile_payload = api.get_json("/v2/activity/growth/profile")
    if api.last_status == 401:
        log("  登录已失效（HTTP 401）：该账号的 Token 已被服务端撤销，需重新登录后更新")
        summary["auth_failed"] = True
        return summary
    profile = (profile_payload.get("data") or {})

    credit_info = query_credits(api)
    usage = query_usage(api)
    energy = (api.get_json("/v2/activity/growth/energy").get("data") or {}).get("balance")
    streak = ((api.get_json("/v2/activity/growth/streak").get("data") or {}).get("streak") or {})
    log(
        "积分: 合计%s（%s）%s"
        % (credit_info["total"], credit_info["text"], " [付费]" if credit_info["paid"] else "")
    )
    log("用量: %s" % usage)
    try:
        cells = (api.get_json("/v2/activity/growth/heatmap", timeout=20).get("data") or {}).get("cells") or []
        signed = sum(1 for cell in cells if isinstance(cell, dict) and cell.get("score", 0) > 0)
    except Exception:
        signed = "?"
    log(
        "成长: 等级%s 连签%s天 能量%s 累签%s天"
        % (profile.get("level", "?"), streak.get("days", "?"), energy, signed)
    )
    summary.update(
        {
            "level": profile.get("level", "?"),
            "energy": energy,
            "streak": streak.get("days", "?"),
            "credits": credit_info["total"],
            "credit_groups": credit_info["groups"],
        }
    )
    if query_only:
        return summary

    log("  ── 云端任务 ──")
    t_accept_all(api, log)
    sign = t_sign(api, log)
    if sign:
        summary.update(
            {"sign_credit": sign.get("credit", "?"), "sign_streak": sign.get("streak_days", "?")}
        )
    t_team_3(api, log)
    t_buddy_apps(api, log)
    t_theme(api, log)
    t_library(api, log)
    t_canvas_automation(api, log)
    t_expert_5(api, log)
    t_expert_experience_tasks(api, log)
    mini.run(api, log)
    t_template_5(api, log)
    t_glm52(api, log)
    t_black_cat(api, log)
    t_badges(api, log)
    t_lottery(api, log)
    t_blindbox(api, log)
    t_buddy_info(api, log)
    t_travel(api, log)
    t_redeem(api, log, streak.get("days"))
    t_gift_compensation(api, log)
    t_first_buddy(api, log)
    t_makeup(api, log)
    t_unknown_tasks(api, log)

    log("  ── 领奖 ──")
    claimed = 0
    for task in api.tasks():
        if task.get("accept_status") == "completed":
            api.claim(task.get("task_code", ""))
            claimed += 1
            time.sleep(1)
    if claimed == 0:
        log("   无待领奖励")

    all_tasks = api.tasks()
    done = sum(1 for task in all_tasks if task.get("accept_status") in ("claimed", "completed"))
    rest = [task.get("task_code") for task in all_tasks if task.get("accept_status") not in ("claimed", "completed")]
    profile = api.get_json("/v2/activity/growth/profile").get("data") or {}
    summary.update({"done": done, "total": len(all_tasks), "rest": rest, "level": profile.get("level", "?")})
    log(
        "完成%s/%s 等级%s 剩余: %s"
        % (done, len(all_tasks), profile.get("level", "?"), ", ".join(rest) if rest else "无")
    )
    # 运行结束后再查一次积分，把签到之外的活动收益也汇总出来（兑换会减少积分，按净增显示）
    after_credits = query_credits(api)
    if after_credits["total"] not in (None, "?", "未知"):
        summary["credits"] = after_credits["total"]
    if after_credits["groups"]:
        summary["credit_groups"] = after_credits["groups"]
    gain = _credit_delta(credit_info["total"], after_credits["total"])
    if gain is not None:
        summary["credit_gain"] = gain
        try:
            sign_value = int(summary.get("sign_credit"))
        except (TypeError, ValueError):
            sign_value = None
        if sign_value is not None:
            summary["activity_credit"] = gain - sign_value
        log(
            "  积分: 本次净增 %+d（签到 %s，活动 %s）"
            % (
                gain,
                "+%d" % sign_value if sign_value is not None else "未知",
                "%+d" % (gain - sign_value) if sign_value is not None else "未知",
            )
        )
    return summary
