# antigravity-notify (v2.3)

> **v2.3** — 真·PCM 波形放大（突破 macOS `afplay -v` 截断，实测提亮 +15～17 dB）· 前台/后台智能分流（后台原生完成音 / 前台高响度 `Glass`）· 逐对话 3 态 HMM 自动适配 · 点击通知直跳 Antigravity · 三端零依赖

跨平台（**macOS / Windows / Linux**）提示音 + 带真实消息预览的桌面弹窗 Skill（适用于 Google Antigravity 生命周期 Hooks，零第三方依赖）。

A cross-platform Agent Skill and zero-dependency Python hook kit for Google Antigravity on **macOS, Windows, and Linux**—featuring a **per-conversation 3-state Hidden Markov Model (`--preset dynamic`)** that automatically customizes notifications for each chat's permission mode (**Turbo**, **Auto**, or **Request Review**) alongside Empirical Bayes latency learning.

---

## 核心亮点 / Key Highlights

* **逐对话自动适配（`--preset dynamic` 默认推荐）**：每个对话（`conversationId`）维护独立的 3 态隐马尔可夫（HMM）后验分布——**对话 A 开极速自动静音、对话 B 开自动启用自适应提醒、对话 C 开请求审查自动提速，中途切模式也能 1～2 步自动跟上**；同时无缝兼容未来 Antigravity 原生 `permissionPreset` 字段与手动锁定 `--preset turbo | auto | review`。
* **经验贝叶斯冷启动基线 + 误报自愈**：内置脱敏实测先验开箱即准，后续按本机耗时平滑学习，支持误报自愈且自动剔除人工长等待防止样本污染。
* **真实正文预览**：完成通知自动从 `transcriptPath` 提取最新回复正文；审批/提问通知直接显示具体问题、命令摘要或计划名称。
* **真·PCM 波形放大 + `tanh` 软限幅**：突破 macOS `afplay -v` 底层硬截断在 `1.0` 的限制，把原本仅 `-25 dBFS` 的系统音峰值归一化并做软限幅提亮缓存（实测真实响度 **+14.8～+17.4 dB**，响亮清脆不破音）。
* **前台/后台智能完成音（`--smart-native-stop-sound`）**：零权限检测当前前台窗口（macOS `lsappinfo` / Windows `GetForegroundWindow` / Linux `xdotool`）——**Antigravity 在后台时让位给原生完成音（不叠音）+ 弹回复预览横幅；在 Antigravity 前台时自动补播高响度 `Glass.aiff`**。
* **macOS 点击直跳 Antigravity**：自动编译不占 Dock 栏的 `AntigravityNotify.app`（自带 Antigravity 图标），点击右上角横幅直接激活 Antigravity，彻底告别误跳「脚本编辑器」。
* **跨窗口热切换、三端零依赖**：纯 Python 3 标准库实现，通过 `preset.json` 实时生效，无损合并 `hooks.json` 并自动留备份。

---

## 跨平台支持 / Platform Support

| 平台 / OS | 声音引擎 / Audio | 桌面弹窗 / Banner | 依赖 / Dependencies |
| :--- | :--- | :--- | :--- |
| **macOS** | 真·PCM `tanh` 软限幅放大缓存 + `afplay` + `/System/Library/Sounds/*.aiff` | 自动编译 `AntigravityNotify.app`（带 Antigravity 图标，**点击直跳 Antigravity**） | 零额外依赖（系统自带 Python 3 + `afconvert` + `osacompile`） |
| **Windows** | `winsound` + `C:\Windows\Media\*.wav` | PowerShell 原生 WinRT Toast（失败自动回退托盘气泡） | 零额外依赖（Python 3 + 系统 PowerShell） |
| **Linux** | 自动探测 `paplay` / `pw-play` / `aplay` / `ffplay` / `canberra-gtk-play` | `notify-send` | 桌面环境自带音频工具与 `libnotify` |

---

## 触发规则与模式 / Trigger Matrix & Modes

| 场景 / Scenario | 触发条件 / Trigger | 延迟 / Timing | 默认声音 / Default Sound | 弹窗预览 / Banner Preview |
| :--- | :--- | :--- | :--- | :--- |
| **AI 出选择题 / 审计划 / 特殊权限** | `ask_question` / `ask_user_question` / `ask_custom_permission` / `RequestFeedback: true` | **0 秒立刻响**（全模式生效） | macOS `Ping` / Win `Notify System Generic` / Linux `dialog-information` | 问题内容 / 权限内容 / 计划摘要 |
| **命令 / 文件 / MCP 权限审批框** | 仅 **`auto` / `review`** 档位启用：`run_command`、`write_file` / `edit_file`、`call_mcp_tool` / `mcp_*` 卡住未完成 | **`turbo` 档彻底关闭（零误报）**；`auto` 档自适应学习 | 同上 | 具体命令摘要 / 目标文件名 / 工具名 |
| **整轮任务完成** | `Stop` 正常结束且 `fullyIdle != false` | **立刻响** | macOS `Glass` / Win `Notify Calendar` / Linux `complete` | 自动截取 `transcriptPath` 最新回复正文 |
| **报错 / 超限中断** | `Stop` 为 `ERROR` / `MAX_INVOCATIONS` / `MAX_TOKEN_BUDGET_EXCEEDED` 等 | **立刻响** | macOS `Basso` / Win `Critical Stop` / Linux `dialog-error` | 具体报错信息预览 |
| **静音不打扰** | **`turbo` 档下的所有命令与普通文件读写**；`auto` 档正常跑完的命令；手动点停 (`USER_CANCELED`)；等待后台子任务 (`fullyIdle: false`) | **不响** | 无 | 无 |

| 安装参数 (`--preset`) | 等价旧参数 (`--mode`) | 行为 / Behavior | 适用人群 |
| :--- | :--- | :--- | :--- |
| **`--preset dynamic`（默认推荐）** | — | **逐对话 3 态 HMM 自动识别**：每个 `conversationId` 独立推断 `极速 / 自动 / 请求审查`，极速对话自动静音、自动/审查对话精准提醒，中途切模式自动跟上 | 同时开多个对话、不同对话切换不同权限档位的绝大多数用户 |
| `--preset turbo` | `--mode strict` | 全局强制极速：彻底不监听 `run_command` / MCP 与普通文件读写，100% 零命令误报 | 所有对话固定只用「极速」模式的用户 |
| `--preset auto` | `--mode smart` | 全局强制自动：所有对话始终启用经验贝叶斯自适应延迟引擎 | 所有对话固定使用「自动」模式的用户 |
| `--preset review` | `--mode aggressive` | 全局强制请求审查：沙箱外命令 0 秒立刻响 + 其余工具走自适应延迟检测 | 所有对话固定使用「请求审查」模式的用户 |

---

## 自适应启发式引擎原理与数学模型 / Adaptive Empirical Bayes Model

在没有独立 `PermissionRequest` Hook 事件的前提下，核心问题是一个**在线二分类 / 停时检测问题**：当 `PreToolUse` 触发后，如何在最短时间 $`d(s)`$ 内区分以下两个假设：

* $`H_0`$（自动放行执行）：工具已通过权限校验，正在正常执行，将在较短耗时 $`\Delta t`$ 后触发 `PostToolUse`；
* $`H_1`$（卡在审批弹窗）：界面正阻塞在「允许 / 拒绝」交互卡片等待人工点击，`PostToolUse` 不会触发。

```mermaid
flowchart LR
    A["PreToolUse 触发"] --> B{"是否 100% 人工交互?"}
    B -- "是 (选择题 / 审计划)" --> C["0 秒立刻响 Ping + 弹窗"]
    B -- "否 (命令 / 文件 / MCP)" --> D["提取签名 s 计算自适应阈值 d(s)"]
    D --> E["写入 marker 并后台等待 d(s)"]
    E --> F{"d(s) 内收到 PostToolUse / Stop?"}
    F -- 是 --> G["取消闹钟静音 + 更新贝叶斯统计"]
    F -- 否 --> H["响 Ping + 弹预览 + 标记 fired=True"]
    H --> I{"后续 PostToolUse: Δt <= C(s)+1?"}
    I -- 是 --> J["判定误报: 自愈提档 b(s)+1.0"]
    I -- 否 --> K["判定人工等待: 跳过样本防污染"]
```

### 1. 命令签名空间与上界分离（`WaitMsBeforeAsync` Bound）

脚本将每次工具调用映射到归一化签名 $`s \in \mathcal{S}`$，并将沙箱内与沙箱外权限**严格隔离建档**（例如 `cmd:gh:api` 与 `unsandboxed:cmd:python3:script` 分开统计）。

对于自动放行的 `run_command`（$`H_0`$），Antigravity 会在 $`W = \mathrm{WaitMsBeforeAsync} / 1000`$ 到达时自动将长命令转入后台并立即触发 `PostToolUse`，因此 $`H_0`$ 下的完成时间存在天然上界：

```math
C(s) = \mathrm{clip}\left(W + 1.5,\; 3.0,\; 11.5\right)
```

（未提供 `WaitMsBeforeAsync` 时默认 `9.0s`；文件工具取 `3.5s`；MCP 工具取 `8.5s`）。而在 $`H_1`$（审批弹窗阻塞）下，命令尚未启动，$`W`$ 计时器不会开始，因此 $`\Delta t \gg C(s)`$。

### 2. 经验贝叶斯冷启动收缩估计（Empirical Bayes Shrinkage）

如果纯粹依赖在线学习，新机器冷启动（$`n = 0`$）阶段会在 `gh api`、Python 脚本等命令上反复误报；如果只用固定静态阈值，又无法适配不同电脑的 CPU 与网络速度。

因此采用**经验贝叶斯收缩估计**，将内置脱敏实测先验 $`\mu_0(s)`$（伪样本权重 $`w_0 = 2.0`$）与本机最近 $`N_{\max} = 12`$ 次干净完成样本的 85 分位数 $`\hat{q}_{0.85}(s)`$ 加权融合：

```math
\hat{\tau}_{0.85}(s) = \frac{w_0 \cdot \mu_0(s) + n \cdot \hat{q}_{0.85}(s)}{w_0 + n}, \qquad \hat{q}_{0.85}(s) = \mathrm{Quantile}_{0.85}\left(t_1, \dots, t_n\right)
```

* **冷启动（$`n = 0`$）**：$`\hat{\tau}_{0.85}(s) = \mu_0(s)`$，直接套用脱敏实测基线（写/改文件 `2.5s`、本地 `git`/`rm` `3.0s`、只读安全命令 `3.5s`、沙箱内 `python3` 脚本 `4.5s`、网络 CLI 如 `gh api`/`curl` `5.5–6.0s`、沙箱外 `BypassSandbox` 脚本 `2.2–2.5s`）。
* **收敛期（$`n \gg w_0`$）**：先验权重 $`\frac{w_0}{w_0 + n} \to 0`$，估计值平滑收敛到本机真实延迟分布。

### 3. 自适应延迟决策函数

令 $`d_0(s)`$ 为冷启动基线延迟，$`d_{\min}(s)`$ 为响应下界（沙箱外 `2.2s`、沙箱内 `2.5s`），$`b(s) \ge 0`$ 为误报自愈偏置，则自适应观察窗口 $`d(s)`$ 计算为：

```math
d_{\mathrm{learned}}(s) = \alpha \cdot \hat{\tau}_{0.85}(s) + \beta + b(s)
```

其中命令与 MCP 工具取 $`\alpha = 1.45`$、$`\beta = 1.2`$，文件工具取 $`\alpha = 1.6`$、$`\beta = 1.2`$；最终输出受上界 $`C(s)`$ 截断：

```math
d(s) = \mathrm{clip}\Big(\max\big(d_{\mathrm{floor}}(s),\; d_{\mathrm{learned}}(s)\big),\; d_{\min}(s),\; C(s)\Big)
```

其中当自动放行累计次数 `autoCount` < 2 时 $`d_{\mathrm{floor}}(s) = d_0(s)`$，达到 ≥ 2 后放宽为 $`d_{\min}(s)`$，允许高速网络机器把阈值进一步压低。

### 4. 防人工等待污染与误报自愈更新律

当 `PostToolUse` 捕获到实际耗时 $`\Delta t = t_{\mathrm{post}} - t_{\mathrm{pre}}`$ 以及闹钟是否已触发的指示变量 $`I_{\mathrm{fired}} \in \{0, 1\}`$ 时，按如下规则更新 `/tmp/agy_notify_stats.json`：

* **情况 A（真实人工审批长等待，$`\Delta t > C(s) + 1.0`$）**：判定为 $`H_1`$，**丢弃本次 $`\Delta t`$**（绝不写入样本队列，避免一次 60 秒的人工犹豫拉坏未来报警阈值），并温和衰减历史误报偏置：

```math
b_{k+1}(s) = \max\big(0,\; b_k(s) - 0.5\big)
```

* **情况 B（自动放行完成，$`\Delta t \le C(s) + 1.0`$）**：判定为 $`H_0`$，将 $`\Delta t`$ 写入近 12 次滑动窗口，并按指示变量更新自愈偏置：

```math
b_{k+1}(s) = \begin{cases}
\min\big(3.0,\; b_k(s) + 1.0\big), & I_{\mathrm{fired}} = 1 \quad \text{(false-positive self-healing)} \\
\max\big(0,\; b_k(s) - 0.15\big), & I_{\mathrm{fired}} = 0 \quad \text{(gradual relaxation)}
\end{cases}
```

> 实测效果：若首次慢网络 `gh api`（`8.9s`）在 `6s` 处误报一次，下一次 `gh api` 阈值会立刻自愈上调至上界 `9.5s` 附近实现零误报；而当你真的停在审批框 70 秒才点允许，系统自动记录 `skip_human_wait`，保持下一次审批依旧灵敏。

### 5. 逐对话 3 态隐马尔可夫模式自动适配（Per-Conversation 3-State HMM Filter）

Antigravity 当前版本的 Hook `stdin` 尚未直接传递当前对话的权限预设，但每个工具调用都带有唯一的 `conversationId`。在默认的 `--preset dynamic` 下，脚本为**每个对话 $`c`$ 独立维护一个 3 态隐马尔可夫滤波器**（持久化在 `/tmp/agy_notify_conv_modes.json`），隐状态空间为 $`\mathcal{M} = \{\mathrm{Turbo},\; \mathrm{Auto},\; \mathrm{Review}\}`$，初始先验为：

```math
\pi_0 = \big(0.45,\; 0.40,\; 0.15\big)
```

每次 `PostToolUse` 观察到事件 $`E_t`$（例如 `auto_bypass` 沙箱外命令自动完成、`auto_cmd` 普通命令自动完成、或 `human_wait` 真实人工等待 $`\Delta t > C(s) + 1.0`$）时，执行带状态切换漂移 $`\eta = 0.05`$ 的**预测 + 贝叶斯更新**：

```math
\pi_{t \mid t-1}(m) = (1 - \eta)\,\pi_{t-1}(m) + \eta\,\pi_0(m)
```

```math
\pi_t(m) = \frac{P(E_t \mid m)\,\pi_{t \mid t-1}(m)}{\sum_{m' \in \mathcal{M}} P(E_t \mid m')\,\pi_{t \mid t-1}(m')}
```

按当前对话的后验概率决定该对话专属的通知策略（互不干扰）：

* **推断为极速（$`\pi_t(\mathrm{Turbo}) \ge 0.78`$）**：不启动任何后台闹钟（**零误报静音**），仅写一个轻量被动时间戳 marker；若你中途把该对话切回「自动 / 请求审查」并出现一次 `human_wait`，后验立刻跌破阈值并自动恢复提醒。
* **推断为请求审查（$`\pi_t(\mathrm{Review}) \ge 0.55`$）**：沙箱外 `BypassSandbox` 命令 **0 秒立刻响**，其余命令自适应阈值自动提速为 $`0.75\times`$。
* **其余情况（`Auto`）**：执行完整的经验贝叶斯自适应延迟监控。
* **未来原生字段优先**：一旦 Antigravity 后续版本在 Hook `stdin` 中直接下发 `permissionPreset` / `permissionMode`，立即跳过推断并按精确档位执行。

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
# macOS / Linux（默认 --preset dynamic 逐对话 HMM 自动适配 + 6.0 倍音量）
python3 scripts/install.py
python3 ~/.local/share/antigravity-notify/notify_hook.py test

# 如需全局强制锁定某一档位，可显式指定：
python3 scripts/install.py --preset turbo   # 强制全局极速零误报
python3 scripts/install.py --preset auto    # 强制全局自动自适应
python3 scripts/install.py --preset review  # 强制全局请求审查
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
   * **推荐顺手关闭 Antigravity 自带提示音**：Antigravity「设置 → 声音 → 启用智能体提示音」声音偏小且后台会与 Hook 重叠，关掉它之后，前后台统一由本工具 +17 dB 真·放大版 `Glass` 接管，最清脆响亮且绝不叠音。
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
   # 调整音量（默认 6.0 倍，想更大或更小可自定义）
   python3 scripts/install.py --volume 8.0

   # 切换为 Antigravity「自动」档位（启用经验贝叶斯自适应命令审批检测）
   python3 scripts/install.py --preset auto

   # 切换为 Antigravity「请求审查」档位（沙箱外命令 0 秒提醒）
   python3 scripts/install.py --preset review

   # 切回最高档「极速」零误报档位（立刻生效，含已开旧窗口）
   python3 scripts/install.py --preset turbo

   # 任务完成：后台未聚焦时响 Antigravity 原生提示音，前台聚焦时补播高响度 Glass.aiff（同时保留回复预览弹窗）
   python3 scripts/install.py --smart-native-stop-sound

   # 任务完成完全交由 Antigravity 自带原生提示音（保留右上角回复正文预览弹窗，不叠音）
   python3 scripts/install.py --native-stop-sound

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
| `--preset` | `AGY_PERMISSION_PRESET` | `dynamic` | `dynamic`（逐对话 HMM 自动识别）/ `turbo`（强制极速）/ `auto`（强制自动）/ `review`（强制审查） |
| `--mode` | — | 兼容旧参数 | 等价映射：`strict`=`turbo`、`smart`=`auto`、`aggressive`=`review` |
| `--pending-delay` | `AGY_NOTIFY_PENDING_DELAY` | `auto` | `auto`（自适应启发式），或填固定秒数如 `3.5`（`0` 关闭） |
| `--volume` | `AGY_NOTIFY_VOLUME` | `6.0` | 真·PCM 波形放大驱动强度（`>1.0` 时先峰值归一化再做 `tanh` 软限幅缓存，突破 `afplay -v` 1.0 上限） |
| `--debounce` | `AGY_NOTIFY_DEBOUNCE` | `1.5` | 同类通知防抖秒数 |
| `--decision-sound` | `AGY_NOTIFY_DECISION_SOUND` | 系统默认 | 自定义决策/审批提示音路径 |
| `--stop-sound` | `AGY_NOTIFY_STOP_SOUND` | 系统默认 | 自定义完成提示音；`smart-native`（后台原生/前台 `Glass`）；`native`/`none`（始终让位给原生音） |
| `--smart-native-stop-sound` | — | 关闭 | `--stop-sound smart-native` 快捷开关（后台未聚焦响原生、前台聚焦补播高响度 `Glass`） |
| `--native-stop-sound` | — | 关闭 | `--stop-sound native` 快捷开关（始终交由 Antigravity 原生提示音，防叠音） |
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
