# 工具包：获取签到凭据

这个文件夹里有两个工具，专门解决「凭据从哪来」：

| 工具 | 用途 | 能拿到 |
| --- | --- | --- |
| [`extension/`](extension/) | 浏览器扩展，登录后自动记下 Cookie | B站、网易云、贴吧 |
| [`workbuddy-token/`](workbuddy-token/) | 手机号 + 短信验证码登录 WorkBuddy | `手机号:AT:RT` |

这些工具都只在本机工作：扩展不发起网络请求，登录脚本只把手机号和验证码发给 WorkBuddy 官方登录接口。

---

## 一、浏览器扩展（推荐）

### 安装

1. 打开浏览器的扩展管理页：
   - Edge：地址栏输入 `edge://extensions`
   - Chrome：地址栏输入 `chrome://extensions`
2. 打开「开发者模式」开关。
3. 点「加载已解压的扩展程序」。
4. 选择本仓库的 `tools/extension/` 文件夹。
5. 点工具栏的拼图图标，把 CheckinHub 固定出来，以后点一下就能打开。

> 如果你拿到的是 `checkinhub-extension.zip`，先解压，再选择解压出来的文件夹，效果一样。

### 使用（三步）

1. **登录**：点扩展图标 → 点某一站的「登录」（点图标或名字也可以）→ 浏览器打开对应官网 → 完成登录。
2. **确认记录**：回到扩展，卡片上出现绿点和「已记录 1 个」，说明 Cookie 已经存下来了。
3. **复制**：点该站右侧「复制」，或点底部「复制全部」；各站内容分别填到 GitHub Secrets 的 `BILIBILI_ACCOUNTS`、`NETEASE_ACCOUNTS`、`TIEBA_BDUSS`。

| 站点 | 打开的官网 | 登录后需要的字段 |
| --- | --- | --- |
| B站 | `bilibili.com` | `SESSDATA`、`bili_jct` |
| 网易云 | `music.163.com` | `MUSIC_U`、`__csrf`（整段 Cookie） |
| 贴吧 | `tieba.baidu.com` | `BDUSS` |

### 复制出来的格式

```text
=== BILIBILI_ACCOUNTS ===
SESSDATA=xxxx; bili_jct=yyyy

=== NETEASE_ACCOUNTS ===
MUSIC_U=xxxx; __csrf=yyyy; ...

=== TIEBA_BDUSS ===
xxxx
```

复制全部时会带 `=== 名字 ===` 这样的分隔行。往 GitHub 里填的时候，只粘对应那段下面的内容，分隔行不要粘。

几个细节：

- **多账号**：退出当前账号，登录另一个账号，扩展会自动追加一条（同一账号不会重复），每个站点最多保留 10 条。
- **网易云歌单**：弹窗底部「网易云歌单 ID」可填可不填。填了以后复制出来是 `Cookie|歌单ID`，用于听歌打卡任务。
- **清空**：每张卡片右边的垃圾桶只清这一站；底部「清空记录」清全部。

### 常见问题

| 现象 | 处理 |
| --- | --- |
| 一直显示「未检测到登录」 | 确认登录的是当前这个浏览器、当前这个用户配置文件；登录后点一次「重新获取」 |
| 换了浏览器登录还是不行 | `edge://extensions` → CheckinHub → 详细信息 → 网站访问权限，确认允许访问该站点（不要选「单击时」） |
| 登录了但没自动记录 | Cookie 有时会晚几秒写入，点「重新获取」即可 |
| 复制后签到提示 Cookie 无效 | 可能是旧快照，先点垃圾桶清空该站，重新登录后再复制 |
| 换账号后旧账号还在 | 这是给多账号用的；不需要就在对应卡片点垃圾桶 |

### 安全

- 扩展只申请 `cookies`、`storage`、`tabs` 三个权限，不联网、不上传数据。
- 复制出来的内容等于账号的登录凭证，不要发到群里，也不要提交到代码仓库。
- 不想用了：点「清空记录」，或在扩展管理页移除。

---

## 二、手动获取 Cookie（不用扩展）

不想装扩展，或者临时在别的电脑上操作时，可以用开发者工具手动复制。

![在 Application → Cookies 里找到对应 Cookie 并复制 Value](../docs/manual-cookie.png)

通用步骤：

1. 在浏览器登录对应网站。
2. 按 `F12` 打开开发者工具，切到 **Application（应用）**。
3. 左侧展开 **Storage（存储）→ Cookies**，点对应站点（`https://www.bilibili.com`、`https://music.163.com`、`https://tieba.baidu.com`）。
4. 找到需要的 Cookie，双击 **Value** 列，复制整段值。

各平台需要的值：

| 平台 | 需要的 Cookie | 填成什么格式 |
| --- | --- | --- |
| B站 | `SESSDATA`、`bili_jct` | `SESSDATA=值; bili_jct=值`（也支持 `值\|值`） |
| 网易云 | `MUSIC_U`、`__csrf` | `MUSIC_U=值; __csrf=值` |
| 贴吧 | `BDUSS` | 只填值，不要带 `BDUSS=` |

每个值是做什么的：

- **SESSDATA**：B站登录凭证，失效后所有 B 站任务都会失败。
- **bili_jct**：B站 CSRF 令牌，投币、签到等写操作要用，要和 SESSDATA 成对。
- **MUSIC_U**：网易云登录凭证（HttpOnly），`document.cookie` 读不到。
- **__csrf**：网易云 CSRF 令牌，签到、领奖等写接口需要。
- **BDUSS**：百度账号登录凭证（HttpOnly），贴吧签到必需；中间可能带 `~`，不要删。

> 如果 Application 面板里没有对应站点，先在网页上刷新一次；仍然找不到，就改用 **Network（网络）** 面板，刷新后从请求头的 `Cookie:` 里复制整行。

---

## 三、WorkBuddy Token 脚本

WorkBuddy 的凭据是 `手机号:AT:RT`。登录脚本用手机号和短信验证码直接向 WorkBuddy 官方插件接口换取 Token，不读取桌面客户端文件，也不需要客户端登录。

### 前置条件

- 有 Python 3 和 `requests`（`pip install requests`）。
- 手机能收到 WorkBuddy 的登录验证码。

### 用法

```bash
# 交互式：输入手机号 → 收到验证码 → 输出 手机号:AT:RT
python tools/workbuddy-token/workbuddy_login.py

# 直接指定手机号
python tools/workbuddy-token/workbuddy_login.py 13800000000

# 登录后用 refresh token 再试刷新一次，确认能长期续期
python tools/workbuddy-token/workbuddy_login.py --verify
```

把输出的整行 `手机号:AT:RT` 填进 `WORKBUDDY_REFRESH_TOKEN`。多账号就每个账号跑一次，输出多行，每行一个。

### 为什么不用客户端提取

桌面客户端切换账号或退出登录时，会主动向服务端注销上一个账号的 Token，导致旧账号的签到直接 401。短信登录走独立通道，多个账号的 Token 可以同时有效，也不会因为切号互相影响。

### 常见问题

| 现象 | 处理 |
| --- | --- |
| 收不到验证码 | 确认号码格式正确；发送频繁时等一会儿再试 |
| 验证码失效 | 验证码约 5 分钟有效，重新运行脚本发送新的 |
| `RT 不是 eyJ 开头的三段式 JWT` | 登录接口返回异常，重新登录一次；仍失败就提 issue 并附上脱敏信息 |
| 多账号只想要其中一个 | 每个账号单独运行一次，把需要的那一行填进 `WORKBUDDY_REFRESH_TOKEN` |

---

## 四、凭据对照表

| 平台 | GitHub Secret | 来源 |
| --- | --- | --- |
| WorkBuddy | `WORKBUDDY_REFRESH_TOKEN` | 本文件夹 `workbuddy-token/` 脚本 |
| 贴吧 | `TIEBA_BDUSS` | 扩展「复制」，或手动取 `BDUSS` |
| B站 | `BILIBILI_ACCOUNTS` | 扩展「复制」，或手动拼 `SESSDATA=...; bili_jct=...` |
| 网易云 | `NETEASE_ACCOUNTS` | 扩展「复制」，或手动拼接 `MUSIC_U` 与 `__csrf` |

多账号就一行一个，不要用逗号分隔。
