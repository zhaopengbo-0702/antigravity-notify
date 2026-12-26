# Changelog

All notable changes to **antigravity-notify** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.3.1] - 2026-12-26

### Added
- **Anonymized empirical cold-start baselines (`DEFAULT_EMPIRICAL_PRIORS`)**: Pre-calibrated generic tool/CLI latency priors from real Antigravity measurements (zero personal paths or private data), covering file tools (`2.5s`), local shell/git (`3.0s`), sandboxed scripts (`4.5s`), network CLIs like `gh api` / `git push` / `curl` (`5.5s–6.0s`), MCP tools (`4.0s`), and unsandboxed scripts (`2.5s`).
- **Empirical Bayes shrinkage blending (`PRIOR_WEIGHT = 2.0`)**: Smoothly blends the built-in cold-start baseline with each machine's own observed latencies as sample count `n` grows, eliminating first-run false-alarm bursts while still personalizing rapidly to local hardware and network speed.

## [1.3.0] - 2026-12-26

### Added
- **Adaptive heuristic pending-approval engine (`--pending-delay auto`, now default)**:
  - **Static risk tiering**: Unseen `BypassSandbox` commands (`2.2s`), unseen risky CLIs/external scripts/complex shell commands (`2.5s`), ordinary file tools (`2.0s`), MCP tools (`3.5s`), and safe read-only commands (`4.0s`).
  - **Per-signature online latency learning** (`agy_notify_stats.json`): Tracks normalized tool/command signatures (e.g., `cmd:gh:api`, `unsandboxed:cmd:python3:script`) and adapts thresholds using `P85 * 1.45 + 1.2s`.
  - **False-positive self-healing**: When a watch fires shortly before an auto-approved command completes inside `WaitMsBeforeAsync + 1.5s`, the learner automatically bumps that signature's threshold so repeat runs (like `gh api` or PDF parsers) stop false-alarming.
  - **Human-wait contamination guard**: Long waits exceeding `WaitMsBeforeAsync + 2.5s` are ignored during sampling (and gently decay stale false-positive bumps) so genuine manual approval pauses never slow down future alerts.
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
