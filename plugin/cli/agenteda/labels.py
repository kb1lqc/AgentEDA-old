"""Labels as the CLI reads them: Parts part labels from `python3 -m lib.label --json` (one generator, run in the
library checkout with its own code) and Blocks report labels from each report's `- Label:` line (written by the
analysis through lib.label; tools/check_reports.py keeps the report current). Live versus released: the same read at
the latest release tag, with that tag's own files."""

import json
import re
import subprocess
import tempfile
from pathlib import Path

from .core import git, python, run_tool

ORDER = ("DRAFT", "CHECKED", "REVIEWED")
FP_ORDER = ("DIFF", "UNCHECKED", "PLACEHOLDER", "VERIFIED")
LABEL_RE = re.compile(r"^- Label: \*\*(.*?)\*\*", re.M)


def part_labels(ws, log, root=None, env=None):
    """[part label dict] for every part (lib.label --all --json), or None when the library has no lib.label. env: the
    stamp source (stampsrc.main_tree)."""
    root = Path(root or ws.parts)
    if not (root / "lib" / "label.py").is_file():
        return None
    rc, out = run_tool(ws, [python(), "-m", "lib.label", "--all", "--json"], log, cwd=root, env=env)
    try:
        return json.loads(out[out.index("["):]) if rc == 0 else None
    except ValueError:
        return None


def summarize_parts(labs):
    """(label line, counts) over parts: maturity = the lowest; fp counts; draft parts; unstamped rows."""
    if not labs:
        return "no label (library has no lib.label)", {}
    mat = min((x["maturity"] for x in labs), key=ORDER.index)
    fps = [x["footprint"] for x in labs]
    bad = [s for s in FP_ORDER if s != "VERIFIED" and s in fps]
    fp = "fp VERIFIED" if not bad else "fp " + ", ".join(f"{fps.count(s)} {s}" for s in bad)
    draft = sum(x["maturity"] == "DRAFT" for x in labs)
    unst = sum(x["counts"]["unstamped_rows"] for x in labs)
    line = " · ".join([mat, fp] + ([f"{draft} draft parts"] if draft else []) + ([f"{unst} unstamped rows"] if unst else []))
    return line, {"parts": len(labs)}


def report_labels(root, ref=None):
    """{bench: label line or None} from benches/*/docs/design-analysis.md (at git ref when given)."""
    out = {}
    root = Path(root)
    if ref:
        names = git(root, "ls-tree", "-r", "--name-only", ref, "benches").splitlines()
        for n in sorted(x for x in names if x.endswith("/docs/design-analysis.md")):
            m = LABEL_RE.search(git(root, "show", f"{ref}:{n}"))
            out[n.split("/")[1]] = m[1] if m else None
        return out
    for md in sorted(root.glob("benches/*/docs/design-analysis.md")):
        m = LABEL_RE.search(md.read_text(encoding="utf-8"))
        out[md.parent.parent.name] = m[1] if m else None
    return out


def board_labels(root, ref=None):
    """{board: label line or None} from boards/*/docs/label.md (written by Blocks' tools/board_label.py; at git ref
    when given). {} in a repo without boards."""
    out = {}
    root = Path(root)
    if ref:
        names = git(root, "ls-tree", "-r", "--name-only", ref, "boards").splitlines()
        for n in sorted(x for x in names if x.endswith("/docs/label.md")):
            m = LABEL_RE.search(git(root, "show", f"{ref}:{n}"))
            out[n.split("/")[1]] = m[1] if m else None
        return out
    for md in sorted(root.glob("boards/*/docs/label.md")):
        m = LABEL_RE.search(md.read_text(encoding="utf-8"))
        out[md.parent.parent.name] = m[1] if m else None
    return out


def lowest_line(lines):
    """The label line with the lowest maturity among lines (None entries ignored)."""
    lines = [x for x in lines if x]
    if not lines:
        return None
    return min(lines, key=lambda x: ORDER.index(x.split(" · ")[0]) if x.split(" · ")[0] in ORDER else -1)


def latest_tag(root, pattern="v*"):
    """The newest release tag reachable from HEAD (git describe), or None."""
    return git(root, "describe", "--tags", "--abbrev=0", "--match", pattern) or None


def parts_released(ws, log, tag, env=None):
    """Part labels at a release tag, computed by that tag's own lib.label in a temporary worktree (None: no lib.label
    at that tag); env: the stamp source, which a tag's lib.label before the stamp source ignores."""
    if not tag or not git(ws.parts, "ls-tree", tag, "lib/label.py"):
        return None
    with tempfile.TemporaryDirectory(prefix="agenteda-rel-") as t:
        wt = Path(t) / "wt"
        if subprocess.run(["git", "-C", str(ws.parts), "worktree", "add", "--detach", "-q", str(wt), tag],
                          capture_output=True).returncode:
            return None
        try:
            return part_labels(ws, log, wt, env)
        finally:
            subprocess.run(["git", "-C", str(ws.parts), "worktree", "remove", "--force", str(wt)], capture_output=True)
