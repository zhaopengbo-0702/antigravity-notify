# antigravity-notify

跨平台（**macOS / Windows / Linux**）提示音 + 带真实消息预览的桌面弹窗 Skill（适用于 Google Antigravity 生命周期 Hooks，零第三方依赖）。

A cross-platform Agent Skill and zero-dependency Python hook kit that gives Google Antigravity native desktop notification sounds and banner previews on **macOS, Windows, and Linux**—without false alarms during background runs or auto-approved commands.

---

## 跨平台支持 / Platform Support

| 平台 / OS | 声音引擎 / Audio | 桌面弹窗 / Banner | 依赖 / Dependencies |
| :--- | :--- | :--- | :--- |
| **macOS** | `afplay -v 3.0` + `/System/Library/Sounds/*.aiff` | `osascript display notification` | 零额外依赖（系统自带 Python 3） |
| **Windows** | `winsound` + `C:\Windows\Media\*.wav` | PowerShell 原生 WinRT Toast（失败自动回退气泡通知） | 零额外依赖（Python 3 + 系统 PowerShell） |
| **Linux** | 自动探测 `paplay` / `pw-play` / `aplay` / `ffplay` / `canberra-gtk-play` | `notify-send` | 桌面环境自带音频工具与 `libnotify` |

---

## 触发规则 / Trigger Matrix

| 场景 / Scenario | 触发条件 / Trigger | 默认声音 / Default Sound | 弹窗预览 / Banner Preview |
| :--- | :--- | :--- | :--- |
| **需要你判断 / Decision** | 选择题 (`ask_question` / `ask_user_question`)、自定义权限 (`ask_custom_permission`)、计划/文档确认 (`RequestFeedback: true`) | macOS `Ping` / Win `Notify System Generic` / Linux `dialog-information` | 具体问题内容 / 权限内容 / 计划摘要 |
| **任务完成 / Completed** | `Stop` 正常结束且 `fullyIdle != false` | macOS `Glass` / Win `Notify Calendar` / Linux `complete` | 自动读取 `transcriptPath` 中最新一条回复正文预览 |
| **报错中断 / Error** | `Stop` 为 `ERROR` / `MAX_INVOCATIONS` / `MAX_TOKEN_BUDGET_EXCEEDED` 等 | macOS `Basso` / Win `Critical Stop` / Linux `dialog-error` | 具体报错预览 |
| **静音 / Silent** | 手动取消 (`USER_CANCELED`)、等待子 Agent/后台任务 (`fullyIdle: false`)、普通命令、普通文件读写 | 无 / None | 无 / None |

### 为什么默认不监听 `run_command`？
Antigravity 目前支持 6 个 Hook 事件（`SessionStart`、`PreToolUse`、`PostToolUse`、`PreInvocation`、`PostInvocation`、`Stop`），暂未提供单独的 `PermissionRequest` 事件。`PreToolUse` 无法预知某条命令是被 Always Allow 自动放行还是会弹窗等待确认：

* **`strict` 模式（默认，零误报）**：忽略 `run_command`，只在 100% 需要你交互（选择题 / 计划审阅 / 自定义权限）、任务彻底完成或报错时提醒。
* **`aggressive` 模式（宁可多响也不漏）**：额外对 `run_command (BypassSandbox: true)` 提醒（自动放行的沙箱外命令也会响）。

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
# 默认 strict 模式（零误报，3.0 倍音量）
python3 scripts/install.py

# 如需连沙箱外命令审批也一起提示（aggressive 模式）
python3 scripts/install.py --mode aggressive

# 试听声音并查看 3 条带预览的系统弹窗
python3 ~/.local/share/antigravity-notify/notify_hook.py test
```

**Windows (PowerShell / CMD)：**
```powershell
# 默认 strict 模式
py -3 scripts\install.py

# 试听声音并查看 3 条带预览的桌面通知
py -3 "$env:LOCALAPPDATA\antigravity-notify\notify_hook.py" test
```

> `scripts/install.py` 会自动备份原有的 `~/.gemini/config/hooks.json`，仅合并 `task-complete-sound` 和 `need-decision-sound` 两个键，不会覆盖你的其他 Hook。

---

## 自定义参数 / Customization

所有参数都通过**跨平台 CLI 参数**（同时兼容 macOS/Linux `sh` 与 Windows `cmd`）或环境变量控制：

| CLI 参数 / Flag | 环境变量 / Env Var | 默认值 / Default | 说明 / Description |
| :--- | :--- | :--- | :--- |
| `--volume` | `AGY_NOTIFY_VOLUME` | `3.0` | macOS `afplay` / Linux `paplay` 音量增益 |
| `--debounce` | `AGY_NOTIFY_DEBOUNCE` | `1.5` | 同类通知防抖秒数 |
| `--decision-sound` | `AGY_NOTIFY_DECISION_SOUND` | 系统默认 | 自定义决策提示音路径 |
| `--stop-sound` | `AGY_NOTIFY_STOP_SOUND` | 系统默认 | 自定义完成提示音路径 |
| `--error-sound` | `AGY_NOTIFY_ERROR_SOUND` | 系统默认 | 自定义报错提示音路径 |
| `--mode aggressive` | `AGY_NOTIFY_INCLUDE_BYPASS_SANDBOX=1` | `strict` | 开启沙箱外命令提醒 |
| `--log-file` | `AGY_NOTIFY_LOG` | `/tmp` 或 `%TEMP%` 下 `agy_notify_hook.log` | 排查日志路径（自动限制 128 KB） |

### 卸载 / Uninstall

```bash
python3 scripts/install.py --uninstall
```

---

## 排查 / Troubleshooting

* **有声音但没看到弹窗**：
  * **macOS**：检查「系统设置 → 通知 → 脚本编辑器（Script Editor）」是否允许通知，并关闭勿扰模式。
  * **Windows**：检查「设置 → 系统 → 通知」并关闭专注助手 / 勿扰模式。
  * **Linux**：确认已安装 `notify-send`（如 `sudo apt install libnotify-bin`）且桌面通知守护进程正在运行。
* **查看每次触发日志**：
  * macOS / Linux：`tail -n 30 /tmp/agy_notify_hook.log`
  * Windows：`Get-Content "$env:TEMP\agy_notify_hook.log" -Tail 30`
* **修改 `hooks.json` 后旧对话未生效**：新开一个对话窗口或重启 Antigravity 即可加载最新配置。

## License

MIT
