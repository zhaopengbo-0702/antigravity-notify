# antigravity-notify

**Google Antigravity 跨平台（macOS / Windows / Linux）提示音 + 带真实文字预览的桌面通知 Skill**（零第三方依赖）。

用 Antigravity 干活时你可以放心切去刷网页、看论文或写文档——需要你点「允许 / 拒绝」、AI 给你出选择题、整个活干完了、或者报错卡住了，都会自动**放大音量响铃 + 右上角弹出带真实文字预览的通知**；在 macOS 上**点一下通知直接跳回 Antigravity**（彻底告别误跳「脚本编辑器」）。

---

## 完整手把手教程（零基础一步一步跟着做）

### 第 1 步：下载仓库（两种方式二选一）

#### 方式 A：装成 Antigravity Skill，让 AI 自己帮你装（最省事）

打开终端（macOS 按 `Cmd + Space` 搜 `终端` / Windows 打开 PowerShell），复制粘贴下面命令并回车：

**macOS / Linux：**
```bash
git clone https://github.com/zhaopengbo-0702/antigravity-notify.git ~/.gemini/config/skills/antigravity-notify
```

**Windows (PowerShell)：**
```powershell
git clone https://github.com/zhaopengbo-0702/antigravity-notify.git "$HOME\.gemini\config\skills\antigravity-notify"
```

装好后，新开一个 Antigravity 对话直接跟它说：
> 「帮我用 `antigravity-notify` 配置提示音和弹窗预览」

AI 就会自动帮你跑完后面的安装和测试步骤。

#### 方式 B：自己手动一键安装（2 分钟搞定）

在终端把仓库克隆到本地并进入目录：

```bash
git clone https://github.com/zhaopengbo-0702/antigravity-notify.git
cd antigravity-notify
```

---

### 第 2 步：运行一键安装脚本

在 `antigravity-notify` 目录里运行对应系统的安装命令（零第三方依赖，用系统自带 Python 3 即可）：

**macOS / Linux：**
```bash
python3 scripts/install.py
```

**Windows (PowerShell / CMD)：**
```powershell
py -3 scripts\install.py
```

安装脚本会自动帮你做 3 件事：
1. 把核心脚本复制到安全目录（macOS/Linux 在 `~/.local/share/antigravity-notify/`，Windows 在 `%LOCALAPPDATA%\antigravity-notify\`），避开 Antigravity 的受保护配置目录。
2. **自动备份**你原有的 `~/.gemini/config/hooks.json`，只安全合并 `task-complete-sound` 和 `need-decision-sound` 两条规则，**不会覆盖你的其他 Hook**。
3. **macOS 专属**：自动在脚本同目录编译一个不占 Dock 栏的极简小程序 **`AntigravityNotify.app`**（带 Antigravity 图标），专门负责发通知并在你点击横幅时直接切回 Antigravity。

---

### 第 3 步：首次运行测试 & 打开系统通知开关（关键！）

先在终端跑一次测试命令，会依次播放 3 声提示音并弹出 3 条带文字预览的通知：

**macOS / Linux：**
```bash
python3 ~/.local/share/antigravity-notify/notify_hook.py test
```

**Windows (PowerShell)：**
```powershell
py -3 "$env:LOCALAPPDATA\antigravity-notify\notify_hook.py" test
```

#### macOS 用户必看（只做这一次，以后永久生效）：

1. **第一次跑测试时，如果系统弹出授权提示，或者带你跳进了「系统设置 → 通知 → Antigravity」——别慌，这就是对了！**
   * 因为 `AntigravityNotify.app` 是刚新建的小程序，macOS 第一次发通知前默认把它的开关关着。
2. **把页面最上方的「允许通知」开关打开（变成蓝色）。**
   * 开完以后就再也不会跳到系统设置页了。
3. **顺手检查同一个页面里的下面两项（强烈推荐）：**
   * **提醒样式**：默认「**临时**」会在约 5 秒后自动收起；如果你想离开屏幕一会儿回来还能一眼看到并点它跳回 Antigravity，建议改成「**持续**」（横幅会一直停在右上角等你点）。
   * **显示预览**：确认设为「**默认 / 解锁时**」或「**始终**」，这样通知正文就能完整显示问题、命令摘要和最新回复文字，不会只剩标题。
   * *(不用担心声音重音：提示音由 `afplay` 3 倍增益单独播放，横幅本身不附带系统提示音。)*
4. **关掉系统设置窗口，重新跑一遍上面的 `test` 命令。**

#### Windows / Linux 用户检查：
* **Windows**：如果没看到右下角弹窗，去「设置 → 系统 → 通知」确认总开关已打开，并关闭「专注助手 / 勿扰模式」。
* **Linux**：确保系统已安装 `notify-send`（Ubuntu/Debian 可运行 `sudo apt install libnotify-bin`），音频会自动选用 `paplay` / `pw-play` / `aplay` / `ffplay` / `canberra-gtk-play`。

---

### 第 4 步：亲自验证 3 个效果

重新跑完 `test` 命令后，确认下面 3 件事全部正常：

1. **听声音（3 种场景不同音效）**：
   * 第 1 声 **`Ping`**（清脆“叮”）→ 需要你判断 / 点允许
   * 第 2 声 **`Glass`**（柔和完成音）→ 整个任务完成
   * 第 3 声 **`Basso`**（低沉提示音）→ 出错或达到上限中断
2. **看文字预览**：右上角通知横幅里会直接显示具体的问题预览、命令摘要或最新回复正文，不用盲猜发生了什么。
3. **测点击跳回（macOS 重点体验）**：
   * 趁横幅还在右上角（或点开右上角通知中心），**先切去别的软件窗口（比如浏览器 / 访达），再点一下那条带 Antigravity 图标的通知**；
   * 画面直接切回 **Antigravity**，不再跳到「脚本编辑器」，就说明 100% 搞定了！

---

### 第 5 步：新开一个对话窗口让规则全量生效

Antigravity 已经开着的旧对话窗口可能会继续沿用旧的 `hooks.json` 缓存：
* **新开一个对话**（或直接重启一次 Antigravity），之后所有新对话都会立刻按这套新规则工作。

---

### 第 6 步（可选）：按自己习惯微调参数或卸载

觉得声音不够大、2 秒延迟想改长改短，或者想换音效？直接再跑一遍 `install.py` 覆盖参数即可（安全无损，自动备份）：

```bash
# 例 1：把音量调大到 4.0 倍，或者调小到 2.0 倍
python3 scripts/install.py --volume 4.0

# 例 2：不想用默认的自适应算法，想手动固定成 4 秒
python3 scripts/install.py --pending-delay 4.0

# 例 3：希望命令审批一律不响（绝对零误报，只响选择题/计划/完成/报错）
python3 scripts/install.py --mode strict

# 例 4：macOS 换别的系统提示音（/System/Library/Sounds/ 下任选）
python3 scripts/install.py --decision-sound /System/Library/Sounds/Hero.aiff

# 预览将要写入的 hooks.json 但不实际修改文件
python3 scripts/install.py --dry-run

# 完整卸载（只移除本工具的两条 Hook，保留你的其他配置并留备份）
python3 scripts/install.py --uninstall
```

---

## 什么时候会响？什么时候保持静音？

Antigravity 目前支持 6 个生命周期 Hook 事件（`SessionStart`、`PreToolUse`、`PostToolUse`、`PreInvocation`、`PostInvocation`、`Stop`），暂未提供单独的 `PermissionRequest` 事件。本工具通过 **`PreToolUse` + `PostToolUse` + `Stop` 联动** 精准区分“自动放行的快命令”和“卡住等你点的审批框”：

| 场景 / Scenario | 触发条件 / Trigger | 延迟 / Timing | 默认声音 / Default Sound | 弹窗正文预览 / Preview |
| :--- | :--- | :--- | :--- | :--- |
| **AI 出选择题 / 审计划 / 特殊权限** | `ask_question` / `ask_user_question` / `ask_custom_permission` / `RequestFeedback: true` | **0 秒立刻响** | macOS `Ping` / Win `Notify System Generic` / Linux `dialog-information` | 问题内容 / 权限内容 / 计划摘要 |
| **命令 / 文件 / MCP 权限审批框** | `run_command`（无论沙箱内还是 `BypassSandbox`）、`write_file` / `edit_file`、`call_mcp_tool` / `mcp_*` 卡住未完成 | **自适应启发式（`auto`）**<br>高危/首次 2.2～2.5s；已放行慢命令自动学习延后，上限贴合 `WaitMsBeforeAsync` | 同上 | 具体命令摘要 / 目标文件名 / 工具名 |
| **整轮任务完成** | `Stop` 正常结束且 `fullyIdle != false` | **立刻响** | macOS `Glass` / Win `Notify Calendar` / Linux `complete` | 自动截取 `transcriptPath` 最新一条回复正文 |
| **报错 / 超限中断** | `Stop` 为 `ERROR` / `MAX_INVOCATIONS` / `MAX_TOKEN_BUDGET_EXCEEDED` 等 | **立刻响** | macOS `Basso` / Win `Critical Stop` / Linux `dialog-error` | 具体报错信息预览 |
| **静音不打扰** | 正常自动跑完的命令与文件读写（含已学会耗时的 `gh api` 等慢网络命令）、手动点停 (`USER_CANCELED`)、等待后台子任务 (`fullyIdle: false`) | **不响** | 无 | 无 |

### 自适应启发式引擎是怎么减少误报的？（默认 `--pending-delay auto`）

固定死等 2 秒会误报慢网络命令（如 `gh api`、读大 PDF 的 Python 脚本），固定等太久又嫌审批响应慢。本工具内置了轻量自适应学习器（数据存在 `/tmp/agy_notify_stats.json`，越用越准）：

1. **内置脱敏实测冷启动基线（开箱即准）**：
   * 基于真实 Antigravity 运行分布预置了脱敏先验基准（不含任何个人路径或隐私）：
     * 沙箱外高风险命令（`BypassSandbox`）→ **2.2～2.5 秒**快提醒；
     * 常规写/改文件 → **2.5 秒**（平时 `< 1s` 完成，顺带吸收并发文件编辑的云端安全审核抖动）；
     * 本地常用命令（`git commit`/`rm`/`cp`）→ **3.0 秒**，只读安全命令（`ls`/`grep`/`git status`）→ **3.5 秒**；
     * 沙箱内 `python3` 脚本 → **4.5 秒**，网络 CLI（`gh api`/`git push`/`curl`/`npm install`）→ **5.5～6.0 秒**，MCP 工具 → **4.0 秒**。
2. **经验贝叶斯在线学习（`P85` 平滑过渡 + 误报自愈）**：
   * 每次自动放行的命令在 `PostToolUse` 结束时，脚本按命令签名记录真实耗时，并按 `(2 × 基线先验 + n × 本机实测) / (2 + n)` 自动过渡到你这台电脑的真实速度；
   * 如果某次误报完命令很快自己跑完了，还会**自动调高该命令阈值实现自愈**；真正的人工审批长等待会被自动剔除，**绝不污染学习数据**。
3. **`WaitMsBeforeAsync` 上界保护**：
   * Antigravity 对自动放行的慢命令会在 `WaitMsBeforeAsync` 到达时自动转后台并触发 `PostToolUse`，因此学习上限自动贴合 `WaitMsBeforeAsync + 1.5s`，而真正卡在权限弹窗的命令永远不会转后台，必定会响！

### 三种模式对比 / Modes

| 模式 / Mode | 行为 / Behavior | 适合谁 |
| :--- | :--- | :--- |
| **`smart`（默认推荐）** | 选择题/计划 0 秒响；命令/文件/MCP 启用**自适应启发式引擎**（`auto`），高危快响、常用慢命令越用越安静 | 既不想漏掉「允许 / 拒绝」审批框，又不想被慢网络/脚本命令反复误报 |
| **`strict`** | 彻底不监听 `run_command`，只在选择题 / 计划审阅 / 自定义权限 / 完成 / 报错时响 | 追求绝对零误报，不需要命令审批提醒 |
| **`aggressive`** | 在 `smart` 基础上，遇到 `BypassSandbox: true` 沙箱外命令 0 秒立刻响 | 希望沙箱外命令第一时间响铃 |

---

## 跨平台实现与参数速查

| 平台 / OS | 声音引擎 / Audio | 桌面弹窗 / Banner | 依赖 / Dependencies |
| :--- | :--- | :--- | :--- |
| **macOS** | `afplay -v 3.0` + `/System/Library/Sounds/*.aiff` | 自动编译 `AntigravityNotify.app`（带 Antigravity 图标，点击直跳 Antigravity） | 零额外依赖（系统自带 Python 3 + `osacompile`） |
| **Windows** | `winsound` + `C:\Windows\Media\*.wav` | PowerShell 原生 WinRT Toast（失败自动回退托盘气泡） | 零额外依赖（Python 3 + 系统 PowerShell） |
| **Linux** | 自动探测 `paplay` / `pw-play` / `aplay` / `ffplay` / `canberra-gtk-play` | `notify-send` | 桌面环境自带音频工具与 `libnotify` |

| CLI 参数 / Flag | 环境变量 / Env Var | 默认值 / Default | 说明 / Description |
| :--- | :--- | :--- | :--- |
| `--mode` | — | `smart` | `smart` / `strict` / `aggressive` |
| `--pending-delay` | `AGY_NOTIFY_PENDING_DELAY` | `auto` | `auto`（自适应启发式），或填固定秒数如 `3.0`（`0` 表示关闭） |
| `--volume` | `AGY_NOTIFY_VOLUME` | `3.0` | macOS `afplay` / Linux `paplay` 音量增益 |
| `--debounce` | `AGY_NOTIFY_DEBOUNCE` | `1.5` | 同类通知防抖秒数（防连环爆响） |
| `--decision-sound` | `AGY_NOTIFY_DECISION_SOUND` | 系统默认 | 自定义决策/审批提示音路径 |
| `--stop-sound` | `AGY_NOTIFY_STOP_SOUND` | 系统默认 | 自定义完成提示音路径 |
| `--error-sound` | `AGY_NOTIFY_ERROR_SOUND` | 系统默认 | 自定义报错提示音路径 |
| `--target-bundle-id` | — | `com.google.antigravity` | macOS 点击通知横幅时激活的目标应用 Bundle ID |
| `--log-file` | `AGY_NOTIFY_LOG` | `/tmp` 或 `%TEMP%` 下 `agy_notify_hook.log` | 排查日志路径（自动限制 128 KB） |

---

## 常见问题排查 / Troubleshooting

* **有声音但看不到右上角弹窗**：
  * **macOS**：打开「系统设置 → 通知 → Antigravity」，确认「允许通知」已打开，且顶部未开启「勿扰 / 专注模式」。
  * **Windows**：检查「设置 → 系统 → 通知」并关闭专注助手。
  * **Linux**：确认已安装 `notify-send` 且通知守护进程正在运行。
* **弹窗只显示标题、不显示正文预览**：
  * 在 macOS「系统设置 → 通知 → Antigravity」里把「显示预览」改为「默认 / 解锁时」或「始终」。
* **点通知跳进了「脚本编辑器」而不是 Antigravity**：
  * 说明当前走的是兜底的 `osascript` 而非 `AntigravityNotify.app`。重新在 macOS 本机终端执行一次 `python3 scripts/install.py`（不要在沙箱里执行），确认输出 `Built macOS helper -> .../AntigravityNotify.app`。
* **想知道刚才某次到底为什么响了或没响**：
  * macOS / Linux：`tail -n 30 /tmp/agy_notify_hook.log`
  * Windows：`Get-Content "$env:TEMP\agy_notify_hook.log" -Tail 30`
* **改完配置后旧窗口没生效**：新开一个对话窗口或重启 Antigravity 即可。

## License

MIT
