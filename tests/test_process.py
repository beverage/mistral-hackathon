"""The process plumbing: the guard (scripts/guard.py) and the files that switch it on, which are the agent hooks,
the pre-commit hook, CI and the rule for main."""
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("guard", ROOT / "scripts" / "guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

# Example keys are put together here, so that this file itself passes the guard.
ANTHROPIC = "sk-ant-" + "api03-" + "x" * 40
LANGFUSE = "sk-lf-" + "0a1b2c3d-" * 4
HELD = "m9" * 16  # a key with no shape of its own, as Mistral's are


def write(path="hack/x.py", session="s1", **more):
    return {"tool_name": "Write", "session_id": session, "tool_input": {"file_path": path, "content": "ok"}, **more}


# --- secrets ------------------------------------------------------------------

def test_keys_are_found_by_their_shape_and_placeholders_are_let_through():
    assert guard.find_secrets(f'key = "{ANTHROPIC}"') == ["an Anthropic key"]
    assert guard.find_secrets("LANGFUSE_SECRET_KEY=" + LANGFUSE) == ["a Langfuse secret key"]
    assert guard.find_secrets("id=" + "AKIA" + "ABCDEFGHIJKLMNOP") == ["an AWS access key"]
    assert guard.find_secrets("clickhouse://app:" + "s3cretPw9@db.example.com:9000/hack") == ["a password in a URL"]
    assert guard.find_secrets("postgres://postgres:postgres@localhost:5432/ci") == []
    assert guard.find_secrets("redis://default:${REDIS_AUTH}@redis:6379 and MISTRAL_API_KEY=") == []
    # A port, then an address on a later line or after a path, is not a password. Nor when the line break is
    # written out, as it is in source code and in JSON.
    assert guard.find_secrets("http://127.0.0.1:8125\nalex@example.com http://localhost:3000/a?to=b@c.d") == []
    assert guard.find_secrets(r"http://127.0.0.1:8125\nalex@example.com") == []


def test_a_secret_this_machine_holds_is_found_by_its_value_and_reported_by_its_name(tmp_path, monkeypatch):
    stack = tmp_path / "vendor" / "agentic-data-stack"
    stack.mkdir(parents=True)
    (tmp_path / ".env").write_text("# a comment\nLANGFUSE_BASE_URL=http://localhost:3000\nSOME_TOKEN='" + HELD + "'\n")
    (stack / ".env").write_text("OPENAI_API_KEY=user_provided\nNEXTAUTH_URL=http://localhost:3000/a/long/path\n")
    monkeypatch.setenv("MISTRAL_API_KEY", HELD.upper())
    known = guard.known_secrets(str(tmp_path))
    assert known[HELD] == "SOME_TOKEN" and known[HELD.upper()] == "MISTRAL_API_KEY"
    assert "user_provided" not in known and not any("localhost" in value for value in known)
    assert guard.find_secrets("curl -H 'Authorization: Bearer " + HELD + "'", known) == ["the value of SOME_TOKEN"]
    assert guard.find_secrets("nothing to see", known) == []


# --- what agents do not write ---------------------------------------------------

def test_agents_do_not_write_env_files_vendor_or_the_pre_registration():
    assert "agents don't write .env" in guard.off_limits(".env")
    assert guard.off_limits("/work/repo/config/.env.local") and not guard.off_limits(".env.example")
    assert "vendor/" in guard.off_limits("/work/repo/vendor/agentic-data-stack/librechat.yaml")
    assert "PREREG.md" in guard.off_limits("/work/repo/PREREG.md")
    assert guard.off_limits("hack/vendor.py") == "" and guard.off_limits("docs/prep-log.md") == ""


def test_written_paths_are_read_from_claude_and_codex_tool_calls():
    assert guard.written_paths({"file_path": "a.py"}) == ["a.py"]
    assert guard.written_paths({"notebook_path": "n.ipynb", "path": ""}) == ["n.ipynb"]
    patch = "*** Begin Patch\n*** Add File: .env\n+X=1\n*** Update File: hack/a.py\n*** End Patch"
    assert guard.written_paths({"patch": patch}) == [".env", "hack/a.py"]
    assert guard.written_paths({"command": "ls"}) == []


# --- one tool call ------------------------------------------------------------

def test_a_write_is_allowed_on_a_branch_and_denied_on_main(monkeypatch):
    monkeypatch.delenv("GUARD_ALLOW_MAIN", raising=False)
    assert guard.decide(write(), branch="alex/console") == ""
    assert guard.decide(write(), branch="") == ""  # a file outside the repo, such as a scratch file
    assert "don't edit on main" in guard.decide(write(), branch="main")
    assert guard.decide({"tool_name": "Bash", "tool_input": {"command": "git status"}}, branch="main") == ""
    monkeypatch.setenv("GUARD_ALLOW_MAIN", "1")  # the phase where Alex works alone
    assert guard.decide(write(), branch="main") == ""


def test_a_second_session_in_one_checkout_is_denied_until_the_first_has_been_quiet_for_ten_minutes():
    now = 1_000_000.0
    assert "another agent session" in guard.decide(write(), "b", {"session": "other", "at": now - 60}, now=now)
    assert guard.decide(write(), "b", {"session": "other", "at": now - 3600}, now=now) == ""
    assert guard.decide(write(), "b", {"session": "s1", "at": now - 60}, now=now) == ""


def test_a_secret_is_denied_in_any_tool_call_and_off_limits_paths_in_edit_tools():
    call = {"tool_name": "Bash", "tool_input": {"command": f'curl -H "x-api-key: {ANTHROPIC}" https://example.com'}}
    assert "an Anthropic key" in guard.decide(call, branch="b")
    nested = {"tool_name": "MultiEdit", "tool_input": {"file_path": "a.py", "edits": [{"new_string": HELD}]}}
    assert "the value of MISTRAL_API_KEY" in guard.decide(nested, branch="b", known={HELD: "MISTRAL_API_KEY"})
    assert HELD not in guard.decide(nested, branch="b", known={HELD: "MISTRAL_API_KEY"})
    assert "agents don't write .env" in guard.decide(write(".env"), branch="b")
    assert "PREREG.md" in guard.decide(write("PREREG.md"), branch="b")
    assert "vendor/" in guard.decide(write("vendor/agentic-data-stack/docker-compose.yml"), branch="b")
    # A note to the team's room (teamroom) leaves the machine. It is no edit, so only its text is judged.
    note = {"tool_name": "mcp__teamroom__teamroom_post_note", "tool_input": {"text": "the key is " + ANTHROPIC}}
    assert "an Anthropic key" in guard.decide(note, branch="main")
    assert guard.decide({**note, "tool_input": {"text": "moving auth", "files": ["a.py"]}}, branch="main") == ""


def test_committed_files_are_scanned_for_secret_files_vendor_and_keys():
    texts = {".env": "A=1", "vendor/x/y.yml": "ok", "hack/a.py": f'KEY = "{LANGFUSE}"', "docs/b.md": "fine",
             "data/c.bin": "\0" + ANTHROPIC}
    problems = guard.scan(sorted(texts) + ["gone.py"], lambda name: texts[name] if name in texts else open(name))
    assert problems == [".env: a secret file must not be committed", "hack/a.py: looks like a Langfuse secret key",
                        "vendor/x/y.yml: vendor/ holds the upstream repos and is never committed"]


# --- the hook as the agent tools run it: JSON in, JSON out, in a repo of its own ------------------

def run_guard(script, mode, payload):
    env = {name: value for name, value in os.environ.items() if name != "GUARD_ALLOW_MAIN"}
    done = subprocess.run([sys.executable, "-I", str(script), mode], input=json.dumps(payload), env=env,
                          capture_output=True, text=True, check=True)
    return json.loads(done.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if done.stdout else ""


def test_the_hook_judges_the_checkout_a_file_is_in_and_a_session_holds_it_until_it_ends(tmp_path):
    def git(*args, cwd):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, check=True,
                       capture_output=True)

    primary, worktree = tmp_path / "repo", tmp_path / "repo-task"
    (primary / "scripts").mkdir(parents=True)
    script = primary / "scripts" / "guard.py"
    script.write_text((ROOT / "scripts" / "guard.py").read_text())
    git("init", "--initial-branch", "main", cwd=primary)
    git("commit", "--allow-empty", "--message", "start", cwd=primary)
    git("worktree", "add", str(worktree), "-b", "task", cwd=primary)

    def call(path, session="s1"):
        return run_guard(script, "--hook", {**write(str(path), session), "cwd": str(primary)})

    assert "don't edit on main" in call(primary / "hack" / "new.py")  # the folder does not exist yet
    assert call(tmp_path / "scratch.txt") == ""  # outside the repo: not ours to judge
    assert call(worktree / "a.py") == ""  # a session started in the primary checkout may write to a worktree
    lock = primary / ".git" / "worktrees" / "repo-task" / "agent-session.json"
    assert json.loads(lock.read_text())["session"] == "s1"
    assert "another agent session" in call(worktree / "a.py", session="s2")
    assert "an Anthropic key" in run_guard(script, "--hook", {"tool_name": "Bash", "cwd": str(worktree),
                                                              "tool_input": {"command": "echo " + ANTHROPIC}})
    assert run_guard(script, "--release", {"session_id": "s2", "cwd": str(primary)}) == "" and lock.exists()
    assert run_guard(script, "--release", {"session_id": "s1", "cwd": str(primary)}) == "" and not lock.exists()
    assert call(worktree / "a.py", session="s2") == ""


# --- the files that switch it on ----------------------------------------------

def test_the_hooks_and_the_pre_commit_hook_call_the_guard():
    claude = json.loads((ROOT / ".claude" / "settings.json").read_text())["hooks"]
    codex = json.loads((ROOT / ".codex" / "hooks.json").read_text())["hooks"]
    for hooks in (claude, codex):
        for event, mode in (("PreToolUse", "--hook"), ("SessionEnd", "--release")):
            (command,) = [hook["command"] for entry in hooks[event] for hook in entry["hooks"]]
            assert "scripts/guard.py" in command and command.endswith(mode)
    assert {"Write", "Edit", "MultiEdit", "NotebookEdit", "Bash"} <= set(claude["PreToolUse"][0]["matcher"].split("|"))
    assert re.fullmatch(claude["PreToolUse"][0]["matcher"], "mcp__teamroom__teamroom_post_note")
    # teamroom writes its own git hooks beside ours, with one machine's paths in them: they stay out of git.
    ignored = (ROOT / ".gitignore").read_text().split()
    assert all(f".githooks/post-{name}" in ignored for name in ("checkout", "commit", "merge", "rewrite"))
    pre_commit = ROOT / ".githooks" / "pre-commit"
    assert "scripts/guard.py" in pre_commit.read_text() and os.access(pre_commit, os.X_OK)
    assert "core.hooksPath .githooks" in (ROOT / "scripts" / "bootstrap.sh").read_text()


def test_the_rule_on_main_requires_only_checks_that_ci_runs_and_no_approval():
    # The rule Alex turns on for main before the team fans out (docs/decisions). A job with no `name:` reports
    # its check under the job's id; a required check that CI does not run would block every pull request.
    ruleset = json.loads((ROOT / ".github" / "rulesets" / "main.json").read_text())
    rules = {rule["type"]: rule.get("parameters", {}) for rule in ruleset["rules"]}
    jobs = re.findall(r"^  ([\w-]+):$", (ROOT / ".github" / "workflows" / "ci.yml").read_text().split("\njobs:\n")[1],
                      re.M)
    required = [check["context"] for check in rules["required_status_checks"]["required_status_checks"]]
    assert required and set(required) <= set(jobs)
    assert rules["pull_request"]["required_approving_review_count"] == 0
    assert {"deletion", "non_fast_forward"} <= set(rules)
