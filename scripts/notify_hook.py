#!/usr/bin/env python3
"""Cross-platform Antigravity lifecycle hook for notification sounds + banner previews.

Supports macOS (afplay + osascript), Windows (winsound + PowerShell Toast/Balloon),
and Linux (paplay/pw-play/canberra-gtk-play/aplay + notify-send) with zero third-party
dependencies.

Modes (argv[1]):
  - decision  : PreToolUse hook.
                * Immediate alert for guaranteed user prompts (ask_question,
                  ask_user_question, ask_custom_permission, write_file/edit_file
                  with ArtifactMetadata.RequestFeedback == true).
                * Smart pending-approval watch (default 2.0s delay) for tools
                  that may show a permission dialog (run_command, write_file,
                  edit_file, call_mcp_tool, mcp_*): writes a pending marker and
                  spawns a detached watcher. If PostToolUse or Stop clears the
                  marker before the delay expires (normal auto-approved fast
                  execution), it stays completely silent; if still blocked after
                  the delay, it plays the decision sound + banner preview.
  - post_tool : PostToolUse hook; clears the pending marker for that toolCall.id
                so fast auto-approved commands never trigger false alarms.
  - stop      : Stop hook; clears all pending markers for the conversation, then
                plays completion sound + reply preview on normal finish (when
                fullyIdle != false), error sound on errors/limits, and stays
                silent on USER_CANCELED.
  - watch     : Internal detached timer mode spawned by `decision`.
  - test      : Play all three sounds + banners sequentially to verify volume
                and desktop notifications.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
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
ORPHAN_MARKER_AGE_SECONDS = 600.0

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


def short_hash(value: str) -> str:
    return hashlib.sha1(value.encode("utf-8", errors="ignore")).hexdigest()[:16]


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
    pending_delay: float
    sounds: dict[str, str]
    include_bypass_sandbox: bool
    log_file: Path
    state_file: Path
    pending_dir: Path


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
            helper_app = Path(__file__).resolve().parent / "AntigravityNotify.app"
            custom_app = os.environ.get("AGY_NOTIFY_MAC_APP", "").strip()
            if custom_app:
                helper_app = Path(custom_app).expanduser()

            if helper_app.is_dir():
                payload_path = default_temp_dir() / "agy_notify_mac_payload.txt"
                safe_parts = [
                    p.replace("\x1f", " ").replace("\r", " ").replace("\n", " ")
                    for p in (title, subtitle, message)
                ]
                tmp_payload = payload_path.with_name(f"{payload_path.name}.{os.getpid()}.tmp")
                tmp_payload.write_text("\x1f".join(safe_parts), encoding="utf-8")
                os.replace(tmp_payload, payload_path)
                cmd = ["/usr/bin/open", "-g", "-a", str(helper_app)]
                run_process(cmd, blocking=blocking)
                log_event(
                    cfg,
                    f"banner platform=darwin via=helper_app title={title} subtitle={subtitle} msg={message[:40]}",
                )
                return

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
            log_event(cfg, f"banner platform=darwin via=osascript title={title} subtitle={subtitle} msg={message[:40]}")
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


def marker_path_for(cfg: Config, payload: dict) -> Path:
    conv = str(payload.get("conversationId") or "default")
    tool_call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    call_id = str(tool_call.get("id") or "").strip()
    if not call_id:
        step_idx = payload.get("stepIdx", "")
        name = str(tool_call.get("name") or "")
        call_id = f"step_{step_idx}_{name}"
    return cfg.pending_dir / f"{short_hash(conv)}_{short_hash(call_id)}.json"


def clear_conversation_markers(cfg: Config, conversation_id: str) -> None:
    try:
        if not cfg.pending_dir.is_dir():
            return
        prefix = f"{short_hash(conversation_id or 'default')}_"
        now = time.time()
        for entry in cfg.pending_dir.iterdir():
            if not entry.is_file():
                continue
            if entry.name.startswith(prefix):
                try:
                    entry.unlink()
                except OSError:
                    pass
            else:
                try:
                    if now - entry.stat().st_mtime > ORPHAN_MARKER_AGE_SECONDS:
                        entry.unlink()
                except OSError:
                    pass
    except Exception:
        pass


def spawn_pending_watcher(cfg: Config, payload: dict, message: str, tool_name: str) -> None:
    try:
        cfg.pending_dir.mkdir(parents=True, exist_ok=True)
        marker = marker_path_for(cfg, payload)
        token = f"{time.time():.6f}_{os.getpid()}"
        marker.write_text(
            json.dumps(
                {
                    "token": token,
                    "tool": tool_name,
                    "message": message,
                    "createdAt": time.time(),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        cmd = [
            sys.executable,
            str(Path(__file__).resolve()),
            "watch",
            "--marker",
            str(marker),
            "--token",
            token,
            "--pending-delay",
            f"{cfg.pending_delay:g}",
            "--volume",
            f"{cfg.volume:g}",
            "--debounce",
            f"{cfg.debounce:g}",
            "--log-file",
            str(cfg.log_file),
            "--state-file",
            str(cfg.state_file),
            "--pending-dir",
            str(cfg.pending_dir),
            "--message",
            message,
        ]
        if cfg.sounds.get("decision"):
            cmd.extend(["--decision-sound", cfg.sounds["decision"]])
        run_process(cmd, blocking=False)
        log_event(cfg, f"watch armed tool={tool_name} delay={cfg.pending_delay:g}s msg={message[:40]}")
    except Exception as exc:
        log_event(cfg, f"watch_arm_error tool={tool_name} exc={exc}")


def handle_watch(cfg: Config, marker_path: str, expected_token: str, message: str) -> None:
    if cfg.pending_delay > 0:
        time.sleep(cfg.pending_delay)
    marker = Path(marker_path)
    if not marker.is_file():
        log_event(cfg, f"watch canceled marker={marker.name}")
        return
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        if expected_token and data.get("token") != expected_token:
            log_event(cfg, f"watch token_mismatch marker={marker.name}")
            return
    except Exception:
        return
    try:
        marker.unlink()
    except OSError:
        pass
    log_event(cfg, f"watch fired marker={marker.name} msg={message[:40]}")
    notify(cfg, "decision", message=message)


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


def build_pending_preview(name: str, args: dict) -> str:
    if name == "run_command":
        summary = clean_preview(str(args.get("toolSummary") or args.get("CommandLine") or ""), 68)
        return f"命令审批：{summary}" if summary else "有命令等待你的审批，请回来确认"
    if name in {"write_file", "edit_file"}:
        target = clean_preview(os.path.basename(str(args.get("Path") or "")), 68)
        return f"文件权限确认：{target}" if target else "有文件写入等待你的确认"
    if name == "call_mcp_tool":
        server = str(args.get("ServerName") or "").strip()
        tool = str(args.get("ToolName") or "").strip()
        label = clean_preview(f"{server}/{tool}".strip("/"), 68)
        return f"工具审批：{label}" if label else "有外部工具调用等待你确认"
    label = clean_preview(name, 68)
    return f"操作审批：{label}" if label else "有操作正在等待你的确认"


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

    # 1. Immediate alerts for 100%-guaranteed user prompts
    if name in {"ask_question", "ask_user_question"}:
        questions = args.get("questions")
        if isinstance(questions, list) and questions:
            first_q = questions[0]
            q_text = first_q.get("question") if isinstance(first_q, dict) else str(first_q)
            preview = clean_preview(str(q_text or ""), 68)
            suffix = f"（共{len(questions)}题）" if len(questions) > 1 else ""
            custom_msg = f"提问：{preview}{suffix}" if preview else "模型向你提出了问题，等你选择后继续"
        else:
            custom_msg = "模型向你提出了问题，等你选择后继续"
        log_event(cfg, f"decision match tool={name}")
        notify(cfg, "decision", message=custom_msg)
        return

    if name == "ask_custom_permission":
        grant = clean_preview(str(args.get("Grant") or ""), 68)
        custom_msg = f"权限申请：{grant}" if grant else "有自定义权限请求等待你确认"
        log_event(cfg, f"decision match tool={name}")
        notify(cfg, "decision", message=custom_msg)
        return

    if name in {"write_file", "edit_file"}:
        meta = args.get("ArtifactMetadata")
        if isinstance(meta, dict) and meta.get("RequestFeedback") is True:
            summary = clean_preview(
                str(meta.get("Summary") or os.path.basename(str(args.get("Path") or ""))), 68
            )
            custom_msg = f"计划确认：{summary}" if summary else "有计划或文档等待你审阅并点击确认"
            log_event(cfg, f"decision match {name}:RequestFeedback")
            notify(cfg, "decision", message=custom_msg)
            return

    if cfg.include_bypass_sandbox and name == "run_command" and args.get("BypassSandbox") is True:
        summary = clean_preview(str(args.get("toolSummary") or args.get("CommandLine") or ""), 68)
        custom_msg = f"命令审批：{summary}" if summary else "有沙箱外命令申请权限，等你点允许或拒绝"
        log_event(cfg, "decision match run_command:BypassSandbox")
        notify(cfg, "decision", message=custom_msg)
        return

    # 2. Smart pending-approval watch for tools that may trigger permission dialogs
    is_watchable = name in {"run_command", "write_file", "edit_file", "call_mcp_tool"} or name.startswith("mcp_")
    if is_watchable and cfg.pending_delay > 0:
        preview = build_pending_preview(name, args)
        spawn_pending_watcher(cfg, payload, preview, name)
        return

    log_event(cfg, f"decision ignore tool={name}")


def handle_post_tool(cfg: Config, payload: dict) -> None:
    marker = marker_path_for(cfg, payload)
    if marker.is_file():
        try:
            marker.unlink()
            tool_call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
            name = str(tool_call.get("name") or "")
            log_event(cfg, f"post_tool cleared tool={name} marker={marker.name}")
        except OSError:
            pass


def handle_stop(cfg: Config, payload: dict) -> None:
    clear_conversation_markers(cfg, str(payload.get("conversationId") or "default"))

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


def parse_args(argv: list[str]) -> tuple[argparse.Namespace, Config]:
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument(
        "mode",
        nargs="?",
        default="stop",
        choices=("decision", "post_tool", "stop", "watch", "test"),
    )
    parser.add_argument("--volume", type=float, default=None)
    parser.add_argument("--debounce", type=float, default=None)
    parser.add_argument("--pending-delay", type=float, default=None)
    parser.add_argument("--decision-sound", default=None)
    parser.add_argument("--stop-sound", default=None)
    parser.add_argument("--error-sound", default=None)
    parser.add_argument("--include-bypass-sandbox", action="store_true")
    parser.add_argument("--log-file", default=None)
    parser.add_argument("--state-file", default=None)
    parser.add_argument("--pending-dir", default=None)
    # Internal watch flags
    parser.add_argument("--marker", default="")
    parser.add_argument("--token", default="")
    parser.add_argument("--message", default="")

    ns = parser.parse_args(argv)

    try:
        default_vol = float(os.environ.get("AGY_NOTIFY_VOLUME", "3.0"))
    except ValueError:
        default_vol = 3.0
    try:
        default_debounce = float(os.environ.get("AGY_NOTIFY_DEBOUNCE", "1.5"))
    except ValueError:
        default_debounce = 1.5
    try:
        default_pending_delay = float(os.environ.get("AGY_NOTIFY_PENDING_DELAY", "2.0"))
    except ValueError:
        default_pending_delay = 2.0

    tmp_dir = default_temp_dir()
    log_path = Path(ns.log_file or os.environ.get("AGY_NOTIFY_LOG") or (tmp_dir / "agy_notify_hook.log"))
    state_path = Path(
        ns.state_file or os.environ.get("AGY_NOTIFY_STATE") or (tmp_dir / "agy_notify_hook_state.json")
    )
    pending_dir = Path(
        ns.pending_dir or os.environ.get("AGY_NOTIFY_PENDING_DIR") or (tmp_dir / "agy_notify_pending")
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
        pending_delay=max(0.0, ns.pending_delay if ns.pending_delay is not None else default_pending_delay),
        sounds=sounds,
        include_bypass_sandbox=ns.include_bypass_sandbox
        or env_bool("AGY_NOTIFY_INCLUDE_BYPASS_SANDBOX", False),
        log_file=log_path,
        state_file=state_path,
        pending_dir=pending_dir,
    )
    return ns, cfg


def main() -> int:
    ns, cfg = parse_args(sys.argv[1:])
    mode = ns.mode

    if mode == "watch":
        handle_watch(cfg, ns.marker, ns.token, ns.message)
        return 0

    if mode == "test":
        samples = [
            ("decision", "命令审批：允许执行脚本并等待你确认"),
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
    elif mode == "post_tool":
        handle_post_tool(cfg, payload)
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
