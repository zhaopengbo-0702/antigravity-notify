#!/usr/bin/env python3
"""Cross-platform Antigravity lifecycle hook for notification sounds + banner previews.

Supports macOS (afplay + osascript), Windows (winsound + PowerShell Toast/Balloon),
and Linux (paplay/pw-play/canberra-gtk-play/aplay + notify-send) with zero third-party
dependencies.

Usage:
  notify_hook.py <decision|stop|test> [options]

Options (override environment variables):
  --volume FLOAT                Volume multiplier (default: 3.0; macOS afplay / Linux Pulse/PipeWire)
  --debounce FLOAT              Debounce window in seconds (default: 1.5)
  --decision-sound PATH         Custom audio file for decision alerts
  --stop-sound PATH             Custom audio file for completion alerts
  --error-sound PATH            Custom audio file for error alerts
  --include-bypass-sandbox      Also alert on run_command with BypassSandbox=true
  --log-file PATH               Custom log file path
  --state-file PATH             Custom debounce state file path
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")

DEFAULT_NOTIFICATIONS = {
    "decision": ("Antigravity", "需要你判断 / 审批", "有操作正在等待你的确认，请回来处理"),
    "stop": ("Antigravity", "任务已完成", "当前轮次已结束，可以回来查看结果"),
    "error": ("Antigravity", "任务异常中断", "执行遇到错误或达到上限，请回来查看"),
}

MAX_LOG_BYTES = 128 * 1024
TRANSCRIPT_TAIL_BYTES = 64 * 1024

ERROR_REASONS = {
    "ERROR",
    "MAX_INVOCATIONS",
    "MAX_FORCED_INVOCATIONS",
    "MAX_TOKEN_BUDGET_EXCEEDED",
}

MAC_APPLESCRIPT_NOTIFY = (
    "on run argv\n"
    "  display notification (item 3 of argv) with title (item 1 of argv) subtitle (item 2 of argv)\n"
    "end run"
)

WIN_POWERSHELL_NOTIFY = r"""
$title = $env:AGY_BANNER_TITLE
$subtitle = $env:AGY_BANNER_SUBTITLE
$message = $env:AGY_BANNER_MESSAGE
$heading = if ($subtitle) { "$title · $subtitle" } else { $title }
$shown = $false
try {
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
    $escTitle = [System.Security.SecurityElement]::Escape($heading)
    $escBody = [System.Security.SecurityElement]::Escape($message)
    $xmlStr = "<toast><visual><binding template='ToastGeneric'><text>$escTitle</text><text>$escBody</text></binding></visual><audio silent='true'/></toast>"
    $doc = New-Object Windows.Data.Xml.Dom.XmlDocument
    $doc.LoadXml($xmlStr)
    $toast = New-Object Windows.UI.Notifications.ToastNotification $doc
    $appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
    [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)
    $shown = $true
} catch {
    $shown = $false
}
if (-not $shown) {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        Add-Type -AssemblyName System.Drawing
        $ni = New-Object System.Windows.Forms.NotifyIcon
        $ni.Icon = [System.Drawing.SystemIcons]::Information
        $ni.BalloonTipTitle = $heading
        $ni.BalloonTipText = $message
        $ni.Visible = $true
        $ni.ShowBalloonTip(5000)
        Start-Sleep -Milliseconds 5500
        $ni.Dispose()
    } catch {}
}
""".strip()

WIN_PLAY_SOUND_PY = (
    "import sys, winsound\n"
    "path = sys.argv[1]\n"
    "flag = int(sys.argv[2])\n"
    "try:\n"
    "    if path:\n"
    "        winsound.PlaySound(path, winsound.SND_FILENAME)\n"
    "    else:\n"
    "        winsound.MessageBeep(flag)\n"
    "except Exception:\n"
    "    try:\n"
    "        winsound.MessageBeep(flag)\n"
    "    except Exception:\n"
    "        pass\n"
)


def default_temp_dir() -> Path:
    if os.name != "nt" and Path("/tmp").is_dir():
        return Path("/tmp")
    return Path(tempfile.gettempdir())


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def resolve_default_sound(kind: str) -> str:
    if IS_MAC:
        mac_map = {
            "decision": "/System/Library/Sounds/Ping.aiff",
            "stop": "/System/Library/Sounds/Glass.aiff",
            "error": "/System/Library/Sounds/Basso.aiff",
        }
        return mac_map.get(kind, "/System/Library/Sounds/Glass.aiff")

    if IS_WIN:
        media_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Media"
        win_candidates = {
            "decision": [
                "Windows Notify System Generic.wav",
                "Windows Exclamation.wav",
                "Windows Ding.wav",
            ],
            "stop": [
                "Windows Notify Calendar.wav",
                "Windows Notify.wav",
                "chimes.wav",
            ],
            "error": [
                "Windows Critical Stop.wav",
                "Windows Foreground.wav",
                "chord.wav",
            ],
        }
        for filename in win_candidates.get(kind, []):
            candidate = media_dir / filename
            if candidate.is_file():
                return str(candidate)
        return ""

    if IS_LINUX:
        sound_dirs = [
            Path("/usr/share/sounds/freedesktop/stereo"),
            Path("/usr/share/sounds/gnome/default/alerts"),
            Path("/usr/share/sounds/ubuntu/stereo"),
        ]
        linux_candidates = {
            "decision": ["dialog-information.oga", "bell.oga", "message-new-instant.oga", "drip.ogg"],
            "stop": ["complete.oga", "message.oga", "glass.ogg"],
            "error": ["dialog-error.oga", "dialog-warning.oga", "sonar.ogg"],
        }
        for directory in sound_dirs:
            if not directory.is_dir():
                continue
            for filename in linux_candidates.get(kind, []):
                candidate = directory / filename
                if candidate.is_file():
                    return str(candidate)
        return ""

    return ""


@dataclass
class Config:
    volume: float
    debounce: float
    sounds: dict[str, str]
    include_bypass_sandbox: bool
    log_file: Path
    state_file: Path


def log_event(cfg: Config, message: str) -> None:
    try:
        if cfg.log_file.exists() and cfg.log_file.stat().st_size > MAX_LOG_BYTES:
            lines = cfg.log_file.read_text(encoding="utf-8", errors="ignore").splitlines()[-200:]
            cfg.log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with cfg.log_file.open("a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] {message}\n")
    except Exception:
        pass


def clean_preview(text: str, max_len: int = 80) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    cleaned = re.sub(r"[`*_#>]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def extract_last_reply(cfg: Config, transcript_path: str) -> str:
    if not transcript_path:
        return ""
    path = Path(transcript_path)
    if not path.is_file():
        return ""
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > TRANSCRIPT_TAIL_BYTES:
                fh.seek(size - TRANSCRIPT_TAIL_BYTES)
                fh.readline()
            chunk = fh.read().decode("utf-8", errors="ignore")

        for line in reversed(chunk.splitlines()):
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except Exception:
                continue
            if not isinstance(entry, dict):
                continue
            if entry.get("type") == "PLANNER_RESPONSE":
                content = entry.get("content")
                if isinstance(content, str) and content.strip():
                    return clean_preview(content)
    except Exception as exc:
        log_event(cfg, f"transcript_read_error exc={exc}")
    return ""


def should_debounce(cfg: Config, kind: str) -> bool:
    if cfg.debounce <= 0:
        return False
    now = time.time()
    state: dict[str, float] = {}
    try:
        if cfg.state_file.exists():
            state = json.loads(cfg.state_file.read_text(encoding="utf-8"))
    except Exception:
        state = {}

    last = float(state.get(kind, 0.0))
    if now - last < cfg.debounce:
        return True

    state[kind] = now
    try:
        cfg.state_file.write_text(json.dumps(state), encoding="utf-8")
    except Exception:
        pass
    return False


def run_process(
    cmd: list[str],
    *,
    blocking: bool = False,
    env: dict[str, str] | None = None,
) -> None:
    kwargs: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if env is not None:
        kwargs["env"] = env

    if blocking:
        if IS_WIN:
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(cmd, check=False, **kwargs)
        return

    if IS_WIN:
        flags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
        kwargs["creationflags"] = flags
    else:
        kwargs["start_new_session"] = True
        kwargs["close_fds"] = True

    subprocess.Popen(cmd, **kwargs)


def show_banner(
    cfg: Config,
    kind: str,
    title: str,
    subtitle: str,
    message: str,
    *,
    blocking: bool = False,
) -> None:
    try:
        if IS_MAC:
            cmd = [
                "/usr/bin/osascript",
                "-e",
                MAC_APPLESCRIPT_NOTIFY,
                "--",
                title,
                subtitle,
                message,
            ]
            run_process(cmd, blocking=blocking)
            log_event(cfg, f"banner platform=darwin title={title} subtitle={subtitle} msg={message[:40]}")
            return

        if IS_WIN:
            ps = shutil.which("powershell.exe") or shutil.which("powershell") or shutil.which("pwsh")
            if not ps:
                log_event(cfg, "banner_skip platform=win32 reason=no_powershell")
                return
            encoded = base64.b64encode(WIN_POWERSHELL_NOTIFY.encode("utf-16le")).decode("ascii")
            env = os.environ.copy()
            env["AGY_BANNER_TITLE"] = title
            env["AGY_BANNER_SUBTITLE"] = subtitle
            env["AGY_BANNER_MESSAGE"] = message
            cmd = [ps, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-EncodedCommand", encoded]
            run_process(cmd, blocking=blocking, env=env)
            log_event(cfg, f"banner platform=win32 title={title} subtitle={subtitle} msg={message[:40]}")
            return

        if IS_LINUX:
            notify_send = shutil.which("notify-send")
            if not notify_send:
                log_event(cfg, "banner_skip platform=linux reason=no_notify_send")
                return
            urgency = "critical" if kind == "error" else "normal"
            heading = f"{title} · {subtitle}" if subtitle else title
            cmd = [notify_send, "-a", title, "-u", urgency, heading, message]
            run_process(cmd, blocking=blocking)
            log_event(cfg, f"banner platform=linux title={title} subtitle={subtitle} msg={message[:40]}")
            return

        log_event(cfg, f"banner_skip platform={sys.platform} reason=unsupported")
    except Exception as exc:
        log_event(cfg, f"banner_error platform={sys.platform} exc={exc}")


def play_sound(cfg: Config, kind: str, *, blocking: bool = False) -> bool:
    sound_path = cfg.sounds.get(kind, "")
    try:
        if IS_MAC:
            if not sound_path or not os.path.exists(sound_path):
                log_event(cfg, f"sound_skip platform=darwin kind={kind} path={sound_path}")
                return False
            vol_str = f"{cfg.volume:g}"
            cmd = ["/usr/bin/afplay", "-v", vol_str, sound_path]
            run_process(cmd, blocking=blocking)
            log_event(cfg, f"play platform=darwin kind={kind} vol={vol_str} sound={os.path.basename(sound_path)}")
            return True

        if IS_WIN:
            # Windows MB_ICON constants: 0x30 exclamation, 0x00 ok/default, 0x10 critical hand
            beep_map = {"decision": "48", "stop": "0", "error": "16"}
            flag = beep_map.get(kind, "0")
            valid_path = sound_path if (sound_path and os.path.isfile(sound_path)) else ""
            if blocking:
                import winsound  # type: ignore

                try:
                    if valid_path:
                        winsound.PlaySound(valid_path, winsound.SND_FILENAME)
                    else:
                        winsound.MessageBeep(int(flag))
                except Exception:
                    winsound.MessageBeep(int(flag))
            else:
                cmd = [sys.executable, "-c", WIN_PLAY_SOUND_PY, valid_path, flag]
                run_process(cmd, blocking=False)
            label = os.path.basename(valid_path) if valid_path else f"MessageBeep({flag})"
            log_event(cfg, f"play platform=win32 kind={kind} sound={label}")
            return True

        if IS_LINUX:
            if sound_path and os.path.isfile(sound_path):
                paplay = shutil.which("paplay")
                if paplay:
                    # PulseAudio normal volume is 65536; cap boost to 1.5x to prevent distortion
                    pa_vol = str(max(1, min(98304, int(65536 * min(cfg.volume, 1.5)))))
                    run_process([paplay, f"--volume={pa_vol}", sound_path], blocking=blocking)
                    log_event(cfg, f"play platform=linux player=paplay kind={kind} sound={os.path.basename(sound_path)}")
                    return True

                pw_play = shutil.which("pw-play")
                if pw_play:
                    pw_vol = f"{min(cfg.volume, 1.5):.2f}"
                    run_process([pw_play, f"--volume={pw_vol}", sound_path], blocking=blocking)
                    log_event(cfg, f"play platform=linux player=pw-play kind={kind} sound={os.path.basename(sound_path)}")
                    return True

                if sound_path.lower().endswith(".wav"):
                    aplay = shutil.which("aplay")
                    if aplay:
                        run_process([aplay, "-q", sound_path], blocking=blocking)
                        log_event(cfg, f"play platform=linux player=aplay kind={kind} sound={os.path.basename(sound_path)}")
                        return True

                ffplay = shutil.which("ffplay")
                if ffplay:
                    run_process(
                        [ffplay, "-nodisp", "-autoexit", "-loglevel", "quiet", sound_path],
                        blocking=blocking,
                    )
                    log_event(cfg, f"play platform=linux player=ffplay kind={kind} sound={os.path.basename(sound_path)}")
                    return True

            canberra = shutil.which("canberra-gtk-play")
            if canberra:
                event_map = {"decision": "bell", "stop": "complete", "error": "dialog-error"}
                ev = event_map.get(kind, "bell")
                run_process([canberra, "-i", ev], blocking=blocking)
                log_event(cfg, f"play platform=linux player=canberra kind={kind} event={ev}")
                return True

            log_event(cfg, f"sound_skip platform=linux kind={kind} reason=no_player_or_file")
            return False

        log_event(cfg, f"sound_skip platform={sys.platform} kind={kind} reason=unsupported")
        return False
    except Exception as exc:
        log_event(cfg, f"sound_error platform={sys.platform} kind={kind} exc={exc}")
        return False


def notify(
    cfg: Config,
    kind: str,
    *,
    subtitle: str | None = None,
    message: str | None = None,
    blocking: bool = False,
) -> bool:
    if not blocking and should_debounce(cfg, kind):
        log_event(cfg, f"skip kind={kind} reason=debounced")
        return False

    title, default_subtitle, default_msg = DEFAULT_NOTIFICATIONS.get(
        kind, ("Antigravity", "通知", "请查看 Antigravity")
    )
    show_banner(
        cfg,
        kind,
        title,
        subtitle or default_subtitle,
        message or default_msg,
        blocking=blocking,
    )
    return play_sound(cfg, kind, blocking=blocking)


def read_stdin_json(cfg: Config) -> dict:
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return {}
        raw = sys.stdin.read().strip()
        if not raw:
            return {}
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        log_event(cfg, f"stdin_parse_error exc={exc}")
        return {}


def handle_decision(cfg: Config, payload: dict) -> None:
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        if not payload:
            notify(cfg, "decision")
        return

    name = str(tool_call.get("name") or "").strip().lower()
    args = tool_call.get("args")
    if not isinstance(args, dict):
        args = {}

    trigger_reason = None
    custom_msg = None

    if name in {"ask_question", "ask_user_question"}:
        trigger_reason = f"tool={name}"
        questions = args.get("questions")
        if isinstance(questions, list) and questions:
            first_q = questions[0]
            q_text = first_q.get("question") if isinstance(first_q, dict) else str(first_q)
            preview = clean_preview(str(q_text or ""), 68)
            suffix = f"（共{len(questions)}题）" if len(questions) > 1 else ""
            custom_msg = f"提问：{preview}{suffix}" if preview else "模型向你提出了问题，等你选择后继续"
        else:
            custom_msg = "模型向你提出了问题，等你选择后继续"
    elif name == "ask_custom_permission":
        trigger_reason = f"tool={name}"
        grant = clean_preview(str(args.get("Grant") or ""), 68)
        custom_msg = f"权限申请：{grant}" if grant else "有自定义权限请求等待你确认"
    elif cfg.include_bypass_sandbox and name == "run_command" and args.get("BypassSandbox") is True:
        trigger_reason = "run_command:BypassSandbox"
        summary = clean_preview(str(args.get("toolSummary") or args.get("CommandLine") or ""), 68)
        custom_msg = f"命令审批：{summary}" if summary else "有沙箱外命令申请权限，等你点允许或拒绝"
    elif name in {"write_file", "edit_file"}:
        meta = args.get("ArtifactMetadata")
        if isinstance(meta, dict) and meta.get("RequestFeedback") is True:
            trigger_reason = f"{name}:RequestFeedback"
            summary = clean_preview(
                str(meta.get("Summary") or os.path.basename(str(args.get("Path") or ""))), 68
            )
            custom_msg = f"计划确认：{summary}" if summary else "有计划或文档等待你审阅并点击确认"

    if trigger_reason:
        log_event(cfg, f"decision match {trigger_reason}")
        notify(cfg, "decision", message=custom_msg)
    else:
        log_event(cfg, f"decision ignore tool={name}")


def handle_stop(cfg: Config, payload: dict) -> None:
    reason = str(payload.get("terminationReason") or "").strip().upper()
    err = str(payload.get("error") or "").strip()
    transcript_path = str(payload.get("transcriptPath") or "").strip()
    last_user_input = clean_preview(str(payload.get("lastUserInput") or ""), 68)

    if reason == "USER_CANCELED":
        log_event(cfg, "stop ignore reason=USER_CANCELED")
        return

    reply_preview = extract_last_reply(cfg, transcript_path)

    if reason in ERROR_REASONS or err:
        log_event(cfg, f"stop match error reason={reason or 'NONE'}")
        err_preview = clean_preview(err, 72) or reply_preview or f"原因：{reason}"
        notify(cfg, "error", message=err_preview)
        return

    if payload.get("fullyIdle") is False:
        log_event(cfg, f"stop ignore fullyIdle=false reason={reason or 'NONE'}")
        return

    log_event(cfg, f"stop match complete reason={reason or 'MANUAL'}")
    msg = reply_preview or (f"已完成：{last_user_input}" if last_user_input else None)
    notify(cfg, "stop", message=msg)


def parse_args(argv: list[str]) -> tuple[str, Config]:
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("mode", nargs="?", default="stop", choices=("decision", "stop", "test"))
    parser.add_argument("--volume", type=float, default=None)
    parser.add_argument("--debounce", type=float, default=None)
    parser.add_argument("--decision-sound", default=None)
    parser.add_argument("--stop-sound", default=None)
    parser.add_argument("--error-sound", default=None)
    parser.add_argument("--include-bypass-sandbox", action="store_true")
    parser.add_argument("--log-file", default=None)
    parser.add_argument("--state-file", default=None)

    ns = parser.parse_args(argv)

    try:
        default_vol = float(os.environ.get("AGY_NOTIFY_VOLUME", "3.0"))
    except ValueError:
        default_vol = 3.0
    try:
        default_debounce = float(os.environ.get("AGY_NOTIFY_DEBOUNCE", "1.5"))
    except ValueError:
        default_debounce = 1.5

    tmp_dir = default_temp_dir()
    log_path = Path(ns.log_file or os.environ.get("AGY_NOTIFY_LOG") or (tmp_dir / "agy_notify_hook.log"))
    state_path = Path(
        ns.state_file or os.environ.get("AGY_NOTIFY_STATE") or (tmp_dir / "agy_notify_hook_state.json")
    )

    sounds = {
        "decision": ns.decision_sound
        or os.environ.get("AGY_NOTIFY_DECISION_SOUND")
        or resolve_default_sound("decision"),
        "stop": ns.stop_sound
        or os.environ.get("AGY_NOTIFY_STOP_SOUND")
        or resolve_default_sound("stop"),
        "error": ns.error_sound
        or os.environ.get("AGY_NOTIFY_ERROR_SOUND")
        or resolve_default_sound("error"),
    }

    cfg = Config(
        volume=max(0.1, ns.volume if ns.volume is not None else default_vol),
        debounce=max(0.0, ns.debounce if ns.debounce is not None else default_debounce),
        sounds=sounds,
        include_bypass_sandbox=ns.include_bypass_sandbox
        or env_bool("AGY_NOTIFY_INCLUDE_BYPASS_SANDBOX", False),
        log_file=log_path,
        state_file=state_path,
    )
    return ns.mode, cfg


def main() -> int:
    mode, cfg = parse_args(sys.argv[1:])

    if mode == "test":
        samples = [
            ("decision", "提问：确认采用这套跨平台提示音与弹窗方案吗？"),
            ("stop", "任务已完成，所有检查均已通过。"),
            ("error", "工具执行超时或达到上限，请回来查看"),
        ]
        for kind, sample_msg in samples:
            notify(cfg, kind, message=sample_msg, blocking=True)
            time.sleep(0.6)
        return 0

    payload = read_stdin_json(cfg)

    if mode == "decision":
        handle_decision(cfg, payload)
    elif mode == "stop":
        handle_stop(cfg, payload)
    else:
        log_event(cfg, f"unknown mode={mode}")

    # Always emit valid empty protojson so Antigravity hooks never fail-open with errors.
    sys.stdout.write("{}\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
