#!/usr/bin/env python3
"""Cross-platform (macOS / Windows / Linux) installer for antigravity-notify hooks."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

SMART_PRE_MATCHER = (
    "ask_question|ask_user_question|ask_custom_permission|run_command|write_file|edit_file|call_mcp_tool|mcp_.*"
)
SMART_POST_MATCHER = "run_command|write_file|edit_file|call_mcp_tool|mcp_.*"
STRICT_PRE_MATCHER = "ask_question|ask_user_question|ask_custom_permission|write_file|edit_file"
HOOK_KEYS = ("task-complete-sound", "need-decision-sound")


def default_python_exe() -> str:
    if sys.platform == "darwin" and Path("/usr/bin/python3").is_file():
        return "/usr/bin/python3"
    return str(Path(sys.executable).resolve())


def default_script_path() -> Path:
    home = Path.home()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
        return base / "antigravity-notify" / "notify_hook.py"
    return home / ".local" / "share" / "antigravity-notify" / "notify_hook.py"


def format_command(parts: list[str]) -> str:
    if os.name == "nt":
        return subprocess.list2cmdline(parts)
    return " ".join(shlex.quote(p) for p in parts)


def build_command(
    python_exe: str,
    script_path: Path,
    hook_mode: str,
    *,
    volume: str,
    debounce: str,
    pending_delay: str,
    aggressive: bool,
    decision_sound: str | None,
    stop_sound: str | None,
    error_sound: str | None,
) -> str:
    parts = [python_exe, str(script_path), hook_mode]
    if hook_mode == "post_tool":
        return format_command(parts)
    if volume != "3.0":
        parts.extend(["--volume", volume])
    if debounce != "1.5":
        parts.extend(["--debounce", debounce])
    if hook_mode == "decision" and pending_delay != "4.0":
        parts.extend(["--pending-delay", pending_delay])
    if hook_mode == "decision" and aggressive:
        parts.append("--include-bypass-sandbox")
    if decision_sound:
        parts.extend(["--decision-sound", decision_sound])
    if stop_sound:
        parts.extend(["--stop-sound", stop_sound])
    if error_sound:
        parts.extend(["--error-sound", error_sound])
    return format_command(parts)


def load_hooks(hooks_path: Path) -> dict:
    if not hooks_path.exists():
        return {}
    raw = hooks_path.read_text(encoding="utf-8").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"{hooks_path} must contain a top-level JSON object")
    return data


def backup_file(path: Path) -> Path | None:
    if not path.exists():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(f"{path.name}.{stamp}.bak")
    shutil.copy2(path, backup)
    return backup


def parse_args() -> argparse.Namespace:
    home = Path.home()
    parser = argparse.ArgumentParser(
        description="Install or uninstall cross-platform antigravity-notify lifecycle hooks."
    )
    parser.add_argument(
        "--mode",
        choices=("smart", "strict", "aggressive"),
        default="smart",
        help=(
            "smart (default): immediate alert for questions/plans + delayed approval watch "
            "(PreToolUse + PostToolUse) so fast auto-approved commands stay silent while blocked "
            "permission prompts alert; strict: ignore run_command completely; aggressive: also "
            "alert immediately on BypassSandbox run_command."
        ),
    )
    parser.add_argument(
        "--pending-delay",
        default="4.0",
        help="Seconds before alerting on a pending tool approval in smart/aggressive mode (default: 4.0).",
    )
    parser.add_argument(
        "--volume",
        default="3.0",
        help="Volume multiplier for macOS afplay / Linux Pulse/PipeWire (default: 3.0).",
    )
    parser.add_argument(
        "--debounce",
        default="1.5",
        help="Debounce window in seconds (default: 1.5).",
    )
    parser.add_argument("--decision-sound", default=None, help="Custom path for decision sound.")
    parser.add_argument("--stop-sound", default=None, help="Custom path for completion sound.")
    parser.add_argument("--error-sound", default=None, help="Custom path for error sound.")
    parser.add_argument(
        "--python",
        dest="python_exe",
        default=default_python_exe(),
        help="Python executable written into hooks.json.",
    )
    parser.add_argument(
        "--hooks-path",
        type=Path,
        default=home / ".gemini" / "config" / "hooks.json",
        help="Path to Antigravity hooks.json (default: ~/.gemini/config/hooks.json).",
    )
    parser.add_argument(
        "--script-path",
        type=Path,
        default=default_script_path(),
        help="Destination path for notify_hook.py (avoids ~/.gemini/config/scripts).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned changes without writing files.",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove only task-complete-sound and need-decision-sound from hooks.json.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    hooks_path: Path = args.hooks_path.expanduser().resolve()
    script_path: Path = args.script_path.expanduser().resolve()
    source_script = Path(__file__).resolve().parent / "notify_hook.py"

    if not source_script.is_file():
        print(f"Error: missing source script at {source_script}", file=sys.stderr)
        return 1

    try:
        hooks = load_hooks(hooks_path)
    except Exception as exc:
        print(f"Error reading {hooks_path}: {exc}", file=sys.stderr)
        return 1

    if args.uninstall:
        removed = [k for k in HOOK_KEYS if k in hooks]
        for key in removed:
            del hooks[key]
        rendered = json.dumps(hooks, indent=2, ensure_ascii=False) + "\n"
        if args.dry_run:
            print(f"[dry-run] Would remove {removed} from {hooks_path}")
            print(rendered)
            return 0
        if removed:
            backup = backup_file(hooks_path)
            hooks_path.write_text(rendered, encoding="utf-8")
            print(f"Removed {removed} from {hooks_path} (backup: {backup})")
        else:
            print(f"Nothing to remove in {hooks_path}")
        return 0

    strict = args.mode == "strict"
    aggressive = args.mode == "aggressive"
    effective_delay = "0" if strict else args.pending_delay

    hooks["task-complete-sound"] = {
        "Stop": [
            {
                "type": "command",
                "command": build_command(
                    args.python_exe,
                    script_path,
                    "stop",
                    volume=args.volume,
                    debounce=args.debounce,
                    pending_delay=effective_delay,
                    aggressive=False,
                    decision_sound=args.decision_sound,
                    stop_sound=args.stop_sound,
                    error_sound=args.error_sound,
                ),
                "timeout": 10,
            }
        ]
    }

    decision_block: dict = {
        "PreToolUse": [
            {
                "matcher": STRICT_PRE_MATCHER if strict else SMART_PRE_MATCHER,
                "hooks": [
                    {
                        "type": "command",
                        "command": build_command(
                            args.python_exe,
                            script_path,
                            "decision",
                            volume=args.volume,
                            debounce=args.debounce,
                            pending_delay=effective_delay,
                            aggressive=aggressive,
                            decision_sound=args.decision_sound,
                            stop_sound=args.stop_sound,
                            error_sound=args.error_sound,
                        ),
                        "timeout": 10,
                    }
                ],
            }
        ]
    }

    if not strict:
        decision_block["PostToolUse"] = [
            {
                "matcher": SMART_POST_MATCHER,
                "hooks": [
                    {
                        "type": "command",
                        "command": build_command(
                            args.python_exe,
                            script_path,
                            "post_tool",
                            volume=args.volume,
                            debounce=args.debounce,
                            pending_delay=effective_delay,
                            aggressive=False,
                            decision_sound=None,
                            stop_sound=None,
                            error_sound=None,
                        ),
                        "timeout": 10,
                    }
                ],
            }
        ]

    hooks["need-decision-sound"] = decision_block

    rendered = json.dumps(hooks, indent=2, ensure_ascii=False) + "\n"

    if args.dry_run:
        print(f"[dry-run] Would copy {source_script} -> {script_path}")
        print(f"[dry-run] Would update {hooks_path} (mode={args.mode}):")
        print(rendered)
        return 0

    script_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_script, script_path)
    if os.name != "nt":
        script_path.chmod(script_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    hooks_path.parent.mkdir(parents=True, exist_ok=True)
    backup = backup_file(hooks_path)
    hooks_path.write_text(rendered, encoding="utf-8")

    test_cmd = format_command([args.python_exe, str(script_path), "test"])
    print(f"Installed hook script -> {script_path}")
    print(f"Updated hooks config  -> {hooks_path} (mode={args.mode})")
    if backup:
        print(f"Backup saved          -> {backup}")
    print("\nTest audio + banner previews:")
    print(f"  {test_cmd}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
