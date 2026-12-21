"""Run scripts/pipeline.sh on another machine over SSH, with this checkout's code for a try."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import tempfile
import time
from pathlib import Path

from codegraph_schema import streams

from .rules import Refused, RemoteRun, loaded_in, not_published, outcome

#: The snapshot's checkout on the other machine (a worktree of its codegraph repository).
CODE = ".cache/codegraph/try-code"
REF = "refs/pipeline/try"
_BUSY = (
    "systemctl --user list-units --type=service --state=active,activating --no-legend --plain "
    "'pipeline-*' 'codegraph-nightly*' | awk '{print $1}'"
)


def _git(repo: Path, *args: str, env: dict[str, str] | None = None) -> str:
    r = subprocess.run(
        ["git", "-C", str(repo), *args],
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
    )
    if r.returncode:
        raise Refused(f"git {args[0]} failed: {r.stderr.strip()}")
    return r.stdout.strip()


def main_checkout(repo: Path) -> Path:
    """The repository's first checkout, also when called in one of its worktrees."""
    return Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).parent


def snapshot(repo: Path) -> tuple[str, str]:
    """(commit, description) of the checkout as it is now: tracked changes and new files that are
    not ignored. Made through an index of its own, so the checkout and its index stay untouched."""
    head, status = _git(repo, "rev-parse", "HEAD"), _git(repo, "status", "--porcelain")
    where = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    if not status:
        return head, f"{where} {head[:7]}"
    changed = len(status.splitlines())
    with tempfile.TemporaryDirectory() as d:
        env = {"GIT_INDEX_FILE": str(Path(d) / "index")}
        _git(repo, "read-tree", "HEAD", env=env)
        _git(repo, "add", "-A", env=env)
        tree = _git(repo, "write-tree", env=env)
    text = f"{where} {head[:7]} + {changed} uncommitted file(s)"
    return _git(repo, "commit-tree", tree, "-p", head, "-m", f"pipeline try: {text}"), text


def left_out(repo: Path) -> str | None:
    files = len(_git(repo, "status", "--porcelain").splitlines())
    return not_published(files, int(_git(repo, "rev-list", "--count", "origin/main..HEAD")))


class Remote:
    def __init__(self, host: str, repo: str) -> None:
        self.loaded: list[str] = []  # by the run that was followed
        self.host, self.repo = host, repo  # repo: relative to the home folder there, or absolute

    def ssh(self, cmd: str, *, show: bool = False, check: bool = True) -> str:
        r = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", self.host, cmd],
            stdin=subprocess.DEVNULL,
            stdout=None if show else subprocess.PIPE,
            stderr=None if show else subprocess.PIPE,
            text=True,
        )
        if check and r.returncode:
            detail = "" if show else f": {(r.stderr or r.stdout).strip()[-600:]}"
            raise Refused(f"on {self.host}, exit {r.returncode}{detail}")
        return (r.stdout or "").strip()

    def ship(self, repo: Path) -> str:
        commit, text = snapshot(repo)
        _git(repo, "push", "--quiet", "--force", f"{self.host}:{self.repo}", f"{commit}:{REF}")
        code, theirs = shlex.quote(CODE), shlex.quote(self.repo)
        self.ssh(
            f"set -e; if [ -e {code}/.git ]; "
            f"then git -C {code} checkout -q --force --detach {commit}; "
            f'else git -C {theirs} worktree add -q --force --detach "$HOME/"{code} {commit}; fi; '
            f"git -C {code} clean -fdq"  # ignored files (the environment) stay
        )
        return text

    def start(self, run: RemoteRun, repo: Path) -> int:
        if run.background and (busy := self.ssh(_BUSY)):
            raise Refused(f"{self.host} is already running {' '.join(busy.split())}")
        code = self.repo
        if run.ships_code:
            print(f"== code sent to {self.host}: {self.ship(repo)}", flush=True)
            code = CODE
        elif run.loads:
            print(f"== code: {self.host}'s checkout, brought up to date", flush=True)
            if text := left_out(repo):
                print(f"   {text}", flush=True)
        # the same stream there: its configuration on that machine names its folders and graph
        env = f"{streams.STREAM_ENV}={shlex.quote(streams.name())}"
        cmd = f"cd {shlex.quote(code)} && {env} scripts/pipeline.sh {shlex.join(run.args)}"
        if not run.background:
            self.ssh(cmd, show=True)
            return 0
        out = self.ssh(cmd + " 2>&1")
        print(out, flush=True)
        if not (m := re.search(r"^started (pipeline-[\w-]+)", out, re.MULTILINE)):
            raise Refused("it did not say which run it started")
        if not run.follow:
            return 0
        work = self.ssh(f"cd {shlex.quote(code)} && {env} uv run --quiet cg-stream path work")
        return self.follow(m[1], work.strip())

    def follow(self, unit: str, work: str) -> int:
        """Show the steps as they finish. Ctrl-C stops following; the run goes on."""
        print(f"== following {unit} on {self.host} (Ctrl-C leaves it running)", flush=True)
        seen, lost = 0, 0
        while True:
            try:
                # state first: a run that ends between the two still shows its last lines
                out = self.ssh(
                    f"systemctl --user is-active {unit}; "
                    f"cat {shlex.quote(work)}/{unit}/summary.txt 2>/dev/null; true"
                )
                lost = 0
            except Refused as e:  # a dropped connection does not stop the run
                if (lost := lost + 1) >= 20:
                    raise
                print(f"   ({e}; trying again)", flush=True)
                time.sleep(30)
                continue
            state, _, summary = out.partition("\n")
            lines = summary.splitlines()
            for line in lines[seen:]:
                if not line.endswith(": start"):
                    print("  " + line[11:], flush=True)
            seen = len(lines)
            if state not in {"active", "activating"}:
                break
            time.sleep(10)
        self.loaded = loaded_in(summary)
        if (done := outcome(summary)) is None:
            print(self.ssh(f"journalctl --user -u {unit} --no-pager -o cat | tail -15"))
            print(f"== {unit} ended early")
        return 0 if done else 1
