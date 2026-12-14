# CheckinHub

![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-green)
![Platforms](https://img.shields.io/badge/platforms-WorkBuddy%20%7C%20Tieba%20%7C%20Bilibili%20%7C%20NetEase-1f6feb)
[![Last commit](https://img.shields.io/github/last-commit/hzw190/checkinhub)](https://github.com/hzw190/checkinhub/commits/main)
[![Stars](https://img.shields.io/github/stars/hzw190/checkinhub)](https://github.com/hzw190/checkinhub/stargazers)

每天自动签到：**WorkBuddy、百度贴吧、B站、网易云音乐**。

一个仓库、一个 GitHub Actions 工作流就能跑完，不需要服务器，也不需要一直开着电脑。

- 凭证只保存在你自己仓库的 Secrets 里
- 哪个平台没配置就自动跳过，不会让工作流失败
- 支持多账号，一行一个账号
- 带一个浏览器扩展，登录后自动记录 Cookie，不用手动翻开发者工具

如果你在找这些方案，这个项目应该对得上：贴吧自动签到、B站每日任务与粉丝牌点亮、网易云黑胶乐签、云贝签到与听歌打卡、WorkBuddy 积分任务，以及「跑在 GitHub Actions 上、不用服务器的多平台签到脚本」。

## 写在前面的前面：也可以放在自己电脑上跑

GitHub Actions 的定时任务由平台统一调度，实际触发经常比设定时间晚，偶尔还会因为队列或平台原因直接不执行。如果你每天都会开电脑，可以把签到放到本机运行：让 AI 帮你创建每日定时任务，设置为无窗口后台执行；或者改成开机联网后每天补跑一次。这样每天都能按时执行，也顺带省下 Actions 的运行时间。

不用另找本机教程：把下面的 AI 提示词原样发给 AI，再补一句「我要在本机跑，不要用 GitHub Actions。定时方式二选一：每天固定时间启动，或者开机并联网后补跑一次。两种都默认无窗口后台执行，并且每天最多跑一次，同一天重启电脑不要重复执行」，AI 就会按本机定时任务来配置。

## 写在前面：让 AI 全托管配置

这个项目可以从头到尾交给 AI 完成：建仓库、上传 Secrets、触发并跑通工作流、确认定时任务。你只需要提供账号凭据，并在最后确认结果。

把下面这段复制给支持终端操作的 AI（豆包、WorkBuddy、ZCode、Claude Code、Codex、Cursor 等）：

> 帮我部署 CheckinHub 每日签到，仓库地址：https://github.com/hzw190/checkinhub
>
> 请你全托管完成，不要只给我操作步骤；每一步直接执行，执行前用一句话说明你在做什么：
>
> 1. 准备环境：检查本机是否安装并登录了 `gh`（GitHub CLI）。没有就帮我安装，再用 `gh auth login` 登录（需要 repo 和 workflow 权限）。
> 2. 准备仓库：把这个仓库 Fork 或克隆到我自己的账号下；如果我已经有同名仓库，直接用它，不要重复创建。如果打算开启小众听歌任务（服务端每次下发的推荐歌单数量不固定，脚本第一次拉几首就做几首，建议本地跑并在晚上补跑一次），主仓库保持 **Public**（Actions 免费），另建一个 **Private** 状态仓库；否则优先用私有仓库。
> 3. 获取凭据：阅读仓库里的 README.md 和 tools/README.md，**帮我安装好浏览器扩展，并运行 WorkBuddy 登录脚本**；完成后告诉我具体怎么用：
>    - 浏览器扩展：把它加载到我的 Edge / Chrome，告诉我点哪里登录、登录后怎么复制对应站点的凭据；
>    - WorkBuddy 脚本：运行 `tools/workbuddy-token/workbuddy_login.py`，按提示输入手机号和收到的短信验证码，把输出的 `手机号:AT:RT` 交给我；
>    - 最终需要四类凭据：WorkBuddy 的 `手机号:AT:RT`、贴吧 BDUSS、B站 SESSDATA 和 bili_jct、网易云 MUSIC_U 和 __csrf；
>    - 我把结果贴给你，你只负责校验格式并写入 Secrets。
> 4. 上传 Secrets：用 `gh secret set` 直接写入我的仓库，名称严格使用 `WORKBUDDY_REFRESH_TOKEN`、`TIEBA_BDUSS`、`BILIBILI_ACCOUNTS`、`NETEASE_ACCOUNTS`；同时建议配置**免费的** Server酱（我会提供 SendKey），写入 `SERVERCHAN_SENDKEY`，用于接收 Cookie/Token 失效提醒。我暂时不用的平台不要填，留空会自动跳过。
> 5. 跑通工作流：确认 GitHub 已识别 `.github/workflows/daily.yml`，用 `gh workflow run daily.yml -f platform=all` 触发，轮询到结束，把每个平台的结果读给我；有失败就查日志、修复后重跑，直到全部通过。
> 6. 确认定时任务：检查工作流已启用，并确认北京时间每天 12:00 会运行一次，跑全部平台并推送微信汇总。
> 7. 交付清单：最后给我一份清单，包含仓库地址、已写入的 Secret 名称（不要显示值）、最近一次运行结果、下次运行时间。
> 8. **主动询问是否开启小众听歌任务**（默认关闭）：请先问我，并说明：
>    - 收益：每首约 150 云贝，单日最多 10 次（约 1500 云贝/账号）
>    - 数量：服务端每次下发的推荐歌单数量不固定（常见 4-10 首），脚本第一次拉几首就做几首，所以当天可能只做 4-6 首，属于正常现象；单日上限固定 10 首
>    - 建议：优先在本机跑（家宽 IP 更稳），晚上可以补跑一次；用 Actions 时工作流会在晚上 20:20 自动补跑一次（只跑小众听歌、不推送）
>    - 代价：每首 30 秒 + 约 180 秒冷却；5 次约 18 分钟、10 次约 35 分钟/账号，存在风控风险，会明显拉长 Actions 运行时间
>    - 额度：主仓库如果是 **Private**，GitHub Free 每月只有 **2,000 分钟**（所有 workflow 共用，Linux ×1）；2 个账号各 5 次约 1,300–1,600 分钟/月，10 次/账号会超过 2,000。**Public 仓库不限分钟**；Private 状态仓库只接收 git push、不运行 workflow，不消耗分钟
>    - 前提：主仓库保持 **Public**（Actions 免费）；WorkBuddy Token 状态必须放独立的 **Private** 仓库（`STATE_REPO` + `STATE_REPO_TOKEN`），不要把凭据写进公开仓库
>    - 只有我明确同意后，才在仓库 Variables 里设置 `NETEASE_INDIE_LISTEN=1`，并告诉我可选 `NETEASE_INDIE_LISTEN_TIMES`、`NETEASE_INDIE_LISTEN_INTERVAL`
>
> 安全要求：我的 Cookie 和 Token 只用于 `gh secret set`，不要打印、不要写进任何文件、不要提交到仓库。遇到 README 没写清楚的地方先问我，不要自己猜。

## 每天做什么

| 平台 | 自动完成 |
| --- | --- |
| **WorkBuddy** | 每日签到（积分 + 连签）；接受全部云端任务；团队 3 人、Buddy 应用、主题、资料库、画布自动化、专家任务 5 个、专家体验、模板 5 个、GLM5.2、黑猫；小程序任务（对话、专家、定时任务、灵感）；徽章、抽奖、盲盒、Buddy 信息与旅行（出发 / 领礼）；积分兑换、补偿礼包、首个 Buddy、补签；统一领取所有已完成任务的奖励；Token 自动续期（间隔 10 天或剩余不足 7 天时）；推送里汇总当天签到之外的活动积分 |
| **百度贴吧** | 用 BDUSS 换 tbs，拉取全部关注贴吧，逐吧签到；失败的 15 秒后刷新 tbs 再重试一轮 |
| **B站** | 大会员签到、领经验包、领取未领权益、漫画大会员礼包；粉丝牌点亮（只点亮正在直播房间的未点亮勋章）；银瓜子兑换硬币；主站观看心跳上报；分享第一个推荐视频（默认开启，-403 风控则跳过）；首页推荐视频投币（默认最多 5 枚，6 级后停止，按每日 50 经验封顶） |
| **网易云音乐** | 黑胶乐签；会员任务奖励一键领取；云贝签到；听歌打卡（歌单前 30 首逐首上报，需配歌单 ID）；免费听（先拉广告、停留 6 秒再领，按 `gainFlag` 判定真实结果）；云贝任务（听歌时长兑云贝等，默认领取全部已完成任务）；云贝增强（预约领云贝、连签抽奖、红心/关注一次、浏览会员中心、统一领奖、当日流水核对）；小众听歌（默认关闭，每首 150 云贝，单日上限 10 首；服务端每次下发的推荐歌单数量不固定，第一次拉几首就做几首） |

> 没填对应 Secret 的平台会自动跳过；各任务的开关和上限见下方「可选配置」。

## 三步开始

> 不想手动操作？把上面的提示词发给 AI，它会替你完成下面全部三步。

### 第 1 步：准备仓库

新建一个仓库（推荐 **Private**），把本项目代码推上去。已经有仓库的跳过这一步。

### 第 2 步：添加 Secrets

打开仓库页面：`Settings → Secrets and variables → Actions → New repository secret`，按下表添加。

**只填你在用的平台就行**，没填的平台会自动跳过。

| Secret | 格式 | 怎么拿 |
| --- | --- | --- |
| `WORKBUDDY_REFRESH_TOKEN` | 一行 `手机号:AT:RT` | 运行 `tools/workbuddy-token/workbuddy_login.py` |
| `TIEBA_BDUSS` | 一行一个 BDUSS | 扩展复制，或手动取 |
| `BILIBILI_ACCOUNTS` | 一行 `SESSDATA=...; bili_jct=...` | 扩展复制，或手动拼 |
| `NETEASE_ACCOUNTS` | 一行 Cookie（含 `MUSIC_U`、`__csrf`；可选 `\|歌单ID` 用于听歌打卡） | 扩展复制，或手动拼接 |

具体怎么取，见下面的「获取凭据」，完整教程在 **[tools/README.md](tools/README.md)**。

> **建议顺手配置免费的 Server酱**（见下文「每日微信推送」）：Cookie 或 Token 失效时会直接推到微信，能第一时间重新登录并更新 Secret，不用等任务连续失败几天后才发现。

### 第 3 步：跑一次

1. 打开仓库的 `Actions` 页面。
2. 左侧选 `Daily Check-in`。
3. 右侧点 `Run workflow`，平台选 `all`，然后运行。
4. 看到每个平台都有一段日志、最后是成功，就配置好了。

之后它会按计划自动运行，不用再管。

## 获取凭据

### 方式一：浏览器扩展（推荐）

1. 打开 `edge://extensions`（Chrome 为 `chrome://extensions`），开启「开发者模式」。
2. 点「加载已解压的扩展程序」，选择本仓库的 `tools/extension/` 文件夹。
3. 点扩展图标，点某站的「登录」，在打开的官网里完成登录。
4. 卡片显示「已记录 1 个」后，点「复制」或「复制全部」。

![CheckinHub Cookie Helper](docs/extension-popup.png)

安装步骤、复制格式、排查方法都在 **[tools/README.md](tools/README.md)**。

### 方式二：手动从开发者工具复制

![在 Application → Cookies 里找到对应 Cookie 并复制 Value](docs/manual-cookie.png)

通用步骤：

1. 在浏览器登录对应网站。
2. 按 `F12` 打开开发者工具，切到 **Application（应用）**。
3. 左侧展开 **Storage（存储）→ Cookies**，点对应站点，比如 `https://music.163.com`。
4. 在列表里找到需要的 Cookie，双击 **Value** 列，复制整段值。

各平台需要的值：

| 平台 | 需要的 Cookie | 填写格式 |
| --- | --- | --- |
| B站 | `SESSDATA`、`bili_jct` | `SESSDATA=值; bili_jct=值`（也支持 `值\|值`） |
| 网易云 | `MUSIC_U`、`__csrf` | `MUSIC_U=值; __csrf=值` |
| 贴吧 | `BDUSS` | 只填值，不要带 `BDUSS=` |

每个值是做什么的：

- **SESSDATA**：B站登录凭证，决定账号身份；失效后 B 站所有任务都会失败。
- **bili_jct**：B站 CSRF 令牌，投币、签到等写操作要用，必须和 SESSDATA 一起填。
- **MUSIC_U**：网易云登录凭证（HttpOnly），网页 JS 读不到，只能在开发者工具里看。
- **__csrf**：网易云 CSRF 令牌，签到、领奖等写接口需要。
- **BDUSS**：百度账号登录凭证（HttpOnly），贴吧签到必需；值中间可能带 `~`，是值的一部分，不要删。

> 如果 Application 面板里找不到，也可以切到 **Network（网络）**，刷新页面后点第一条请求，在 `Request Headers` 的 `Cookie:` 里复制整行。

### WorkBuddy Token

```bash
python tools/workbuddy-token/workbuddy_login.py
# 输入手机号 → 收到短信验证码 → 输出：手机号:AT:RT
```

用手机号和短信验证码直接登录，不需要桌面客户端参与，也不会因为客户端切换账号而让其他账号的 Token 失效。每个账号跑一次，多账号就输出多行。加 `--verify` 会在登录后用 refresh token 试刷新一次，确认能长期续期。

## 可选配置

| 名称 | 作用 | 不填会怎样 |
| --- | --- | --- |
| `STATE_REPO` | 公开仓库需要：独立的私有状态仓库，保存 WorkBuddy 轮换后的 Token | 私有仓库会直接写回本仓库；公开仓库则不保存 |
| `STATE_REPO_TOKEN` | 对 `STATE_REPO` 有 Contents 读写权限的 fine-grained PAT | 同上 |
| `NETEASE_API_BASE` | 自己的网易云 API 实例地址 | 工作流会临时启动一个，跑完销毁 |
| `NETEASE_VIP_REWARD` | 设 `0` 关闭会员任务奖励一键领取（默认开启） | 默认开启 |
| `NETEASE_FREE_LISTEN_MINUTES` | 免费听目标时长（分钟），决定最多尝试几轮 | 1440 |
| `NETEASE_FREE_LISTEN_INTERVAL` | 两次免费听领取之间的间隔秒数 | 15 秒 |
| `NETEASE_YUNBEI_TASK` | 设 `0` 关闭云贝任务领取（听歌时长兑云贝等） | 开启 |
| `NETEASE_YUNBEI_TASK_KEYWORD` | 只领名称含该关键词的云贝任务；默认空字符串 = 领取全部已完成任务 | 空（全部） |
| `NETEASE_YUNBEI_EXTRA` | 设 `0` 关闭云贝增强任务（预约、连签抽奖、红心、关注、浏览会员中心、统一领奖、流水核对） | 开启 |
| `NETEASE_INDIE_LISTEN` | 设 `1` 开启「探索小众歌曲」听歌任务（默认关闭）；服务端每次下发的歌单不固定，拉几首做几首 | 关闭 |
| `NETEASE_INDIE_LISTEN_TIMES` | 每账号每天最多完成次数（0–10）；实际完成数还受当天推荐歌单数量限制 | 5 次 |
| `NETEASE_INDIE_LISTEN_INTERVAL` | 两次听歌之间的冷却秒数 | 180 秒 |
| `BILIBILI_SHARE` | 设 `0` 关闭视频分享（默认开启；命中 -403 风控会自动跳过） | 默认开启 |
| `SERVERCHAN_SENDKEY` | Server酱 SendKey（**免费**，每天 5 条额度），用于微信推送每日汇总和失效提醒 | 收不到推送，Cookie/Token 失效时无法及时知道 |

> `BILIBILI_SHARE`、`NETEASE_VIP_REWARD`、免费听/云贝任务/小众听歌的配置都是仓库 **Variables**（`Settings → Secrets and variables → Actions → Variables`），不是 Secrets。

WorkBuddy 每次运行都会换一个新的 refresh token：

- **私有仓库**：不用做任何额外配置。工作流会自动把新 Token 提交回本仓库的 `state/workbuddy_tokens.json`。
- **公开仓库**：不要把 Token 提交到公开仓库。这时才需要额外建一个 **Private** 状态仓库：
  1. 新建一个 Private 仓库，比如 `checkinhub-state`。
  2. 创建一个 fine-grained PAT，只授权这个仓库，权限选 **Contents: Read and write**。
  3. 在本仓库添加 `STATE_REPO`（填 `用户名/仓库名`）和 `STATE_REPO_TOKEN`（填 PAT）。

### 云贝任务增强（默认开启）

除签到和听歌外，脚本还会做任务中心里的这些云贝任务。接口走 App 的 `/api` 协议（Android 设备 Cookie + `X-MUSIC-LOC-SITE`），不需要 api-enhanced；设 `NETEASE_YUNBEI_EXTRA=0` 可整体关闭。

| 任务 | 做法 | 收益 |
| --- | --- | --- |
| 预约领云贝 | 读取预约状态，自动预约次日奖励；次日按奖励列表逐条领取 | 约 68 云贝/天 |
| 开宝箱 | 宝箱倒计时结束后领取，已领会返回重复请求 | 约 100 云贝/天 |
| 连签抽奖 | 读取连签 3/7/14/28 天档，逐个尝试可领取的档位 | 10~200 云贝/档 |
| 红心歌曲 | 先快照原红心列表 → 红心一首未收藏歌曲 → 领奖 → 取消红心 | 约 10 云贝 |
| 关注歌手 | 先快照原关注列表 → 关注一位未关注歌手 → 领奖 → 取消关注 | 约 10 云贝 |
| 浏览会员中心 | 打开会员中心页面停留 20 秒 → 申请易盾 checkToken → 走新版 xeapi 标记完成 → 领奖 | 约 10~100 云贝 |
| 统一领奖 | 领取任务中心里 `completed=true` 的奖励；跳过分享/小众听歌，避免和现有流程重复 | 视任务 |
| 流水核对 | 分页读取当日云贝流水，汇总成一条「今日 +N 云贝」 | 仅核对 |

说明：

- **收益以流水为准**：每个任务执行前后都对比一次云贝流水，日志和推送写「任务名：到账 +N 云贝」，不信任接口返回的 code。
- **请求有节流**：任务中心的读请求间隔 1.2 秒、写请求间隔 3.2 秒；遇到限流码会停止本轮云贝任务，不会硬撞。
- **领奖去重**：当天已经提交过的任务记录在本地状态里，重复运行不会重复提交。
- **红心/关注会临时改账号数据**：每次都先快照、完成后回滚；接口契约变化时只跳过，不会硬做。
- **浏览会员中心需要 checkToken**：易盾 token 由 `ac.dun.163.com` 下发 tid 后本地算法生成，不需要浏览器或人工验证码；xeapi 握手用 X25519 + AES-GCM。失败只记录一行，不影响其他任务。
- 任务中心每天下发的任务池不同（红心/关注/浏览会员中心不一定每天都有），当天没有的任务直接跳过，不报错。

### 小众听歌任务（默认关闭）

云贝任务中心的「探索小众歌曲」：每首模拟播放 30 秒，约 **150 云贝**，单日最多 10 次（约 1500 云贝/账号）。

**每次下发的数量不固定（重要）**：服务端每次调用推荐接口返回的歌单长度不固定，常见 4-10 首。脚本第一次拉到几首就做几首，所以当天完成 4~7 首是正常的，不是脚本漏做；日志会打印「本次推荐 N 首」和「完成 X/N 次」。单日上限固定 10 首，第 11 次申请凭证会返回「单日完成任务数已达上限」。

想尽量做满 10 首，可以补跑：

- **本地跑（推荐）**：家宽 IP 比 Actions 机房稳。中午跑完后，晚上再跑一次
  `python -m checkin netease --indie-only`，推荐会重新轮换，把当天剩下的额度补上。
  本仓库配套的 `autorun/checkinhub-daily/run_local.py indie` 就是无窗口的补跑入口。
- **Actions**：工作流现在每天跑两次——北京时间 12:00 全部平台并推送，20:20 只补跑小众听歌（不推送）。第二次会重新拉歌单继续做，直到当天 10 首上限。

**默认关闭**，因为代价明显：

- 每首需要 30 秒播放 + **约 180 秒冷却**；实测 35 秒间隔连续跑 9 首只有 3 首计数，180 秒间隔才正常计数
- 默认 5 次/账号约 18 分钟，10 次约 35 分钟；两个账号会接近 1 小时
- 属于风控敏感行为，建议低频使用

**开启方式**：到 `Settings → Secrets and variables → Actions → Variables` 新建：

| Variable | 值 |
| --- | --- |
| `NETEASE_INDIE_LISTEN` | `1` |
| `NETEASE_INDIE_LISTEN_TIMES` | `5`（可设 1–10） |
| `NETEASE_INDIE_LISTEN_INTERVAL` | `180`（秒） |

**仓库怎么管（重要）**：

- 主仓库保持 **Public**：Public 仓库的 Actions 分钟免费，长任务不会产生账单
- WorkBuddy Token 状态放**独立的 Private 仓库**（例如 `checkinhub-state`），并配置 `STATE_REPO` + `STATE_REPO_TOKEN`
- Private 状态仓库只接收 git push、**不运行 workflow，不消耗 Actions 分钟**
- 不要把 Token/状态提交到公开仓库

```text
hzw190/checkinhub        Public    代码 + Actions（免费分钟）
hzw190/checkinhub-state  Private   workbuddy_tokens.json（凭据状态，不跑 workflow）
```

**私有仓库的月度额度（重要）**：GitHub Free 的私有仓库每月只有 **2,000 分钟**，所有 workflow 共用（Linux ×1、Windows ×2、macOS ×10）。按每天 1 次网易云运行估算：

| 场景 | 每天耗时（约） | 每月（约） |
| --- | --- | --- |
| 1 账号 × 5 次 + 基础任务 | 20–25 分钟 | 600–750 分钟 |
| 2 账号 × 5 次 + 基础任务（含其他平台） | 45–55 分钟 | 1,350–1,650 分钟 |
| 2 账号 × 10 次 + 基础任务（含其他平台） | 70–80 分钟 | 2,100–2,400 分钟 → **超出免费额度** |

如果主仓库必须设为 Private，建议把 `NETEASE_INDIE_LISTEN_TIMES` 降到 3–5，或单独跑 `platform=netease`。Public 仓库不受这个限制。

B站每天最多投 5 枚币，账号到 6 级后自动停止。想调整的话，在 `.github/workflows/daily.yml` 的 `env` 里加一行 `BILIBILI_COIN_MAX: "10"`（设 `0` 关闭）。

B站的分享视频默认开启，但 `share/add` 对非浏览器调用普遍返回 `-403`（账号级风控）。脚本按 BiliBiliToolPro 的做法只尝试一次，命中 -403 就跳过当日分享，不影响其他任务；不想发这个请求就在 Variables 里设 `BILIBILI_SHARE=0`。

## 每日微信推送（免费，强烈建议配置）

**Server酱免费版就够用，不需要付费。** 免费额度是每天 5 条，本项目默认每天只发 1 条（北京时间 12:00 的汇总），只有手动运行才会额外发送。

推荐配置的核心理由：Cookie 和 Token 会过期，而且是**静默过期**——不配推送的话，经常要等某天打开 Actions 才发现已经连续失败好几天。配置后：

- 哪个平台、第几个账号失效，会直接推到微信，可以马上重新登录并更新 Secret；
- 需要处理的问题排在最前面，标题带「需处理」，不用翻日志；
- 当天各平台的具体收益也会一起汇总，顺便确认任务真的执行了。

每天 12:00 的运行结束后，会把当天各平台的具体收益（签到积分、投币经验、听歌打卡等）和 Token/Cookie 失效提醒一起发到微信。

### 开启方法

1. 打开 [sct.ftqq.com](https://sct.ftqq.com)，用微信扫码登录。
2. 复制页面上的 **SendKey**。
3. 到仓库 `Settings → Secrets and variables → Actions`，新建 `SERVERCHAN_SENDKEY`，粘贴 SendKey。

手动运行一次工作流也会推送，方便测试。不配置也能正常签到，只是收不到失效提醒。

### 推送内容示例

下面是一版**全部任务都完成、没有需要处理项**的完整示例（数字是示例值，实际以当天接口返回为准）：

```text
## CheckinHub 每日汇总

时间：2026-12-14 12:00（北京时间）

### WorkBuddy

- 账号1：套餐基础积分 剩 500/总 500
- 账号1：平台奖励积分 剩 851/总 3372
- 账号1：积分合计 1351，连签 7 天
- 账号1：任务完成 14/14，等级 5
- 账号1：今日签到 +20 积分
- 账号1：其他活动 +760 积分
- 账号1：今日净增 +780 积分

### 百度贴吧

- 账号1：今日已签到 20 个吧

### B站

- 账号1：大会员签到：成功，经验包：成功
- 账号1：粉丝牌点亮 2/2 枚（+亲密度）
- 账号1：银瓜子换硬币：成功（+1 硬币）
- 账号1：观看视频：成功（+5 经验）
- 账号1：分享视频：成功（+5 经验）
- 账号1：投币：5 枚（+50 经验）

### 网易云音乐

- 账号1：黑胶乐签：成功
- 账号1：会员任务奖励：已领取（+5 成长值）
- 账号1：云贝签到：成功
- 账号1：听歌打卡：30/30 首
- 账号1：云贝任务：暂无已完成可领取
- 账号1：预约领云贝：今日已预约（明日 +68）
- 账号1：连签抽奖：+100 云贝（第 3 天档）
- 账号1：红心歌曲：完成（+10 云贝）
- 账号1：关注歌手：完成（+10 云贝）
- 账号1：浏览会员中心：完成（+10 云贝）
- 账号1：云贝任务领奖：领取 2 项 +50 云贝
- 账号1：云贝流水：今日 +235 云贝（已核对 3 页）
- 账号1：免费听：未领到（没有可用广告）
- 账号1：小众听歌：推荐 4 首，完成 4/4 次（+600 云贝）
- 昨日小众听歌晚间补跑：账号1 完成 6/6 次（+900 云贝）

由 CheckinHub 自动发送
```

说明：

- 当天任务池里没有红心/关注/浏览会员中心时，对应的行不会出现；已预约但当天没有可领奖励时，也不会出现「预约奖励」行。
- 「昨日小众听歌晚间补跑」只在昨晚确实跑过补跑时出现；补跑本身不推送，避免一天两条消息。
- 收益全部以云贝流水为准，接口返回成功但流水没增加的不会写成到账。

有平台需要处理时，标题会变成 `CheckinHub 每日汇总 12-14 需处理`，正文顶部会先列出：

```text
### 需要处理

1. B站 账号2：SESSDATA 或 bili_jct 已失效，请重新登录后更新 Secret
```

各平台任务项和收益都来自当次运行的实际结果；当天已经完成或触发上限的任务会显示 `+0`、`已跳过` 或 `已签`，不会隐藏。Actions 日志末尾的「汇总」也会逐条打印同样的详情，即使 Server酱没配置或推送失败，也能在日志里看到。

推送里只有统计和提醒，不包含任何 Cookie 或 Token。

本地想测试推送：

```bash
SERVERCHAN_SENDKEY=你的SendKey CHECKIN_PUSH=1 python -m checkin all
```

## 定时

- 每天固定两次：北京时间 **12:00**（UTC 04:00）全部平台一起跑并推送当日汇总；**20:20**（UTC 12:20）只补跑网易云小众听歌、不推送。
- 补跑原因：服务端白天下发的推荐歌单可能只有 4-10 首，脚本第一次拉几首就做几首；晚上的补跑会重新拉歌单继续做，直到当天 10 首上限。日志里会记录「本次推荐 N 首」。想在本机手动补跑，用 `run_local.py indie`。
- 晚间补跑结果会写到 `state/indie_night.json`（只含推荐数、完成数、云贝数，不含任何凭据），第二天中午的推送会多一行「昨日小众听歌晚间补跑：账号N 完成 X/Y 次（+Z 云贝）」。本地跑同样生效；Actions 会把这个文件自动提交到主仓库。
- 云贝增强任务（预约/连签/红心/关注/浏览会员中心）会让 12:00 的运行多花约 1 分钟（浏览会员中心要停留 20 秒），失败只记录、不中断。
- WorkBuddy 的「夜猫子」只在 23:00–08:00 计数，中午这次会跳过；「旅行」也需要早上出发，中午可能领不到礼物。想拿满这两个任务，可以在本机早上补跑一次 `python -m checkin workbuddy`。
- 也可以在 Actions 页面手动运行，并选择只跑某一个平台；手动选 `all` 会跑全部。
- GitHub 的 `schedule` 在整点和高负载时可能延迟（实测有延迟数小时的情况）。对时间敏感的任务，建议放本机跑，Actions 只做兜底。
- 网易云用到的加密服务只在运行期间临时启动，跑完即销毁，Cookie 不会离开 GitHub；npm 包会缓存到 `~/.npm/_npx`，启动失败自动重启一次，接口偶发 502/503/504 会退避重试一次。
- 开启小众听歌后，12:00 的运行会明显变长（5 次约 18 分钟/账号，10 次约 35 分钟/账号）；工作流超时已设为 90 分钟，该任务默认关闭。实际完成数取决于当天服务端下发的推荐歌单（常见 4-10 首），不足 10 首时晚上 20:20 的补跑会继续。
- 如果仓库 60 天没有任何提交，GitHub 可能暂停定时任务；去 Actions 页面点一次 `Enable` 即可恢复。

## 本地运行

```bash
python -m pip install -r requirements.txt
cp .env.example .env         # 按需填写
set -a; source .env; set +a  # Windows Git Bash / Linux / macOS

python -m checkin --list     # 只看配置状态
python -m checkin all        # 全部平台
python -m checkin tieba      # 只跑单个平台
python -m checkin --dry-run  # 只读，不发写请求
python -m checkin --query    # 只查 WorkBuddy 积分/成长
python -m checkin --refresh  # 只刷新 WorkBuddy Token
python -m checkin netease --indie-only           # 只补跑网易云小众听歌
python -m checkin netease --indie-only --no-push # 补跑且不发 Server酱推送
python -m unittest discover -s tests
```

> 本地跑 WorkBuddy 会真实完成任务并轮换 Token。只想验证登录态时用 `--query`。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 某个平台显示「未配置，跳过」 | 对应的 Secret 是空的，补上即可 |
| 贴吧提示「BDUSS 失效或获取 tbs 失败」 | 重新复制 BDUSS，注意不要带多余空格或引号 |
| B站提示「Cookie 无效或未登录」 | `SESSDATA` 过期了，重新登录后更新 Secret |
| B站粉丝牌全部点亮失败 | 直播间没开播属正常；也可能是风控，隔天会自动重试 |
| B站分享提示风控拒绝 | 正常：该接口对非浏览器调用普遍 -403，脚本只尝试一次并跳过；可设 `BILIBILI_SHARE: "0"` 关闭 |
| 网易云请求失败 | 看日志里有没有 `api-enhanced ready`；如果填了 `NETEASE_API_BASE`，检查那个实例是否可达 |
| 听歌打卡部分失败 | `/scrobble/v1` 依赖 `clientlog3.music.163.com`，机房 IP 偶尔会被拦成 502；脚本连续失败 3 首后会停掉 v1，改用旧 `/scrobble` 接口补报，并把最终失败数汇总成一条 |
| 免费听提示「权益下发失败」 | 服务端没有拿到有效广告曝光：脚本会先 `/ad/get` 拉广告、按 `clickStayTime` 停留再领，第一次失败就停止，不再空撞。日志里会写明「没有可用广告」或服务端拒绝原因；每天可领次数本身只有 1~4 次 |
| 免费听一直「没有可用广告」 | Actions 机房 IP 通常拿不到网易的激励广告，属于正常现象；脚本会直接停止。想领免费听时长建议在本机（家宽 IP）跑 |
| 云贝任务没有领到 | 默认领取 `/yunbei/tasks` 里所有 `completed=true` 的任务，日志会打印任务名、状态和阶梯档位。免费听页面的「今日听歌可得 180 云贝」阶梯任务目前不在该接口里，脚本暂时领不到 |
| 云贝增强任务跳过或提示「契约变化」 | 任务中心每天下发的任务池不同，红心/关注/浏览会员中心不一定每天都有；接口字段变化时脚本会跳过并写日志，不影响其他任务 |
| 红心/关注后数据没恢复 | 脚本会在 `finally` 里取消红心和关注；如果回滚请求也失败，日志会记录「任务进度未确认」，下一次运行前的红心/关注快照会基于当前状态，不会重复操作 |
| 云贝流水和预期不符 | 收益以流水前后差值为准，重试 3 次；仍没有新流水会写「暂未核对到新增流水」。服务端账单有延迟，可第二天再看 |
| 小众听歌完成数少于 10 首 | 先看日志里的「本次推荐 N 首」：服务端每次下发的歌单长度不固定（常见 4-10 首），脚本拉几首就做几首，不是漏做。晚上补跑一次（本机 `run_local.py indie`，或 Actions 20:20 那次）会重新拉歌单继续做 |
| 小众听歌只计了部分/没到账 | 服务端有冷却：两次听歌至少间隔约 180 秒；35 秒间隔会大量漏计。把 `NETEASE_INDIE_LISTEN_INTERVAL` 设为 180、次数降到 5 更稳 |
| WorkBuddy 续期失败 | RT 失效了，重新运行 Token 脚本并更新 Secret |
| 扩展一直显示「未检测到登录」 | 确认登录的是同一个浏览器配置文件；到扩展详情里允许该站点的网站访问权限 |
| 没有收到 Server酱推送 | 确认 `SERVERCHAN_SENDKEY` 已填写；推送只在每天 12:00 的运行和手动运行时发送 |
| 两个仓库同时跑 WorkBuddy | 不要这样做：同一账号的 RT 会互相覆盖 |

## 目录结构

```text
checkin/                    签到主程序（Python）
  __main__.py               命令行入口：all / 单平台 / --list / --dry-run
  common.py                 环境变量、Session、日志、账号解析
  workbuddy/                auth.py（Token 池） client.py（API） tasks.py（任务）
  tieba.py
  bilibili.py
  netease.py
  push.py                   Server酱每日汇总推送
.github/workflows/daily.yml 唯一的定时工作流
tools/                      获取凭据的工具
  extension/                浏览器扩展：登录后自动记录 Cookie
  workbuddy-token/          WorkBuddy Token 登录脚本（手机号 + 短信验证码）
  README.md                 扩展与脚本的完整教程
state/                      本地运行或私有仓库工作流生成的状态（Token；公开仓库不提交）
tests/                      单元测试
```

## 安全说明

- Cookies 和 Token 只存在两个地方：你浏览器的本地存储，和 GitHub 仓库的 Secrets。
- 工作流日志不会打印任何凭证。
- Server酱推送只包含统计和提醒，不包含任何 Cookie 或 Token。
- WorkBuddy 轮换后的 Token：私有仓库会提交到 `state/`；公开仓库请用独立的状态仓库，不要把 Token 提交到公开仓库。
- 建议使用私有仓库；如果公开，至少确保 Secrets 里没有可被读取的内容（Secrets 本身不会暴露）。

## 更新日志

### 2026-12-13

- WorkBuddy：修复切换账号导致旧账号 Token 失效的问题。
- WorkBuddy：新增小程序通道任务，覆盖对话、专家、定时任务和灵感。
- 网易云音乐：小众听歌注明当天推荐几首，晚上的补跑结果在第二天推送里单独展示。
- 网易云音乐：新增云贝预约、连签抽奖、红心/关注、浏览会员中心和当日收益核对。
- 网易云音乐：云贝任务补开宝箱和预约奖励领取，请求加节流，重复领奖自动跳过。
- 定时新增晚上的一轮小众听歌补跑，本机和 Actions 都支持。

### 2026-12-10

- WorkBuddy：已签到时不再误报接口异常，积分查询失败显示未知而不是 0。
- WorkBuddy：Token 续期后立即保存，避免账号因凭据丢失而失效。

### 2026-12-07

- WorkBuddy：登录失效会明确报错，并加入每日推送提醒。
- 网易云音乐：会员任务奖励显示实际获得的成长值。
- 百度贴吧：汇总改为只显示今日已签到的吧数。
- 运行日志移除表情符号，格式统一。

### 2026-12-06

- 定时改为每天北京时间 12:00 一次，全部平台一起跑并推送汇总。
- 网易云音乐：听歌打卡失败自动回退，免费听按实际结果统计，新增云贝任务领取。
- 淘宝幸运星：任务领取常触发滑块验证、容易被风控，已移除。

### 2026-12-03

- WorkBuddy：Token 获取与续期适配新版客户端，支持解密新版客户端 Token。

