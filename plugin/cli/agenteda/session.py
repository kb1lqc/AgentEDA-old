"""One review session, one stamp PR (AgentEDA docs/workspace.md rule 5; library docs/spec/stamps.md "Auto-merge").

`agenteda review start` puts the library working copy on the person's session branch, `review/<login>-<YYYYMMDD>`
from origin/main (or back on it, to add to an open session). The person then approves each stamp command at the
Claude Code prompt (`tools/stamp.py --approved-in-claude-code ...`; this module never stamps). `agenteda review pr`
commits the session's stamp files, rebases on origin/main (the person's own stamp file merged by union when main
moved: stamps are a set), pushes and opens one PR, or updates the open one. Library CI merges it by itself when only
the author's own stamp files changed, append-only and hash-matched.

Refused, nothing committed or pushed: a dirty tree at start; anything but the person's own
review/<Mfr>/<Value>/stamps/<login>.toml changed on the branch. Stdlib only; the stamp files are merged with the
library's own writer (lib.stamps.merged_text), run with the library's code.
"""

import datetime
import json
import os
import re
import subprocess
from pathlib import Path

from .core import Result, Usage, log_path, python, run_tool

BRANCH = "review/{login}-{date}"
LOGIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")


def _git(ws, log, *args, env=None):
    return run_tool(ws, ["git", *args], log, cwd=ws.root, env=env)


def login_of(ws, log, who=None):
    """The person's GitHub login: --who, else `gh api user`. Usage error when neither gives one."""
    if who is None:
        rc, out = run_tool(ws, ["gh", "api", "user", "--jq", ".login"], log, cwd=ws.root)
        who = out.strip().splitlines()[-1] if rc == 0 and out.strip() else None
        if who is None:
            raise Usage("no GitHub login: run `gh auth login`, or pass --who <login>")
    if not LOGIN_RE.match(who):
        raise Usage(f"--who '{who}' is not a GitHub login")
    return who


def own_file_re(login):
    return re.compile(rf"^review/[^/]+/[^/]+/stamps/{re.escape(login)}\.toml$", re.I)


def changed_paths(ws, log, base):
    """Paths changed on this branch since base plus uncommitted and untracked ones."""
    _, committed = _git(ws, log, "diff", "--name-only", "--no-renames", f"{base}...HEAD")
    _, status = _git(ws, log, "status", "--porcelain", "--untracked-files=all")
    paths = {p for p in committed.splitlines() if p.strip()}
    paths |= {ln[3:] for ln in status.splitlines() if ln.strip()}
    return sorted(paths)


def _require_parts(ws):
    if ws.kind != "parts":
        raise Usage("review start/pr run in the library working copy (AgentEDA-Parts-dev), where stamps are written: run "
                    "`agenteda --repo <path to AgentEDA-Parts-dev> review start` (or `pr`) from here; no cd needed")


def start(ws, a):
    _require_parts(ws)
    r = Result("review start")
    r.log = log_path(ws, "review-start")
    login = login_of(ws, r.log, a.who)
    branch = BRANCH.format(login=login, date=(a.date or datetime.date.today().isoformat()).replace("-", ""))
    _, status = _git(ws, r.log, "status", "--porcelain")
    if status.strip():
        r.broken = True
        r.findings.append("the library working copy has uncommitted changes: commit or stash them first")
        r.next = "git status"
        return r
    rc, out = _git(ws, r.log, "fetch", "origin")
    if rc:
        r.broken = True
        r.findings.append(f"git fetch origin failed: {out.strip()[:200]}")
        return r
    _, cur = _git(ws, r.log, "rev-parse", "--abbrev-ref", "HEAD")
    if cur.strip() == branch:
        r.findings.append(f"already on {branch}: stamps add to this session")
    elif _git(ws, r.log, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")[0] == 0:
        rc, out = _git(ws, r.log, "switch", branch)
        r.findings.append(f"back on {branch}: stamps add to this session")
    else:
        rc, out = _git(ws, r.log, "switch", "-c", branch, "origin/main")
        r.findings.append(f"new session branch {branch} from origin/main")
    if rc:
        r.broken = True
        r.findings.append(f"cannot switch to {branch}: {out.strip()[:200]}")
        return r
    r.counts["branch"] = branch
    r.next = ("the person approves one plain `python3 tools/stamp.py --approved-in-claude-code <Part:key>...` per batch of "
              "rows they confirmed; then agenteda review pr")
    return r


MERGE_CODE = r'''
import sys, tomllib
from pathlib import Path
sys.path.insert(0, ".")
from lib import stamps as S
path, ours, theirs = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
a, b = tomllib.loads(ours or ""), tomllib.loads(theirs or "")
entries = {}
for doc in (a, b):  # stamps are a set: per key the newer date wins, then theirs (the session's own)
    for k, e in (doc.get("stamp") or {}).items():
        if isinstance(e, dict) and (k not in entries or e["date"] >= entries[k][1]):
            entries[k] = (e["hash"], e["date"], False)
revokes = {**(a.get("revoke") or {}), **(b.get("revoke") or {})}
path.write_text(ours or "")
text = S.merged_text(path, entries)
for k, e in sorted(revokes.items()):
    if f'[revoke."{k}"]' not in text:
        text += f'\n[revoke."{k}"]\ntarget = "{e["target"]}"\nreason = {S._q(e["reason"])}\n'
tomllib.loads(text)
path.write_text(text)
print("merged", path)
'''


def _union_conflicts(ws, log, login):
    """Resolve a rebase stop when only the person's own stamp files conflict: union of both sides. True if resolved."""
    _, out = _git(ws, log, "diff", "--name-only", "--diff-filter=U")
    files = [p for p in out.splitlines() if p.strip()]
    if not files or any(not own_file_re(login).match(p) for p in files):
        return False
    for p in files:
        ours = subprocess.run(["git", "-C", str(ws.root), "show", f":2:{p}"], capture_output=True, text=True).stdout
        theirs = subprocess.run(["git", "-C", str(ws.root), "show", f":3:{p}"], capture_output=True, text=True).stdout
        rc, _ = run_tool(ws, [python(), "-c", MERGE_CODE, p, ours, theirs], log, cwd=ws.root)
        if rc or _git(ws, log, "add", "--", p)[0]:
            return False
    return True


def _rows_added(ws, log, base, paths):
    """["<Value>:<key>", ...] stamped or revoked on this branch (entries new or changed since base)."""
    import tomllib
    out = []
    for p in paths:
        new = tomllib.loads((ws.root / p).read_text(encoding="utf-8")) if (ws.root / p).is_file() else {}
        rc, old_text = _git(ws, log, "show", f"{base}:{p}")
        old = tomllib.loads(old_text) if rc == 0 else {}
        value = p.split("/")[2]
        for table, verb in (("stamp", ""), ("revoke", "revoke ")):
            for k, e in sorted((new.get(table) or {}).items()):
                if (old.get(table) or {}).get(k) != e:
                    out.append(f"{verb}{value}:{k}")
    return out


def pr(ws, a):
    _require_parts(ws)
    r = Result("review pr")
    r.log = log_path(ws, "review-pr")
    login = login_of(ws, r.log, a.who)
    _, cur = _git(ws, r.log, "rev-parse", "--abbrev-ref", "HEAD")
    branch = cur.strip()
    if not branch.startswith("review/"):
        raise Usage(f"on {branch or 'a detached HEAD'}, not a review session branch: agenteda review start first")
    rc, out = _git(ws, r.log, "fetch", "origin")
    if rc:
        r.broken = True
        r.findings.append(f"git fetch origin failed: {out.strip()[:200]}")
        return r
    paths = changed_paths(ws, r.log, "origin/main")
    mine = own_file_re(login)
    other = [p for p in paths if not mine.match(p)]
    if other:  # a stamp PR is the person's own stamp files only: anything else is a person's call, never pushed here
        r.broken = True
        r.findings.append(f"not only {login}'s stamp files changed: {', '.join(other[:5])}")
        r.next = "move the other changes to their own branch, then agenteda review pr"
        return r
    if not paths:
        r.findings.append("no stamps in this session yet")
        r.next = "the person approves a `python3 tools/stamp.py --approved-in-claude-code <Part:key>...` command first"
        return r
    rows = _rows_added(ws, r.log, "origin/main", paths)
    values = sorted({p.split("/")[2] for p in paths})
    title = f"Stamps by {login}: {', '.join(values)}"[:120]
    _, status = _git(ws, r.log, "status", "--porcelain", "--untracked-files=all")
    if status.strip():
        _git(ws, r.log, "add", "--", *paths)
        rc, out = _git(ws, r.log, "commit", "-m", title + "\n\n" + "\n".join(f"- {x}" for x in rows))
        if rc:
            r.broken = True
            r.findings.append(f"git commit failed: {out.strip()[:200]}")
            return r
    env = {"GIT_EDITOR": "true"}
    rc, out = _git(ws, r.log, "rebase", "origin/main", env=env)
    while rc and _union_conflicts(ws, r.log, login):  # main moved under the person's own file: stamps are a set
        rc, out = _git(ws, r.log, "rebase", "--continue", env=env)
    if rc:
        _git(ws, r.log, "rebase", "--abort")
        r.broken = True
        r.findings.append(f"rebase on origin/main stopped on more than {login}'s own stamp files; nothing pushed")
        r.next = "git rebase origin/main by hand, then agenteda review pr"
        return r
    rc, out = _git(ws, r.log, "push", "--force-with-lease", "-u", "origin", branch)
    if rc:
        r.broken = True
        r.findings.append(f"git push failed: {out.strip()[:200]}")
        return r
    rc, out = run_tool(ws, ["gh", "pr", "view", branch, "--json", "url", "--jq", ".url"], r.log, cwd=ws.root)
    url = out.strip().splitlines()[-1] if rc == 0 and out.strip().startswith("https://") else None
    if url:
        r.findings.append(f"updated the open PR: {url}")
    else:
        body = ("Stamps approved in one review session (`agenteda review pr`): only "
                f"`review/<Mfr>/<Value>/stamps/{login}.toml`.\n\n" + "\n".join(f"- {x}" for x in rows) +
                "\n\nLibrary CI merges this by itself when it is stamp-only, append-only and hash-matched "
                "(docs/spec/stamps.md \"Auto-merge\").\n")
        rc, out = run_tool(ws, ["gh", "pr", "create", "--base", "main", "--head", branch, "--title", title, "--body", body],
                           r.log, cwd=ws.root)
        url = next((ln.strip() for ln in reversed(out.splitlines()) if ln.strip().startswith("https://")), None)
        if rc or not url:
            r.broken = True
            r.findings.append(f"gh pr create failed; {branch} is pushed: open the PR on GitHub")
            return r
        r.findings.append(f"opened {url}")
    r.counts.update(rows=len(rows), parts=len(values))
    r.data = {"url": url, "branch": branch, "rows": rows}
    r.findings += rows[:4]
    r.next = "library CI merges a stamp-only PR by itself once verify passes; read its checks with gh pr checks"
    return r
