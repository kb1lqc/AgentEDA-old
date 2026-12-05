"""agenteda: drive AgentEDA-Parts and AgentEDA-Blocks from Claude Code (docs/plan.md C2; docs/command-map.md).

  agenteda status [--brief]                       labels (DRAFT/CHECKED/REVIEWED, footprint state), live vs released, jobs
  agenteda verify [--ci] [args...]                the repo's after-change chain (--ci: Blocks preflight, CI parity)
  agenteda review list [--by-cause|--layout-critical|--feeds]   rows and formulas that lack a human stamp
  agenteda review show <Part>[:<key>] | --block <Bench> [--pdf <link|file>] [--open auto|none]   the rows to check, with datasheet crops
  agenteda review start|pr [--who <login>]        library working copy: one session branch, then one stamp-only PR
  agenteda part new|quick <Mfr> <Value> --datasheet-url URL [--stock-footprint Lib:Name] [--pdf DS.pdf]
  agenteda part status <Value>...                 one part's label and release status
  agenteda jobs [start verify|part-check <Value> | resume]      background checks
  agenteda show <Bench> [sheets|pdf|report]       render a bench: live local link (opens), or the file path
  agenteda doctor                                 are the repo's tools installed at CI's pins (read-only; fix: plugin/scripts/setup-env.sh)

Every command: one verdict line, at most 5 findings, a log path; --json (versioned schema); exit 0 OK, 1 BROKEN,
2 usage. A label below REVIEWED is not broken. Global: --repo <path> (default: the git repo of the current directory).
"""

import argparse
import sys

from . import commands as C
from . import jobs as J
from . import session as SE
from .core import EXIT_USAGE, Usage, Workspace


def parser():
    ap = argparse.ArgumentParser(prog="agenteda", description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--repo", help="repo path (default: the git repo of the current directory)")
    ap.add_argument("--json", action="store_true", help="one JSON object (schema agenteda.<cmd>/1)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status")
    s.add_argument("--brief", action="store_true", help="10 lines or fewer (SessionStart); resumes stalled jobs")

    s = sub.add_parser("verify")
    s.add_argument("--ci", action="store_true", help="Blocks: tools/preflight.py (CI's steps)")
    s.add_argument("args", nargs="*")

    s = sub.add_parser("review")
    rs = s.add_subparsers(dest="action", required=True)
    rl = rs.add_parser("list")
    g = rl.add_mutually_exclusive_group()
    g.add_argument("--by-cause", action="store_true")
    g.add_argument("--layout-critical", action="store_true")
    g.add_argument("--feeds", action="store_true")
    sw = rs.add_parser("show")
    sw.add_argument("target", nargs="?", help="Part or Part:key")
    sw.add_argument("--block", help="a bench: only the rows its analysis reads")
    sw.add_argument("--pdf", help="the person's datasheet link or file path (one part)")
    sw.add_argument("--open", choices=["auto", "none"], default="auto", help="open the images (macOS: Safari; $AGENTEDA_VIEWER names another app, or none)")
    sw.add_argument("--max-open", type=int, default=1)  # one image per row: viewers bog down on piles of windows
    for name in ("start", "pr"):
        rp = rs.add_parser(name)
        rp.add_argument("--who", help="GitHub login (default: gh api user)")
        if name == "start":
            rp.add_argument("--date", help=argparse.SUPPRESS)  # YYYY-MM-DD for the branch name (tests)

    s = sub.add_parser("part")
    ps = s.add_subparsers(dest="action", required=True)
    for name in ("new", "quick"):
        p = ps.add_parser(name)
        p.add_argument("mfr")
        p.add_argument("value")
        p.add_argument("--datasheet-url", required=True)
        p.add_argument("--stock-footprint", metavar="LIB:NAME")
        p.add_argument("--kicad-footprints", metavar="DIR")
        if name == "quick":
            p.add_argument("--pdf", help="local datasheet PDF: check the symbol's pins against its pin table")
    p = ps.add_parser("status")
    p.add_argument("values", nargs="+")

    s = sub.add_parser("jobs")
    s.add_argument("action", nargs="?", default="list", choices=["list", "start", "resume", "_run"])
    s.add_argument("kind", nargs="?")
    s.add_argument("value", nargs="?")

    s = sub.add_parser("show")
    s.add_argument("bench")
    s.add_argument("what", nargs="?", default="sheets", choices=["sheets", "pdf", "report"])
    s.add_argument("--no-open", action="store_true", help="do not open the browser")
    sub.add_parser("doctor")
    return ap


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        ws = Workspace(a.repo)
        if a.cmd == "jobs" and a.action == "_run":
            return J.run(ws, a.kind)
        if a.cmd == "status":
            r = C.status(ws, a)
            if a.brief:
                print("\n".join(r.text(limit=7).splitlines()[:10]) if not a.json else "")
                return 0 if not a.json else r.emit(True)
        elif a.cmd == "verify":
            r = C.verify(ws, a)
        elif a.cmd == "review":
            r = {"show": C.review_show, "list": C.review_list, "start": SE.start, "pr": SE.pr}[a.action](ws, a)
        elif a.cmd == "part":
            if a.action == "status":
                if ws.kind == "blocks":
                    ws.root, ws.kind = ws.parts, "parts"
                r = C.part_status(ws, a)
            else:
                r = C.part_new(ws, a, quick=a.action == "quick")
        elif a.cmd == "jobs":
            r = C.jobs_cmd(ws, a)
        elif a.cmd == "show":
            r = C.show(ws, a)
        elif a.cmd == "doctor":
            r = C.doctor(ws, a)
        return r.emit(a.json)
    except Usage as e:
        print(f"agenteda: {e}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
