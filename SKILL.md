---
name: antigravity-notify
description: >-
  Configure, customize, test, and debug cross-platform (macOS, Windows, Linux)
  notification sounds and desktop banner previews for Antigravity lifecycle
  hooks (PreToolUse and Stop). Use when the user wants sound or popup alerts
  when Antigravity needs a decision, finishes a turn, or hits an error, or
  wants to fix missing, quiet, or false-positive Antigravity notification hooks.
license: MIT
metadata:
  short-description: Cross-platform sound and banner preview hooks for Antigravity
---

# Antigravity Notify (macOS / Windows / Linux)

Configure zero-dependency desktop notification sounds and native notification banners with real message previews for Antigravity's `PreToolUse` and `Stop` lifecycle hooks across macOS, Windows, and Linux.

## Trigger Rules (Default Strict Mode)

| Event | Condition | Default Sound | Banner Preview |
| :--- | :--- | :--- | :--- |
| **User decision needed** | `PreToolUse` matching `ask_question`, `ask_user_question`, `ask_custom_permission`, or `write_file` / `edit_file` with `ArtifactMetadata.RequestFeedback == true` | macOS `Ping.aiff` / Win `Windows Notify System Generic.wav` / Linux `dialog-information.oga` | Question text, permission grant, or plan summary |
| **Task completed** | `Stop` with normal completion and `fullyIdle != false` | macOS `Glass.aiff` / Win `Windows Notify Calendar.wav` / Linux `complete.oga` | Latest `PLANNER_RESPONSE` content from `transcriptPath` (falls back to `lastUserInput`) |
| **Error / limit stop** | `Stop` with `ERROR`, `MAX_INVOCATIONS`, `MAX_FORCED_INVOCATIONS`, `MAX_TOKEN_BUDGET_EXCEEDED`, or non-empty `error` | macOS `Basso.aiff` / Win `Windows Critical Stop.wav` / Linux `dialog-error.oga` | Error message or latest reply preview |
| **Silent (no alert)** | `USER_CANCELED`, `fullyIdle == false` (waiting on subagents/background tasks), ordinary `run_command`, ordinary `write_file` / `edit_file` | None | None |

### Platform Trade-off: `run_command` Approval Prompts

Antigravity currently exposes six hook events (`SessionStart`, `PreToolUse`, `PostToolUse`, `PreInvocation`, `PostInvocation`, `Stop`) and **no dedicated `PermissionRequest` event**. A `PreToolUse` hook cannot tell whether a `run_command` call with `BypassSandbox: true` will prompt the user or auto-execute via cached Always Allow rules.

Offer the user two explicit modes when this trade-off matters:
1. **`strict` (default — zero false alarms)**: Ignore `run_command`; alert only on guaranteed user prompts (`ask_question`, `ask_custom_permission`, `RequestFeedback` artifacts), task completion, and errors.
2. **`aggressive` (never miss unsandboxed commands)**: Pass `--mode aggressive` so `run_command` with `BypassSandbox == true` also triggers a decision alert. Warn the user that auto-approved unsandboxed commands will also ring.

## Non-Obvious Operational Invariants

- **Strict protojson stdout**: Antigravity parses hook stdout strictly as protojson. Every hook invocation MUST emit `{}` and nothing else, exit `0`, and spawn audio/banner helpers detached (`start_new_session=True` on POSIX; `CREATE_NO_WINDOW | DETACHED_PROCESS` on Windows) with `stdin/stdout/stderr` redirected to `DEVNULL`.
- **Cross-platform command syntax**: Antigravity executes hooks with `sh -c` on Unix and `cmd /c` on Windows. Always pass options as CLI flags (`--volume`, `--debounce`, `--include-bypass-sandbox`) rather than POSIX inline `VAR=val cmd` prefixes so commands work identically on Windows `cmd.exe`.
- **Fail-open silence**: User hooks fail open silently on errors. Always inspect the log file (`/tmp/agy_notify_hook.log` on macOS/Linux; `%TEMP%\agy_notify_hook.log` on Windows) when diagnosing missed or unexpected triggers.
- **Avoid protected script paths**: Do not place the runtime script inside `~/.gemini/config/scripts/` (protected by Antigravity's system boundary for agent reads/edits). Install to `~/.local/share/antigravity-notify/notify_hook.py` (Unix) or `%LOCALAPPDATA%\antigravity-notify\notify_hook.py` (Windows).
- **Merge `hooks.json`, never overwrite**: Preserve unrelated hooks in `~/.gemini/config/hooks.json` and create a timestamped backup before writing.
- **Sandbox testing caveat**: On macOS, `afplay` fails inside Antigravity's terminal sandbox (`AudioQueueStart failed (-66680)`) and desktop notifications are blocked in sandboxed commands. Run live audio/banner previews outside the sandbox (`BypassSandbox: true`); Antigravity lifecycle hooks themselves execute on the host outside the tool sandbox.
- **No double audio**: Suppress native banner sounds (`osascript` without `sound name`; Windows Toast `<audio silent="true"/>`) so audio is played once by the dedicated sound player.

## Workflow

### 1. Install or Update

Run [scripts/install.py](./scripts/install.py) to copy [scripts/notify_hook.py](./scripts/notify_hook.py) and merge `task-complete-sound` and `need-decision-sound` into `~/.gemini/config/hooks.json`:

```bash
# Default strict mode (zero false alarms, 3.0x volume on macOS)
python3 ./scripts/install.py

# Aggressive mode (also alert on BypassSandbox run_command)
python3 ./scripts/install.py --mode aggressive

# Custom volume or debounce
python3 ./scripts/install.py --volume 2.5 --debounce 2.0

# Preview planned changes without writing
python3 ./scripts/install.py --dry-run
```

On Windows, invoke with `py -3 ./scripts/install.py` or `python ./scripts/install.py`.

If `~/.gemini/config/hooks.json` is edited while older conversations are open, open a new conversation (or restart Antigravity) to guarantee reloaded hook matchers; edits to `notify_hook.py` apply immediately.

### 2. Verify and Test

1. **Logic dry-run (safe inside sandbox)**: Pipe sample JSON payloads into `notify_hook.py decision` and `notify_hook.py stop`, verify stdout is strictly `{}`, and check the log file for expected `match` / `ignore` entries.
2. **Live audio + banner preview (host / `BypassSandbox: true`)**:
   ```bash
   python3 ~/.local/share/antigravity-notify/notify_hook.py test
   ```
3. **Live `ask_question` check**: Call `ask_question` to confirm the decision sound and question preview banner fire together.

### 3. Customize Sounds or Behavior

Pass CLI flags via [scripts/install.py](./scripts/install.py) (or set environment variables):
- `--volume` / `AGY_NOTIFY_VOLUME` (default `3.0`, used by macOS `afplay -v` and Linux `paplay`/`pw-play`)
- `--debounce` / `AGY_NOTIFY_DEBOUNCE` (default `1.5` seconds)
- `--decision-sound` / `AGY_NOTIFY_DECISION_SOUND`
- `--stop-sound` / `AGY_NOTIFY_STOP_SOUND`
- `--error-sound` / `AGY_NOTIFY_ERROR_SOUND`
- `--mode aggressive` / `AGY_NOTIFY_INCLUDE_BYPASS_SANDBOX=1`
- `AGY_NOTIFY_LOG` (custom log path)

Platform sound directories:
- **macOS**: `/System/Library/Sounds/*.aiff` (`Ping`, `Glass`, `Basso`, `Hero`, `Submarine`, `Funk`, `Sosumi`, `Pop`, `Tink`)
- **Windows**: `C:\Windows\Media\*.wav`
- **Linux**: `/usr/share/sounds/freedesktop/stereo/*.oga` (requires `paplay`, `pw-play`, `canberra-gtk-play`, `aplay`, or `ffplay`, plus `notify-send` for banners)

### 4. Debug and Uninstall

- **No banner visible**:
  - macOS: Check System Settings -> Notifications -> Script Editor (`脚本编辑器`) and disable Focus / Do Not Disturb.
  - Windows: Check Settings -> System -> Notifications and disable Do Not Disturb / Focus Assist.
  - Linux: Verify `notify-send` (`libnotify-bin` / `libnotify`) is installed and a notification daemon is running.
- **Inspect recent triggers**: Check `/tmp/agy_notify_hook.log` (macOS/Linux) or `%TEMP%\agy_notify_hook.log` (Windows).
- **Uninstall cleanly**:
  ```bash
  python3 ./scripts/install.py --uninstall
  ```
