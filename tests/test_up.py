"""scripts/up.sh builds the forecast images again only when it is asked to, with --build.

A build looks up its base images at the registry, and the ClickHouse tag there moves (docs/timings.md, cold
start). The chat's image is another matter: its base is named by digest and is on the machine already, so
up.sh builds it on every start. The real up.sh runs here beside stand-ins for everything it leans on: no Docker,
no network."""
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# In place of scripts/lib.sh: the two Compose wrappers write their arguments down and start nothing.
LIB = """
STACK="$FAKE/stack"
TIMESERIES_MODEL=timestral-209m
primary_only() { :; }
forecast_compose() { echo "forecast $*" >> "$FAKE/calls"; }
stack_compose() { echo "stack $*" >> "$FAKE/calls"; }
"""


def up(fake, *args):
    """Run up.sh with these arguments in a folder of stand-ins. Returns its exit code, the Compose calls, stderr."""
    for folder in ("scripts", "bin", "stack"):
        (fake / folder).mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "up.sh", fake / "scripts" / "up.sh")
    (fake / "scripts" / "lib.sh").write_text(LIB)
    (fake / "stack" / ".env").write_text("")  # the stack's secrets exist, so none are generated
    (fake / "calls").write_text("")
    for stand_in in ("scripts/bootstrap.sh", "scripts/make_env.sh", "bin/curl"):  # each does nothing, and succeeds
        (fake / stand_in).write_text("#!/bin/sh\n")
        (fake / stand_in).chmod(0o755)
    env = {**os.environ, "FAKE": str(fake), "PATH": f"{fake / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run(["bash", str(fake / "scripts" / "up.sh"), *args], capture_output=True, text=True, env=env)
    return done.returncode, (fake / "calls").read_text().splitlines(), done.stderr


def test_up_builds_the_forecast_images_only_when_asked(tmp_path):
    assert up(tmp_path / "plain")[:2] == (
        0, ["forecast up -d --wait --wait-timeout 1200", "stack build librechat", "stack up -d"])
    assert up(tmp_path / "asked", "--build")[:2] == (
        0, ["forecast up --build -d --wait --wait-timeout 1200", "stack build librechat", "stack up -d"])


def test_up_refuses_any_other_argument_before_it_starts_anything(tmp_path):
    for number, args in enumerate((["--pull"], ["build"], ["--build", "--build"], [""])):
        code, calls, stderr = up(tmp_path / str(number), *args)
        assert (code, calls) == (2, []) and "usage: up.sh [--build]" in stderr, args
