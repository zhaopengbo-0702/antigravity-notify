# Changelog

All notable changes to **antigravity-notify** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.3.1] - 2026-12-27

### Documentation
- Updated `README.md` setup tips to reflect the real PCM loudness boost (+17 dB) and recommend disabling Antigravity's quieter built-in "Enable Agent Sound" toggle when using default boosted `Glass` across both foreground and background windows.

## [2.3.0] - 2026-12-27

### Added
- **Real PCM waveform loudness boost + `tanh` soft limiter (`prepare_boosted_wav`)**: Bypasses macOS CoreAudio's `1.0` clamp on `afplay -v` by decoding source alerts once (`afconvert` / stdlib `wave`), peak-normalizing to full scale, applying smooth `tanh` soft-limited drive, and caching boosted 16-bit WAVs in `<tmp>/agy_notify_boosted/`. Measured real loudness gain: `Ping` `+14.8 dB`, `Glass` `+17.4 dB`, `Basso` `+16.6 dB` (active RMS lifted from `-25 dBFS` to `-7 to -9.8 dBFS`) with zero harsh clipping and zero third-party dependencies.
- **Focus-aware completion sound (`--smart-native-stop-sound` / `--stop-sound smart-native`)**: Uses zero-permission frontmost app detection (macOS `lsappinfo front`, Windows `GetForegroundWindow`, Linux `xdotool`) so when Antigravity is unfocused in the background it yields to Antigravity's native completion sound (with reply-preview banner), and when Antigravity is focused in the foreground (where native sound stays silent) it automatically plays boosted `Glass.aiff`.

## [2.2.2] - 2026-12-27

### Added
- **Native completion sound delegation (`--native-stop-sound` / `--stop-sound native`)**: Allows delegating the normal task-completion sound to Antigravity's built-in "Enable Agent Sound" setting (preventing double audio) while still displaying the reply-preview banner (click-to-focus Antigravity) and keeping custom sounds for decisions (`Ping`) and errors (`Basso`).
- Extended sibling `preset.json` hot-reload support to include sound overrides (`stopSound`, `decisionSound`, `errorSound`) so already-open chats apply the change immediately.

## [2.2.1] - 2026-12-27

### Changed
- Increased default macOS `afplay` volume multiplier (`--volume` / `AGY_NOTIFY_VOLUME`) from `3.0` to `6.0` for clearer audibility across system alert sounds (`Ping`, `Glass`, `Basso`).

## [2.2.0] - 2026-12-27

### Added
- **Per-conversation 3-state HMM automatic preset adaptation (`--preset dynamic`, now default)**:
  - Maintains an independent Bayesian posterior over `{Turbo, Auto, Review}` per `conversationId` in `agy_notify_conv_modes.json` (LRU-capped at 100 conversations, 7-day TTL).
  - Conversations running in **Turbo (`极速`)** automatically enter silent passive-tracking mode (`P(Turbo) >= 0.78`, zero watcher processes, zero false alarms) after 1–4 auto-completed commands while still detecting mid-chat switches back to Auto/Review via passive timestamp markers and HMM drift (`eta = 0.05`).
  - Conversations hitting repeated approval prompts automatically escalate to **Review (`请求审查`)** (`P(Review) >= 0.55`: immediate `0s` alerts on `BypassSandbox` and `0.75x` faster adaptive watch) without affecting other Turbo conversations.
  - Still honors exact `permissionPreset` / `permissionMode` fields in Hook `stdin` immediately if exposed by Antigravity, as well as explicit global overrides (`--preset turbo | auto | review`).
- Added Section 5 (Per-Conversation 3-State HMM Filter equations) to `README.md` using GitHub-native `math` blocks and updated `SKILL.md`.

## [2.1.0] - 2026-12-27

### Added
- **Permission-preset alignment (`--preset turbo | auto | review`)**: Directly aligns notification strategy with Antigravity's three official permission presets (`极速 Turbo`, `自动 Auto`, `请求审查 Request Review`), making **`turbo` (zero command/file false alarms)** the recommended default.
- **Instant cross-window hot reload (`preset.json`)**: `scripts/install.py` writes `preset.json` next to `notify_hook.py` so switching presets takes effect immediately across already-open Antigravity chats without waiting for a restart.
- **Runtime preset detection**: `scripts/notify_hook.py` automatically honors `permissionPreset` / `permissionMode` fields if supplied by Antigravity hook payloads or `AGY_PERMISSION_PRESET`, dynamically suppressing command watches in Turbo chats.
- Updated `SKILL.md` workflow so the agent always checks/confirms the user's Antigravity permission preset before installing and recommends **Turbo (`极速`)** for zero-noise operation.

## [2.0.0] - 2026-12-26

### Major Highlights (v2)
- **Adaptive Empirical Bayes approval delay engine (`--pending-delay auto`, now default)**:
  - **Anonymized empirical cold-start baselines (`DEFAULT_EMPIRICAL_PRIORS`)**: Pre-calibrated generic tool/CLI latency priors from real Antigravity measurements (zero personal paths or private data), covering file tools (`2.5s`), local shell/git (`3.0s`), read-only commands (`3.5s`), sandboxed scripts (`4.5s`), MCP tools (`4.0s`), network CLIs like `gh api` / `git push` / `curl` (`5.5s–6.0s`), and unsandboxed `BypassSandbox` scripts (`2.2s–2.5s`).
  - **Empirical Bayes online shrinkage blending (`PRIOR_WEIGHT = 2.0`)**: Smoothly blends the cold-start prior with each machine's rolling `P85` execution latency (`agy_notify_stats.json`, up to 12 recent samples per normalized signature).
  - **False-positive self-healing**: When a watch fires shortly before an auto-approved command completes inside `WaitMsBeforeAsync + 1.5s`, the learner automatically bumps that signature's threshold so repeat slow commands stop false-alarming.
  - **Human-wait contamination guard**: Long waits exceeding `WaitMsBeforeAsync + 2.5s` are excluded from latency samples (and gently decay stale false-positive bumps) so genuine manual approval pauses never degrade future responsiveness.
- **Documentation & GitHub Math**: Added full Empirical Bayes mathematical formulation, update laws, and Mermaid flowchart to `README.md` (using GitHub-native `math` fenced blocks, backtick inline math, and `\mathrm`), balanced alongside the complete 6-step beginner tutorial.
- Kept full backward compatibility: passing a numeric `--pending-delay` (e.g., `3.0`) pins a fixed delay, and `0` disables pending watch.

## [1.2.1] - 2026-12-26

### Documentation
- Rewrote `README.md` into a complete, beginner-friendly 6-step hand-holding guide (download/clone → one-command install → first-time macOS **Allow Notifications** / **Show Previews** / **Alerts (`持续`)** setup → 3-point live verification including click-to-Antigravity → reload new chats → customization & troubleshooting), plus aligned `SKILL.md` walkthrough instructions.

## [1.2.0] - 2026-12-26

### Added
- **macOS click-to-focus Antigravity (`AntigravityNotify.app`)**: `scripts/install.py` now compiles a zero-dependency background macOS helper bundle (`LSUIElement=true`, ad-hoc signed, with Antigravity's app icon) next to `notify_hook.py`.
- `scripts/notify_hook.py` automatically delivers macOS banners through `AntigravityNotify.app` (falling back to `osascript` only if the helper bundle is absent).

### Fixed
- Fixed clicking macOS notification banners opening Script Editor (`脚本编辑器`) instead of returning to Antigravity; clicking any banner now activates `com.google.antigravity` directly via `/usr/bin/open -b com.google.antigravity`.

## [1.1.1] - 2026-12-26

### Changed
- Reduced the default `smart` mode pending-approval watch delay (`--pending-delay` / `AGY_NOTIFY_PENDING_DELAY`) from `4.0s` to `2.0s` for faster feedback on permission dialogs while keeping fast auto-approved file edits and shell commands (< 2s) silent.

## [1.1.0] - 2026-12-26

### Added
- **Smart delayed approval watcher (`smart` default mode)**: Combined `PreToolUse` + `PostToolUse` + `Stop` hooks in `scripts/notify_hook.py` (`decision`, `post_tool`, and detached `watch` modes) with a configurable `--pending-delay` (default `4.0s`).
  - Catches real permission approval prompts for `run_command` (both sandboxed and `BypassSandbox`), `write_file` / `edit_file`, `call_mcp_tool`, and `mcp_*` tools once blocked past the delay threshold.
  - Automatically cancels pending timers on `PostToolUse` (fast auto-approved commands stay completely silent) and clears all conversation markers on `Stop` (including `USER_CANCELED`), plus prunes stale orphan markers.
- Added `--mode smart|strict|aggressive` and `--pending-delay` CLI options to `scripts/install.py`, with automatic `PostToolUse` hook registration in `smart` and `aggressive` modes.
- Updated `examples/hooks.json`, `SKILL.md`, and `README.md` with the new three-mode comparison and `PostToolUse` configuration.

### Fixed
- Fixed missed alerts on Antigravity command approval cards (e.g., sandboxed CLI commands such as `gh` or external scripts prompting `Allow once / Always allow`) that were previously silenced in strict mode.

## [1.0.0] - 2026-12-26

### Added
- Initial cross-platform release of the `antigravity-notify` Agent Skill supporting **macOS** (`afplay` + `osascript`), **Windows** (`winsound` + PowerShell WinRT Toast / Balloon fallback), and **Linux** (`paplay`/`pw-play`/`aplay`/`ffplay`/`canberra-gtk-play` + `notify-send`) with zero third-party dependencies.
- Distinct alerts for user decisions (`Ping`), task completion (`Glass`), and error/limit stops (`Basso`) with default `3.0x` volume boost on macOS and `1.5s` debounce.
- Real message preview banners extracted from `transcriptPath` (`PLANNER_RESPONSE` content) and `toolCall.args` (questions, custom permissions, plan feedback, commands).
- Silence guards for `USER_CANCELED` and `fullyIdle: false` (waiting on subagents or background tasks).
- Cross-platform CLI-flag installer/uninstaller (`scripts/install.py`) with automatic timestamped backups and non-destructive `hooks.json` merging.
- Rotating diagnostic log (`agy_notify_hook.log`, capped at 128 KB) and `test` preview mode.
