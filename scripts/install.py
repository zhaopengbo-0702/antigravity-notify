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
DEFAULT_MAC_TARGET_BUNDLE_ID = "com.google.antigravity"
MAC_HELPER_BUNDLE_ID = "com.antigravity-notify.helper"


def build_mac_helper_applescript(target_bundle_id: str) -> str:
    safe_bid = target_bundle_id.replace('"', "").replace("'", "").strip() or DEFAULT_MAC_TARGET_BUNDLE_ID
    return f'''on handleActivation()
\tset consumed to ""
\ttry
\t\tset consumed to do shell script "if [ -f /tmp/agy_notify_mac_payload.txt ]; then tmp=/tmp/agy_notify_mac_$$.txt; mv /tmp/agy_notify_mac_payload.txt $tmp 2>/dev/null && cat $tmp && rm -f $tmp; fi"
\tend try
\tif consumed is not "" then
\t\tset oldDelims to AppleScript's text item delimiters
\t\tset AppleScript's text item delimiters to (character id 31)
\t\tset parts to text items of consumed
\t\tset AppleScript's text item delimiters to oldDelims
\t\tset tTitle to "Antigravity"
\t\tset tSub to ""
\t\tset tMsg to ""
\t\tif (count of parts) >= 1 then set tTitle to item 1 of parts
\t\tif (count of parts) >= 2 then set tSub to item 2 of parts
\t\tif (count of parts) >= 3 then set tMsg to item 3 of parts
\t\tdisplay notification tMsg with title tTitle subtitle tSub
\telse
\t\tdo shell script "/usr/bin/open -b {safe_bid}"
\tend if
end handleActivation

on run
\thandleActivation()
end run

on reopen
\thandleActivation()
end reopen
'''


def install_mac_helper_app(script_dir: Path, target_bundle_id: str) -> Path | None:
    if sys.platform != "darwin":
        return None
    osacompile = shutil.which("osacompile") or "/usr/bin/osacompile"
    if not os.path.exists(osacompile):
        return None

    app_path = script_dir / "AntigravityNotify.app"
    src_path = Path("/tmp") / f"agy_notify_helper_{os.getpid()}.applescript"
    try:
        src_path.write_text(build_mac_helper_applescript(target_bundle_id), encoding="utf-8")
        if app_path.exists():
            shutil.rmtree(app_path)
        res = subprocess.run(
            [osacompile, "-o", str(app_path), str(src_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            print(f"Warning: could not compile AntigravityNotify.app: {res.stderr.strip()}", file=sys.stderr)
            return None

        plist = app_path / "Contents" / "Info.plist"
        plistbuddy = "/usr/libexec/PlistBuddy"
        if os.path.exists(plistbuddy) and plist.is_file():
            for key, kind, value in (
                ("CFBundleIdentifier", "string", MAC_HELPER_BUNDLE_ID),
                ("CFBundleName", "string", "Antigravity"),
                ("CFBundleDisplayName", "string", "Antigravity"),
                ("LSUIElement", "bool", "true"),
            ):
                set_res = subprocess.run(
                    [plistbuddy, "-c", f"Set :{key} {value}", str(plist)],
                    capture_output=True,
                    check=False,
                )
                if set_res.returncode != 0:
                    subprocess.run(
                        [plistbuddy, "-c", f"Add :{key} {kind} {value}", str(plist)],
                        capture_output=True,
                        check=False,
                    )

        antigravity_icon = Path("/Applications/Antigravity.app/Contents/Resources/icon.icns")
        target_icon = app_path / "Contents" / "Resources" / "applet.icns"
        if antigravity_icon.is_file() and target_icon.parent.is_dir():
            shutil.copy2(antigravity_icon, target_icon)

        codesign = shutil.which("codesign") or "/usr/bin/codesign"
        if os.path.exists(codesign):
            subprocess.run(
                [codesign, "--force", "--deep", "--sign", "-", str(app_path)],
                capture_output=True,
                check=False,
            )
        return app_path
    finally:
        try:
            src_path.unlink()
        except OSError:
            pass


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
    if volume != "6.0":
        parts.extend(["--volume", volume])
    if debounce != "1.5":
        parts.extend(["--debounce", debounce])
    if hook_mode == "decision" and pending_delay != "auto":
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
        "--preset",
        choices=("dynamic", "turbo", "auto", "review"),
        default=None,
        help=(
            "Permission preset strategy: "
            "dynamic (default — per-conversation 3-state HMM auto-adapts every chat independently "
            "to Turbo / Auto / Request Review); "
            "turbo (force zero command noise globally); "
            "auto (force adaptive Empirical Bayes watcher globally); "
            "review (force immediate BypassSandbox alert + adaptive watcher globally)."
        ),
    )
    parser.add_argument(
        "--mode",
        choices=("strict", "smart", "aggressive"),
        default=None,
        help=(
            "Legacy alias for --preset (strict=turbo, smart=auto, aggressive=review). "
            "If neither --preset nor --mode is passed, defaults to dynamic."
        ),
    )
    parser.add_argument(
        "--pending-delay",
        default="auto",
        help=(
            "Approval watch delay in seconds, or 'auto' (default) for the adaptive "
            "risk + per-command latency heuristic engine."
        ),
    )
    parser.add_argument(
        "--volume",
        default="6.0",
        help="Volume multiplier for macOS afplay / Linux Pulse/PipeWire (default: 6.0).",
    )
    parser.add_argument(
        "--debounce",
        default="1.5",
        help="Debounce window in seconds (default: 1.5).",
    )
    parser.add_argument("--decision-sound", default=None, help="Custom path for decision sound (or 'native'/'none' to mute).")
    parser.add_argument("--stop-sound", default=None, help="Custom path for completion sound (or 'native'/'none' to let Antigravity native sound play).")
    parser.add_argument("--error-sound", default=None, help="Custom path for error sound (or 'native'/'none' to mute).")
    parser.add_argument(
        "--native-stop-sound",
        action="store_true",
        help="Shorthand for --stop-sound native: always mute hook completion sound and rely on Antigravity's built-in sound.",
    )
    parser.add_argument(
        "--smart-native-stop-sound",
        action="store_true",
        help=(
            "Shorthand for --stop-sound smart-native: let Antigravity's native sound play when "
            "Antigravity is in the background (unfocused), and play boosted Glass.aiff when in foreground."
        ),
    )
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
        "--target-bundle-id",
        default=DEFAULT_MAC_TARGET_BUNDLE_ID,
        help="macOS bundle ID to activate when clicking a notification banner (default: com.google.antigravity).",
    )
    parser.add_argument(
        "--skip-mac-helper",
        action="store_true",
        help="Skip compiling AntigravityNotify.app on macOS (falls back to osascript/Script Editor).",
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

    # Resolve effective preset/mode (default: dynamic per-conversation HMM auto-adaptation)
    preset_to_mode = {"dynamic": "smart", "turbo": "strict", "auto": "smart", "review": "aggressive"}
    mode_to_preset = {"strict": "turbo", "smart": "auto", "aggressive": "review"}
    if args.preset is not None:
        effective_preset = args.preset
        effective_mode = preset_to_mode[args.preset]
    elif args.mode is not None:
        effective_mode = args.mode
        effective_preset = mode_to_preset[args.mode]
    else:
        effective_preset = "dynamic"
        effective_mode = "smart"

    strict = effective_mode == "strict"
    aggressive = effective_mode == "aggressive"
    effective_delay = "0" if strict else args.pending_delay
    effective_stop_sound = args.stop_sound
    if args.smart_native_stop_sound:
        effective_stop_sound = "smart-native"
    elif args.native_stop_sound:
        effective_stop_sound = "native"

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
                    stop_sound=effective_stop_sound,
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
        if sys.platform == "darwin" and not args.skip_mac_helper:
            print(
                f"[dry-run] Would build macOS click-to-focus helper -> "
                f"{script_path.parent / 'AntigravityNotify.app'} (target={args.target_bundle_id})"
            )
        print(f"[dry-run] Would update {hooks_path} (preset={effective_preset}, mode={effective_mode}):")
        print(rendered)
        return 0

    script_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_script, script_path)
    if os.name != "nt":
        script_path.chmod(script_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    preset_payload: dict[str, str] = {
        "preset": effective_preset,
        "mode": effective_mode,
        "targetBundleId": args.target_bundle_id,
    }
    if args.decision_sound:
        preset_payload["decisionSound"] = args.decision_sound
    if effective_stop_sound:
        preset_payload["stopSound"] = effective_stop_sound
    if args.error_sound:
        preset_payload["errorSound"] = args.error_sound
    (script_path.parent / "preset.json").write_text(
        json.dumps(preset_payload, indent=2) + "\n",
        encoding="utf-8",
    )

    helper_app = None
    if sys.platform == "darwin" and not args.skip_mac_helper:
        helper_app = install_mac_helper_app(script_path.parent, args.target_bundle_id)

    hooks_path.parent.mkdir(parents=True, exist_ok=True)
    backup = backup_file(hooks_path)
    hooks_path.write_text(rendered, encoding="utf-8")

    test_cmd = format_command([args.python_exe, str(script_path), "test"])
    print(f"Installed hook script -> {script_path}")
    if helper_app:
        print(f"Built macOS helper    -> {helper_app} (click activates {args.target_bundle_id})")
    print(f"Updated hooks config  -> {hooks_path} (preset={effective_preset}, mode={effective_mode})")
    if backup:
        print(f"Backup saved          -> {backup}")
    print("\nTest audio + banner previews:")
    print(f"  {test_cmd}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
