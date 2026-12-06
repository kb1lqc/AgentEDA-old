"""Stamps from Parts `main` (docs/workspace.md rule 8): labels read human stamp files from `main`, rows from the checkout
or pinned tag. `main`'s `review/` tree is fetched and cached by commit; the library's lib.label reads it through
$AGENTEDA_STAMPS_FROM and $AGENTEDA_STAMPS_SHA (AgentEDA-Parts docs/spec/stamps.md, "Stamp source"). Offline: the last
cache, with a WARN giving its age and SHA; never a failure."""

import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import time
from pathlib import Path

from .core import git

FETCH_TIMEOUT = 60  # s; a slow network counts as offline


def cache_root():
    return Path(os.environ.get("AGENTEDA_CACHE") or Path.home() / ".cache" / "agenteda") / "stamps"


def _key(repo):
    """A cache folder name for a checkout's origin (owner-repo), or None without an origin."""
    url = git(repo, "remote", "get-url", "origin")
    m = re.search(r"([^/:]+)/([^/]+?)(?:\.git)?/?$", url)
    return f"{m[1]}-{m[2]}" if m else None


def _fetch(repo):
    try:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        return subprocess.run(["git", "-C", str(repo), "fetch", "-q", "origin", "main"], capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=FETCH_TIMEOUT,
                              env={**env, "GIT_TERMINAL_PROMPT": "0"}).returncode == 0  # a prompt is offline
    except subprocess.TimeoutExpired:
        return False


def _extract(repo, sha, dest):
    """`git archive <sha> review` into dest (atomic: a temp dir renamed). False when main has no review/."""
    r = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", sha, "review"], capture_output=True)
    if r.returncode:
        return False
    tmp = dest.with_name(dest.name + f".tmp{os.getpid()}")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        with tarfile.open(fileobj=io.BytesIO(r.stdout)) as t:
            t.extractall(tmp, filter="data")
    except (tarfile.TarError, OSError, TypeError):  # TypeError: a Python without extraction filters
        shutil.rmtree(tmp, ignore_errors=True)
        return False
    try:
        tmp.rename(dest)
    except OSError:  # another run made it first
        shutil.rmtree(tmp, ignore_errors=True)
    return True


def _age(seconds):
    m = int(seconds // 60)
    return f"{m} min" if m < 120 else f"{m // 60} h" if m < 2880 else f"{m // 1440} days"


def main_tree(repo, log=None):
    """(env, warn, source) for running lib.label in the Parts checkout repo. env: {AGENTEDA_STAMPS_FROM,
    AGENTEDA_STAMPS_SHA} or {} (stamps from the checkout); warn: one line or None; source: {from, sha, fetched}."""
    key = _key(repo)
    if not key:
        return {}, "WARN: no origin remote: stamps read from this checkout, not main", {"from": "checkout"}
    base = cache_root() / key
    meta = base / "main.json"
    fetched = _fetch(repo)
    warn = None
    if fetched:
        sha = git(repo, "rev-parse", "--verify", "-q", "refs/remotes/origin/main")
        now = time.time()
    else:
        try:
            m = json.loads(meta.read_text())
            sha, now = m["sha"], m["fetched"]
        except (OSError, ValueError, KeyError):
            return {}, "WARN: cannot fetch Parts main and no cache: stamps read from this checkout", \
                {"from": "checkout"}
        warn = f"WARN: offline: stamps from Parts main {sha[:12]}, fetched {_age(time.time() - now)} ago"
    tree = base / sha
    if not sha or not (tree.is_dir() or (fetched and _extract(repo, sha, tree))):
        why = "Parts main has no review/ tree" if fetched else "cannot fetch Parts main and its cache is gone"
        return {}, f"WARN: {why}: stamps read from this checkout", {"from": "checkout"}
    if fetched:
        base.mkdir(parents=True, exist_ok=True)
        meta.write_text(json.dumps({"sha": sha, "fetched": now}) + "\n")
        for old in base.iterdir():  # keep only the current tree (a run reading an older one meanwhile falls back to
            # the checkout's stamps with lib.label's WARN: a known limit, never a wrong label)
            if old.is_dir() and old.name != sha:
                shutil.rmtree(old, ignore_errors=True)
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"stamps from Parts main {sha} ({tree}){'; ' + warn if warn else ''}\n")
    return ({"AGENTEDA_STAMPS_FROM": str(tree), "AGENTEDA_STAMPS_SHA": sha}, warn,
            {"from": "main", "sha": sha, "fetched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))})
