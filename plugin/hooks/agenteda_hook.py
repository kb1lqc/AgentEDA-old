#!/usr/bin/env python3
"""AgentEDA plugin hooks (docs/plan.md C3, "Hooks"). One script, one event per subcommand; stdlib only.

  session-start  SessionStart: puts the agenteda CLI on the Bash tool's PATH (an `export PATH=...` line in
                 $CLAUDE_ENV_FILE), then `agenteda status --brief` for each AgentEDA repo in the project (10 lines or
                 fewer in all) plus one [env] line when `agenteda doctor` finds a missing tool (AGENTEDA_NO_ENV_CHECK=1 skips it);
                 resumes stalled check jobs. Plain stdout becomes session context.
  pre-bash       PreToolUse(Bash): DENY the stamp tools (tools/stamp.py, tools/review.py, tools/eq_review.py,
                 tools/equations.py review|stamp) and any attempt to unset or override CLAUDECODE; WARN on layout
                 actions (kicad-cli pcb, pcbnew, pcb layout).
  pre-edit       PreToolUse(Edit|Write|MultiEdit|NotebookEdit): WARN on generated files and on layout files.
  post-edit      PostToolUse(Edit|Write|MultiEdit): the edited file's repo's own tools/hook_post_edit.py (pcb fmt on
                 .zen, part checks): the one post-edit hook, wherever the session started.
A warning never blocks: it is a systemMessage for the user and additionalContext for the agent. Only the stamp tools
are denied. Any hook error exits 0 silently except post-edit, which passes the repo hook's exit code and stderr on.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLI = HERE.parent / "cli" / "path" / "agenteda"
BRIEF_LINES = 10

# a command that RUNS a stamp tool (python ... X.py, ./X.py, tools/X.py at a command start); reading one is fine
STAMP = re.compile(r"(?:python[\w.]*\s+(?:-\S+\s+)*|(?:^|[;&|(]\s*|\bexec\s+)(?:\./)?)(?:\S*/)?(?:stamp|review|eq_review)\.py\b"
                   r"|\bequations\.py\s+(?:review|stamp)\b")
# the row stamp tool and the equation stamp subcommand, alone: the person may approve either at the permission prompt
# (the flag is set by the command they see)
STAMP_ROW = re.compile(r"^\s*(?:python[\w.]*\s+(?:-\S+\s+)*|(?:\./)?)(?:\S*/)?stamp\.py\b")
STAMP_EQ = re.compile(r"^\s*(?:python[\w.]*\s+(?:-\S+\s+)*|(?:\./)?)(?:\S*/)?equations\.py\s+(?:--(?:root|zl)\s+\S+\s+)*stamp\b")
# a release tag is the mentor's: whoever starts it, the person sees and approves the exact dispatch
RELEASE = re.compile(r"\bgh\s+workflow\s+run\s+(?:\S+\s+)*release(?:\.yml)?\b")
APPROVED = re.compile(r"\s--approved-in-claude-code(?:\s|$)")
COMPOUND = re.compile(r"[;&|`\n<>]|\$\(")  # one plain command only, so the prompt shows exactly what runs
CLAUDECODE = re.compile(r"(?:env\s+(?:-\S+\s+)*-u\s*CLAUDECODE|unset\s+CLAUDECODE|CLAUDECODE=|del\s+os\.environ\[['\"]CLAUDECODE"
                        r"|os\.environ\.pop\(['\"]CLAUDECODE|-i\s+env|env\s+-i\b)")
LAYOUT_CMD = re.compile(r"\bkicad-cli\s+pcb\b|\bpcbnew\b|\bpcb\s+layout\b|\.kicad_pcb\b")

GENERATED = [  # (regex on the repo-relative path, what generates it)
    (r"^components/[^/]+/[^/]+/README\.md$", "python3 -m lib.readme"),
    (r"^components/[^/]+/([^/]+)/\1\.zen$", "python3 -m lib.zen (change component.toml)"),
    (r"^(?:review/[^/]+/[^/]+|components/[^/]+/[^/]+/review)/review\.toml$",
     "tools/ds_review.py (it holds no stamp: stamps live in review/<Mfr>/<Value>/stamps/<login>.toml)"),
    (r"^docs/(PARTS|EQUATIONS)\.md$", "python3 -m lib.readme / tools/equations.py index"),
    (r"^benches/[^/]+/docs/design-analysis(\.md|\.pdf|/)", "python3 blocks/<Block>/analysis.py"),
    (r"^benches/[^/]+/docs/[^/]+\.pdf$", "tools/schematic/export_pdf.sh"),
    (r"^benches/[^/]+/eda/.*\.kicad_sch$", "pcb apply / arrange_sheet.py (KiCad edits are presentation only; "
                                           "circuit changes go in the .zen)"),
]


def payload():
    try:
        return json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return {}


def toplevel(path):
    p = Path(path)
    d = p if p.is_dir() else p.parent
    while d and not d.exists():
        d = d.parent
    r = subprocess.run(["git", "-C", str(d), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None


def is_agenteda(root):
    return root and ((root / "lib" / "check.py").is_file() and (root / "components").is_dir()
                     or (root / "analysis" / "_zl.py").is_file() and (root / "blocks").is_dir())


def warn(msg, ctx=None):
    print(json.dumps({"systemMessage": f"agenteda: {msg}",
                      "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": ctx or msg}}))
    return 0


def deny(msg):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": msg}}))
    return 0


def repos(project):
    """AgentEDA repos for the session: the project dir's own repo, else its child directories that are one."""
    top = toplevel(project)
    if is_agenteda(top):
        return [top]
    out = []
    for d in sorted(Path(project).iterdir()) if Path(project).is_dir() else []:
        t = toplevel(d) if (d / ".git").exists() else None
        if is_agenteda(t) and t not in out:
            out.append(t)
    return out


def put_cli_on_path():
    """Append the CLI directory to PATH for later Bash tool commands, once (CLAUDE_ENV_FILE, set for SessionStart)."""
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if not env_file:
        return False
    line = f'export PATH="{CLI.parent}:$PATH"\n'
    try:
        old = Path(env_file).read_text() if Path(env_file).is_file() else ""
        if line not in old:
            with open(env_file, "a") as f:
                f.write(line)
        return True
    except OSError:
        return False


def env_line(repo):
    """One line when the repo's tools are missing (agenteda doctor), else none. A doctor failure is silent."""
    if os.environ.get("AGENTEDA_NO_ENV_CHECK"):
        return []
    try:
        r = subprocess.run([str(CLI), "--repo", str(repo), "--json", "doctor"], capture_output=True, text=True, timeout=60)
        d = json.loads(r.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []
    if not d.get("broken"):
        return []
    names = ", ".join(f.split(":")[0] for f in d["findings"])
    return [f"[env] tools missing: {names}. Fix: {d.get('next') or 'agenteda doctor'}"]


def session_start(p):
    put_cli_on_path()
    project = os.environ.get("CLAUDE_PROJECT_DIR") or p.get("cwd") or os.getcwd()
    rs = repos(project)
    if not rs:
        return 0
    lines = []
    per = max(2, (BRIEF_LINES - 1) // len(rs))
    for r in rs:
        out = subprocess.run([str(CLI), "--repo", str(r), "status", "--brief"], capture_output=True, text=True,
                             timeout=300).stdout.strip().splitlines()
        if out:
            lines += [f"[{r.name}] {out[0]}"] + out[1:per]
    lines = env_line(rs[0]) + lines
    lines.append("AgentEDA: labels are computed (agenteda status); a stamp is the mentor's approval of one plain stamp command at the prompt (skill review); see the plugin skills.")
    print("\n".join(lines[:BRIEF_LINES]))
    return 0


def ask(msg):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                             "permissionDecisionReason": msg}}))
    return 0


def pre_bash(p):
    cmd = (p.get("tool_input") or {}).get("command", "")
    plain = APPROVED.search(cmd) and not COMPOUND.search(cmd) and not CLAUDECODE.search(cmd)
    if STAMP_ROW.match(cmd) and plain:
        return ask("AgentEDA: this writes human stamps for the rows the mentor confirmed in chat. Approve only if the "
                   "rows listed are the ones you confirmed; the stamp line is marked as made through Claude Code.")
    if STAMP_EQ.match(cmd) and plain:
        return ask("AgentEDA: this writes human stamps for the formulas the mentor confirmed in chat. Approve only if "
                   "the equations listed are the ones you confirmed; the stamp line is marked as made through Claude Code.")
    if STAMP.search(cmd):
        return deny("AgentEDA: the review pages are the mentor's, and stamps are written only by one plain stamp command "
                    "with --approved-in-claude-code (rows: tools/stamp.py; formulas: tools/equations.py stamp), which "
                    "the mentor approves at the prompt. Run it yourself in Claude Code, after the mentor confirmed the rows in chat: one "
                    "command with absolute paths and --root, no cd, &&, ; or pipe, CLAUDECODE untouched (skill review). "
                    "Do not hand it to the mentor to run.")
    if RELEASE.search(cmd) and not COMPOUND.search(cmd):
        return ask("AgentEDA: this dispatches a release workflow; release tags are the mentor's. Approve only if you "
                   "asked for this release (/agenteda:release) and the repo and version are the ones you meant.")
    if RELEASE.search(cmd):
        return deny("AgentEDA: a release dispatch must be one plain command, so the prompt shows exactly what runs.")
    if CLAUDECODE.search(cmd):
        return deny("AgentEDA: changing or clearing CLAUDECODE is not allowed (it is how tools know an agent runs them).")
    if LAYOUT_CMD.search(cmd):
        return warn("layout action. No PCB layout until the mentor says layout has started (CLAUDE.md).")
    return 0


def pre_edit(p):
    ti = p.get("tool_input") or {}
    f = ti.get("file_path") or ti.get("notebook_path") or ""
    if not f:
        return 0
    if f.endswith(".kicad_pcb"):
        return warn(f"layout file {Path(f).name}. No PCB layout until the mentor says layout has started.")
    root = toplevel(f)
    if not is_agenteda(root):
        return 0
    try:
        rel = Path(f).resolve().relative_to(root).as_posix()
    except ValueError:
        return 0
    for rx, gen in GENERATED:
        if re.search(rx, rel):
            return warn(f"{rel} is generated ({gen}); edit the source and regenerate instead.",
                        f"{rel} is a generated file. Do not hand-edit it: change its source and run {gen}.")
    return 0


def post_edit(p):
    f = (p.get("tool_input") or {}).get("file_path") or ""
    root = toplevel(f) if f else None
    hook = root / "tools" / "hook_post_edit.py" if is_agenteda(root) else None
    if not hook or not hook.is_file():
        return 0
    r = subprocess.run([sys.executable, str(hook), "--root", str(root)], input=json.dumps(p), capture_output=True,
                       text=True, timeout=120)
    sys.stderr.write(r.stderr)
    sys.stdout.write(r.stdout)
    return r.returncode


def main(argv):
    p = payload()
    fn = {"session-start": session_start, "pre-bash": pre_bash, "pre-edit": pre_edit, "post-edit": post_edit}.get(
        argv[1] if len(argv) > 1 else "")
    if fn is None:
        print(__doc__)
        return 0
    try:
        return fn(p)
    except Exception as e:  # a convenience hook never blocks work because it broke; post-edit errors are reported
        if argv[1] == "post-edit":
            print(f"agenteda post-edit hook error: {e}", file=sys.stderr)
            return 2
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
