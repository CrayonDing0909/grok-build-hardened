#!/usr/bin/env python3
"""Read-only, privacy-scoped Grok 4.7 second-opinion wrapper for Hermes."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

PINNED_VERSION = "1.0.46"
MODEL = "grok-4.7"
REAL_HOME = Path.home().resolve()
GROK_BIN = REAL_HOME / ".grok" / "bin" / "grok"
GROK_HOME = REAL_HOME / ".grok"
ISOLATED_HOME = REAL_HOME / ".local" / "share" / "hermes-grok" / "home"
DEFAULT_CWD = Path(tempfile.gettempdir()) / "hermes-grok-scratch"
BLOCKED_ROOTS = [
    REAL_HOME,
    REAL_HOME / ".hermes",
    REAL_HOME / ".ssh",
    REAL_HOME / ".grok",
    REAL_HOME / ".aws",
    REAL_HOME / ".gnupg",
    REAL_HOME / "Library",
]
SENSITIVE_NAMES = {
    ".env",
    ".npmrc",
    ".pypirc",
    "credentials.json",
    "service-account.json",
    "id_rsa",
    "id_ed25519",
}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "dist", "build", "__pycache__"}
REFRESH_TIMEOUT_S = 30
SIGN_IN_ERROR = (
    "Grok 登入已失效，自動更新登入失敗（{reason}）。"
    "請 Dylan 重新登入 Grok：在終端機執行 `grok login` 完成登入後，再重跑這個工作。"
)
MODE_GUIDANCE = {
    "consult": "Give an independent answer. State assumptions and the strongest uncertainty.",
    "review": "Review read-only. Return prioritized findings with exact file and line evidence.",
    "debate": "Challenge the strongest version of the supplied position and isolate the remaining disagreement.",
}


def emit(payload: dict, *, error: bool = False) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2), file=sys.stderr if error else sys.stdout)


def is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def validate_cwd(raw: str | None) -> Path:
    if raw is None:
        DEFAULT_CWD.mkdir(parents=True, exist_ok=True, mode=0o700)
        DEFAULT_CWD.chmod(0o700)
        return DEFAULT_CWD.resolve()
    path = Path(raw).expanduser().resolve()
    if not path.is_dir():
        raise ValueError(f"cwd is not a directory: {path}")
    for root in BLOCKED_ROOTS:
        if is_within(path, root.resolve()):
            raise ValueError(f"refusing sensitive directory: {path}")
    scan_sensitive_files(path)
    return path


def scan_sensitive_files(root: Path) -> None:
    hits: list[str] = []
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        current_path = Path(current)
        try:
            depth = len(current_path.relative_to(root).parts)
        except ValueError:
            continue
        if depth >= 5:
            dirs[:] = []
        for name in files:
            low = name.lower()
            sensitive = (
                low in SENSITIVE_NAMES
                or (low.startswith(".env.") and not low.endswith((".example", ".sample", ".template")))
                or low.endswith((".pem", ".p12", ".pfx"))
                or "private_key" in low
                or ("credential" in low and low.endswith(".json"))
            )
            if sensitive:
                hits.append(str((current_path / name).relative_to(root)))
                if len(hits) >= 10:
                    break
        if len(hits) >= 10:
            break
    if hits:
        raise ValueError("sensitive files detected; use a sanitized copy: " + ", ".join(hits))


def safe_env(web: bool) -> dict[str, str]:
    env = dict(os.environ)
    secret_fragments = ("API_KEY", "ACCESS_KEY", "SECRET", "PASSWORD", "TOKEN")
    for key in list(env):
        if any(fragment in key.upper() for fragment in secret_fragments) or key.upper().startswith("AWS_"):
            env.pop(key, None)
    env.update(
        {
            "HOME": str(ISOLATED_HOME),
            "GROK_HOME": str(GROK_HOME),
            "CLAUDE_CONFIG_DIR": str(ISOLATED_HOME / ".claude"),
            "XDG_CONFIG_HOME": str(ISOLATED_HOME / ".config"),
            "GROK_SUBAGENTS": "0",
            "GROK_MEMORY": "0",
            "GROK_WEB_FETCH": "1" if web else "0",
            "GROK_TELEMETRY_ENABLED": "0",
            "GROK_FEEDBACK_ENABLED": "0",
        }
    )
    return env


def verify_install() -> None:
    if not GROK_BIN.is_file():
        raise RuntimeError("official Grok Build CLI is not installed")
    proc = subprocess.run([str(GROK_BIN), "--version"], capture_output=True, text=True, timeout=15)
    version = (proc.stdout or proc.stderr).strip()
    if proc.returncode != 0 or PINNED_VERSION not in version:
        raise RuntimeError(f"expected pinned Grok {PINNED_VERSION}; got {version or 'unknown'}")


def verify_oauth_only() -> None:
    auth_file = GROK_HOME / "auth.json"
    if not auth_file.is_file():
        raise RuntimeError("Grok OAuth session is not available")
    if auth_file.stat().st_mode & 0o077:
        raise RuntimeError("Grok OAuth credential permissions are too broad")
    config_paths = [
        GROK_HOME / "config.toml",
        GROK_HOME / "requirements.toml",
        GROK_HOME / "managed_config.toml",
        Path("/etc/grok/requirements.toml"),
        Path("/etc/grok/managed_config.toml"),
    ]
    forbidden = ("api_key", "env_key", "base_url")
    for path in config_paths:
        if not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if any(line.startswith(f"{key} =") or line.startswith(f"{key}=") for key in forbidden):
                raise RuntimeError(f"refusing non-OAuth Grok routing in {path}")


def lists_model(listing: str) -> bool:
    return re.search(rf"(?<![\w.-]){re.escape(MODEL)}(?![\w.-])", listing) is not None


def refresh_session() -> str | None:
    """Renew an expired OAuth token outside the strict sandbox; return a sign-in error or None.

    The strict sandbox denies ~/.grok/auth.json.lock, so a sandboxed call cannot
    refresh and misreports the expiry as an unknown model id. `grok models`
    sends no prompt content. Output goes to a file, not a pipe, so grandchildren
    cannot hold the wrapper open, and the whole process group is killed.
    """
    with tempfile.TemporaryFile() as listing_file:
        proc = subprocess.Popen(
            [str(GROK_BIN), "--no-auto-update", "models"],
            cwd=validate_cwd(None),
            env=safe_env(False),
            stdin=subprocess.DEVNULL,
            stdout=listing_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        timed_out = False
        try:
            proc.wait(timeout=REFRESH_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            proc.wait()
        listing_file.seek(0)
        listing = listing_file.read().decode("utf-8", errors="replace")
    if timed_out:
        return SIGN_IN_ERROR.format(reason=f"grok models 超過 {REFRESH_TIMEOUT_S} 秒未結束")
    if proc.returncode != 0 or not lists_model(listing):
        return SIGN_IN_ERROR.format(reason=f"grok models 未列出 {MODEL}")
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask Grok 4.7 through OAuth with a read-only boundary")
    parser.add_argument("--mode", choices=MODE_GUIDANCE, default="consult")
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--cwd")
    parser.add_argument("--web", action="store_true")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()

    try:
        verify_install()
        verify_oauth_only()
        cwd = validate_cwd(args.cwd)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        emit({"ok": False, "error": str(exc)}, error=True)
        return 2

    ISOLATED_HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    ISOLATED_HOME.chmod(0o700)
    (ISOLATED_HOME / ".claude").mkdir(exist_ok=True, mode=0o700)
    (ISOLATED_HOME / ".config").mkdir(exist_ok=True, mode=0o700)
    sign_in_error = refresh_session()
    if sign_in_error is not None:
        emit({"ok": False, "error": sign_in_error}, error=True)
        return 4
    tools = ["read_file", "grep", "list_dir"]
    if args.web:
        tools.extend(["web_search", "web_fetch"])
    full_prompt = (
        f"{MODE_GUIDANCE[args.mode]}\n"
        "Do not modify files, execute shell commands, use credentials, or perform external side effects.\n\n"
        f"Task:\n{args.prompt.strip()}"
    )

    prompt_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", prefix="grok-prompt-", suffix=".txt", delete=False) as handle:
            handle.write(full_prompt)
            prompt_path = Path(handle.name)
        prompt_path.chmod(0o600)
        command = [
            str(GROK_BIN),
            "--no-auto-update",
            "--model", MODEL,
            "--cwd", str(cwd),
            "--sandbox", "strict",
            "--tools", ",".join(tools),
            "--permission-mode", "plan",
            "--no-memory",
            "--no-subagents",
            "--max-turns", "8",
            "--system-prompt-override",
            "You are a read-only independent reviewer. Follow the user request, use only explicitly allowed tools, return a concise final answer, and never modify files, execute commands, access credentials, or perform external side effects.",
            "--verbatim",
            "--output-format", "json",
            "--prompt-file", str(prompt_path),
        ]
        if not args.web:
            command.append("--disable-web-search")
        proc = subprocess.run(
            command,
            cwd=cwd,
            env=safe_env(args.web),
            capture_output=True,
            text=True,
            timeout=args.timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        emit({"ok": False, "error": f"Grok timed out after {args.timeout} seconds"}, error=True)
        return 124
    finally:
        if prompt_path is not None:
            prompt_path.unlink(missing_ok=True)

    if proc.returncode != 0:
        emit({"ok": False, "error": (proc.stderr or proc.stdout).strip()[:2000]}, error=True)
        return proc.returncode
    try:
        raw = json.loads(proc.stdout)
    except json.JSONDecodeError:
        emit({"ok": False, "error": "Grok returned invalid JSON"}, error=True)
        return 1

    usage = raw.get("modelUsage") if isinstance(raw, dict) else None
    # Never echo a non-object value: it could carry Grok's text.
    route = ", ".join(usage) if isinstance(usage, dict) else None
    if not isinstance(usage, dict) or list(usage) != [MODEL]:
        emit(
            {
                "ok": False,
                "error": "Grok route changed outside the reviewed OAuth routes; stopped for review",
                "route": route,
            },
            error=True,
        )
        return 3
    emit(
        {
            "ok": True,
            "model": MODEL,
            "route": route,
            "mode": args.mode,
            "text": str(raw.get("text", "")).strip(),
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
