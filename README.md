# antigravity-notify

跨平台（**macOS / Windows / Linux**）提示音 + 带真实消息预览的桌面弹窗 Skill（适用于 Google Antigravity 生命周期 Hooks，零第三方依赖）。

A cross-platform Agent Skill and zero-dependency Python hook kit that gives Google Antigravity native desktop notification sounds and banner previews on **macOS, Windows, and Linux**—catching command/file/MCP permission approval prompts while staying quiet on fast auto-approved commands.

---

## 核心亮点：智能审批延迟检测（`smart` 默认模式）

Antigravity 目前暂未提供单独的 `PermissionRequest` Hook 事件，直接监听 `PreToolUse` 会把自动放行的命令也一起报警，而彻底关闭 `run_command` 又会漏掉需要你点“允许 / 拒绝”的命令弹窗。

本工具通过 **`PreToolUse` + `PostToolUse` + `Stop` 联动** 解决这个痛点：
* **选择题 / 审计划 / 自定义权限** → **0 秒立刻响** `Ping` + 弹问题/计划预览。
* **命令 / 文件 / MCP 权限弹窗**（不管是沙箱内 `gh`/`python3` 还是沙箱外 `BypassSandbox`）→ `PreToolUse` 埋下标记并启动后台延迟观察（默认 **2 秒**）：
  * 如果命令被自动放行且在 2 秒内跑完 → `PostToolUse` 瞬间取消闹钟，**全程静音、零误报**；
  * 如果卡在“允许 / 拒绝”卡片等你点超过 2 秒 → **立刻响 `Ping` 并弹出命令摘要预览**叫你回来点！
* **整轮任务完成** → 响 `Glass` + 自动从 `transcriptPath` 读取**最新回复正文预览**（等待子 Agent/后台任务的 `fullyIdle: false` 和手动取消 `USER_CANCELED` 自动静音）。
* **任务报错 / 达到上限** → 响 `Basso` + 报错预览。

---

## 跨平台支持 / Platform Support

| 平台 / OS | 声音引擎 / Audio | 桌面弹窗 / Banner | 依赖 / Dependencies |
| :--- | :--- | :--- | :--- |
| **macOS** | `afplay -v 3.0` + `/System/Library/Sounds/*.aiff` | 自动编译的 `AntigravityNotify.app`（自带 Antigravity 图标，**点击横幅直接跳回 Antigravity**，不再误跳“脚本编辑器”） | 零额外依赖（系统自带 Python 3 + `osacompile`） |
| **Windows** | `winsound` + `C:\Windows\Media\*.wav` | PowerShell 原生 WinRT Toast（失败自动回退气泡通知） | 零额外依赖（Python 3 + 系统 PowerShell） |
| **Linux** | 自动探测 `paplay` / `pw-play` / `aplay` / `ffplay` / `canberra-gtk-play` | `notify-send` | 桌面环境自带音频工具与 `libnotify` |

---

## 触发模式对比 / Modes

| 模式 / Mode | 行为 / Behavior | 适用人群 |
| :--- | :--- | :--- |
| **`smart`（默认推荐）** | 选择题/计划 0 秒响；命令/文件/MCP 卡住超过 `--pending-delay`（默认 2s）才响；快命令静音 | 既不想漏审批弹窗，又不想被日常快命令吵到 |
| **`strict`** | 彻底不监听 `run_command`，仅选择题 / 计划审阅 / 自定义权限 / 完成 / 报错响 | 追求绝对零误报，不关心命令审批弹窗 |
| **`aggressive`** | 在 `smart` 基础上，遇到 `BypassSandbox: true` 沙箱外命令 0 秒立刻响 | 希望沙箱外命令第一时间响铃 |

---

## 安装 / Installation

### 方式一：作为 Antigravity Skill 安装（推荐）

克隆到 Antigravity 全局 Skills 目录（或项目内 `.agents/skills/`）：

```bash
git clone https://github.com/zhaopengbo-0702/antigravity-notify.git \
  ~/.gemini/config/skills/antigravity-notify
```

安装后直接在 Antigravity 对话中说：“帮我配置提示音和弹窗预览”即可由 Agent 自动完成跨平台安装、调优与测试。

### 方式二：一键命令行安装 Hook

**macOS / Linux：**
```bash
# 默认 smart 模式（2 秒智能审批检测 + 3.0 倍音量）
python3 scripts/install.py

# 调整延迟秒数或音量
python3 scripts/install.py --pending-delay 4.0 --volume 2.5

# 试听声音并查看 3 条带预览的系统弹窗
python3 ~/.local/share/antigravity-notify/notify_hook.py test
```

**Windows (PowerShell / CMD)：**
```powershell
py -3 scripts\install.py
py -3 "$env:LOCALAPPDATA\antigravity-notify\notify_hook.py" test
```

> `scripts/install.py` 会自动备份原有的 `~/.gemini/config/hooks.json`，仅合并 `task-complete-sound` 和 `need-decision-sound` 两个键，不会覆盖你的其他 Hook。

---

## 自定义参数 / Customization

所有参数均通过跨平台 CLI 参数（兼容 Unix `sh` 与 Windows `cmd`）或环境变量控制：

| CLI 参数 / Flag | 环境变量 / Env Var | 默认值 / Default | 说明 / Description |
| :--- | :--- | :--- | :--- |
| `--mode` | — | `smart` | `smart` / `strict` / `aggressive` |
| `--pending-delay` | `AGY_NOTIFY_PENDING_DELAY` | `2.0` | 命令/工具卡住几秒后触发审批提醒（`0` 表示关闭） |
| `--volume` | `AGY_NOTIFY_VOLUME` | `3.0` | macOS `afplay` / Linux `paplay` 音量增益 |
| `--debounce` | `AGY_NOTIFY_DEBOUNCE` | `1.5` | 同类通知防抖秒数 |
| `--decision-sound` | `AGY_NOTIFY_DECISION_SOUND` | 系统默认 | 自定义决策/审批提示音路径 |
| `--stop-sound` | `AGY_NOTIFY_STOP_SOUND` | 系统默认 | 自定义完成提示音路径 |
| `--error-sound` | `AGY_NOTIFY_ERROR_SOUND` | 系统默认 | 自定义报错提示音路径 |
| `--log-file` | `AGY_NOTIFY_LOG` | `/tmp` 或 `%TEMP%` 下 `agy_notify_hook.log` | 排查日志路径（自动限制 128 KB） |

### 卸载 / Uninstall

```bash
python3 scripts/install.py --uninstall
```

---

## macOS 首次使用手把手教程 / macOS First-Time Setup Guide

在 macOS 上，`scripts/install.py` 会自动生成一个不占 Dock 栏的小程序 **`AntigravityNotify.app`**（带 Antigravity 图标），用来替代会误跳「脚本编辑器」的系统 `osascript`——以后点任何右上角通知横幅都会**直接跳回 Antigravity**。

**第一次跑测试或第一次触发通知时，按下面 4 步走一遍就行（只做一次，以后永久生效）：**

1. **第一次触发时，系统会带你跳到「系统设置 → 通知 → Antigravity」——别慌，这就是对了！**
   * 因为 `AntigravityNotify.app` 是刚新建的小程序，macOS 第一次发通知前默认把它的通知开关关着。
2. **把页面最上方的「允许通知」开关打开（变成蓝色）**
   * 打开后，以后就再也不会跳去系统设置页了。
3. **顺手检查下面两项设置（推荐）**
   * **提醒样式**：默认「**临时**」会在约 5 秒后自动收起；如果你想离开电脑回来也能一眼看到并点击跳回 Antigravity，建议改成「**持续**」（横幅会一直停在右上角等你点）。
   * **显示预览**：保持「**默认 / 解锁时**」或选「**始终**」，这样弹窗正文就能完整显示具体问题、命令摘要和最新回复预览，不会只剩个标题。
   * *(说明：提示音由 `afplay` 3 倍增益单独播放，横幅本身不带系统提示音，不用担心双声重叠。)*
4. **验证一下点击跳回效果**
   * 再跑一次测试命令：`python3 ~/.local/share/antigravity-notify/notify_hook.py test`
   * 看到右上角带反重力图标的横幅弹出来后，**先切去别的软件窗口，再点一下那条通知**——能直接跳回 Antigravity 就彻底大功告成了！

---

## 排查 / Troubleshooting

* **有声音但没看到弹窗**：
  * **macOS**：检查「系统设置 → 通知 → Antigravity / AntigravityNotify」（若回退到 `osascript` 则检查「脚本编辑器」）是否允许通知，并关闭勿扰模式。
  * **Windows**：检查「设置 → 系统 → 通知」并关闭专注助手 / 勿扰模式。
  * **Linux**：确认已安装 `notify-send`（如 `sudo apt install libnotify-bin`）且桌面通知守护进程正在运行。
* **查看每次触发日志**：
  * macOS / Linux：`tail -n 30 /tmp/agy_notify_hook.log`
  * Windows：`Get-Content "$env:TEMP\agy_notify_hook.log" -Tail 30`
* **修改 `hooks.json` 后旧对话未生效**：新开一个对话窗口或重启 Antigravity 即可加载最新 `PreToolUse` / `PostToolUse` 规则。

## License

MIT
