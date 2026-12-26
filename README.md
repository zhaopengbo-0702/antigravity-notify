# antigravity-notify

跨平台（**macOS / Windows / Linux**）提示音 + 带真实消息预览的桌面弹窗 Skill（适用于 Google Antigravity 生命周期 Hooks，零第三方依赖）。

A cross-platform Agent Skill and zero-dependency Python hook kit that gives Google Antigravity native desktop notification sounds and banner previews on **macOS, Windows, and Linux**—using an adaptive Empirical Bayes heuristic to catch real approval dialogs while staying quiet on auto-approved commands.

---

## 核心亮点 / Key Highlights

* **智能审批检测 + 自适应学习（`smart` 默认模式）**：Antigravity 目前暂未提供单独的 `PermissionRequest` 事件，本工具通过 `PreToolUse` + `PostToolUse` + `Stop` 联动与经验贝叶斯在线学习，精准区分“自动跑完的命令”和“卡在允许/拒绝框等你点的审批”。
* **内置脱敏实测基线（开箱即准）**：预置基于真实运行分布的脱敏冷启动先验，后续自动按本机耗时平滑学习，支持**误报自愈**且**自动排除人工长等待防止样本污染**。
* **真实正文预览**：完成通知自动从 `transcriptPath` 提取最新回复正文；审批通知直接显示具体问题、命令摘要或计划名称。
* **macOS 点击直跳 Antigravity**：自动编译不占 Dock 栏的 `AntigravityNotify.app`（自带 Antigravity 图标），点击右上角横幅直接激活 Antigravity，彻底告别误跳「脚本编辑器」。
* **三端通用、零第三方依赖**：纯 Python 3 标准库实现，无损合并 `hooks.json` 并自动留备份。

---

## 跨平台支持 / Platform Support

| 平台 / OS | 声音引擎 / Audio | 桌面弹窗 / Banner | 依赖 / Dependencies |
| :--- | :--- | :--- | :--- |
| **macOS** | `afplay -v 3.0` + `/System/Library/Sounds/*.aiff` | 自动编译 `AntigravityNotify.app`（带 Antigravity 图标，**点击直跳 Antigravity**） | 零额外依赖（系统自带 Python 3 + `osacompile`） |
| **Windows** | `winsound` + `C:\Windows\Media\*.wav` | PowerShell 原生 WinRT Toast（失败自动回退托盘气泡） | 零额外依赖（Python 3 + 系统 PowerShell） |
| **Linux** | 自动探测 `paplay` / `pw-play` / `aplay` / `ffplay` / `canberra-gtk-play` | `notify-send` | 桌面环境自带音频工具与 `libnotify` |

---

## 触发规则与模式 / Trigger Matrix & Modes

| 场景 / Scenario | 触发条件 / Trigger | 延迟 / Timing | 默认声音 / Default Sound | 弹窗预览 / Banner Preview |
| :--- | :--- | :--- | :--- | :--- |
| **AI 出选择题 / 审计划 / 特殊权限** | `ask_question` / `ask_user_question` / `ask_custom_permission` / `RequestFeedback: true` | **0 秒立刻响** | macOS `Ping` / Win `Notify System Generic` / Linux `dialog-information` | 问题内容 / 权限内容 / 计划摘要 |
| **命令 / 文件 / MCP 权限审批框** | `run_command`（沙箱内或 `BypassSandbox`）、`write_file` / `edit_file`、`call_mcp_tool` / `mcp_*` 卡住未完成 | **自适应（`auto`）**<br>高危/沙箱外 2.2～2.5s；网络 CLI 5.5～6s；按本机越用越准 | 同上 | 具体命令摘要 / 目标文件名 / 工具名 |
| **整轮任务完成** | `Stop` 正常结束且 `fullyIdle != false` | **立刻响** | macOS `Glass` / Win `Notify Calendar` / Linux `complete` | 自动截取 `transcriptPath` 最新回复正文 |
| **报错 / 超限中断** | `Stop` 为 `ERROR` / `MAX_INVOCATIONS` / `MAX_TOKEN_BUDGET_EXCEEDED` 等 | **立刻响** | macOS `Basso` / Win `Critical Stop` / Linux `dialog-error` | 具体报错信息预览 |
| **静音不打扰** | 正常自动完成的命令与文件读写、手动点停 (`USER_CANCELED`)、等待后台子任务 (`fullyIdle: false`) | **不响** | 无 | 无 |

| 模式 / Mode | 行为 / Behavior | 适用人群 |
| :--- | :--- | :--- |
| **`smart`（默认推荐）** | 选择题/计划 0 秒响；命令/文件/MCP 启用**自适应启发式引擎**（`auto`），高危快响、常用慢命令越用越安静 | 既不想漏审批弹窗，又不想被慢网络/脚本命令误报 |
| **`strict`** | 彻底不监听 `run_command`，仅选择题 / 计划审阅 / 自定义权限 / 完成 / 报错响 | 追求绝对零误报，不需要命令审批提醒 |
| **`aggressive`** | 在 `smart` 基础上，遇到 `BypassSandbox: true` 沙箱外命令 0 秒立刻响 | 希望沙箱外命令第一时间响铃 |

---

## 自适应启发式引擎原理 / How Adaptive Delay Works

默认 `--pending-delay auto` 结合 3 层机制消除“固定阈值太短误报、太长迟钝”的痛点（学习统计存放在 `/tmp/agy_notify_stats.json`）：

1. **脱敏实测冷启动基线（`DEFAULT_EMPIRICAL_PRIORS`）**：
   * 沙箱外高风险命令（`BypassSandbox`）→ **2.2～2.5s**；写/改文件 → **2.5s**（吸收并发云端审核抖动）；
   * 本地常用命令（`git commit`/`rm`/`cp`）→ **3.0s**；只读安全命令（`ls`/`grep`/`git status`）→ **3.5s**；
   * 沙箱内 `python3` 脚本 → **4.5s**；MCP 工具 → **4.0s**；网络 CLI（`gh api`/`git push`/`curl`/`npm install`）→ **5.5～6.0s**。
2. **经验贝叶斯在线学习 + 误报自愈**：
   * 每次自动放行的命令完成时按命令签名（如 `cmd:gh:api`、`unsandboxed:cmd:python3:script`，沙箱内外独立建档）记录耗时，按 `(2 × 先验 + n × 本机 P85) / (2 + n)` 平滑过渡到本机真实速度；
   * 若刚误报完命令就在 `WaitMsBeforeAsync` 内自己跑完，立即触发 `fp_self_heal` 提档；真实人工审批长等待（超过上界）自动跳过，**绝不污染样本**。
3. **`WaitMsBeforeAsync` 上界保护**：
   * 自动放行的慢命令到达 `WaitMsBeforeAsync` 会被 Antigravity 自动转后台并触发 `PostToolUse`，而真正卡在权限审批框的命令永远不会转后台，因此必会提醒。

---

## 快速安装 / Quick Start

### 方式一：作为 Antigravity Skill 安装（推荐）

```bash
# macOS / Linux
git clone https://github.com/zhaopengbo-0702/antigravity-notify.git \
  ~/.gemini/config/skills/antigravity-notify
```

```powershell
# Windows (PowerShell)
git clone https://github.com/zhaopengbo-0702/antigravity-notify.git `
  "$HOME\.gemini\config\skills\antigravity-notify"
```

安装后新开对话直接对 Antigravity 说：“帮我用 `antigravity-notify` 配置提示音和弹窗预览”即可由 AI 自动完成安装与引导。

### 方式二：一键命令行安装 Hook

```bash
# macOS / Linux（默认 smart 自适应模式 + 3.0 倍音量）
python3 scripts/install.py
python3 ~/.local/share/antigravity-notify/notify_hook.py test
```

```powershell
# Windows (PowerShell / CMD)
py -3 scripts\install.py
py -3 "$env:LOCALAPPDATA\antigravity-notify\notify_hook.py" test
```

> `scripts/install.py` 会自动备份原有的 `~/.gemini/config/hooks.json`，仅合并本工具的两条规则，不会覆盖其他 Hook。

---

## 零基础完整手把手教程 / Step-by-Step Beginner Walkthrough

如果你是第一次配 Hook，直接照着下面 6 步一步一步点就行：

1. **第 1 步 · 打开终端并下载仓库**
   * macOS 按 `Cmd + Space` 搜「终端」打开；Windows 打开 PowerShell。
   * 复制运行：`git clone https://github.com/zhaopengbo-0702/antigravity-notify.git && cd antigravity-notify`
2. **第 2 步 · 执行一键安装**
   * macOS / Linux 运行 `python3 scripts/install.py`；Windows 运行 `py -3 scripts\install.py`。
   * macOS 上会自动在同目录生成 `AntigravityNotify.app`（用于点击通知直接跳回 Antigravity）。
3. **第 3 步 · 首次跑测试并打开通知开关（macOS 必看，只做一次）**
   * 运行测试：`python3 ~/.local/share/antigravity-notify/notify_hook.py test`（Windows 运行 `py -3 "$env:LOCALAPPDATA\antigravity-notify\notify_hook.py" test`）。
   * **macOS 第一次触发时，系统会带你跳进「系统设置 → 通知 → Antigravity」——别慌，这就是对了！** 因为 `AntigravityNotify.app` 是刚新建的小程序，系统默认把通知开关关着。
   * 把最上方的 **「允许通知」开关打开（变蓝）**，以后就再也不会跳设置页了。
   * 顺手检查同页两项设置：
     * **提醒样式**：想让横幅一直停在右上角等你点 → 改选「**持续**」；想 5 秒自动收起 → 保持「**临时**」。
     * **显示预览**：保持「**默认 / 解锁时**」或选「**始终**」，确保正文预览完整显示。
   * 关掉系统设置后，再跑一次上面的 `test` 命令。
   * *(Windows 检查「设置 → 系统 → 通知」并关闭专注助手；Linux 确保已装 `notify-send`。)*
4. **第 4 步 · 验证 3 个效果**
   * 听到 3 种不同提示音：`Ping`（等你审批）→ `Glass`（干完活）→ `Basso`（报错了）；
   * 看到右上角横幅里带真实文字预览；
   * **切去别的软件窗口（如浏览器/访达），再点一下右上角带 Antigravity 图标的通知** → 直接跳回 Antigravity 即大功告成！
5. **第 5 步 · 新开对话生效**
   * 之前已打开的旧对话窗口可能缓存了旧 `hooks.json`，新开一个对话或重启一次 Antigravity 即可全窗口生效。
6. **第 6 步 · 按习惯微调或卸载（可选）**
   ```bash
   # 调大音量到 4.0 倍
   python3 scripts/install.py --volume 4.0

   # 改为固定 4 秒延迟（不用默认的 auto 自适应）
   python3 scripts/install.py --pending-delay 4.0

   # 切换为绝对零误报 strict 模式（彻底不监听 run_command）
   python3 scripts/install.py --mode strict

   # macOS 更换系统提示音（/System/Library/Sounds/ 下任选）
   python3 scripts/install.py --decision-sound /System/Library/Sounds/Hero.aiff

   # 完整卸载（只移除本工具的两条 Hook 并自动备份）
   python3 scripts/install.py --uninstall
   ```

---

## 自定义参数速查 / Configuration Reference

所有参数均通过跨平台 CLI 参数（同时兼容 Unix `sh` 与 Windows `cmd`）或环境变量控制：

| CLI 参数 / Flag | 环境变量 / Env Var | 默认值 / Default | 说明 / Description |
| :--- | :--- | :--- | :--- |
| `--mode` | — | `smart` | `smart` / `strict` / `aggressive` |
| `--pending-delay` | `AGY_NOTIFY_PENDING_DELAY` | `auto` | `auto`（自适应启发式），或填固定秒数如 `3.5`（`0` 关闭） |
| `--volume` | `AGY_NOTIFY_VOLUME` | `3.0` | macOS `afplay` / Linux `paplay` 音量增益 |
| `--debounce` | `AGY_NOTIFY_DEBOUNCE` | `1.5` | 同类通知防抖秒数 |
| `--decision-sound` | `AGY_NOTIFY_DECISION_SOUND` | 系统默认 | 自定义决策/审批提示音路径 |
| `--stop-sound` | `AGY_NOTIFY_STOP_SOUND` | 系统默认 | 自定义完成提示音路径 |
| `--error-sound` | `AGY_NOTIFY_ERROR_SOUND` | 系统默认 | 自定义报错提示音路径 |
| `--target-bundle-id` | — | `com.google.antigravity` | macOS 点击通知横幅时激活的目标应用 Bundle ID |
| `--log-file` | `AGY_NOTIFY_LOG` | `/tmp` 或 `%TEMP%` 下 `agy_notify_hook.log` | 排查日志路径（自动限制 128 KB） |

---

## 排查 / Troubleshooting

* **有声音但没看到弹窗**：
  * **macOS**：检查「系统设置 → 通知 → Antigravity」的「允许通知」是否打开，并关闭勿扰/专注模式。
  * **Windows**：检查「设置 → 系统 → 通知」并关闭专注助手。
  * **Linux**：确认已安装 `notify-send`（如 `sudo apt install libnotify-bin`）且桌面通知守护进程正在运行。
* **弹窗只显示标题、不显示正文预览**：在 macOS 通知设置页把「显示预览」改为「默认 / 解锁时」或「始终」。
* **点通知跳进了「脚本编辑器」而非 Antigravity**：说明当前走了兜底的 `osascript`；请在 macOS 本机终端重新执行 `python3 scripts/install.py`（不要在沙箱里执行），确认输出 `Built macOS helper -> .../AntigravityNotify.app`。
* **查看每次触发与自适应学习日志**：
  * macOS / Linux：`tail -n 30 /tmp/agy_notify_hook.log`（学习数据在 `/tmp/agy_notify_stats.json`）
  * Windows：`Get-Content "$env:TEMP\agy_notify_hook.log" -Tail 30`
* **修改 `hooks.json` 后旧对话未生效**：新开一个对话窗口或重启 Antigravity 即可。

## License

MIT
