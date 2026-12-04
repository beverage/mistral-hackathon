#!/usr/bin/env python3
"""The repo's guards in one script, used by the agent hooks (Claude Code, Codex), the git pre-commit hook and CI.

  1. No secrets in files, commands or commits: nothing that looks like an API key, a token, a private key or a
     password in a URL, and nothing equal to a secret this machine holds (a variable such as MISTRAL_API_KEY in
     the shell, the values in .env and in the stack's .env). A finding names the kind or the variable, never
     the value.
  2. Agents do not write .env files, anything under vendor/, or PREREG.md.
  3. One agent session per checkout, and never on main: agents edit on a branch, in a worktree of their own.

  python3 -I scripts/guard.py --hook     PreToolUse hook: reads the tool call as JSON on stdin
  python3 -I scripts/guard.py --release  SessionEnd hook: frees the checkouts this session held
  python3 -I scripts/guard.py --staged   pre-commit: checks the staged files
  python3 -I scripts/guard.py --all      CI: checks every tracked file

Standard library only, and no syntax newer than Python 3.9, so the python3 that ships with macOS runs it.

Rules 2 and 3 hold agents only, and only through their edit tools: a person is not stopped, and a shell command
can still write anywhere. AGENTS.md states the rules; they hold whether or not the guard catches a breach.
"""
from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import sys
import time

KEY_PATTERNS = [
    ("an Anthropic key", r"sk-ant-[A-Za-z0-9_-]{20,}"),
    ("an OpenAI-style key", r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}"),
    ("a Langfuse secret key", r"\bsk-lf-[0-9a-f-]{20,}"),
    ("a Hugging Face token", r"\bhf_[A-Za-z0-9]{30,}"),
    ("an AWS access key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("a GitHub token", r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{40,}"),
    ("a Slack token", r"\bxox[abposr]-[A-Za-z0-9-]{10,}"),
    ("a JWT", r"\beyJ[A-Za-z0-9_-]{20,}\.eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}"),
    ("a private key", r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
]
# user:password@ in a URL. A slash or a backslash ends the candidate, so that a port followed by a path, or
# by a line break written out as in source code or JSON, and then an address further on, is not read as a
# password.
URL_PASSWORD = re.compile(r"\b[a-z][a-z0-9+.-]*://[^:\s/@\"']+:([^@\s\"'/\\]+)@")
PLACEHOLDER_PASSWORDS = {"password", "postgres", "pass", "secret", "test"}

# A Mistral key has no shape of its own, so secrets this machine holds are also matched by value. A variable
# counts when its name ends like a secret's and its value is long enough not to be a placeholder such as
# "user_provided".
SECRET_NAME = re.compile(r"(KEY|SECRET|PASSWORD|TOKEN|SALT|AUTH)$")
MIN_SECRET_LENGTH = 16

WRITE_TOOLS = re.compile(r"^(Write|Edit|MultiEdit|NotebookEdit|apply_patch|ApplyPatch)$", re.IGNORECASE)
LOCK_NAME = "agent-session.json"
LOCK_SECONDS = 10 * 60
HERE = os.path.dirname(os.path.abspath(__file__))
WORKTREE = "`git worktree add ../mistral-hackathon-<task> -b <task>`"


def known_secrets(primary: str) -> dict:
    """Secret values this machine holds, each with the name to report: {value: name}. Empty in CI."""
    named = list(os.environ.items())
    for path in (os.path.join(primary, ".env"), os.path.join(primary, "vendor", "agentic-data-stack", ".env")):
        try:
            with open(path, encoding="utf-8") as lines:
                for line in lines:
                    name, _, value = line.strip().partition("=")
                    named.append((name.lstrip("# "), value.strip().strip("'\"")))
        except OSError:
            pass  # no such file on this machine
    return {value: name for name, value in named if SECRET_NAME.search(name) and len(value) >= MIN_SECRET_LENGTH}


def find_secrets(text: str, known: dict | None = None) -> list:
    """What in a text looks like a secret, or is one this machine holds. Kinds and names, never values."""
    found = [kind for kind, pattern in KEY_PATTERNS if re.search(pattern, text)]
    for match in URL_PASSWORD.finditer(text):
        password = match.group(1)
        if password not in PLACEHOLDER_PASSWORDS and password[0] not in "<$[{":
            found.append("a password in a URL")
    found += ["the value of " + name for value, name in (known or {}).items() if value in text]
    return list(dict.fromkeys(found))


def is_secret_file(path: str) -> bool:
    """.env, .env.local, config/.env.production and so on, but not .env.example."""
    name = path.replace("\\", "/").split("/")[-1]
    return bool(re.match(r"^\.env(\..+)?$", name)) and name != ".env.example"


def off_limits(path: str) -> str:
    """Why an agent may not write this path, or "" if it may. Judged by the path's own names."""
    parts = path.replace("\\", "/").split("/")
    if is_secret_file(path):
        return f"agents don't write {path}. Ask the person to fill it in; .env.example lists the names."
    if "vendor" in parts[:-1]:
        return (f"agents don't write under vendor/ ({path}). The upstream repos stay as pinned: change compose/ "
                "or config/ instead.")
    if parts[-1] == "PREREG.md":
        return "agents don't edit PREREG.md. It is in force; a change is Alex's to make, listed in its section 10."
    return ""


def strings(value) -> list:
    """Every string inside a tool call's input, whatever its shape."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    return [text for item in value for text in strings(item)] if isinstance(value, list) else []


def written_paths(tool_input: dict) -> list:
    """Paths a tool call writes to: Claude's file_path or notebook_path, or the files named in a Codex patch."""
    paths = [tool_input.get(key) for key in ("file_path", "notebook_path", "path")]
    patch = tool_input.get("patch") if isinstance(tool_input.get("patch"), str) else tool_input.get("input")
    if isinstance(patch, str):
        paths += [name.strip() for name in re.findall(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", patch, re.M)]
    return [path for path in paths if isinstance(path, str) and path]


def decide(payload: dict, branch: str = "", lock: dict | None = None, known: dict | None = None,
           now: float | None = None) -> str:
    """Decides one tool call against one checkout of this repo. Returns "" to allow, or the reason to deny.

    `branch` and `lock` describe the checkout the call writes to; both are empty for a file outside the repo.
    """
    tool_input = payload.get("tool_input") or {}
    secrets = find_secrets("\n".join(strings(tool_input)), known)
    if secrets:
        return ("Blocked: this contains what looks like " + ", ".join(secrets) + ". Secrets live in the shell or "
                "in .env (filled by a person), never in files, commands or chat.")
    if not WRITE_TOOLS.match(payload.get("tool_name") or ""):
        return ""
    for path in written_paths(tool_input):
        if off_limits(path):
            return "Blocked: " + off_limits(path)
    if branch == "main" and not os.environ.get("GUARD_ALLOW_MAIN"):
        return f"Blocked: don't edit on main. Work in a worktree and branch of your own: {WORKTREE}, then open a PR."
    session, now = payload.get("session_id"), time.time() if now is None else now
    if lock and session and lock.get("session") != session and now - lock.get("at", 0) < LOCK_SECONDS:
        return ("Blocked: another agent session edited this checkout in the last 10 minutes. One session per "
                f"worktree: {WORKTREE} and work there. If no other session is running, delete {LOCK_NAME} in "
                "this checkout's git folder (`git rev-parse --absolute-git-dir`) and retry.")
    return ""


def git(args: list, cwd: str) -> str:
    try:
        done = subprocess.run(["git"] + args, cwd=cwd, check=True, universal_newlines=True,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        return done.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def common_dir(folder: str) -> str:
    """The .git folder shared by every checkout of the repo that holds `folder`, or "" outside a repo."""
    found = git(["rev-parse", "--git-common-dir"], folder)
    return os.path.realpath(os.path.join(folder, found)) if found else ""


def existing_folder(path: str) -> str:
    """The nearest folder that exists at or above a path that may not exist yet."""
    folder = os.path.dirname(os.path.abspath(path))
    while not os.path.isdir(folder) and os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
    return folder


def read_lock(folder: str) -> tuple:
    """The lock file of the checkout that holds `folder`, and what it says (None if nobody holds it)."""
    git_dir = git(["rev-parse", "--absolute-git-dir"], folder)
    path = os.path.join(git_dir, LOCK_NAME) if git_dir else ""
    try:
        with open(path, encoding="utf-8") as file:
            return path, json.load(file)
    except (OSError, ValueError):
        return path, None


def hook() -> None:
    """PreToolUse. The checkout that counts is the one the written file is in, not where the session started."""
    payload = json.loads(sys.stdin.read() or "{}")
    cwd = payload.get("cwd") or os.getcwd()
    ours = common_dir(HERE)
    known = known_secrets(os.path.dirname(ours)) if ours else {}
    paths = written_paths(payload.get("tool_input") or {})
    reason, locks = "", []
    for folder in sorted({existing_folder(os.path.join(cwd, path)) for path in paths} or {cwd}):
        branch, lock_file, lock = "", "", None
        if ours and common_dir(folder) == ours:  # a checkout of this repo, primary or worktree
            branch = git(["branch", "--show-current"], folder)
            lock_file, lock = read_lock(folder)
            locks.append(lock_file)
        reason = reason or decide(payload, branch, lock, known)
    if reason:
        json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                          "permissionDecisionReason": reason}}, sys.stdout)
    elif payload.get("session_id") and WRITE_TOOLS.match(payload.get("tool_name") or ""):
        for lock_file in filter(None, locks):
            with open(lock_file, "w", encoding="utf-8") as file:
                json.dump({"session": payload["session_id"], "at": time.time()}, file)


def release() -> None:
    """SessionEnd: the session gives back every checkout it held."""
    payload = json.loads(sys.stdin.read() or "{}")
    ours = common_dir(HERE)
    for path in [os.path.join(ours, LOCK_NAME)] + glob.glob(os.path.join(ours, "worktrees", "*", LOCK_NAME)):
        try:
            with open(path, encoding="utf-8") as file:
                holder = json.load(file).get("session")
            if holder and holder == payload.get("session_id"):
                os.remove(path)
        except (OSError, ValueError):
            pass  # no lock there, or not ours to judge


def scan(files: list, read, known: dict | None = None) -> list:
    """Problems in a list of files about to be committed, or already tracked."""
    problems = []
    for name in files:
        if is_secret_file(name):
            problems.append(f"{name}: a secret file must not be committed")
        if name.split("/")[0] == "vendor":
            problems.append(f"{name}: vendor/ holds the upstream repos and is never committed")
        try:
            text = read(name)
        except (OSError, subprocess.CalledProcessError):
            continue  # deleted or unreadable
        if "\0" in text:
            continue  # binary
        problems += [f"{name}: looks like {secret}" for secret in find_secrets(text, known)]
    return problems


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "--hook":
        return hook() or 0
    if mode == "--release":
        return release() or 0
    if mode not in ("--staged", "--all"):
        print("usage: guard.py --hook | --release | --staged | --all", file=sys.stderr)
        return 2
    root = git(["rev-parse", "--show-toplevel"], HERE)
    if mode == "--staged":
        files = git(["diff", "--cached", "--name-only", "--diff-filter=ACMR"], root).splitlines()

        def read(name: str) -> str:
            done = subprocess.run(["git", "show", ":" + name], cwd=root, check=True, stdout=subprocess.PIPE)
            return done.stdout.decode("utf-8", "replace")
    else:
        files = git(["ls-files"], root).splitlines()

        def read(name: str) -> str:
            with open(os.path.join(root, name), encoding="utf-8", errors="replace") as file:
                return file.read()
    problems = scan(files, read, known_secrets(os.path.dirname(common_dir(HERE))))
    if problems:
        print(f"guard: {len(problems)} problem(s)\n  " + "\n  ".join(problems), file=sys.stderr)
        return 1
    print(f"guard: {len(files)} file(s) clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
