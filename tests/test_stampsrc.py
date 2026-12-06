"""Stamps from Parts main (plugin/cli/agenteda/stampsrc.py; docs/workspace.md rule 8): fetch and cache main's review/
tree by commit; offline, the last cache with a WARN giving age and SHA; never a failure. Real git, a local bare origin."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugin" / "cli"))
from agenteda import stampsrc as S  # noqa: E402


def git(d, *a):
    return subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c", "user.name=t", *a], capture_output=True,
                          text=True, check=True).stdout.strip()


class MainTree(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        up = root / "upstream"  # stands for Parts main on GitHub
        (up / "review/Acme/P1/stamps").mkdir(parents=True)
        (up / "review/Acme/P1/stamps/alice.toml").write_text('[stamp."iq"]\nhash = "0123456789ab"\n')
        git(root, "init", "-q", "-b", "main", str(up))
        git(up, "add", "-A")
        git(up, "commit", "-qm", "one")
        self.origin = root / "AgentEDA-Parts.git"
        git(root, "clone", "-q", "--bare", str(up), str(self.origin))
        git(up, "remote", "add", "origin", str(self.origin))
        self.up = up
        self.parts = root / "parts"
        git(root, "clone", "-q", str(self.origin), str(self.parts))
        env = mock.patch.dict(os.environ, {"AGENTEDA_CACHE": str(root / "cache")})
        env.start()
        self.addCleanup(env.stop)

    def push(self, login):
        (self.up / f"review/Acme/P1/stamps/{login}.toml").write_text("")
        git(self.up, "add", "-A")
        git(self.up, "commit", "-qm", login)
        git(self.up, "push", "-q", "origin", "main")

    def test_fetches_main_and_caches_by_sha(self):
        self.push("bob")  # on main after the clone: only a fetch sees it
        env, warn, src = S.main_tree(self.parts)
        sha = git(self.origin, "rev-parse", "main")
        self.assertIsNone(warn)
        self.assertEqual((src["from"], src["sha"], env["AGENTEDA_STAMPS_SHA"]), ("main", sha, sha))
        tree = Path(env["AGENTEDA_STAMPS_FROM"])
        self.assertEqual(sorted(p.name for p in (tree / "review/Acme/P1/stamps").iterdir()), ["alice.toml", "bob.toml"])
        self.push("carol")
        env2, _, _ = S.main_tree(self.parts)
        self.assertNotEqual(env2["AGENTEDA_STAMPS_FROM"], str(tree))
        self.assertFalse(tree.exists())  # the old tree is pruned

    def test_offline_uses_last_cache_with_warn(self):
        env, _, src = S.main_tree(self.parts)
        self.origin.rename(self.origin.with_suffix(".gone"))
        env2, warn, src2 = S.main_tree(self.parts)
        self.assertEqual(env2, env)
        self.assertRegex(warn, rf"^WARN: offline: stamps from Parts main {src['sha'][:12]}, fetched \d+ min ago$")
        self.assertEqual(src2["sha"], src["sha"])

    def test_offline_without_cache_reads_the_checkout(self):
        self.origin.rename(self.origin.with_suffix(".gone"))
        env, warn, src = S.main_tree(self.parts)
        self.assertEqual((env, src["from"]), ({}, "checkout"))
        self.assertIn("no cache", warn)

    def test_offline_with_cache_gone_says_so(self):
        env, _, src = S.main_tree(self.parts)
        import shutil
        shutil.rmtree(env["AGENTEDA_STAMPS_FROM"])
        self.origin.rename(self.origin.with_suffix(".gone"))
        env2, warn, src2 = S.main_tree(self.parts)
        self.assertEqual((env2, src2["from"]), ({}, "checkout"))
        self.assertIn("cache is gone", warn)

    def test_main_without_review_tree(self):
        git(self.up, "rm", "-rq", "review")
        git(self.up, "commit", "-qm", "old library")
        git(self.up, "push", "-q", "origin", "main")
        env, warn, src = S.main_tree(self.parts)
        self.assertEqual((env, src["from"]), ({}, "checkout"))
        self.assertIn("no review/", warn)


if __name__ == "__main__":
    unittest.main()
