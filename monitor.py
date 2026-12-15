import json, os, re, urllib.request, urllib.parse

CINEMA_ID = "42536"
CINEMA_NAME = "伍笛坞（城西银泰CINITY LED店）"
WATCH = "复仇者联盟5"
STATE = "cinema_state.json"
API = "https://m.maoyan.com/mtrade/cinema/cinema/shows.json?cinemaId=%s&ci=10&channelId=4" % CINEMA_ID


def fetch():
    req = urllib.request.Request(API, headers={"User-Agent": "Mozilla/5.0 (iPhone)"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.load(r)


def current(d):
    snap = {}
    for m in d.get("data", {}).get("movies", []):
        if m.get("nm") == WATCH:
            for s in m.get("shows", []):
                date = s.get("showDate")
                times = sorted(set(p.get("tm") for p in s.get("plist", []) if p.get("tm")))
                if times:
                    snap[date] = times
            break
    return snap


def load_state():
    if os.path.exists(STATE):
        try:
            with open(STATE) as f:
                return json.load(f)
        except Exception:
            return {}
    return None  # None = 首次运行


def clean(s):
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"\b\d{8,}\b", "", s)
    return s.strip()


def push(msg, key, qq=""):
    if not key:
        print("未配置 QMSG_KEY，跳过推送")
        return
    url = "https://qmsg.zendee.cn/v3/send/%s" % key
    params = {"msg": clean(msg)}
    if qq:
        params["qq"] = qq
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(url, data=data)
    with urllib.request.urlopen(req, timeout=25) as r:
        print("推送返回:", r.read().decode()[:200])


def brief(times, n=8):
    if len(times) <= n:
        return "、".join(times)
    return "、".join(times[:n]) + " 等%d场" % len(times)


def main():
    key = os.environ.get("QMSG_KEY", "")
    qq = os.environ.get("TARGET_QQ", "")
    old = load_state()
    cur = current(fetch())

    if old is None:
        push("🎬 排片监控已启动\n影院：%s\n关注：《%s》" % (CINEMA_NAME, WATCH), key, qq)
        with open(STATE, "w") as f:
            json.dump(cur, f, ensure_ascii=False)
        print("首次运行，已建立快照")
        return

    new_movie = bool(cur) and not old
    new_dates = [d for d in cur if d not in old]
    new_shows = []
    for d, times in cur.items():
        old_times = set(old.get(d, []))
        added = [t for t in times if t not in old_times]
        if added:
            new_shows.append((d, added))

    lines = []
    if new_movie:
        lines.append("🆕 《%s》开始排片！" % WATCH)
    if new_dates:
        lines.append("📅 新增日期：" + "、".join(new_dates))
    if new_shows:
        lines.append("🕐 新增场次：")
        for d, times in new_shows[:4]:
            lines.append("%s %s" % (d[-5:], brief(times)))
        if len(new_shows) > 4:
            lines.append("（另有%d天也有新增）" % (len(new_shows) - 4))

    if lines:
        push("🎬 %s排片更新\n%s\n📍%s" % (WATCH, "\n".join(lines), CINEMA_NAME), key, qq)
        print("已推送新增通知")
    else:
        print("无新增")

    with open(STATE, "w") as f:
        json.dump(cur, f, ensure_ascii=False)
    print("快照已更新")


if __name__ == "__main__":
    main()
