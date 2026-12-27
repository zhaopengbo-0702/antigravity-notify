---
name: antigravity-notify
description: >-
  Configure, customize, test, and debug cross-platform (macOS, Windows, Linux)
  notification sounds and desktop banner previews for Antigravity lifecycle
  hooks (PreToolUse, PostToolUse, and Stop). Use when the user wants sound or
  popup alerts when Antigravity needs approval or a decision, finishes a turn,
  or hits an error, or wants to fix missing, quiet, or false-positive
  Antigravity notification hooks.
license: MIT
metadata:
  short-description: Cross-platform sound and banner preview hooks for Antigravity
---

# Antigravity Notify (macOS / Windows / Linux)

Configure zero-dependency desktop notification sounds and native notification banners with real message previews for Antigravity's `PreToolUse`, `PostToolUse`, and `Stop` lifecycle hooks across macOS, Windows, and Linux.

## Permission-Preset-Aware Trigger Rules (`--preset dynamic` Default!)

Every Antigravity conversation can have a different permission preset (`极速 Turbo` / `自动 Auto` / `请求审查 Request Review`). Antigravity's current Hook `stdin` payload exposes `conversationId` (not yet `permissionPreset`), so **`--preset dynamic` (default)** maintains an independent **3-state Hidden Markov Model (HMM)** per `conversationId` in `agy_notify_conv_modes.json`:

| Preset Flag | Behavior |
| :--- | :--- |
| **`--preset dynamic`** *(Default recommended)* | **Automatic per-conversation adaptation.** Each `conversationId` independently infers whether that chat is `Turbo` (`P(Turbo) >= 0.78` -> zero command watches, passive marker only), `Auto` (Empirical Bayes adaptive delay), or `Review` (`P(Review) >= 0.55` -> 0s `BypassSandbox` + 0.75x faster watches), and automatically adapts if the user switches presets mid-chat. Also immediately honors exact `permissionPreset`/`permissionMode` if Antigravity adds it to Hook `stdin`. |
| **`--preset turbo`** (`--mode strict`) | **Force global Turbo (极速).** Zero command/file watching across all chats; alerts only on `ask_question`, `ask_custom_permission`, `RequestFeedback` plan review, completion (`Stop`), and errors. |
| **`--preset auto`** (`--mode smart`) | **Force global Auto (自动).** Always runs Empirical Bayes adaptive delay on commands/files/MCP. |
| **`--preset review`** (`--mode aggressive`) | **Force global Request Review (请求审查).** Always alerts at `0s` on `BypassSandbox` + adaptive watch on other tools. |

`install.py` writes `preset.json` next to `notify_hook.py` so switching presets takes effect immediately across already-open Antigravity chats without restarting.

| Event | Condition | Timing | Default Sound | Banner Preview |
| :--- | :--- | :--- | :--- | :--- |
| **Immediate decision** | `ask_question`, `ask_user_question`, `ask_custom_permission`, or `write_file` / `edit_file` with `ArtifactMetadata.RequestFeedback == true` | **0s (immediate)** | macOS `Ping` / Win `Notify System Generic` / Linux `dialog-information` | Question text, permission grant, or plan summary |
| **Permission approval box** | `run_command`, `write_file`, `edit_file`, `call_mcp_tool`, or `mcp_*` | **Per-chat HMM in `dynamic`** (silent in inferred Turbo chats; adaptive in Auto chats; accelerated in Review chats) | Same decision sound | Command summary, target filename, or MCP tool name |
| **Task completed** | `Stop` with normal completion and `fullyIdle != false` | Immediate | macOS `Glass` / Win `Notify Calendar` / Linux `complete` | Latest `PLANNER_RESPONSE` content from `transcriptPath` (falls back to `lastUserInput`) |
| **Error / limit stop** | `Stop` with `ERROR`, `MAX_INVOCATIONS`, `MAX_FORCED_INVOCATIONS`, `MAX_TOKEN_BUDGET_EXCEEDED`, or non-empty `error` | Immediate | macOS `Basso` / Win `Critical Stop` / Linux `dialog-error` | Error message or latest reply preview |
| **Silent (no alert)** | Commands & ordinary file edits in Turbo chats; fast/learned auto-approved tools in Auto chats; `USER_CANCELED`; `fullyIdle == false` | None | None | None |

### Why `smart` Mode Uses `PreToolUse` + `PostToolUse`

Antigravity exposes six hook events (`SessionStart`, `PreToolUse`, `PostToolUse`, `PreInvocation`, `PostInvocation`, `Stop`) and **no dedicated `PermissionRequest` event**. A `PreToolUse` hook fires before Antigravity decides whether to auto-approve or show a permission dialog (for both sandboxed commands like `gh` and unsandboxed `BypassSandbox` commands).

`smart` mode solves this cleanly with an **adaptive heuristic engine (`--pending-delay auto`)**:
1. `PreToolUse` extracts a normalized tool/command signature (separating sandboxed vs. `BypassSandbox` calls, e.g., `cmd:gh:api` vs. `unsandboxed:cmd:python3:script`) and computes a tailored delay using **Empirical Bayes cold-start priors + online learning**:
   - **Built-in anonymized empirical priors (`DEFAULT_EMPIRICAL_PRIORS`)**: Pre-calibrated from real macOS Antigravity measurements (zero personal data) so cold starts (`n = 0`) avoid false-alarm storms — ordinary file edits (`2.5s`, absorbing parallel cloud-review jitter), local `git`/`rm` (`3.0s`), sandboxed `python3` scripts (`4.5s`), network CLIs like `gh api` / `git push` / `curl` (`5.5s–6.0s`), MCP tools (`4.0s`), and unsandboxed `BypassSandbox` scripts (`2.2s–2.5s` fast alert).
   - **Online per-signature Empirical Bayes blend** (`agy_notify_stats.json`): `PostToolUse` records actual auto-completed durations (`<= WaitMsBeforeAsync + 1.5s`) and blends `(2 * prior_p85 + n * local_p85) / (2 + n)` into `P85 * 1.45 + 1.2s` capped at `min(WaitMsBeforeAsync / 1000 + 1.5, 11.5)`. False alarms that complete inside `WaitMsBeforeAsync` trigger immediate self-healing (`fpBump`), while long human waits (`> cap + 1s`) are excluded.
2. `PostToolUse` deletes the pending marker immediately on completion (and `Stop` clears all markers for that conversation).
3. Users can still pass a fixed numeric delay (e.g., `--pending-delay 3.0`) if they prefer constant timing over `auto`.

Available modes in [scripts/install.py](./scripts/install.py):
- **`smart` (default)**: Recommended balance — catches all permission boxes (even sandboxed commands) while keeping fast auto-approved commands silent. Trade-off: an auto-approved command that genuinely runs longer than `--pending-delay` without backgrounding will alert once.
- **`strict`**: Disables pending watch (`--pending-delay 0`); alerts only on guaranteed user prompts (`ask_question`, `ask_custom_permission`, `RequestFeedback`), completion, and errors.
- **`aggressive`**: Combines `smart` watch with immediate (0s) alerts on `run_command (BypassSandbox: true)`.

## Non-Obvious Operational Invariants

- **Strict protojson stdout**: Antigravity parses hook stdout strictly as protojson. Every hook invocation MUST emit `{}` and nothing else, exit `0`, and spawn detached subprocesses (`start_new_session=True` on POSIX; `CREATE_NO_WINDOW | DETACHED_PROCESS` on Windows) with `stdin/stdout/stderr` redirected to `DEVNULL`.
- **Cross-platform command syntax**: Antigravity runs hooks via `sh -c` on Unix and `cmd /c` on Windows. Always pass options as CLI flags (`--volume`, `--debounce`, `--pending-delay`) rather than POSIX inline `VAR=val cmd` prefixes.
- **Fail-open silence**: User hooks fail open silently on errors. Inspect `/tmp/agy_notify_hook.log` (macOS/Linux) or `%TEMP%\agy_notify_hook.log` (Windows) when diagnosing triggers.
- **Avoid protected script paths**: Do not store the runtime script inside `~/.gemini/config/scripts/` (protected by Antigravity's system boundary). Install to `~/.local/share/antigravity-notify/notify_hook.py` (Unix) or `%LOCALAPPDATA%\antigravity-notify\notify_hook.py` (Windows).
- **Merge `hooks.json`, never overwrite**: Preserve unrelated hooks in `~/.gemini/config/hooks.json` and create a timestamped backup before writing.
- **Sandbox testing caveat**: On macOS, `afplay` fails inside Antigravity's terminal sandbox (`AudioQueueStart failed (-66680)`) and desktop banners are blocked inside sandboxed tool runs. Run live `test` previews outside the sandbox (`BypassSandbox: true`); Antigravity hooks themselves run on the host outside the tool sandbox.
- **No Script Editor hijack on macOS**: Direct `osascript -e 'display notification ...'` attributes banners to Script Editor (`com.apple.ScriptEditor2`), so clicking a banner opens Script Editor instead of Antigravity. On macOS, `scripts/install.py` compiles a tiny background helper bundle (`AntigravityNotify.app`, `LSUIElement=true`, copying Antigravity's icon) via built-in `osacompile`; clicking its banner runs `/usr/bin/open -b com.google.antigravity` to focus Antigravity directly without Automation TCC prompts. Note: `osacompile` needs host execution outside the terminal sandbox.
- **Real PCM loudness boost (no `afplay -v` clamp)**: macOS CoreAudio clamps `afplay -v` at `1.0`, and `/System/Library/Sounds/*.aiff` assets peak at only `-10` to `-14 dBFS` (`-25 dBFS` active RMS). When `--volume > 1.0`, `notify_hook.py` decodes once via `/usr/bin/afconvert` (or stdlib `wave` on `.wav`), peak-normalizes to full scale, applies smooth `tanh` soft-limited drive, and caches the boosted 16-bit WAV in `<tmp>/agy_notify_boosted/` (+14 to +17 dB real loudness gain with zero distortion).
- **Focus-aware completion sound (`--stop-sound smart-native`)**: Checks if Antigravity is the focused foreground app (macOS `lsappinfo front` with zero TCC permissions; Windows `GetForegroundWindow`; Linux `xdotool`). When Antigravity is unfocused in the background, hook completion audio yields to Antigravity's native sound (still showing the reply-preview banner); when Antigravity is focused in the foreground (where Antigravity's native sound stays silent), it plays boosted `Glass.aiff`.
- **No double audio**: Suppress native banner sounds (helper applet / `osascript` without `sound name`; Windows Toast `<audio silent="true"/>`) so audio plays once via the dedicated sound player.

## Workflow

### 1. Install or Switch Preset

Run [scripts/install.py](./scripts/install.py). Default `--preset dynamic` automatically adapts every conversation independently; use `--preset turbo`, `--preset auto`, or `--preset review` only if the user explicitly wants to pin one global strategy:

```bash
# Default recommended: per-conversation HMM auto-adaptation (Turbo/Auto/Review per chat)
python3 ./scripts/install.py

# Or pin a single global preset if the user explicitly requests it:
python3 ./scripts/install.py --preset turbo   # Force global Turbo (zero command noise)
python3 ./scripts/install.py --preset auto    # Force global Auto (Empirical Bayes watcher)
python3 ./scripts/install.py --preset review  # Force global Request Review

# Preview without writing files
python3 ./scripts/install.py --dry-run
```

On Windows, invoke with `py -3 ./scripts/install.py` or `python ./scripts/install.py`.

If `~/.gemini/config/hooks.json` is updated while older conversations are open, open a new conversation (or restart Antigravity) to guarantee reloaded `PreToolUse`/`PostToolUse` matchers.

### 2. Verify and Test

1. **Dry-run logic check (safe inside sandbox)**:
   - Fast-command silent check: run `decision` then immediately `post_tool` with the same `toolCall.id` and confirm the log records `watch canceled` with no `play`.
   - Blocked-approval check: run `decision` with `--pending-delay 0.5` without `post_tool` and confirm the log records `watch fired` + `play kind=decision`.
2. **Live audio + banner preview (host / `BypassSandbox: true`)**:
   ```bash
   python3 ~/.local/share/antigravity-notify/notify_hook.py test
   ```
3. **Guide first-time macOS users through the one-time permission step**:
   - Tell the user explicitly: on the very first notification from the newly built `AntigravityNotify.app`, macOS will take them to **System Settings -> Notifications -> Antigravity** with **Allow Notifications** toggled off.
   - Instruct them to flip **Allow Notifications** ON (blue), verify **Show Previews** is set to Default/When Unlocked/Always (so question/command/reply previews show), and optionally switch banner style to **Alerts (`持续`)** so banners stay visible until clicked.
   - Re-run one live banner test and ask them to switch to another window and click the banner to verify it jumps straight back to Antigravity instead of Script Editor.

### 3. Debug and Uninstall

- **No banner visible or missing preview text**:
  - macOS: On first run of `AntigravityNotify.app`, macOS requires enabling **Allow Notifications** once under System Settings -> Notifications -> `Antigravity` (or `AntigravityNotify`). Also verify **Show Previews** is set to Default/When Unlocked/Always (so question, command, and reply text previews appear), optionally set alert style to **Alerts** (`持续`), and disable Focus / Do Not Disturb.
  - Windows: Check Settings -> System -> Notifications and turn off Do Not Disturb / Focus Assist.
  - Linux: Verify `notify-send` (`libnotify-bin` / `libnotify`) is installed and a notification daemon is running.
- **Inspect recent triggers**: `tail -n 30 /tmp/agy_notify_hook.log` (Unix) or `Get-Content "$env:TEMP\agy_notify_hook.log" -Tail 30` (Windows).
- **Uninstall cleanly**:
  ```bash
  python3 ./scripts/install.py --uninstall
  ```
