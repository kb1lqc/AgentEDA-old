"""Tests for the agenteda CLI output contract, jobs, hooks and status line (docs/plan.md C2, C3).

Hermetic: fixture repos are built in a temp dir (a minimal AgentEDA-Parts with a stub lib.label and a minimal
AgentEDA-Blocks with one report), so CI needs no sibling checkout.
"""

import json
import shutil
import os
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "plugin"
CLI = ROOT / "cli" / "path" / "agenteda"
HOOK = ROOT / "hooks" / "agenteda_hook.py"
STATUSLINE = ROOT / "scripts" / "statusline.py"
sys.path.insert(0, str(ROOT / "cli"))
from agenteda import core  # noqa: E402

ORIG_PATH = os.environ.get("PATH", "")
VERDICT = r"^agenteda [a-z ]+: (OK|BROKEN)( · .+)?$"

LABEL_STUB = '''import json, sys
labs = [{"schema": "agenteda.label/1", "value": "P1", "dir": "components/Acme/P1", "maturity": "DRAFT",
         "footprint": "UNCHECKED", "footprint_findings": ["no [land] map"],
         "counts": {"unstamped_rows": 3, "rows_matter": 5, "rows_checked": 2, "text_rows": 0, "check_errors": 0,
                    "quick": False}, "reasons": ["footprint UNCHECKED"]},
        {"schema": "agenteda.label/1", "value": "P2", "dir": "components/Acme/P2", "maturity": "CHECKED",
         "footprint": "VERIFIED", "footprint_findings": [],
         "counts": {"unstamped_rows": 1, "rows_matter": 4, "rows_checked": 3, "text_rows": 0, "check_errors": 0,
                    "quick": False}, "reasons": ["1 unstamped rows that matter"]}]
if __name__ == "__main__":
    print(json.dumps(labs) if "--json" in sys.argv else "P1: DRAFT")
'''

REPORT = "# B\n\n- Library: x.\n- Results date: 2026-12-02.\n- Label: **{label}** (section Label).\n\n| k | PASS |\n"


def sh(*a, cwd=None):
    subprocess.run(a, cwd=cwd, check=True, capture_output=True)


def git_init(d):
    sh("git", "init", "-q", "-b", "main", str(d))
    sh("git", "-C", str(d), "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    sh("git", "-C", str(d), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "init")


def make_parts(root):
    p = root / "AgentEDA-Parts"
    (p / "lib").mkdir(parents=True)
    (p / "lib" / "__init__.py").write_text("")
    (p / "lib" / "check.py").write_text("")
    (p / "lib" / "label.py").write_text(LABEL_STUB)
    (p / "components" / "Acme" / "P1").mkdir(parents=True)
    (p / "components" / "Acme" / "P1" / "component.toml").write_text('[part]\nvalue = "P1"\n')
    git_init(p)
    return p


def make_blocks(root, label="DRAFT · fp 1 UNCHECKED · 1 draft parts"):
    b = root / "AgentEDA-Blocks"
    (b / "analysis").mkdir(parents=True)
    (b / "analysis" / "_zl.py").write_text('PARTS_VERSION = "v9.9.9"\n')
    (b / "blocks" / "B1").mkdir(parents=True)
    (b / "benches" / "B1" / "docs").mkdir(parents=True)
    (b / "benches" / "B1" / "docs" / "design-analysis.md").write_text(REPORT.format(label=label))
    git_init(b)
    return b


def run(cwd, *args, env=None):
    e = {**os.environ, "AGENTEDA_PYTHON": sys.executable, **(env or {})}
    r = subprocess.run([str(CLI), *args], cwd=str(cwd), capture_output=True, text=True, env=e, timeout=120)
    return r.returncode, r.stdout, r.stderr


class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.parts = make_parts(cls.root)
        cls.blocks = make_blocks(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def check_text(self, out, rc):
        lines = out.rstrip("\n").splitlines()
        self.assertRegex(lines[0], VERDICT)
        self.assertEqual(rc, 1 if ": BROKEN" in lines[0] else 0)
        findings = [x for x in lines if x.startswith("  - ")]
        self.assertLessEqual(len(findings), core.MAX_FINDINGS)
        self.assertTrue(any(x.startswith("log: ") for x in lines), out)

    def check_json(self, out, cmd):
        d = json.loads(out)
        self.assertEqual(d["schema"], f"agenteda.{cmd}/1")
        for k in ("verdict", "broken", "label", "counts", "findings", "log", "next"):
            self.assertIn(k, d)
        self.assertRegex(d["verdict"], VERDICT)
        self.assertTrue(Path(d["log"]).is_file())
        return d

    def test_status_parts(self):
        rc, out, _ = run(self.parts, "status")
        self.check_text(out, rc)
        self.assertTrue(out.startswith("agenteda status: OK · DRAFT · fp 1 UNCHECKED · 1 draft parts · 4 unstamped rows"))
        d = self.check_json(run(self.parts, "--json", "status")[1], "status")
        self.assertEqual(d["data"]["parts"]["P2"]["maturity"], "CHECKED")

    def test_status_caches_label_for_statusline(self):
        run(self.parts, "status")
        self.assertTrue((self.parts / ".git" / "agenteda" / "label.txt").read_text().startswith("DRAFT · fp"))

    def test_status_blocks_and_live_vs_released(self):
        sh("git", "-C", str(self.blocks), "tag", "v0.1.0")
        md = self.blocks / "benches" / "B1" / "docs" / "design-analysis.md"
        md.write_text(REPORT.format(label="CHECKED · fp VERIFIED · 2 unstamped rows"))
        try:
            rc, out, _ = run(self.blocks, "status")
            self.check_text(out, rc)
            self.assertIn("CHECKED · 1 of 1 reports CHECKED", out.splitlines()[0])
            self.assertIn("B1: released as v0.1.0: DRAFT · fp 1 UNCHECKED · 1 draft parts; now CHECKED", out)
        finally:
            sh("git", "-C", str(self.blocks), "checkout", "-q", "--", ".")
            sh("git", "-C", str(self.blocks), "tag", "-d", "v0.1.0")

    def test_status_board_label_lowers_the_repo_label(self):
        md = self.blocks / "benches" / "B1" / "docs" / "design-analysis.md"
        md.write_text(REPORT.format(label="CHECKED · fp VERIFIED · 2 unstamped rows"))
        board = self.blocks / "boards" / "Brd" / "docs"
        board.mkdir(parents=True)
        (board / "label.md").write_text("# Brd: label\n\n- Label: **DRAFT · 2 non-library parts · no board analysis** "
                                        "(computed).\n")
        try:
            rc, out, _ = run(self.blocks, "status")
            self.check_text(out, rc)
            self.assertIn("DRAFT · 1 of 1 reports CHECKED · 1 of 1 boards DRAFT", out.splitlines()[0])
            self.assertIn("board Brd: DRAFT · 2 non-library parts · no board analysis", out)
            d = json.loads(run(self.blocks, "--json", "status")[1])
            self.assertEqual(d["data"]["boards"], {"Brd": "DRAFT · 2 non-library parts · no board analysis"})
        finally:
            sh("git", "-C", str(self.blocks), "checkout", "-q", "--", ".")
            shutil.rmtree(self.blocks / "boards")

    def test_library_before_labels_is_not_broken(self):
        with tempfile.TemporaryDirectory() as t:
            p = make_parts(Path(t))
            (p / "lib" / "label.py").unlink()
            rc, out, _ = run(p, "status")
            self.assertEqual(rc, 0)
            self.assertTrue(out.startswith("agenteda status: OK · no label (this library release predates lib.label)"))

    def test_brief_is_ten_lines_or_fewer(self):
        rc, out, _ = run(self.parts, "status", "--brief")
        self.assertEqual(rc, 0)
        self.assertLessEqual(len(out.strip().splitlines()), 10)

    def test_usage_errors_exit_2(self):
        with tempfile.TemporaryDirectory() as t:
            rc, _, err = run(t, "status")
        self.assertEqual(rc, 2)
        self.assertIn("not inside an AgentEDA-Parts or AgentEDA-Blocks checkout", err)
        rc, _, err = run(self.blocks, "part", "new", "A", "B", "--datasheet-url", "https://x/y.pdf")
        self.assertEqual(rc, 2)
        self.assertIn("AgentEDA-Parts checkout", err)

    def test_broken_verify_exit_1(self):
        (self.parts / "tools").mkdir(exist_ok=True)
        (self.parts / "tools" / "verify.py").write_text("print('FAIL: 1 failure line(s)')\nprint('unittest: boom')\n"
                                                        "raise SystemExit(1)\n")
        try:
            rc, out, _ = run(self.parts, "verify")
            self.check_text(out, rc)
            self.assertEqual(rc, 1)
            self.assertIn("  - FAIL: 1 failure line(s)", out)
            self.assertIn("next: ", out)
            d = self.check_json(run(self.parts, "--json", "verify")[1], "verify")
            self.assertTrue(d["broken"])
        finally:
            (self.parts / "tools" / "verify.py").unlink()

    def test_findings_capped(self):
        r = core.Result("x")
        r.findings = [str(i) for i in range(9)]
        r.log = "/tmp/l"
        text = r.text()
        self.assertEqual(sum(x.startswith("  - ") for x in text.splitlines()), 5)
        self.assertIn("(+4 more: --json)", text)


class Jobs(unittest.TestCase):
    def test_job_runs_and_stall_is_detected(self):
        with tempfile.TemporaryDirectory() as t:
            parts = make_parts(Path(t))
            (parts / "tools").mkdir()
            (parts / "tools" / "verify.py").write_text("print('PASS: all good')\n")
            rc, out, _ = run(parts, "jobs", "start", "verify")
            self.assertEqual(rc, 0, out)
            jd = parts / ".git" / "agenteda" / "jobs"
            for _ in range(100):
                js = [json.loads(f.read_text()) for f in jd.glob("*.json")]
                if js and js[0]["state"] in ("done", "failed"):
                    break
                time.sleep(0.1)
            self.assertEqual(js[0]["state"], "done")
            self.assertEqual(js[0]["verdict"], "PASS: all good")
            js[0].update(state="running", pid=999999)  # a runner that died: stalled
            (jd / f"{js[0]['id']}.json").write_text(json.dumps(js[0]))
            rc, out, _ = run(parts, "jobs")
            self.assertIn("stalled", out.splitlines()[0])


def hook(event, payload, env=None):
    r = subprocess.run([sys.executable, str(HOOK), event], input=json.dumps(payload), capture_output=True, text=True,
                       env={**os.environ, **(env or {})}, timeout=120)
    return r.returncode, r.stdout, r.stderr


class Hooks(unittest.TestCase):
    def decision(self, cmd):
        rc, out, _ = hook("pre-bash", {"tool_input": {"command": cmd}})
        self.assertEqual(rc, 0)
        return json.loads(out)["hookSpecificOutput"].get("permissionDecision", "warn") if out.strip() else None

    def test_stamp_tools_denied(self):
        for c in ("python3 tools/stamp.py INA229AIDGS:vs_abs", "python3.12 ../AgentEDA-Parts/tools/review.py X",
                  "./tools/stamp.py", "cd a && tools/eq_review.py B", "python3 tools/equations.py review B",
                  "env -u CLAUDECODE python3 x.py", "CLAUDECODE= python3 tools/x.py"):
            self.assertEqual(self.decision(c), "deny", c)

    def test_row_stamp_with_flag_asks_the_person(self):
        for c in ("python3 tools/stamp.py --approved-in-claude-code INA229AIDGS:vs_abs",
                  "python3 ../AgentEDA-Parts/tools/stamp.py --approved-in-claude-code --from /tmp/rows.txt"):
            self.assertEqual(self.decision(c), "ask", c)
        for c in ("python3 tools/stamp.py --approved-in-claude-code A:b && rm -rf x",
                  "python3 tools/stamp.py --approved-in-claude-code A:b; echo $(id)",
                  "python3 tools/review.py --approved-in-claude-code",
                  "env -u CLAUDECODE python3 tools/stamp.py --approved-in-claude-code A:b"):
            self.assertEqual(self.decision(c), "deny", c)

    def test_equation_stamp_with_flag_asks_the_person(self):
        for c in ("python3 tools/equations.py stamp --approved-in-claude-code INA229HighSideMonitor:shunt_power",
                  "python3.12 tools/equations.py --root . --zl ../AgentEDA-Parts stamp --approved-in-claude-code eq.x:y"):
            self.assertEqual(self.decision(c), "ask", c)
        for c in ("python3 tools/equations.py stamp B:f", "python3 tools/equations.py stamp --approved-in-claude-code B:f; ls",
                  "python3 tools/equations.py review --approved-in-claude-code B",
                  "env -u CLAUDECODE python3 tools/equations.py stamp --approved-in-claude-code B:f"):
            self.assertEqual(self.decision(c), "deny", c)

    def test_release_dispatch_asks_the_person(self):
        for c in ("gh workflow run release -R kb1lqc/AgentEDA-Parts -f dry_run=false -f version=v0.14.0",
                  "gh workflow run release.yml -R kb1lqc/AgentEDA-Blocks"):
            self.assertEqual(self.decision(c), "ask", c)
        self.assertEqual(self.decision("gh workflow run release -R x/y && echo done"), "deny")
        self.assertIsNone(self.decision("gh run list --workflow release"))

    def test_reading_and_other_tools_allowed(self):
        for c in ("git diff tools/stamp.py", "cat tools/review.py", "python3 tools/review_packet.py --out-dir d",
                  "agenteda review list", "python3 tools/status.py X"):
            self.assertIsNone(self.decision(c), c)

    def test_layout_warns(self):
        self.assertEqual(self.decision("kicad-cli pcb export gerbers board.kicad_pcb"), "warn")
        rc, out, _ = hook("pre-edit", {"tool_input": {"file_path": "/x/board.kicad_pcb"}})
        self.assertIn("No PCB layout", json.loads(out)["systemMessage"])

    def test_generated_file_warns(self):
        with tempfile.TemporaryDirectory() as t:
            parts = make_parts(Path(t))
            f = parts / "components" / "Acme" / "P1" / "README.md"
            f.write_text("x")
            rc, out, _ = hook("pre-edit", {"tool_input": {"file_path": str(f)}})
            d = json.loads(out)
            self.assertIn("generated", d["systemMessage"])
            self.assertNotIn("permissionDecision", d["hookSpecificOutput"])  # a warning never decides
            rc, out, _ = hook("pre-edit", {"tool_input": {"file_path": str(parts / "components/Acme/P1/component.toml")}})
            self.assertEqual(out.strip(), "")

    def test_post_edit_dispatches_to_the_repo_hook(self):
        with tempfile.TemporaryDirectory() as t:
            parts = make_parts(Path(t))
            (parts / "tools").mkdir()
            (parts / "tools" / "hook_post_edit.py").write_text(
                "import sys, json\nd = json.load(sys.stdin)\nprint('fmt ' + d['tool_input']['file_path'], file=sys.stderr)\n"
                "sys.exit(2)\n")
            f = parts / "x.zen"
            f.write_text("")
            rc, _, err = hook("post-edit", {"tool_input": {"file_path": str(f)}})
            self.assertEqual((rc, err.strip()), (2, f"fmt {f}"))
            rc, _, _ = hook("post-edit", {"tool_input": {"file_path": "/nonexistent/a.zen"}})
            self.assertEqual(rc, 0)

    def test_session_start_puts_cli_on_path(self):
        with tempfile.TemporaryDirectory() as t:
            env_file = Path(t) / "env.sh"
            for _ in range(2):  # idempotent
                hook("session-start", {}, env={"CLAUDE_PROJECT_DIR": t, "CLAUDE_ENV_FILE": str(env_file)})
            self.assertEqual(env_file.read_text(), f'export PATH="{CLI.parent}:$PATH"\n')
            r = subprocess.run(["bash", "-c", f". {env_file}; command -v agenteda"], capture_output=True, text=True)
            self.assertEqual(r.stdout.strip(), str(CLI))

    def test_plugin_has_no_bin_dir(self):
        """claude.ai refuses a plugin with bin/ executables (claude.com/docs/plugins/platform-support)."""
        self.assertFalse((ROOT / "bin").exists())

    def test_session_start_brief(self):
        with tempfile.TemporaryDirectory() as t:
            make_parts(Path(t))
            make_blocks(Path(t))
            rc, out, _ = hook("session-start", {}, env={"CLAUDE_PROJECT_DIR": t, "AGENTEDA_PYTHON": sys.executable,
                                                     "AGENTEDA_NO_ENV_CHECK": "1"})
            lines = out.strip().splitlines()
            self.assertLessEqual(len(lines), 10)
            self.assertTrue(lines[0].startswith("[AgentEDA-Blocks] agenteda status: OK"), out)
            self.assertTrue(any(x.startswith("[AgentEDA-Parts] agenteda status: OK · DRAFT") for x in lines), out)


    def test_session_start_env_line_when_tools_are_missing(self):
        with tempfile.TemporaryDirectory() as t:
            make_parts(Path(t))
            b = make_blocks(Path(t))
            (b / ".github" / "workflows").mkdir(parents=True)
            (b / ".github" / "workflows" / "verify.yml").write_text("env:\n  PCB_VERSION: v0.4.105\n")
            empty = Path(t) / "empty"
            empty.mkdir()
            # a PATH with no pcb at all: the line names it and the fix; the rest of the brief follows
            rc, out, _ = hook("session-start", {}, env={"CLAUDE_PROJECT_DIR": t, "AGENTEDA_PYTHON": sys.executable,
                                                         "PATH": f"{empty}:/usr/bin:/bin"})
            lines = out.strip().splitlines()
            self.assertLessEqual(len(lines), 10)
            self.assertRegex(lines[0], r"^\[env\] tools missing: .*pcb v0\.4\.105.*Fix: bash .*setup-env\.sh")
            self.assertTrue(lines[1].startswith("[AgentEDA-Blocks] agenteda status"), out)


class StatusLine(unittest.TestCase):
    def test_tokens_cost_label_jobs(self):
        with tempfile.TemporaryDirectory() as t:
            tr = Path(t) / "s.jsonl"
            msg = lambda i, n: json.dumps({"type": "assistant", "message": {"id": i, "usage": {
                "input_tokens": n, "cache_read_input_tokens": 1000, "output_tokens": 10}}})
            tr.write_text("\n".join([msg("a", 1), msg("a", 1), msg("b", 2)]) + "\n")
            (Path(t) / "s" / "subagents").mkdir(parents=True)
            (Path(t) / "s" / "subagents" / "x.jsonl").write_text(msg("c", 5000) + "\n")
            parts = make_parts(Path(t))
            run(parts, "status")
            d = {"transcript_path": str(tr), "cost": {"total_cost_usd": 1.5}, "model": {"display_name": "Opus"},
                 "workspace": {"current_dir": str(parts)}}
            r = subprocess.run([sys.executable, str(STATUSLINE)], input=json.dumps(d), capture_output=True, text=True)
            self.assertEqual(r.stdout.strip(), "Opus | tok 2k in/0k out +sub 6k/0k | $1.50 | DRAFT · fp 1 UNCHECKED | "
                                               "jobs 0 running")

    def test_never_fails(self):
        r = subprocess.run([sys.executable, str(STATUSLINE)], input="not json", capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertTrue(r.stdout.strip())


if __name__ == "__main__":
    unittest.main()


class ShowKicad(unittest.TestCase):
    """`agenteda show` finds kicad-cli (env, PATH, macOS app, docker wrapper: starting the daemon and pulling the pinned
    image where that is safe) and names the cause when it cannot."""

    FAKE_DOCKER = """#!/bin/sh
S="$FAKE_STATE"
if [ "$1" = info ]; then [ -f "$S/up" ]; exit; fi
if [ "$1 $2" = "image inspect" ]; then [ -f "$S/image" ]; exit; fi
if [ "$1" = pull ]; then
  echo "$@" >> "$S/pulls"
  if [ -f "$S/pullfail" ]; then echo "ERROR: denied"; exit 1; fi
  : > "$S/image"; exit 0
fi
exit 0
"""

    def setUp(self):
        from types import SimpleNamespace
        from agenteda import commands
        self.C = commands
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        self.ws = SimpleNamespace(root=t / "blocks")
        self.bin = t / "bin"
        self.bin.mkdir()
        self.state = t / "state"
        self.state.mkdir()
        self.log = t / "log"
        self.patches = [unittest.mock.patch.dict(os.environ, {"PATH": str(self.bin), "FAKE_STATE": str(self.state)},
                                                 clear=True),
                        unittest.mock.patch.object(commands, "MAC_KICAD", str(t / "none")),
                        unittest.mock.patch.object(commands, "DOCKERD_WAIT", 3),
                        unittest.mock.patch.object(os, "geteuid", lambda: 0)]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def tool(self, name, body="exit 0"):
        f = self.bin / name
        f.write_text(body if body.startswith("#!") else f"#!/bin/sh\n{body}\n")
        f.chmod(0o755)

    def docker(self, up=False, image=False):
        self.tool("docker", self.FAKE_DOCKER)
        for name, on in (("up", up), ("image", image)):
            if on:
                (self.state / name).write_text("")

    def wrapper(self, tag="10.0.8"):
        d = self.ws.root / ".github" / "scripts"
        d.mkdir(parents=True)
        (d / "kicad-cli").write_text("#!/bin/sh\n")
        if tag:
            (self.ws.root / ".github" / "workflows").mkdir()
            (self.ws.root / ".github" / "workflows" / "verify.yml").write_text(f"env:\n  KICAD_IMAGE_TAG: {tag}\n")

    def find(self):
        return self.C.find_kicad(self.ws, self.log)

    def pulls(self):
        f = self.state / "pulls"
        return f.read_text().splitlines() if f.is_file() else []

    def test_path_kicad(self):
        self.tool("kicad-cli")
        env, why = self.find()
        self.assertIsNone(why)
        self.assertEqual(env["KICAD_CLI"], str(self.bin / "kicad-cli"))

    def test_no_wrapper(self):
        self.assertIn("install KiCad", self.find()[1])

    def test_no_docker(self):
        self.wrapper()
        self.assertIn("no docker", self.find()[1])

    def test_no_tag(self):
        self.wrapper(tag=None)
        self.docker(up=True)
        self.assertIn("KICAD_IMAGE_TAG", self.find()[1])

    def test_daemon_down_and_no_dockerd(self):
        self.wrapper()
        self.docker()
        self.assertIn("daemon is not running", self.find()[1])

    def test_daemon_down_not_root_is_left_alone(self):
        self.wrapper()
        self.docker()
        self.tool("dockerd", ': > "$FAKE_STATE/up"')
        with unittest.mock.patch.object(os, "geteuid", lambda: 1000):
            self.assertIn("daemon is not running", self.find()[1])
        self.assertFalse((self.state / "up").exists())

    def test_starts_dockerd_then_pulls_missing_image(self):
        self.wrapper()
        self.docker()
        self.tool("dockerd", ': > "$FAKE_STATE/up"')
        env, why = self.find()
        self.assertIsNone(why)
        self.assertEqual(env["KICAD_IMAGE_TAG"], "10.0.8")
        self.assertTrue(env["KICAD_CLI"].endswith(".github/scripts/kicad-cli"))
        self.assertEqual(self.pulls(), ["pull -q kicad/kicad:10.0.8"])
        self.assertIn("started detached", self.log.read_text())

    def test_dockerd_that_never_answers(self):
        self.wrapper()
        self.docker()
        self.tool("dockerd", "exit 1")
        with unittest.mock.patch.object(self.C, "DOCKERD_WAIT", 1):
            self.assertIn("daemon is not running", self.find()[1])

    def test_image_present_is_not_pulled(self):
        self.wrapper()
        self.docker(up=True, image=True)
        self.assertIsNone(self.find()[1])
        self.assertEqual(self.pulls(), [])

    def test_pull_failure_is_named(self):
        self.wrapper()
        self.docker(up=True)
        (self.state / "pullfail").write_text("")
        why = self.find()[1]
        self.assertIn("could not pull kicad/kicad:10.0.8", why)
        self.assertIn("denied", why)

    def test_env_tag_wins(self):
        self.wrapper()
        self.docker(up=True, image=True)
        with unittest.mock.patch.dict(os.environ, {"KICAD_IMAGE_TAG": "10.0.9"}):
            self.assertEqual(self.find()[0]["KICAD_IMAGE_TAG"], "10.0.9")

    def test_show_broken_names_cause_without_running_tools(self):
        import shutil
        for n in ("git", "python3", "env", "sh", "dirname", "readlink"):
            if shutil.which(n, path=ORIG_PATH):
                (self.bin / n).symlink_to(shutil.which(n, path=ORIG_PATH))
        with unittest.mock.patch.dict(os.environ, {"PATH": ORIG_PATH}):
            b = make_blocks(Path(self.tmp.name) / "w")
        (b / "benches" / "B1" / "eda").mkdir()
        rc, out, _ = run(b, "show", "B1", env={"PATH": str(self.bin)})
        self.assertEqual(rc, 1)
        self.assertRegex(out.splitlines()[0], VERDICT)
        self.assertIn("next: no kicad-cli on PATH", out)
        self.assertIn("DRAFT", out.splitlines()[0])  # the bench label rides on the verdict line


class Doctor(unittest.TestCase):
    """`agenteda doctor` (read-only): each tool the repo's scripts need, at the version its CI pins."""

    def setUp(self):
        from types import SimpleNamespace
        from agenteda import commands
        self.C = commands
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        self.root = t / "repo"
        (self.root / ".github" / "workflows").mkdir(parents=True)
        (self.root / ".github" / "workflows" / "verify.yml").write_text("env:\n  PCB_VERSION: v0.4.105\n")
        (self.root / ".github" / "scripts").mkdir()
        (self.root / ".github" / "scripts" / "kicad-cli").write_text("#!/bin/sh\n")
        self.ws = SimpleNamespace(root=self.root, kind="blocks", state=t / "state")
        self.ws.state.mkdir()
        self.bin = t / "bin"
        self.bin.mkdir()
        real = commands._tool_version

        def tool_version(argv):  # the interpreter is the test's own, whatever CI has installed
            if argv[0] == commands.python():
                return "" if "matplotlib" in argv[-1] else "3.12"
            return real(argv)

        self.patches = [unittest.mock.patch.dict(os.environ, {"PATH": str(self.bin)}, clear=True),
                        unittest.mock.patch.object(commands, "_tool_version", tool_version),
                        unittest.mock.patch.object(commands, "MAC_KICAD", str(t / "none")),
                        unittest.mock.patch.object(commands, "log_path", lambda ws, c: t / f"{c}.log")]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def tool(self, name, out=""):
        f = self.bin / name
        f.write_text(f"#!/bin/sh\necho '{out}'\n")
        f.chmod(0o755)

    def everything(self, pcb_out="pcbc 0.4.105"):
        self.tool("pcb", pcb_out)
        for n in ("pdftoppm", "zsh", "kicad-cli"):
            self.tool(n)

    def test_all_present(self):
        self.everything()
        r = self.C.doctor(self.ws, None)
        self.assertFalse(r.broken, r.findings)
        self.assertEqual(r.to_json()["schema"], "agenteda.doctor/1")
        self.assertIsNone(r.next)

    def test_missing_tools_named_with_the_fix(self):
        self.tool("pcb", "pcbc 0.4.105")
        self.tool("zsh")
        r = self.C.doctor(self.ws, None)
        self.assertTrue(r.broken)
        self.assertEqual(r.counts["missing"], 2)
        self.assertEqual(sorted(f.split(":")[0] for f in r.findings), ["kicad", "pdftoppm"])
        self.assertIn("setup-env.sh", r.next)
        self.assertRegex(r.verdict(), VERDICT)

    def test_wrong_pcb_version(self):
        self.everything("pcbc 0.4.99")
        r = self.C.doctor(self.ws, None)
        self.assertEqual([f.split(":")[0] for f in r.findings], ["pcb v0.4.105"])
        self.assertIn("0.4.99", r.findings[0])

    def test_versioned_pcb_name_is_accepted(self):
        self.everything("pcbc 0.4.99")
        self.tool("pcb-0.4.105", "pcbc 0.4.105")
        self.assertFalse(self.C.doctor(self.ws, None).broken)

    def test_kicad_on_demand_through_docker(self):
        self.everything()
        (self.bin / "kicad-cli").unlink()
        self.tool("docker")
        r = self.C.doctor(self.ws, None)
        self.assertFalse(r.broken)
        self.assertIn("on demand", r.data["checks"]["kicad"]["detail"])

    def test_parts_repo_does_not_need_zsh_or_kicad(self):
        self.tool("pcb", "pcbc 0.4.105")
        self.tool("pdftoppm")
        self.ws.kind = "parts"
        self.assertFalse(self.C.doctor(self.ws, None).broken)


class SetupScript(unittest.TestCase):
    def test_setup_env_is_valid_bash_and_executable(self):
        script = ROOT / "scripts" / "setup-env.sh"
        self.assertTrue(os.access(script, os.X_OK))
        self.assertEqual(subprocess.run(["bash", "-n", str(script)], capture_output=True).returncode, 0)


class Viewer(unittest.TestCase):
    def test_serves_page_state_and_sheet_and_refuses_the_rest(self):
        import json
        import threading
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer
        from agenteda import viewer
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "B1").mkdir()
            (Path(t) / "B1" / "sheet-1.png").write_bytes(b"\x89PNG")
            (Path(t) / "secret.txt").write_text("x")
            srv = ThreadingHTTPServer(("127.0.0.1", 0), viewer.make_handler(Path(t)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.addCleanup(srv.shutdown)
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            get = lambda p: urllib.request.urlopen(base + p).read()  # noqa: E731
            self.assertIn(b"setInterval", get("/B1"))
            self.assertEqual(list(json.loads(get("/api/B1"))), ["sheet-1.png"])
            self.assertEqual(get("/B1/sheet-1.png"), b"\x89PNG")
            for bad in ("/B1/../secret.txt", "/secret.txt", "/B1/x.txt"):
                with self.assertRaises(urllib.error.HTTPError):
                    get(bad)

    def test_watched_only_while_a_page_polls_and_bye_clears_it(self):
        import threading
        import urllib.request
        from http.server import ThreadingHTTPServer
        from agenteda import viewer
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "B1").mkdir()
            srv = ThreadingHTTPServer(("127.0.0.1", 0), viewer.make_handler(Path(t)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.addCleanup(srv.shutdown)
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            self.assertFalse(viewer.watched(base))  # nothing has polled: open a tab
            urllib.request.urlopen(base + "/api/B1").read()
            self.assertTrue(viewer.watched(base))  # a page is live: do not open another
            urllib.request.urlopen(urllib.request.Request(base + "/bye", method="POST")).read()
            self.assertFalse(viewer.watched(base))  # the tab was closed
            self.assertEqual(viewer.live(base)["root"], t)

    def test_port_falls_back_when_busy_and_server_exits_idle(self):
        import socket
        import threading
        import time
        from agenteda import viewer
        with tempfile.TemporaryDirectory() as t:
            busy = socket.socket()
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            self.addCleanup(busy.close)
            srv = viewer.bind(viewer.make_handler(Path(t)), busy.getsockname()[1])
            self.assertNotEqual(srv.server_address[1], busy.getsockname()[1])
            srv.server_close()
            sf = Path(t) / "viewer.json"
            th = threading.Thread(target=viewer.serve, args=(t, sf), kwargs={"idle": 0.4, "port": 0}, daemon=True)
            th.start()
            time.sleep(0.2)
            self.assertTrue(sf.is_file())
            th.join(5)
            self.assertFalse(th.is_alive())
            self.assertFalse(sf.exists())  # idle: it shut down and removed its state


class ReviewShow(unittest.TestCase):
    """`agenteda review show`: the datasheet comes from the person; nothing is fetched on its own, nothing is stamped."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.parts = make_parts(cls.root)
        part = cls.parts / "components" / "Acme" / "P1"
        (part / "component.toml").write_text(
            '[part]\nvalue = "P1"\ndatasheet_url = "https://vendor.example/p1.pdf"\n'
            'datasheet_file = "docs/datasheets/p1.pdf"\n')
        led = cls.parts / "review" / "Acme" / "P1" / "review.toml"  # review state beside the package (library T1)
        led.parent.mkdir(parents=True)
        led.write_text("")
        (cls.parts / "tools").mkdir()
        (cls.parts / "tools" / "review.py").write_text("")
        sh("git", "-C", str(cls.parts), "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
        sh("git", "-C", str(cls.parts), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "p1")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_needs_a_target(self):
        rc, _, err = run(self.parts, "review", "show")
        self.assertEqual(rc, 2)
        self.assertIn("give a part", err)

    def test_unknown_part_is_usage(self):
        rc, _, err = run(self.parts, "review", "show", "NOPE")
        self.assertEqual(rc, 2)
        self.assertIn("no part NOPE", err)

    def test_no_pdf_asks_the_person_and_never_fetches(self):
        empty = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, empty, True)
        rc, out, _ = run(self.parts, "review", "show", "P1", env={"AGENTEDA_NO_OPEN": "1", "AGENTEDA_DOC_DIRS": str(empty)})
        self.assertEqual(rc, 1)
        self.assertRegex(out.splitlines()[0], r"^agenteda review show: BROKEN")
        self.assertIn("no local datasheet at docs/datasheets/p1.pdf", out)
        self.assertIn("library lists: https://vendor.example/p1.pdf", out)  # offered as the suggestion
        self.assertIn("ask the person", out)
        self.assertFalse((self.parts / "docs" / "datasheets" / "p1.pdf").exists())

    def test_find_local_docs_by_value_and_package_code(self):
        from agenteda import commands as C
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        for n in ("ds.pdf", "pkg.pdf", "other.pdf"):
            (d / n).write_bytes(b"%PDF")
        text = {"ds.pdf": "INA229 85-V monitor", "pkg.pdf": "DGS0010A VSSOP", "other.pdf": "unrelated"}
        fake = lambda argv, **k: unittest.mock.Mock(returncode=0, stdout=text[Path(argv[-2]).name])
        with unittest.mock.patch.object(C.subprocess, "run", side_effect=fake):
            got = {f.name: w for f, w in C.find_local_docs({"package": "VSSOP-10 (DGS0010A)"}, "INA229AIDGS", [d])}
        self.assertEqual(got, {"ds.pdf": "datasheet", "pkg.pdf": "package drawing"})  # series INA229 from the Value
        with unittest.mock.patch.object(C.subprocess, "run", side_effect=fake):
            got = {f.name: w for f, w in C.find_local_docs({"package": "VSSOP-10 (DGS0010A)"}, "INA229", [d])}
        self.assertEqual(got, {"ds.pdf": "datasheet", "pkg.pdf": "package drawing"})

    def test_missing_docs_lists_what_to_ask_for(self):
        from agenteda import commands as C
        comp = {"package": "VSSOP-10 (DGS0010A)", "datasheet_url": "https://v.example/ds.pdf"}
        both = C.missing_docs(comp, [])
        self.assertEqual(len(both), 2)
        self.assertIn("https://v.example/ds.pdf", both[0])
        self.assertIn("DGS0010A", both[1])
        self.assertEqual(C.missing_docs(comp, [(Path("a.pdf"), "datasheet and package drawing")]), [])
        out = unittest.mock.Mock(returncode=0, stdout="DGS0010A\n 4221984/A 05/2015\n 4221984/A 05/2015")
        with unittest.mock.patch.object(C.subprocess, "run", return_value=out):
            self.assertEqual(C.package_drawing_refs("x.pdf", "DGS0010A"), [("4221984", "A", "05/2015")])
            lines = C.missing_docs(comp, [(Path("a.pdf"), "datasheet")])
        self.assertEqual(len(lines), 1)
        self.assertIn("4221984/A 05/2015", lines[0])

    def test_fetch_refuses_bad_urls_and_paths(self):
        from agenteda import commands as C
        with self.assertRaises(core.Usage):
            C.fetch_datasheet("ftp://x/y.pdf", self.parts / "docs" / "datasheets" / "a.pdf", self.parts)
        with self.assertRaises(core.Usage):  # a destination outside docs/datasheets/
            C.fetch_datasheet("https://x/y.pdf", self.parts / "components" / "a.pdf", self.parts)

    def test_desktop_opener_per_os(self):
        from agenteda import commands as C
        self.assertEqual(C.desktop_opener("Darwin", {}), ["open", "-a", "Safari"])  # a browser, not Preview (#36)
        self.assertEqual(C.desktop_opener("Darwin", {"AGENTEDA_VIEWER": "Preview"}), ["open", "-a", "Preview"])
        self.assertEqual(C.desktop_opener("Windows", {}), "startfile")
        self.assertIsNone(C.desktop_opener("Linux", {}))  # headless: paths only
        for system in ("Darwin", "Windows", "Linux"):
            self.assertIsNone(C.desktop_opener(system, {"AGENTEDA_VIEWER": "none", "DISPLAY": ":0"}))
        with unittest.mock.patch.object(C.shutil, "which", return_value="/usr/bin/firefox"):
            self.assertEqual(C.desktop_opener("Linux", {"AGENTEDA_VIEWER": "firefox"}), ["firefox"])
            self.assertEqual(C.desktop_opener("Windows", {"AGENTEDA_VIEWER": "firefox"}), ["firefox"])
        with unittest.mock.patch.object(C.shutil, "which", return_value=None):  # unknown command: the OS default
            self.assertEqual(C.desktop_opener("Windows", {"AGENTEDA_VIEWER": "nosuch"}), "startfile")

    def test_open_files_per_os(self):
        from agenteda import commands as C
        png = self.parts / "a.png"
        png.write_bytes(b"x")
        ok, bad = unittest.mock.Mock(returncode=0), unittest.mock.Mock(returncode=1)
        with unittest.mock.patch.object(C, "desktop_opener", return_value=["open", "-a", "Safari"]):  # macOS
            with unittest.mock.patch.object(C.subprocess, "run", return_value=ok) as run_:
                self.assertTrue(C.open_files([png]))
                self.assertEqual(run_.call_args[0][0], ["open", "-a", "Safari", str(png)])
            with unittest.mock.patch.object(C.subprocess, "run", return_value=bad):
                self.assertFalse(C.open_files([png]))  # viewer failed: not reported as opened
            self.assertFalse(C.open_files([self.parts / "missing.png"]))  # missing file: not opened, no launch
        with unittest.mock.patch.object(C, "desktop_opener", return_value=["xdg-open"]):  # Linux desktop
            with unittest.mock.patch.object(C.subprocess, "run", return_value=ok) as run_:
                self.assertTrue(C.open_files([png]))
                self.assertEqual(run_.call_args[0][0], ["xdg-open", str(png)])
        with unittest.mock.patch.object(C, "desktop_opener", return_value="startfile"):  # Windows
            with unittest.mock.patch.object(C.os, "startfile", create=True) as sf:
                self.assertTrue(C.open_files([png]))
                sf.assert_called_once_with(png)
            with unittest.mock.patch.object(C.os, "startfile", create=True, side_effect=OSError):
                self.assertFalse(C.open_files([png]))  # no PNG handler
        with unittest.mock.patch.object(C, "desktop_opener", return_value=None):  # headless
            self.assertFalse(C.open_files([png]))

    def test_review_dir_of_both_layouts(self):
        from agenteda import commands as C
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            rel = "components/Acme/P2"
            self.assertEqual(C.review_dir_of(root, rel), root / rel / "review")  # older library: in the package
            (root / "review" / "Acme" / "P2").mkdir(parents=True)
            self.assertEqual(C.review_dir_of(root, rel), root / "review" / "Acme" / "P2")

    def test_desktop_opener_linux_needs_display_and_xdg_open(self):
        from agenteda import commands as C
        with unittest.mock.patch.object(C.shutil, "which", return_value="/usr/bin/xdg-open"):
            self.assertEqual(C.desktop_opener("Linux", {"DISPLAY": ":0"}), ["xdg-open"])
            self.assertEqual(C.desktop_opener("Linux", {"WAYLAND_DISPLAY": "wayland-0"}), ["xdg-open"])
            self.assertIsNone(C.desktop_opener("Linux", {}))
        with unittest.mock.patch.object(C.shutil, "which", return_value=None):
            self.assertIsNone(C.desktop_opener("Linux", {"DISPLAY": ":0"}))

    def test_never_writes_the_library_ledger(self):
        led = self.parts / "review" / "Acme" / "P1" / "review.toml"
        before = led.read_text()
        run(self.parts, "review", "show", "P1", env={"AGENTEDA_NO_OPEN": "1"})
        self.assertEqual(led.read_text(), before)
        self.assertEqual(core.git(self.parts, "status", "--porcelain"), "")
