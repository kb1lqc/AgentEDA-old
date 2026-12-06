"""agenteda review start / review pr: one review session, one stamp-only PR (plugin/cli/agenteda/session.py).
Real git with a local bare origin; a fake `gh` on PATH records what it was asked; a stub lib.stamps writes stamp files
the way the library does (merged_text: entries sorted, revokes kept)."""

import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cli import make_parts, run, sh  # noqa: E402

STAMPS_STUB = '''
import tomllib
from pathlib import Path


def _q(s):
    return '"' + str(s).replace("\\\\", "\\\\\\\\").replace('"', '\\\\"') + '"'


def merged_text(path, entries):
    path = Path(path)
    old = tomllib.loads(path.read_text()) if path.is_file() and path.read_text().strip() else {}
    rows = {k: (e["hash"], e["date"], False) for k, e in (old.get("stamp") or {}).items()}
    rows.update(entries)
    text = f"# Human stamps by {path.stem}\\n"
    for k in sorted(rows):
        text += f'\\n[stamp."{k}"]\\nhash = "{rows[k][0]}"\\ndate = "{rows[k][1]}"\\n'
    for k, e in sorted((old.get("revoke") or {}).items()):
        text += f'\\n[revoke."{k}"]\\ntarget = "{e["target"]}"\\nreason = {_q(e["reason"])}\\n'
    return text
'''

FAKE_GH = '''#!/bin/sh
echo "$@" >> "$GH_LOG"
case "$1 $2" in
  "api user") echo alice ;;
  "pr view") exit 1 ;;
  "pr create") echo "https://github.com/OWNER/AgentEDA-Parts/pull/7" ;;
esac
'''


def git(d, *a):
    return subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c", "user.name=t", *a], capture_output=True,
                          text=True, check=True).stdout


class Session(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.parts = make_parts(root)
        (self.parts / "lib" / "stamps.py").write_text(STAMPS_STUB)
        (self.parts / "review" / "Acme" / "P1").mkdir(parents=True)
        (self.parts / "review" / "Acme" / "P1" / "review.toml").write_text("[inputs]\n")
        git(self.parts, "add", "-A")
        git(self.parts, "commit", "-qm", "library")
        self.origin = root / "origin.git"
        sh("git", "clone", "-q", "--bare", str(self.parts), str(self.origin))
        git(self.parts, "remote", "add", "origin", str(self.origin))
        git(self.parts, "fetch", "-q", "origin")
        bindir = root / "bin"
        bindir.mkdir()
        (bindir / "gh").write_text(FAKE_GH)
        os.chmod(bindir / "gh", 0o755)
        self.gh_log = root / "gh.log"
        self.env = {"PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}", "GH_LOG": str(self.gh_log),
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                    "GIT_COMMITTER_EMAIL": "t@t"}

    def cli(self, *args):
        return run(self.parts, *args, env=self.env)

    def stamp(self, d, key, h="0123456789ab", login="alice", date="2026-12-06"):
        """What an approved tools/stamp.py run leaves: the person's own stamp file."""
        f = d / "review" / "Acme" / "P1" / "stamps" / f"{login}.toml"
        f.parent.mkdir(parents=True, exist_ok=True)
        old = f.read_text() if f.is_file() else "# Human stamps by alice\n"
        f.write_text(old + f'\n[stamp."{key}"]\nhash = "{h}"\ndate = "{date}"\n')

    def test_start_then_pr_opens_one_stamp_only_pr(self):
        rc, out, err = self.cli("review", "start", "--date", "2026-12-06")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("new session branch review/alice-20261206 from origin/main", out)
        self.assertEqual(git(self.parts, "rev-parse", "--abbrev-ref", "HEAD").strip(), "review/alice-20261206")
        self.stamp(self.parts, "iq")
        self.stamp(self.parts, "vos")
        rc, out, err = self.cli("review", "pr")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("opened https://github.com/OWNER/AgentEDA-Parts/pull/7", out)
        self.assertIn("P1:iq", out)
        pushed = git(self.origin, "diff", "--name-only", "main", "review/alice-20261206").split()
        self.assertEqual(pushed, ["review/Acme/P1/stamps/alice.toml"])  # the person's own stamp file, nothing else
        created = [ln for ln in self.gh_log.read_text().splitlines() if ln.startswith("pr create")]
        self.assertEqual(len(created), 1)
        self.assertIn("--title Stamps by alice: P1", created[0])
        rc, out, _ = self.cli("review", "start", "--date", "2026-12-06")  # same day: the same session
        self.assertIn("already on review/alice-20261206", out)

    def test_pr_refuses_anything_but_own_stamp_files(self):
        self.cli("review", "start", "--date", "2026-12-06")
        self.stamp(self.parts, "iq")
        self.stamp(self.parts, "iq", login="bob")  # someone else's file
        (self.parts / "components" / "Acme" / "P1" / "component.toml").write_text('[part]\nvalue = "P1x"\n')
        rc, out, _ = self.cli("review", "pr")
        self.assertEqual(rc, 1, out)
        self.assertIn("not only alice's stamp files changed: components/Acme/P1/component.toml, "
                      "review/Acme/P1/stamps/bob.toml", out)
        self.assertNotIn("review/alice-20261206", git(self.origin, "branch"))  # nothing pushed
        self.assertFalse(self.gh_log.is_file() and "pr create" in self.gh_log.read_text())

    def test_start_refuses_a_dirty_tree(self):
        (self.parts / "components" / "Acme" / "P1" / "component.toml").write_text('[part]\nvalue = "dirty"\n')
        rc, out, _ = self.cli("review", "start")
        self.assertEqual(rc, 1, out)
        self.assertIn("uncommitted changes", out)
        self.assertEqual(git(self.parts, "rev-parse", "--abbrev-ref", "HEAD").strip(), "main")

    def test_main_moved_under_own_file_is_merged_by_union(self):
        """Another session of the same person merged first: the rebase conflict on their own file is a union."""
        self.cli("review", "start", "--date", "2026-12-06")
        self.stamp(self.parts, "iq", date="2026-12-06")
        other = Path(self.tmp.name) / "other"
        sh("git", "clone", "-q", str(self.origin), str(other))
        self.stamp(other, "vos", h="aaaaaaaaaaaa", date="2026-12-05")
        git(other, "add", "-A")
        git(other, "commit", "-qm", "earlier session")
        git(other, "push", "-q", "origin", "HEAD:main")
        rc, out, err = self.cli("review", "pr")
        self.assertEqual(rc, 0, out + err)
        text = git(self.origin, "show", "review/alice-20261206:review/Acme/P1/stamps/alice.toml")
        self.assertEqual(sorted(tomllib.loads(text)["stamp"]), ["iq", "vos"])
        self.assertEqual(git(self.origin, "diff", "--name-only", "main", "review/alice-20261206").split(),
                         ["review/Acme/P1/stamps/alice.toml"])

    def test_runs_only_in_the_library(self):
        from test_cli import make_blocks
        blocks = make_blocks(Path(self.tmp.name) / "b")
        rc, out, err = run(blocks, "review", "pr", env=self.env)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("library working copy", out + err)


if __name__ == "__main__":
    unittest.main()
