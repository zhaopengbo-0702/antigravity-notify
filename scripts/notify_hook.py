#!/usr/bin/env python3
"""Cross-platform Antigravity lifecycle hook for notification sounds + banner previews.

Supports macOS (afplay + AntigravityNotify.app / osascript), Windows (winsound +
PowerShell Toast/Balloon), and Linux (paplay/pw-play/canberra-gtk-play/aplay +
notify-send) with zero third-party dependencies.

Adaptive Heuristic Pending-Approval Watch (default `--pending-delay auto`):
  - Guaranteed prompts (`ask_question`, `ask_user_question`, `ask_custom_permission`,
    `write_file`/`edit_file` with `ArtifactMetadata.RequestFeedback == true`) alert
    immediately (0s).
  - Tools that may show a permission box (`run_command`, `write_file`, `edit_file`,
    `call_mcp_tool`, `mcp_*`) compute a per-signature delay combining:
      1. Static risk heuristic (BypassSandbox, unseen risky CLIs, complex shell
         constructs vs. fast read-only commands and file writes).
      2. Online per-signature execution-time learning (P85 of recent auto-completed
         runs stored in `agy_notify_stats.json`, plus automatic false-positive
         self-adjustment when a command completes within `WaitMsBeforeAsync` right
         after a watch fired).
      3. `WaitMsBeforeAsync` upper bound (auto-approved `run_command` calls are
         backgrounded by Antigravity at `WaitMsBeforeAsync`, firing `PostToolUse`,
         whereas calls blocked on a permission dialog wait indefinitely).
      4. Human-wait contamination guard (long waits exceeding the execution cap are
         not recorded into normal execution-time samples).
"""

from __future__ import annotations

import argparse
import array
import base64
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import wave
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
MAX_TRACKED_SIGNATURES = 200
MAX_SAMPLES_PER_SIG = 12
MAX_TRACKED_CONVS = 100
CONV_TTL_SECONDS = 7 * 24 * 3600.0
PRIOR_WEIGHT = 2.0  # Empirical Bayes pseudo-sample weight for cold-start priors

# Per-conversation 3-state HMM mode inference constants (Turbo / Auto / Review)
HMM_STATES = ("turbo", "auto", "review")
HMM_INIT_PRIOR = {"turbo": 0.45, "auto": 0.40, "review": 0.15}
HMM_DRIFT = 0.05  # Per-step state-switch transition drift allowing mid-chat mode changes
HMM_TURBO_THRESHOLD = 0.78
HMM_REVIEW_THRESHOLD = 0.55
HMM_LIKELIHOODS: dict[str, dict[str, float]] = {
    # Risky or BypassSandbox command auto-completed inside wait_cap (strong Turbo signal)
    "auto_bypass": {"turbo": 0.96, "auto": 0.18, "review": 0.04},
    "auto_risky": {"turbo": 0.95, "auto": 0.38, "review": 0.08},
    # Ordinary sandboxed command auto-completed inside wait_cap
    "auto_cmd": {"turbo": 0.95, "auto": 0.65, "review": 0.25},
    # Ordinary file edit/write auto-completed quickly
    "auto_file": {"turbo": 0.95, "auto": 0.85, "review": 0.50},
    # MCP tool auto-completed inside wait_cap
    "auto_mcp": {"turbo": 0.94, "auto": 0.65, "review": 0.25},
    # Real human approval pause observed (elapsed > wait_cap + 1.0s)
    "human_wait": {"turbo": 0.02, "auto": 0.45, "review": 0.85},
}

# Anonymized empirical cold-start baselines (prior_p85_sec, initial_delay_sec)
# measured from real Antigravity tool executions on macOS (zero personal data).
# Format: signature -> (prior_p85, cold_start_delay)
DEFAULT_EMPIRICAL_PRIORS: dict[str, tuple[float, float]] = {
    # File operations: observed 0.1s–1.0s (2.5s absorbs parallel cloud review jitter)
    "tool:write_file": (0.6, 2.5),
    "tool:edit_file": (0.6, 2.5),
    # Fast local shell / git operations: observed 0.3s–1.2s
    "cmd:rm": (0.8, 3.0),
    "cmd:cp": (0.8, 3.0),
    "cmd:mv": (0.8, 3.0),
    "cmd:chmod": (0.8, 3.0),
    "cmd:git:commit": (1.0, 3.0),
    "cmd:git:add": (0.8, 3.0),
    "cmd:git:init": (0.8, 3.0),
    # Sandboxed Python / Node workloads: observed 0.5s–4.0s
    "cmd:python3:inline": (1.2, 3.5),
    "cmd:python3:script": (2.5, 4.5),
    "cmd:node:script": (2.0, 4.0),
    # High-risk unsandboxed scripts: keep fast alerts when permission prompt appears
    "unsandboxed:cmd:python3:script": (1.0, 2.5),
    "unsandboxed:cmd:python3:inline": (1.0, 2.5),
    # Network CLIs: observed 4.0s–8.9s on macOS Antigravity
    "cmd:gh:api": (4.5, 6.0),
    "cmd:gh:repo": (4.5, 6.0),
    "cmd:gh:pr": (4.0, 5.5),
    "cmd:gh:issue": (3.5, 5.0),
    "cmd:gh:auth": (3.0, 4.5),
    "cmd:git:push": (4.0, 5.5),
    "cmd:git:pull": (4.0, 5.5),
    "cmd:git:fetch": (3.5, 5.0),
    "cmd:git:clone": (4.5, 6.0),
    "cmd:curl": (3.5, 5.5),
    "cmd:wget": (3.5, 5.5),
    # Package managers & build/test runners
    "cmd:npm:install": (4.5, 6.0),
    "cmd:npm:run": (3.5, 5.0),
    "cmd:pip:install": (4.5, 6.0),
    "cmd:pip3:install": (4.5, 6.0),
    "cmd:uv:run": (3.5, 5.0),
    "cmd:brew:install": (4.5, 6.0),
    "cmd:pytest": (4.0, 5.5),
}

ERROR_REASONS = {
    "ERROR",
    "MAX_INVOCATIONS",
    "MAX_FORCED_INVOCATIONS",
    "MAX_TOKEN_BUDGET_EXCEEDED",
}

SILENT_SOUND_TOKENS = {"none", "off", "silent", "native"}
SMART_NATIVE_TOKENS = {"smart-native", "smart_native", "auto-native", "auto_native"}
DEFAULT_MAC_TARGET_BUNDLE_ID = "com.google.antigravity"

MULTI_SUBCOMMAND_BINS = {
    "git",
    "gh",
    "npm",
    "pnpm",
    "yarn",
    "bun",
    "uv",
    "pip",
    "pip3",
    "brew",
    "docker",
    "kubectl",
    "cargo",
    "go",
    "gcloud",
    "aws",
    "az",
}

RISKY_BINS = {
    "gh",
    "curl",
    "wget",
    "ssh",
    "scp",
    "rsync",
    "brew",
    "npm",
    "pnpm",
    "yarn",
    "pip",
    "pip3",
    "uv",
    "docker",
    "kubectl",
    "sudo",
    "open",
    "osascript",
    "osacompile",
    "codesign",
    "kill",
    "pkill",
    "killall",
    "chmod",
    "chown",
    "launchctl",
}

READONLY_SAFE_BINS = {
    "ls",
    "cat",
    "head",
    "tail",
    "grep",
    "rg",
    "find",
    "wc",
    "pwd",
    "echo",
    "printf",
    "which",
    "command",
    "stat",
    "file",
    "du",
    "df",
    "sw_vers",
    "uname",
    "date",
    "env",
    "printenv",
    "true",
    "false",
    "test",
}

READONLY_GIT_SUBS = {"status", "diff", "log", "show", "branch", "rev-parse", "ls-files"}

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
    pending_delay: float | None  # None = adaptive heuristic ("auto"); 0 = disabled; >0 = fixed seconds
    sounds: dict[str, str]
    include_bypass_sandbox: bool
    log_file: Path
    state_file: Path
    pending_dir: Path
    stats_file: Path
    conv_modes_file: Path
    boost_cache_dir: Path
    target_bundle_id: str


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
        tmp = cfg.state_file.with_name(f"{cfg.state_file.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(state), encoding="utf-8")
        os.replace(tmp, cfg.state_file)
    except Exception:
        pass
    return False


# ---------------------------------------------------------------------------
# Adaptive Heuristic Engine
# ---------------------------------------------------------------------------


def load_stats(cfg: Config) -> dict[str, dict]:
    try:
        if cfg.stats_file.is_file():
            data = json.loads(cfg.stats_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def save_stats(cfg: Config, stats: dict[str, dict]) -> None:
    try:
        if len(stats) > MAX_TRACKED_SIGNATURES:
            ordered = sorted(
                stats.items(),
                key=lambda kv: float(kv[1].get("updatedAt", 0.0)),
                reverse=True,
            )[:MAX_TRACKED_SIGNATURES]
            stats = dict(ordered)
        cfg.stats_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = cfg.stats_file.with_name(f"{cfg.stats_file.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(stats, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, cfg.stats_file)
    except Exception:
        pass


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    idx = (len(s) - 1) * p
    lo = int(math.floor(idx))
    hi = min(len(s) - 1, int(math.ceil(idx)))
    frac = idx - lo
    return s[lo] + (s[hi] - s[lo]) * frac


def parse_command_tokens(command_line: str) -> list[str]:
    """Extract tokens of the primary executable from a shell command line."""
    # Split on top-level command separators to inspect the first meaningful command
    # while skipping leading `cd <dir> &&` or simple `VAR=val` assignments.
    segments = re.split(r"\s*(?:&&|\|\||;|\n)\s*", command_line.strip())
    for seg in segments:
        seg = seg.strip()
        if not seg:
            continue
        try:
            tokens = shlex.split(seg)
        except ValueError:
            tokens = seg.split()
        # Strip leading VAR=val assignments
        while tokens and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]):
            tokens.pop(0)
        if not tokens:
            continue
        first_base = os.path.basename(tokens[0]).lower()
        # Skip pure directory changes / temp cleanup prefixes if another segment follows
        if first_base in {"cd", "export", "unset", "mkdir", "rm"} and len(segments) > 1:
            continue
        return tokens
    # Fallback to first non-empty segment
    for seg in segments:
        seg = seg.strip()
        if seg:
            try:
                return shlex.split(seg)
            except ValueError:
                return seg.split()
    return []


def extract_tool_signature(name: str, args: dict) -> tuple[str, dict[str, bool]]:
    """Build a stable signature and static risk features for a tool call."""
    features = {
        "bypass_sandbox": False,
        "risky_bin": False,
        "readonly_safe": False,
        "complex_shell": False,
        "external_script": False,
    }

    if name == "run_command":
        cmd_line = str(args.get("CommandLine") or "").strip()
        bypass = args.get("BypassSandbox") is True
        features["bypass_sandbox"] = bypass
        features["complex_shell"] = bool(re.search(r"\$\(|`|<\(", cmd_line))

        tokens = parse_command_tokens(cmd_line)
        if not tokens:
            sig = "cmd:unknown"
        else:
            raw_bin = os.path.basename(tokens[0]).lower()
            if raw_bin in {"python", "python3", "python3.9", "python3.10", "python3.11", "python3.12", "python3.13"}:
                raw_bin = "python3"
            sub = ""
            if len(tokens) > 1:
                second = tokens[1]
                if raw_bin in MULTI_SUBCOMMAND_BINS and not second.startswith("-"):
                    sub = second.lower()
                elif raw_bin == "python3":
                    if second == "-c":
                        sub = "inline"
                    elif second == "-m" and len(tokens) > 2:
                        sub = f"mod:{tokens[2].lower()}"
                    elif not second.startswith("-"):
                        sub = "script"
                        features["external_script"] = True
                elif raw_bin in {"bash", "sh", "zsh", "node"}:
                    if not second.startswith("-"):
                        sub = "script"
                        features["external_script"] = True

            if raw_bin in RISKY_BINS:
                features["risky_bin"] = True
            if raw_bin in READONLY_SAFE_BINS or (raw_bin == "git" and sub in READONLY_GIT_SUBS):
                features["readonly_safe"] = True
            if raw_bin == "rm" and any(t in {"-rf", "-fr", "-r"} for t in tokens[1:4]):
                features["risky_bin"] = True

            sig = f"cmd:{raw_bin}:{sub}" if sub else f"cmd:{raw_bin}"

        if bypass:
            sig = f"unsandboxed:{sig}"
        return sig, features

    if name in {"write_file", "edit_file"}:
        return f"tool:{name}", features

    if name == "call_mcp_tool":
        server = str(args.get("ServerName") or "mcp").strip().lower()
        tool = str(args.get("ToolName") or "call").strip().lower()
        return f"mcp:{server}:{tool}", features

    return f"tool:{name}", features


def compute_wait_cap(name: str, args: dict) -> float:
    """Upper bound on normal auto-approved execution before PostToolUse fires."""
    if name == "run_command":
        raw_wait = args.get("WaitMsBeforeAsync")
        try:
            wait_ms = float(raw_wait)
            if wait_ms > 0:
                # Antigravity backgrounds running commands after WaitMsBeforeAsync
                return max(3.0, min(wait_ms / 1000.0 + 1.5, 11.5))
        except (TypeError, ValueError):
            pass
        return 9.0
    if name in {"write_file", "edit_file"}:
        return 3.5
    return 8.5


def lookup_empirical_prior(sig: str, name: str) -> tuple[float, float] | None:
    """Return (prior_p85, cold_start_delay) for a signature if an empirical baseline exists."""
    if sig in DEFAULT_EMPIRICAL_PRIORS:
        return DEFAULT_EMPIRICAL_PRIORS[sig]
    if sig.startswith("cmd:python3:mod:"):
        return (1.5, 3.5)
    if name == "call_mcp_tool" or name.startswith("mcp_"):
        return (2.0, 4.0)
    return None


def compute_adaptive_delay(
    cfg: Config,
    name: str,
    args: dict,
) -> tuple[float, str, str, float]:
    """Return (delay_seconds, signature, reason_note, wait_cap)."""
    sig, feat = extract_tool_signature(name, args)
    wait_cap = compute_wait_cap(name, args)

    # Fixed numeric delay explicitly requested by user
    if cfg.pending_delay is not None:
        return cfg.pending_delay, sig, f"fixed({cfg.pending_delay:g}s)", wait_cap

    stats = load_stats(cfg)
    entry = stats.get(sig) if isinstance(stats.get(sig), dict) else {}
    samples = [float(x) for x in entry.get("samples", []) if isinstance(x, (int, float)) and x >= 0]
    auto_count = int(entry.get("autoCount", 0))
    fp_bump = float(entry.get("fpBump", 0.0))
    prior = lookup_empirical_prior(sig, name)

    # 1. File tools: fast when auto-approved (<1.0s), 2.5s baseline absorbs parallel review jitter
    if name in {"write_file", "edit_file"}:
        prior_p85, base = prior if prior else (0.6, 2.5)
        if samples:
            local_p85 = percentile(samples, 0.85)
            n = len(samples)
            blended_p85 = (PRIOR_WEIGHT * prior_p85 + n * local_p85) / (PRIOR_WEIGHT + n)
            delay = max(base, min(blended_p85 * 1.6 + 1.2 + fp_bump, wait_cap))
            return round(delay, 2), sig, f"adaptive_file(n={n},p85={blended_p85:.1f}s)", wait_cap
        return round(min(base + fp_bump, wait_cap), 2), sig, "empirical_file_prior", wait_cap

    # 2. MCP tools: often involve network round-trips
    if name == "call_mcp_tool" or name.startswith("mcp_"):
        prior_p85, base = prior if prior else (2.0, 4.0)
        if samples:
            local_p85 = percentile(samples, 0.85)
            n = len(samples)
            blended_p85 = (PRIOR_WEIGHT * prior_p85 + n * local_p85) / (PRIOR_WEIGHT + n)
            delay = max(2.5, min(blended_p85 * 1.45 + 1.2 + fp_bump, wait_cap))
            return round(delay, 2), sig, f"adaptive_mcp(n={n},p85={blended_p85:.1f}s)", wait_cap
        return round(min(base + fp_bump, wait_cap), 2), sig, "empirical_mcp_prior", wait_cap

    # 3. run_command: Empirical Bayes cold-start prior + risk tier + online learning + WaitMs cap
    if prior is not None:
        prior_p85, base = prior
        reason = "empirical_prior"
    elif feat["bypass_sandbox"] and auto_count == 0:
        prior_p85, base = 0.8, 2.2
        reason = "high_risk_bypass_unseen"
    elif (feat["risky_bin"] or feat["external_script"] or feat["complex_shell"]) and auto_count == 0:
        prior_p85, base = 1.0, 2.5
        reason = "high_risk_unseen"
    elif feat["readonly_safe"] and not feat["bypass_sandbox"]:
        prior_p85, base = 1.5, 3.5
        reason = "readonly_safe"
    else:
        prior_p85, base = 1.5, 3.2
        reason = "cmd_default"

    if samples:
        local_p85 = percentile(samples, 0.85)
        n = len(samples)
        blended_p85 = (PRIOR_WEIGHT * prior_p85 + n * local_p85) / (PRIOR_WEIGHT + n)
        learned = blended_p85 * 1.45 + 1.2 + fp_bump
        floor = 2.2 if feat["bypass_sandbox"] else 2.5
        delay = max(floor, min(max(base if auto_count < 2 else floor, learned), wait_cap))
        return (
            round(delay, 2),
            sig,
            f"adaptive(n={n},auto={auto_count},p85={blended_p85:.1f}s,fp={fp_bump:.1f}s,cap={wait_cap:.1f}s)",
            wait_cap,
        )

    delay = max(2.0, min(base + fp_bump, wait_cap))
    return round(delay, 2), sig, f"{reason}(cap={wait_cap:.1f}s)", wait_cap


def record_completion_learning(
    cfg: Config,
    sig: str,
    elapsed: float,
    wait_cap: float,
    watch_fired: bool,
) -> None:
    """Update per-signature latency stats without letting human waits contaminate samples."""
    if not sig or elapsed < 0:
        return

    # If elapsed vastly exceeded wait_cap, it was almost certainly a human sitting
    # on a permission dialog, NOT a normal auto-approved execution.
    if elapsed > wait_cap + 1.0:
        # Gently decay any stale false-positive bump since a real approval just happened.
        stats = load_stats(cfg)
        entry = stats.get(sig)
        if isinstance(entry, dict) and float(entry.get("fpBump", 0.0)) > 0:
            entry["fpBump"] = round(max(0.0, float(entry["fpBump"]) - 0.5), 2)
            entry["updatedAt"] = time.time()
            save_stats(cfg, stats)
        log_event(cfg, f"learn skip_human_wait sig={sig} elapsed={elapsed:.1f}s cap={wait_cap:.1f}s")
        return

    stats = load_stats(cfg)
    entry = stats.get(sig)
    if not isinstance(entry, dict):
        entry = {"samples": [], "autoCount": 0, "fpBump": 0.0}

    samples = [float(x) for x in entry.get("samples", []) if isinstance(x, (int, float)) and x >= 0]
    samples.append(round(elapsed, 2))
    samples = samples[-MAX_SAMPLES_PER_SIG:]

    auto_count = int(entry.get("autoCount", 0)) + 1
    fp_bump = float(entry.get("fpBump", 0.0))

    if watch_fired:
        # Watch fired, yet the tool finished inside wait_cap -> self-heal false positive!
        fp_bump = min(3.0, round(fp_bump + 1.0, 2))
    elif fp_bump > 0:
        # Slowly relax fp_bump once samples themselves absorb the true latency
        fp_bump = max(0.0, round(fp_bump - 0.15, 2))

    entry["samples"] = samples
    entry["autoCount"] = auto_count
    entry["fpBump"] = fp_bump
    entry["updatedAt"] = time.time()
    stats[sig] = entry
    save_stats(cfg, stats)
    log_event(
        cfg,
        f"learn sig={sig} elapsed={elapsed:.2f}s auto={auto_count} fp_self_heal={watch_fired} fp_bump={fp_bump:.2f}s",
    )


# ---------------------------------------------------------------------------
# Per-Conversation 3-State HMM Mode Inference (Turbo / Auto / Review)
# ---------------------------------------------------------------------------


def load_conv_modes(cfg: Config) -> dict[str, dict]:
    try:
        if cfg.conv_modes_file.is_file():
            data = json.loads(cfg.conv_modes_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def save_conv_modes(cfg: Config, store: dict[str, dict]) -> None:
    try:
        now = time.time()
        fresh = {
            k: v
            for k, v in store.items()
            if isinstance(v, dict) and now - float(v.get("updatedAt", now)) <= CONV_TTL_SECONDS
        }
        if len(fresh) > MAX_TRACKED_CONVS:
            ordered = sorted(
                fresh.items(),
                key=lambda kv: float(kv[1].get("updatedAt", 0.0)),
                reverse=True,
            )[:MAX_TRACKED_CONVS]
            fresh = dict(ordered)
        cfg.conv_modes_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = cfg.conv_modes_file.with_name(f"{cfg.conv_modes_file.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(fresh, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, cfg.conv_modes_file)
    except Exception:
        pass


def get_conv_posterior(cfg: Config, conv_id: str) -> tuple[dict[str, float], str]:
    """Return (posterior_probs, inferred_mode) for a conversationId."""
    store = load_conv_modes(cfg)
    entry = store.get(conv_id) if isinstance(store.get(conv_id), dict) else {}
    raw_probs = entry.get("probs") if isinstance(entry.get("probs"), dict) else {}
    probs = {s: float(raw_probs.get(s, HMM_INIT_PRIOR[s])) for s in HMM_STATES}
    total = sum(max(0.0, v) for v in probs.values())
    if total <= 0:
        probs = dict(HMM_INIT_PRIOR)
    else:
        probs = {s: max(0.0, v) / total for s, v in probs.items()}

    if probs["turbo"] >= HMM_TURBO_THRESHOLD:
        inferred = "turbo"
    elif probs["review"] >= HMM_REVIEW_THRESHOLD:
        inferred = "review"
    else:
        inferred = "auto"
    return probs, inferred


def update_conv_hmm(cfg: Config, conv_id: str, event_type: str) -> tuple[dict[str, float], str]:
    """Run one 3-state HMM predict + Bayes update step for conversationId."""
    if not conv_id or event_type not in HMM_LIKELIHOODS:
        return get_conv_posterior(cfg, conv_id)

    store = load_conv_modes(cfg)
    prev_probs, _ = get_conv_posterior(cfg, conv_id)
    # 1. Predict step with small transition drift toward prior (handles mid-chat preset switches)
    pred = {
        s: (1.0 - HMM_DRIFT) * prev_probs[s] + HMM_DRIFT * HMM_INIT_PRIOR[s]
        for s in HMM_STATES
    }
    # 2. Bayes update with event likelihood
    like = HMM_LIKELIHOODS[event_type]
    unnorm = {s: max(1e-6, pred[s] * like[s]) for s in HMM_STATES}
    norm = sum(unnorm.values())
    post = {s: round(unnorm[s] / norm, 4) for s in HMM_STATES}

    if post["turbo"] >= HMM_TURBO_THRESHOLD:
        inferred = "turbo"
    elif post["review"] >= HMM_REVIEW_THRESHOLD:
        inferred = "review"
    else:
        inferred = "auto"

    entry = store.get(conv_id) if isinstance(store.get(conv_id), dict) else {}
    entry["probs"] = post
    entry["inferred"] = inferred
    entry["observations"] = int(entry.get("observations", 0)) + 1
    entry["updatedAt"] = time.time()
    store[conv_id] = entry
    save_conv_modes(cfg, store)

    log_event(
        cfg,
        f"conv_hmm conv={short_hash(conv_id)} event={event_type} mode={inferred} "
        f"p_turbo={post['turbo']:.2f} p_auto={post['auto']:.2f} p_review={post['review']:.2f}",
    )
    return post, inferred


def classify_hmm_auto_event(tool_name: str, sig: str, feat: dict[str, bool]) -> str:
    if tool_name in {"write_file", "edit_file"}:
        return "auto_file"
    if tool_name == "call_mcp_tool" or tool_name.startswith("mcp_"):
        return "auto_mcp"
    if feat.get("bypass_sandbox") or sig.startswith("unsandboxed:"):
        return "auto_bypass"
    if feat.get("risky_bin") or feat.get("external_script") or feat.get("complex_shell"):
        return "auto_risky"
    return "auto_cmd"


def write_passive_marker(
    cfg: Config,
    payload: dict,
    tool_name: str,
    sig: str,
    wait_cap: float,
    auto_event: str,
) -> None:
    """Write a silent timestamp marker (no watcher process) so PostToolUse can still detect mode switches."""
    try:
        cfg.pending_dir.mkdir(parents=True, exist_ok=True)
        marker = marker_path_for(cfg, payload)
        marker.write_text(
            json.dumps(
                {
                    "token": f"{time.time():.6f}_{os.getpid()}",
                    "tool": tool_name,
                    "sig": sig,
                    "waitCap": wait_cap,
                    "autoEvent": auto_event,
                    "passive": True,
                    "fired": False,
                    "createdAt": time.time(),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Process, Banner & Audio Dispatch
# ---------------------------------------------------------------------------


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


def is_antigravity_frontmost(cfg: Config) -> bool | None:
    """Return True if Antigravity is the focused foreground app, False if background, None if unknown."""
    try:
        if IS_MAC:
            front = subprocess.run(
                ["/usr/bin/lsappinfo", "front"],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            asn = front.stdout.strip()
            if not asn:
                return None
            info = subprocess.run(
                ["/usr/bin/lsappinfo", "info", "-only", "bundleid", asn],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            m = re.search(r'bundleID="([^"]+)"', info.stdout)
            if not m:
                return None
            front_bid = m.group(1).strip().lower()
            target_bid = (cfg.target_bundle_id or DEFAULT_MAC_TARGET_BUNDLE_ID).strip().lower()
            return front_bid == target_bid or "antigravity" in front_bid

        if IS_WIN:
            import ctypes

            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return None
            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            return "antigravity" in buf.value.lower()

        if IS_LINUX:
            xdotool = shutil.which("xdotool")
            if not xdotool:
                return None
            res = subprocess.run(
                [xdotool, "getactivewindow", "getwindowclassname"],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                return "antigravity" in res.stdout.strip().lower()
            return None
    except Exception as exc:
        log_event(cfg, f"frontmost_check_error exc={exc}")
    return None


def prepare_boosted_wav(cfg: Config, sound_path: str, volume: float) -> str:
    """Create and cache a genuinely louder 16-bit PCM WAV using peak normalization + tanh soft limiter.

    Why: macOS `afplay -v` clamps gain at 1.0 in CoreAudio, and Apple's built-in
    `/System/Library/Sounds/*.aiff` assets peak at only -10 to -14 dBFS (-25 dBFS RMS).
    Peak-normalizing to full scale + applying soft-limited drive (`volume > 1.0`) gives
    +12 to +18 dB real perceived loudness without harsh clipping.
    """
    if volume <= 1.0 or not sound_path or not os.path.isfile(sound_path):
        return sound_path

    try:
        src = Path(sound_path)
        st = src.stat()
        cache_key = short_hash(f"{src.resolve()}|{st.st_size}|{st.st_mtime_ns}|{volume:.2f}|v1")
        cfg.boost_cache_dir.mkdir(parents=True, exist_ok=True)
        out_wav = cfg.boost_cache_dir / f"{src.stem}_{cache_key}.wav"
        if out_wav.is_file() and out_wav.stat().st_size > 44:
            return str(out_wav)

        raw_wav = out_wav.with_name(f"{out_wav.stem}_{os.getpid()}_src.wav")
        need_cleanup_raw = False
        try:
            if src.suffix.lower() == ".wav":
                decode_src = src
            elif IS_MAC and os.path.exists("/usr/bin/afconvert"):
                conv = subprocess.run(
                    ["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16", str(src), str(raw_wav)],
                    capture_output=True,
                    timeout=5.0,
                    check=False,
                )
                if conv.returncode != 0 or not raw_wav.is_file():
                    return sound_path
                decode_src = raw_wav
                need_cleanup_raw = True
            else:
                return sound_path

            with wave.open(str(decode_src), "rb") as wf:
                nch = wf.getnchannels()
                sw = wf.getsampwidth()
                fr = wf.getframerate()
                nf = wf.getnframes()
                frames = wf.readframes(nf)

            if sw != 2 or not frames:
                return sound_path

            samples = array.array("h")
            samples.frombytes(frames)
            if sys.byteorder == "big":
                samples.byteswap()

            peak = max((abs(x) for x in samples), default=0)
            if peak <= 0:
                return sound_path

            # Peak-normalize to full scale first, then apply gentle soft-limited drive.
            # Maps user volume (e.g. 2.0..10.0) into smooth tanh drive (1.4..4.5).
            norm_gain = 32767.0 / float(peak)
            drive = min(4.5, 1.0 + (volume - 1.0) * 0.55)
            ceiling = 0.96
            scale = (norm_gain * drive) / (32767.0 * ceiling)
            out_scale = 32767.0 * ceiling

            boosted = array.array("h", (int(round(out_scale * math.tanh(x * scale))) for x in samples))
            if sys.byteorder == "big":
                boosted.byteswap()

            tmp_out = out_wav.with_name(f"{out_wav.stem}_{os.getpid()}.tmp.wav")
            with wave.open(str(tmp_out), "wb") as wf_out:
                wf_out.setnchannels(nch)
                wf_out.setsampwidth(2)
                wf_out.setframerate(fr)
                wf_out.writeframes(boosted.tobytes())
            os.replace(tmp_out, out_wav)
            log_event(cfg, f"audio_boost cached={out_wav.name} vol={volume:g} drive={drive:.2f}")
            return str(out_wav)
        finally:
            if need_cleanup_raw:
                try:
                    raw_wav.unlink()
                except OSError:
                    pass
    except Exception as exc:
        log_event(cfg, f"audio_boost_error exc={exc}")
        return sound_path


def play_sound(cfg: Config, kind: str, *, blocking: bool = False) -> bool:
    sound_path = cfg.sounds.get(kind, "")
    token = sound_path.strip().lower()
    if token in SILENT_SOUND_TOKENS:
        log_event(cfg, f"sound_skip kind={kind} reason={token}")
        return False

    if token in SMART_NATIVE_TOKENS:
        frontmost = is_antigravity_frontmost(cfg)
        if frontmost is False:
            log_event(cfg, f"sound_skip kind={kind} reason=smart_native_background")
            return False
        # Antigravity is focused in foreground (where its native sound stays quiet) -> play boosted default sound
        sound_path = resolve_default_sound(kind)
        log_event(cfg, f"sound_fallback kind={kind} reason=smart_native_foreground frontmost={frontmost}")

    try:
        if IS_MAC:
            if not sound_path or not os.path.exists(sound_path):
                log_event(cfg, f"sound_skip platform=darwin kind={kind} path={sound_path}")
                return False
            effective_path = prepare_boosted_wav(cfg, sound_path, cfg.volume)
            af_vol = f"{min(1.0, cfg.volume):g}"
            cmd = ["/usr/bin/afplay", "-v", af_vol, effective_path]
            run_process(cmd, blocking=blocking)
            log_event(
                cfg,
                f"play platform=darwin kind={kind} vol={cfg.volume:g} sound={os.path.basename(effective_path)}",
            )
            return True

        if IS_WIN:
            beep_map = {"decision": "48", "stop": "0", "error": "16"}
            flag = beep_map.get(kind, "0")
            valid_path = sound_path if (sound_path and os.path.isfile(sound_path)) else ""
            if valid_path:
                valid_path = prepare_boosted_wav(cfg, valid_path, cfg.volume)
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


# ---------------------------------------------------------------------------
# Pending Watcher Lifecycle
# ---------------------------------------------------------------------------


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


def spawn_pending_watcher(
    cfg: Config,
    payload: dict,
    message: str,
    tool_name: str,
    delay: float,
    sig: str,
    reason: str,
    wait_cap: float,
    auto_event: str = "auto_cmd",
) -> None:
    try:
        cfg.pending_dir.mkdir(parents=True, exist_ok=True)
        marker = marker_path_for(cfg, payload)
        token = f"{time.time():.6f}_{os.getpid()}"
        marker.write_text(
            json.dumps(
                {
                    "token": token,
                    "tool": tool_name,
                    "sig": sig,
                    "waitCap": wait_cap,
                    "autoEvent": auto_event,
                    "delay": delay,
                    "passive": False,
                    "fired": False,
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
            f"{delay:g}",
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
            "--stats-file",
            str(cfg.stats_file),
            "--conv-modes-file",
            str(cfg.conv_modes_file),
            "--message",
            message,
        ]
        if cfg.sounds.get("decision"):
            cmd.extend(["--decision-sound", cfg.sounds["decision"]])
        run_process(cmd, blocking=False)
        log_event(
            cfg,
            f"watch armed tool={tool_name} sig={sig} delay={delay:g}s reason={reason} msg={message[:40]}",
        )
    except Exception as exc:
        log_event(cfg, f"watch_arm_error tool={tool_name} exc={exc}")


def handle_watch(cfg: Config, marker_path: str, expected_token: str, message: str) -> None:
    delay = cfg.pending_delay if cfg.pending_delay is not None else 2.5
    if delay > 0:
        time.sleep(delay)
    marker = Path(marker_path)
    if not marker.is_file():
        log_event(cfg, f"watch canceled marker={marker.name}")
        return
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        if expected_token and data.get("token") != expected_token:
            log_event(cfg, f"watch token_mismatch marker={marker.name}")
            return
        if data.get("fired") is True:
            return
        # Mark as fired rather than deleting immediately so PostToolUse can still
        # measure elapsed time and self-heal if this was a slow auto-approved command.
        data["fired"] = True
        tmp = marker.with_name(f"{marker.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, marker)
    except Exception:
        return
    log_event(cfg, f"watch fired marker={marker.name} sig={data.get('sig', '')} msg={message[:40]}")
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


def load_saved_preset_config() -> dict:
    """Read optional sibling preset.json written by install.py for instant cross-window hot reload."""
    try:
        preset_file = Path(__file__).resolve().parent / "preset.json"
        if preset_file.is_file():
            data = json.loads(preset_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def detect_saved_preset() -> str:
    """Read preset name from optional sibling preset.json."""
    val = str(load_saved_preset_config().get("preset") or "").strip().lower()
    if val in {"dynamic", "turbo", "auto", "review"}:
        return val
    return ""


def detect_runtime_preset(payload: dict) -> tuple[str, str]:
    """Return (preset, source) where source is 'payload', 'env', 'saved', or 'none'."""
    for src, raw in (
        ("payload", payload.get("permissionPreset")),
        ("payload", payload.get("permissionMode")),
        ("payload", payload.get("executionMode")),
        ("payload", payload.get("approvalMode")),
        ("env", os.environ.get("AGY_PERMISSION_PRESET")),
        ("env", os.environ.get("ANTIGRAVITY_PERMISSION_PRESET")),
        ("saved", detect_saved_preset()),
    ):
        if not raw:
            continue
        val = str(raw).strip().lower()
        if any(k in val for k in ("dynamic", "adaptive_preset", "per_conv", "自适应")):
            return "dynamic", src
        if any(k in val for k in ("turbo", "unrestricted", "dangerously", "bypass", "极速")):
            return "turbo", src
        if any(k in val for k in ("review", "ask", "strict_review", "请求审查")):
            return "review", src
        if any(k in val for k in ("auto", "supervised", "自动")):
            return "auto", src
    return "dynamic", "default"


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

    conv_id = str(payload.get("conversationId") or "default")
    preset, preset_src = detect_runtime_preset(payload)

    # 1. Immediate alerts for 100%-guaranteed user prompts (apply in ALL presets, including Turbo)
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

    # Fixed explicit turbo preset (from payload, env, or saved preset.json)
    if preset == "turbo":
        log_event(cfg, f"decision ignore tool={name} reason=preset_turbo({preset_src})")
        return

    # Per-conversation dynamic HMM preset resolution
    effective_mode = preset
    hmm_probs: dict[str, float] | None = None
    if preset == "dynamic":
        hmm_probs, effective_mode = get_conv_posterior(cfg, conv_id)

    is_watchable = name in {"run_command", "write_file", "edit_file", "call_mcp_tool"} or name.startswith("mcp_")
    if not is_watchable:
        log_event(cfg, f"decision ignore tool={name}")
        return

    sig, feat = extract_tool_signature(name, args)
    wait_cap = compute_wait_cap(name, args)
    auto_event = classify_hmm_auto_event(name, sig, feat)

    # Dynamic HMM inferred THIS conversation is in Turbo mode -> stay completely silent,
    # while recording a passive marker so PostToolUse can immediately detect a mid-chat switch back.
    if preset == "dynamic" and effective_mode == "turbo":
        write_passive_marker(cfg, payload, name, sig, wait_cap, auto_event)
        p_t = hmm_probs["turbo"] if hmm_probs else 1.0
        log_event(
            cfg,
            f"decision silent_turbo conv={short_hash(conv_id)} tool={name} sig={sig} p_turbo={p_t:.2f}",
        )
        return

    if (cfg.include_bypass_sandbox or effective_mode == "review") and name == "run_command" and args.get("BypassSandbox") is True:
        summary = clean_preview(str(args.get("toolSummary") or args.get("CommandLine") or ""), 68)
        custom_msg = f"命令审批：{summary}" if summary else "有沙箱外命令申请权限，等你点允许或拒绝"
        write_passive_marker(cfg, payload, name, sig, wait_cap, auto_event)
        log_event(cfg, f"decision match run_command:BypassSandbox mode={effective_mode}")
        notify(cfg, "decision", message=custom_msg)
        return

    # 2. Adaptive heuristic pending-approval watch (active when conv mode is Auto or Review)
    if cfg.pending_delay is None or cfg.pending_delay > 0:
        delay, sig, reason, wait_cap = compute_adaptive_delay(cfg, name, args)
        if effective_mode == "review" and cfg.pending_delay is None:
            delay = round(max(1.8, delay * 0.75), 2)
            reason = f"conv_review({reason})"
        preview = build_pending_preview(name, args)
        spawn_pending_watcher(cfg, payload, preview, name, delay, sig, reason, wait_cap, auto_event)
        return

    log_event(cfg, f"decision ignore tool={name}")


def handle_post_tool(cfg: Config, payload: dict) -> None:
    marker = marker_path_for(cfg, payload)
    if not marker.is_file():
        return
    data = {}
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except Exception:
        pass
    try:
        marker.unlink()
    except OSError:
        pass

    conv_id = str(payload.get("conversationId") or "default")
    tool_call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    name = str(tool_call.get("name") or data.get("tool") or "")
    created_at = data.get("createdAt")
    sig = str(data.get("sig") or "")
    wait_cap = float(data.get("waitCap") or 9.0)
    auto_event = str(data.get("autoEvent") or "auto_cmd")
    passive = bool(data.get("passive", False))
    watch_fired = bool(data.get("fired", False))
    elapsed = (time.time() - float(created_at)) if isinstance(created_at, (int, float)) else -1.0

    log_event(
        cfg,
        f"post_tool cleared tool={name} sig={sig} elapsed={elapsed:.2f}s fired={watch_fired} passive={passive}",
    )
    if sig and elapsed >= 0:
        record_completion_learning(cfg, sig, elapsed, wait_cap, watch_fired)
        # Update per-conversation HMM regime belief
        preset, _ = detect_runtime_preset(payload)
        if preset == "dynamic":
            hmm_event = "human_wait" if elapsed > wait_cap + 1.0 else auto_event
            update_conv_hmm(cfg, conv_id, hmm_event)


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


def parse_pending_delay(raw: str | None) -> float | None:
    if raw is None:
        return None
    val = raw.strip().lower()
    if not val or val in {"auto", "adaptive", "heuristic"}:
        return None
    try:
        return max(0.0, float(val))
    except ValueError:
        return None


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
    parser.add_argument("--pending-delay", default=None)
    parser.add_argument("--decision-sound", default=None)
    parser.add_argument("--stop-sound", default=None)
    parser.add_argument("--error-sound", default=None)
    parser.add_argument("--include-bypass-sandbox", action="store_true")
    parser.add_argument("--log-file", default=None)
    parser.add_argument("--state-file", default=None)
    parser.add_argument("--pending-dir", default=None)
    parser.add_argument("--stats-file", default=None)
    parser.add_argument("--conv-modes-file", default=None)
    parser.add_argument("--target-bundle-id", default=None)
    # Internal watch flags
    parser.add_argument("--marker", default="")
    parser.add_argument("--token", default="")
    parser.add_argument("--message", default="")

    ns = parser.parse_args(argv)

    try:
        default_vol = float(os.environ.get("AGY_NOTIFY_VOLUME", "6.0"))
    except ValueError:
        default_vol = 6.0
    try:
        default_debounce = float(os.environ.get("AGY_NOTIFY_DEBOUNCE", "1.5"))
    except ValueError:
        default_debounce = 1.5

    raw_delay = ns.pending_delay if ns.pending_delay is not None else os.environ.get("AGY_NOTIFY_PENDING_DELAY", "auto")
    pending_delay = parse_pending_delay(raw_delay)

    tmp_dir = default_temp_dir()
    log_path = Path(ns.log_file or os.environ.get("AGY_NOTIFY_LOG") or (tmp_dir / "agy_notify_hook.log"))
    state_path = Path(
        ns.state_file or os.environ.get("AGY_NOTIFY_STATE") or (tmp_dir / "agy_notify_hook_state.json")
    )
    pending_dir = Path(
        ns.pending_dir or os.environ.get("AGY_NOTIFY_PENDING_DIR") or (tmp_dir / "agy_notify_pending")
    )
    stats_path = Path(
        ns.stats_file or os.environ.get("AGY_NOTIFY_STATS") or (tmp_dir / "agy_notify_stats.json")
    )
    conv_modes_path = Path(
        ns.conv_modes_file
        or os.environ.get("AGY_NOTIFY_CONV_MODES")
        or (tmp_dir / "agy_notify_conv_modes.json")
    )
    boost_cache_dir = Path(
        os.environ.get("AGY_NOTIFY_BOOST_DIR") or (tmp_dir / "agy_notify_boosted")
    )

    saved_cfg = load_saved_preset_config()
    target_bundle_id = (
        ns.target_bundle_id
        or os.environ.get("AGY_NOTIFY_TARGET_BUNDLE_ID")
        or str(saved_cfg.get("targetBundleId") or "").strip()
        or DEFAULT_MAC_TARGET_BUNDLE_ID
    )
    sounds = {
        "decision": ns.decision_sound
        or os.environ.get("AGY_NOTIFY_DECISION_SOUND")
        or str(saved_cfg.get("decisionSound") or "").strip()
        or resolve_default_sound("decision"),
        "stop": ns.stop_sound
        or os.environ.get("AGY_NOTIFY_STOP_SOUND")
        or str(saved_cfg.get("stopSound") or "").strip()
        or resolve_default_sound("stop"),
        "error": ns.error_sound
        or os.environ.get("AGY_NOTIFY_ERROR_SOUND")
        or str(saved_cfg.get("errorSound") or "").strip()
        or resolve_default_sound("error"),
    }

    cfg = Config(
        volume=max(0.1, ns.volume if ns.volume is not None else default_vol),
        debounce=max(0.0, ns.debounce if ns.debounce is not None else default_debounce),
        pending_delay=pending_delay,
        sounds=sounds,
        include_bypass_sandbox=ns.include_bypass_sandbox
        or env_bool("AGY_NOTIFY_INCLUDE_BYPASS_SANDBOX", False),
        log_file=log_path,
        state_file=state_path,
        pending_dir=pending_dir,
        stats_file=stats_path,
        conv_modes_file=conv_modes_path,
        boost_cache_dir=boost_cache_dir,
        target_bundle_id=target_bundle_id,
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
