"""The P3 commands. Each wraps the repo's own tools (docs/command-map.md) and reports through core.Result."""

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import jobs as J
from . import labels as L
from . import stampsrc as S
from . import viewer
from .core import Result, Usage, first_line, git, log_path, parts_version, py_json, python, run_tool


def _cache_label(ws, line):
    """The label line the status line shows (statusline.py reads it; never a source of truth)."""
    try:
        (ws.state / "label.txt").write_text((line or "") + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------- status

def status(ws, a):
    r = Result("status")
    r.log = log_path(ws, "status")
    js = J.load(ws)
    resumed = J.resume(ws) if a.brief else []
    jc = J.counts(J.load(ws) if resumed else js)
    if ws.kind == "parts":
        env, warn, src = S.main_tree(ws.parts, r.log)  # rule 8: stamps from Parts main, rows from this checkout
        labs = L.part_labels(ws, r.log, env=env)
        if labs is None and not (ws.parts / "lib" / "label.py").is_file():
            r.label = "no label (this library release predates lib.label)"
        elif labs is None:
            r.broken, r.label = True, "no label"
            r.findings.append("lib.label missing or failed in this checkout (see log)")
            r.next = "python3 -m lib.label --all"
        else:
            r.label, c = L.summarize_parts(labs)
            r.counts.update(c)
            tag = L.latest_tag(ws.root)
            rel = L.parts_released(ws, r.log, tag, env)
            if tag:
                was = L.summarize_parts(rel)[0] if rel else "no label (before lib.label)"
                if was != r.label:
                    r.findings.append(f"released as {tag}: {was}; now {r.label}")
            for x in sorted(labs, key=lambda x: (L.ORDER.index(x["maturity"]), x["value"])):
                if x["maturity"] != "REVIEWED":
                    r.findings.append(f"{x['value']}: {x['maturity']} · fp {x['footprint']} ({'; '.join(x['reasons'])})")
            r.data = {"parts": {x["value"]: {k: x[k] for k in ("maturity", "footprint", "counts", "reasons")} for x in labs}}
            r.data["stamp_source"] = src  # the commit of Parts main the stamps came from (--json)
        if warn:
            r.findings.insert(0, warn)
    else:
        now = L.report_labels(ws.root)
        low = L.lowest_line(now.values())
        if low:
            mats = [v.split(" · ")[0] for v in now.values() if v]
            r.label = " · ".join([low.split(" · ")[0]] + [f"{mats.count(m)} of {len(now)} reports {m}"
                                                          for m in L.ORDER if mats.count(m)])
        else:
            r.label = "no label (reports predate labels)"
        tag = L.latest_tag(ws.root)
        was = L.report_labels(ws.root, tag) if tag else {}
        for b, line in now.items():
            r.findings.append(f"{b}: {line or 'no label line (rerun the analysis)'}")
            if tag and was.get(b) != line:
                r.findings.append(f"{b}: released as {tag}: {was.get(b) or 'no label'}; now {line or 'no label'}")
        boards = L.board_labels(ws.root)
        for b, line in boards.items():
            r.findings.append(f"board {b}: {line or 'no label line (python3 tools/board_label.py)'}")
        if boards:
            bmats = [(v or "").split(" · ")[0] for v in boards.values()]
            bmats = [m if m in L.ORDER else "DRAFT" for m in bmats]  # no readable label line counts as DRAFT
            low_b = min(bmats, key=L.ORDER.index)
            r.label = (r.label + " · " + " · ".join(f"{bmats.count(m)} of {len(boards)} boards {m}"
                                                    for m in L.ORDER if bmats.count(m)))
            if r.label.split(" · ")[0] in L.ORDER and L.ORDER.index(low_b) < L.ORDER.index(r.label.split(" · ")[0]):
                r.label = low_b + r.label[len(r.label.split(" · ")[0]):]
        pv = parts_version(ws.root)
        r.counts.update(benches=len(now), library=pv)
        if boards:
            r.counts["boards"] = len(boards)
        r.data = {"reports": now, "boards": boards, "released": {"tag": tag, "reports": was}, "parts_version": pv}
    r.counts.update({f"jobs {k}": v for k, v in jc.items() if k in ("running", "queued", "stalled", "failed") and v})
    if jc["running"] and not a.brief:
        r.findings.append(f"{jc['running']} check jobs still running: a CHECKED label may arrive in a later session "
                          "(agenteda jobs)")
    if resumed:
        r.findings.insert(0, f"resumed {len(resumed)} stalled or queued jobs: {', '.join(resumed)}")
    _cache_label(ws, r.label)
    return r


# ---------------------------------------------------------------- verify

def verify(ws, a):
    r = Result("verify")
    r.log = log_path(ws, "verify")
    if ws.kind == "parts":
        argv = [python(), "tools/verify.py", *a.args]
    elif a.ci:
        argv = [python(), "tools/preflight.py", *a.args]
    else:
        argv = [python(), "tools/verify.py", *a.args]
    rc, out = run_tool(ws, argv, r.log)
    line = first_line(out, ("PASS", "FAIL", "PARITY", "RESULT"))
    r.broken = rc != 0 or "PARITY MISMATCH" in out
    r.counts["tool"] = Path(argv[1]).name
    r.findings.append(line[:400])
    for x in out.splitlines():
        if x.startswith(("unittest:", "FAIL", "  ")) and x.strip() and x != line and len(r.findings) < 6:
            r.findings.append(x.strip()[:300])
    if ws.kind == "blocks" and not a.ci:
        rc2, out2 = run_tool(ws, [python(), "tools/equations.py", "check"], r.log)
        r.findings.insert(1, first_line(out2, ("PASS", "FAIL"))[:300])
        r.broken = r.broken or rc2 != 0
    st = status(ws, type("A", (), {"brief": False})())
    r.label = st.label
    if r.broken:
        r.next = f"read the first failure in the log, fix it, then agenteda verify{' --ci' if a.ci else ''}"
    return r


# ---------------------------------------------------------------- review list

REVIEW_CODE = r'''
import json, sys, tomllib
from pathlib import Path
from lib import component as C, label as Lb, review_status as R
items = []
root = Path(".")
blocks = json.loads(sys.argv[1])  # {block: [library-inputs rows]} or {} for the whole library
dirs = sorted(p.parent for p in root.glob("components/*/*/component.toml"))
feeds = {}
for b, rows in blocks.items():
    for row in rows:
        if row.get("dir"):
            feeds.setdefault((row["dir"], row["key"]), set()).add(b)
for d in dirs:
    rel = d.as_posix()
    if blocks and not any(k[0] == rel for k in feeds):
        continue
    lab = Lb.part_label(d, root, gates=False)
    raw = tomllib.loads((d / "component.toml").read_text())
    land = set((raw.get("land") or {}).values())
    if lab["footprint"] != "VERIFIED":
        items.append({"part": d.name, "row": "footprint", "cause": "footprint " + lab["footprint"],
                      "layout": True, "feeds": sorted({b for (dd, _), bs in feeds.items() if dd == rel for b in bs}),
                      "why": "; ".join(lab["footprint_findings"])})
    params = raw.get("param") or {}
    if blocks:  # every row an analysis read that lacks a current human stamp (the report label's unstamped rows)
        for (dd, key), bs in sorted(feeds.items()):
            if dd != rel:
                continue
            if key not in params:  # a catalog.csv row of a selected part: checked by the export record, not stamped
                continue
            state, reason = C._review(d, key, params[key].get("verified"), local_pdf=False, params=params)
            if reason:
                items.append({"part": d.name, "row": key, "cause": reason, "layout": key in land or key.startswith("land_"),
                              "feeds": sorted(bs), "why": state or ""})
        continue
    r = R.review(d, root, local_pdf=False)
    for key, st in sorted(r["status"].items()):
        if st != R.NEEDS:
            continue
        if blocks and (rel, key) not in feeds and key != "pinout":
            continue
        stamp = (params.get(key) or {}).get("verified")
        state, reason = C._review(d, key, stamp, local_pdf=False, params=params) if key != "pinout" else (None, "pinout not stamped")
        items.append({"part": d.name, "row": key, "cause": reason or "no stamp", "layout": key == "pinout" or key in land
                      or key.startswith("land_"), "feeds": sorted(feeds.get((rel, key), [])), "why": state or ""})
print("\n@@JSON@@\n" + json.dumps(items))
'''


def review_list(ws, a):
    r = Result("review list")
    r.log = log_path(ws, "review-list")
    blocks = {}
    if ws.kind == "blocks":
        for f in sorted(ws.root.glob("benches/*/docs/design-analysis/library-inputs.json")):
            blocks[f.parent.parent.parent.name] = json.loads(f.read_text())
    rc, items = py_json(ws, ws.parts, REVIEW_CODE, r.log, json.dumps(blocks))
    if items is None:
        r.broken = True
        r.findings.append(f"cannot read the review ledger in {ws.parts} (see log)")
        r.next = "agenteda status"
        return r
    if ws.kind == "blocks":
        rc2, out = run_tool(ws, [python(), "-c", FORMULA_CODE], r.log)
        try:
            items += json.loads(out[out.index("\n@@JSON@@\n") + 10:])
        except ValueError:
            r.findings.append("equation states unavailable (see log)")
    if a.layout_critical:
        items = [i for i in items if i["layout"]]
    r.counts.update(items=len(items), layout=sum(i["layout"] for i in items))
    if a.by_cause:
        groups = {}
        for i in items:
            groups.setdefault(i["cause"], []).append(i)
        for cause, its in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            r.findings.append(f"{cause}: {len(its)} ({', '.join(sorted({i['part'] for i in its}))[:200]})")
    elif a.feeds:
        groups = {}
        for i in items:
            for b in i["feeds"] or ["(no block)"]:
                groups.setdefault(b, []).append(i)
        for b, its in sorted(groups.items()):
            r.findings.append(f"{b}: {len(its)} items ({sum(x['layout'] for x in its)} layout-critical)")
    else:
        for i in sorted(items, key=lambda i: (not i["layout"], i["part"], i["row"])):
            fb = f" -> {', '.join(i['feeds'])}" if i["feeds"] else ""
            r.findings.append(f"{i['part']}:{i['row']} · {i['cause']}{' · layout' if i['layout'] else ''}{fb}")
    r.data = {"items": items}
    st = status(ws, type("A", (), {"brief": False})())
    r.label = st.label
    if items:
        r.next = ("the mentor checks them in chat (agenteda review show) and says ok per row; then you run, in Claude Code, "
                  "agenteda review start, one plain stamp command per confirmed batch (the mentor approves it at the "
                  "prompt) and agenteda review pr (skill review)")
    return r


# ---------------------------------------------------------------- review show

# Runs in a scratch root (cwd) with the library's code (argv 3): the review page's own model (tools/review.py build_model: statement cards, crops,
# tiers), so nothing here re-implements the check. argv: root dir, {dir: [keys] | null} JSON. Prints one JSON document.
SHOW_CODE = r'''
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[3] + "/tools")
sys.path.insert(1, sys.argv[3])
import review as RV
root = Path(sys.argv[1])
want = json.loads(sys.argv[2])
dirs = {Path(d): (set(k) if k else None) for d, k in want.items()}


def row(d, key, tier, why, card, page, imgs, reference):
    cache = RV.cache_dir(root, d)
    paths = [str(cache / im) for im, _ in imgs if (cache / im).is_file()]
    best = next((str(cache / im) for im, cap in imgs if cap == "row" and (cache / im).is_file()), "")
    loc = None if best else RV.locate_entry(root, d, key)  # tier 3: the cited page with the Locate boxes
    boxed = ""
    if loc:
        best = str(cache / loc["image"])
        try:  # red boxes on the row (library tools/mark_boxes.py; older releases: the plain page)
            import mark_boxes as MB
            mk = best[:-4] + "_marked.png"
            if MB.mark(best, [b["box"] for b in loc["boxes"]], mk):
                best, boxed = mk, loc.get("how", "")
        except ImportError:
            pass
        paths.append(best)
    return {"part": d.name, "key": key, "ref": f"{d.name}:{key}", "tier": tier, "why": why, "reference": reference,
            "card": card, "page": page[0] if page else "", "images": paths, "row_image": best, "boxed": boxed}


out = [row(p["dir"], it["key"], it["tier"], it["why"], it["card"], it["page"], it["images"], False)
       for p in RV.build_model(root, dirs) for it in p["items"]]
# rows a caller named that the library does not list as "rows that matter" (reference rows a block reads): same
# classify / statement_card / page_link the page uses, which work on any param row; human-checked rows are skipped
have = {(r["part"], r["key"]) for r in out}
for d, keys in dirs.items():
    if not keys:
        continue
    try:  # the ledger with its states read from the stamp files (lib.stamps.ledger); older releases: the file itself
        from lib import stamps as ST
        led = ST.ledger(d) if hasattr(ST, "ledger") else RV.read_toml(ST.review_dir(d) / ST.LEDGER)
    except ImportError:  # before review state moved out of the package
        led = RV.read_toml(d / "review" / "review.toml")
    ledger = RV.evidence_merge(led, RV.cache_dir(root, d))
    comp = RV.read_toml(d / "component.toml")
    params, status = comp.get("param", {}), RV.RS.review(d, root)["status"]
    for key in sorted(keys):
        if (d.name, key) in have or key not in params or status.get(key) == RV.RS.CHECKED:
            continue
        tier, why, imgs = RV.classify(root, d, key, ledger, params)
        lrow = ledger.get("row", {}).get(key)
        pg = RV.page_link(ledger, comp.get("part", {}), lrow if isinstance(lrow, dict) else None, [])
        out.append(row(d, key, tier, why, RV.RS.statement_card(d, key, root), pg, imgs, True))
print("\n@@JSON@@\n" + json.dumps({"rows": out}))
'''

def review_dir_of(parts, rel):
    """A part's review state: review/<Mfr>/<Value>/ (library T1 layout), else the older in-package review/."""
    new = Path(parts) / "review" / Path(rel).relative_to("components")
    return new if new.is_dir() else Path(parts) / rel / "review"


FETCH_UA = "Mozilla/5.0 (agenteda)"  # generic client name; some vendors refuse an empty or library default agent


def _sha256(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def fetch_datasheet(url, dest, parts_root):
    """Download a part's own datasheet_url to dest (its datasheet_file, under docs/datasheets/, git-ignored). Refuses a
    non-http(s) URL, a destination outside docs/datasheets/ and anything that is not a PDF. Returns dest."""
    import urllib.request
    from urllib.parse import urlparse
    if urlparse(url).scheme not in ("http", "https") or not urlparse(url).hostname:
        raise Usage(f"datasheet_url is not an http(s) URL: {url}")
    dest = Path(dest).resolve()
    if (Path(parts_root).resolve() / "docs" / "datasheets") not in dest.parents:
        raise Usage(f"refusing to write {dest}: datasheet_file must be under docs/datasheets/")
    dest.parent.mkdir(parents=True, exist_ok=True)
    data = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": FETCH_UA}), timeout=60).read()
    if not data.startswith(b"%PDF"):
        raise Usage(f"{urlparse(url).hostname} did not return a PDF")
    dest.write_bytes(data)
    return dest


def _pdf_names_part(pdf, value):
    """A cheap check that a datasheet is for this part: its first pages mention the Value (or its leading series
    name). A note only; it never blocks."""
    rc = subprocess.run(["pdftotext", "-l", "3", str(pdf), "-"], capture_output=True, text=True)
    norm = lambda t: re.sub(r"[^A-Za-z0-9]", "", t).upper()
    text, v = norm(rc.stdout), norm(value)
    series = re.match(r"[A-Za-z]+\d*", value)
    return rc.returncode != 0 or v in text or bool(series and norm(series.group()) in text)


def find_local_docs(comp, value, dirs=None):
    """Datasheet and package-drawing PDFs the person already has: top-level PDFs in the doc folders (AGENTEDA_DOC_DIRS,
    else ~/Downloads and ~/Desktop) whose first pages name the part Value or its package code (the "(DGS0010A)" in
    `package`). Read-only: pdftotext only, never opens or runs anything. Returns [(path, what it names)]; the
    caller offers them in one question, so the person confirms they are the intended part."""
    if dirs is None:
        env = os.environ.get("AGENTEDA_DOC_DIRS")
        dirs = [Path(d) for d in env.split(os.pathsep) if d] if env else [Path.home() / "Downloads", Path.home() / "Desktop"]
    norm = lambda t: re.sub(r"[^A-Za-z0-9]", "", t).upper()
    code = re.search(r"\(([A-Za-z0-9]{5,})\)", comp.get("package", ""))
    series = re.match(r"[A-Za-z]+\d*", value)  # INA229AIDGS -> INA229: the first pages name the series, not the orderable
    wants = {"datasheet": norm(series.group() if series else value), **({"package drawing": norm(code.group(1))} if code else {})}
    found = []
    for d in dirs:
        for pdf in sorted(Path(d).glob("*.pdf"), key=lambda f: -f.stat().st_mtime)[:200]:
            rc = subprocess.run(["pdftotext", "-l", "3", str(pdf), "-"], capture_output=True, text=True)
            text = norm(rc.stdout) if rc.returncode == 0 else ""
            names = [k for k, w in wants.items() if w and w in text]
            if names:
                found.append((pdf, " and ".join(names)))
    return found


def package_drawing_refs(pdf, code):
    """From a datasheet's own text: the drawing numbers printed with the package code's mechanical pages, as
    [(number, rev, date)], e.g. [("4221984", "A", "05/2015")]. The vendor's standalone drawing for that number may be a
    later revision. Read-only (pdftotext)."""
    rc = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True)
    if rc.returncode != 0 or code.upper() not in rc.stdout.upper():
        return []
    return sorted(set(re.findall(r"\b(\d{7})/([A-Z])\s+(\d{2}/\d{4})", rc.stdout)))


def missing_docs(comp, found):
    """What to ask the person for when it is not on this machine: the datasheet, and the vendor's package drawing
    (the footprint land-pattern source). One line each, with where to get it. `found` is find_local_docs' result."""
    have = {w for _, w in found}
    code = re.search(r"\(([A-Za-z0-9]{5,})\)", comp.get("package", ""))
    lines = []
    if not any("datasheet" in w for w in have):
        lines.append(f"need the datasheet: {comp.get('datasheet_url') or '(no datasheet_url in the library)'}")
    if code and not any("package drawing" in w for w in have):
        refs = ""
        for f, w in found:
            if "datasheet" in w:
                r = package_drawing_refs(f, code.group(1))
                refs = "; its datasheet prints drawing " + ", ".join(f"{n}/{v} {d}" for n, v, d in r) if r else ""
        lines.append(f"need the vendor's package drawing for {code.group(1)} (footprint land pattern, latest revision, "
                     f"the standalone PDF){refs}")
    return lines


def desktop_opener(system=None, env=None):
    """How to open a file on this desktop: argv prefix, "startfile" (Windows) or None (headless: print paths only).
    $AGENTEDA_VIEWER overrides: "none" prints paths only; on macOS an app name (open -a <app>), elsewhere a command."""
    import platform
    system, env = system or platform.system(), os.environ if env is None else env
    viewer = env.get("AGENTEDA_VIEWER", "").strip()
    if viewer.lower() == "none":
        return None
    if system == "Darwin":
        return ["open", "-a", viewer or "Safari"]  # a browser by default: Preview hangs on review crops (issue #36)
    if viewer and shutil.which(viewer):
        return [viewer]
    if system == "Windows":
        return "startfile"
    if (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")) and shutil.which("xdg-open"):
        return ["xdg-open"]
    return None


def open_files(paths):
    op = desktop_opener()
    if op is None:
        return False
    ok = True
    for p in paths:
        if not Path(p).is_file():
            ok = False
            continue
        if op == "startfile":
            try:
                os.startfile(p)  # noqa: Windows only; opens the default PNG viewer
            except OSError:  # no program is associated with PNG
                ok = False
        else:
            rc = subprocess.run([*op, str(p)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            ok = ok and rc.returncode == 0
    return ok


def review_show(ws, a):
    """Put the rows a person must check, with their datasheet crops, in front of them. Wraps the library's own review
    model and ds_review.py; the datasheet comes from the person (--pdf link or file) so they confirm the part; never
    stamps or edits review/."""
    import tomllib
    r = Result("review show")
    r.log = log_path(ws, "review-show")
    if not a.target and not a.block:
        raise Usage("give a part (INA229AIDGS or INA229AIDGS:voh_25c) or --block <Bench>")
    parts = ws.parts if ws.kind == "blocks" else ws.root
    if not (parts / "tools" / "review.py").is_file():
        raise Usage(f"no tools/review.py in {parts}: the library release predates the review page")
    want = {}  # relative component dir -> [keys] (empty: every row that needs a check)
    if a.block:
        if ws.kind != "blocks":
            raise Usage("--block runs in an AgentEDA-Blocks checkout")
        f = ws.root / "benches" / a.block / "docs" / "design-analysis" / "library-inputs.json"
        if not f.is_file():
            raise Usage(f"no {f.relative_to(ws.root)}: run the block's analysis first")
        inputs = json.loads(f.read_text())
        # the rows `review list` reports for this block (ledger only, so a PDF that differs from the pin cannot
        # make a human-stamped row look unchecked); footprints are not datasheet rows
        _, listed = py_json(ws, parts, REVIEW_CODE, r.log, json.dumps({a.block: inputs}))
        need = {(i["part"], i["row"]) for i in listed or [] if i["row"] != "footprint"}
        for row in inputs:
            if row.get("dir") and (Path(row["dir"]).name, row["key"]) in need:
                want.setdefault(row["dir"], []).append(row["key"])
    else:
        value, _, key = a.target.partition(":")
        hits = sorted(p.parent for p in parts.glob(f"components/*/{value}/component.toml"))
        if not hits:
            raise Usage(f"no part {value} in {parts / 'components'}")
        want[hits[0].relative_to(parts).as_posix()] = [key] if key else []
    notes = []
    rr = ws.state / "review-root"
    for rel in want:
        comp = tomllib.loads((parts / rel / "component.toml").read_text()).get("part", {})
        pdf = parts / comp.get("datasheet_file", "")
        if a.pdf:  # the person's own link or file: any host, because they chose it
            if a.block:
                raise Usage("--pdf names one datasheet: use it with a single part, not --block")
            try:
                if a.pdf.startswith(("http://", "https://")):
                    fetch_datasheet(a.pdf, pdf, parts)
                else:
                    shutil.copyfile(a.pdf, pdf) if Path(a.pdf).is_file() else (_ for _ in ()).throw(
                        Usage(f"no such file: {a.pdf}"))
            except Usage:
                raise
            except Exception as e:
                r.broken = True
                r.findings.append(f"{Path(rel).name}: cannot use {a.pdf}: {e}")
                r.next = "ask the person for another link or file path, then rerun with --pdf"
                return r
            notes.append(f"{Path(rel).name}: datasheet from {a.pdf}")
        elif not pdf.is_file() and review_dir_of(parts, rel).is_dir():
            r.broken = True
            r.findings.append(f"{Path(rel).name}: no local datasheet at {comp.get('datasheet_file')}")
            r.findings.append(f"library lists: {comp.get('datasheet_url') or '(no datasheet_url)'}")
            local = find_local_docs(comp, Path(rel).name)
            for f, what in local:
                r.findings.append(f"found on this machine: {f} (text names the {what})")
            r.findings.extend(missing_docs(comp, local))
            r.next = ("ask the person for what is missing (they may need to download it): one message listing each "
                      "needed file with its link (web-search the vendor's package drawing by package code and drawing "
                      "number and give the link; never guess a URL), and offer the files found on this machine for "
                      "them to confirm. They drop the PDFs in Downloads or give a path; rerun with --pdf <link or file>")
            return r
        if pdf.is_file() and not _pdf_names_part(pdf, Path(rel).name):
            notes.append(f"{Path(rel).name}: the PDF text does not mention the part (check it is the intended part)")
        pin = {}
        try:
            pin = tomllib.loads((review_dir_of(parts, rel) / "review.toml").read_text()).get("inputs", {})
        except (OSError, ValueError):
            pass
        if pdf.is_file() and pin.get("pdf_sha256") and _sha256(pdf) != pin["pdf_sha256"]:
            notes.append(f"{Path(rel).name}: local PDF differs from the ledger pin (viewing and stamping still allowed)")
        # evidence lives in a scratch root, never in the library checkout: ds_review.py rewrites the ledger, and
        # a PDF that differs from the pin would turn every human-stamped row into PDF_CHANGED there
        if pdf.is_file():
            shutil.rmtree(rr / rel, ignore_errors=True)
            shutil.copytree(parts / rel, rr / rel)
            rdir = review_dir_of(parts, rel)
            if rdir.is_relative_to(parts / "review"):  # the ledger and stamp files live beside the package (T1)
                shutil.rmtree(rr / rdir.relative_to(parts), ignore_errors=True)
                shutil.copytree(rdir, rr / rdir.relative_to(parts))
            (rr / comp["datasheet_file"]).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(pdf, rr / comp["datasheet_file"])
            # every run: the copy's ledger is the real one again, and ds_review re-renders only what changed
            run_tool(ws, [python(), str(parts / "tools" / "ds_review.py"), rel, "--root", str(rr)], r.log, cwd=parts)
    rc, doc = py_json(ws, rr, SHOW_CODE, r.log, ".", json.dumps(want), parts)
    if doc is None:
        r.broken = True
        r.findings.append("cannot build the review model (see log)")
        return r
    rows = doc["rows"]
    if a.block:  # a block narrows to the rows its analysis read
        used = {(Path(d).name, k) for d, ks in want.items() for k in ks}
        rows = [x for x in rows if (x["part"], x["key"]) in used]
    elif a.target and ":" in a.target:
        rows = [x for x in rows if x["key"] == a.target.partition(":")[2]]
    for x in rows:  # the model reports paths relative to the review root: make them absolute so any viewer finds them
        x["images"] = [str(rr / i) for i in x["images"]]
        x["row_image"] = str(rr / x["row_image"]) if x["row_image"] else ""
    images = []
    for x in rows:
        images += [i for i in x["images"] if i not in images]
    r.counts.update(rows=len(rows), images=len(images))
    r.findings += notes
    for x in rows:
        c = x["card"] or {}
        vals = "; ".join(f"{k} {v}" for k, v in c.get("lines", [])[:2]) or c.get("fix", "")
        r.findings.append(f"{x['ref']} · {x['tier']}{' · reference row' if x.get('reference') else ''} · {vals} · {x['page']} · {'boxed: ' + x['boxed'] + ' · ' if x.get('boxed') else ''}{x['row_image'] or (x['images'] or ['no image'])[0]}")
    opened = False
    if images and a.open != "none" and not os.environ.get("AGENTEDA_NO_OPEN"):
        keys = [x["row_image"] for x in rows if x["row_image"]]  # the row's own image first (boxed when found), then the rest
        opened = open_files((keys + [i for i in images if i not in keys])[:a.max_open])
        if not opened:
            why = "could not open every image in the viewer" if desktop_opener() else "no desktop viewer here"
            r.findings.append(f"{why}; the paths are absolute, open them by hand")
        if opened and len(images) > a.max_open:
            r.findings.append(f"opened the first {a.max_open} of {len(images)} images (--max-open)")
    r.data = {"rows": rows, "images": images, "opened": opened}
    r.next = 'compare each row with its image and reply ok or what is wrong; "stamp the ok rows" runs one stamp command you approve at the permission prompt'
    return r


FORMULA_CODE = r'''
import json, sys
sys.path.insert(0, "tools")
import equations as E
repo = E.Repo(E.ROOT)
used = {}
for f in sorted(E.ROOT.glob("benches/*/docs/design-analysis/equation-cases.json")):
    d = json.loads(f.read_text())
    for c in (d.get("cases", []) if isinstance(d, dict) else d):
        if isinstance(c, dict) and c.get("id"):
            used.setdefault(c["id"], set()).add(f.parts[-4])
items = [{"part": "formula", "row": i, "cause": "formula " + e.state, "layout": False, "feeds": sorted(used.get(i, [])),
          "why": ""} for i, e in sorted(repo.by_id.items()) if e.state != "HUMAN_VERIFIED" and i in used]
print("\n@@JSON@@\n" + json.dumps(items))
'''


# ---------------------------------------------------------------- part

def _need_parts(ws, what):
    if ws.kind != "parts":
        raise Usage(f"part {what} runs in an AgentEDA-Parts checkout (library parts live there); cd {ws.parts}")


def part_new(ws, a, quick=False):
    _need_parts(ws, "quick" if quick else "new")
    r = Result("part quick" if quick else "part new")
    r.log = log_path(ws, "part")
    argv = [python(), "tools/scaffold.py", a.mfr, a.value, "--datasheet-url", a.datasheet_url or ""]
    if quick:
        argv.append("--quick")
    if a.stock_footprint:
        argv += ["--stock-footprint", a.stock_footprint]
    if a.kicad_footprints:
        argv += ["--kicad-footprints", a.kicad_footprints]
    rc, out = run_tool(ws, argv, r.log)
    r.broken = rc != 0
    summary = first_line(out, ("scaffold",))
    r.findings += [x for x in out.splitlines() if " | FAIL | " in x or " | UNSURE | " in x or " | PLACEHOLDER | " in x]
    r.findings.insert(0, summary)
    if r.broken:
        r.next = "fix the FAIL items (vendor files in docs/vendor/<Value>/, --datasheet-url), then rerun"
        return r
    d = next(ws.root.glob(f"components/*/{a.value}"), None)
    if quick:
        if a.pdf:
            idx_dir = r.log.with_suffix(".ds_index")
            run_tool(ws, [python(), "tools/ds_index.py", a.pdf, "--out", str(idx_dir), "--no-crops"], r.log)
            idx = idx_dir / "index.json"
            sym = d / f"{a.value}.kicad_sym"
            rc2, out2 = run_tool(ws, [python(), "tools/pins_from_sym.py", str(sym), "--datasheet-index", str(idx)], r.log)
            r.findings.append("symbol vs DS pin table: " + (out2.strip().splitlines() or ["?"])[-1])
        j = J.start(ws, "part-check", J.part_check_argv(ws, a.value), cwd=ws.parts)
        r.counts["job"] = j["id"]
        r.next = (f"fill [part], [[pin]] function and cite from the DS (docs/briefs/extractor.md; only the rows the design "
                  f"needs), then agenteda part status {a.value}")
    else:
        r.next = f"extract per docs/briefs/orchestrator.md, then agenteda verify {d.relative_to(ws.root) if d else ''}"
    r.label = "DRAFT · fp " + ("PLACEHOLDER" if a.stock_footprint else "UNCHECKED")
    return r


def part_status(ws, a):
    r = Result("part status")
    r.log = log_path(ws, "part-status")
    rc, out = run_tool(ws, [python(), "tools/status.py", *a.values, "--json"], r.log, cwd=ws.parts)
    if rc == 2:
        raise Usage(f"unknown part: {' '.join(a.values)} (agenteda status lists the parts)")
    try:
        rows = json.loads(out[out.index("["):])
    except ValueError:
        r.broken = True
        r.findings.append("tools/status.py gave no JSON (see log)")
        return r
    r.label = L.lowest_line([x.get("label_line") for x in rows]) if all("label_line" in x for x in rows) else \
        "no label (library predates lib.label)"
    r.counts.update(parts=len(rows), released=sum(x["released"] for x in rows))
    for x in rows:
        head = "RELEASED" if x["released"] else "NOT RELEASED"
        r.findings.append(f"{x['value']}: {x.get('label_line', '?')}; {head}, {x['checked']} of {x['matters']} rows checked")
        lab = x.get("label") or {}
        r.findings += [f"{x['value']} footprint: {f}" for f in lab.get("footprint_findings", [])]
        if x["needs_check"]:
            r.findings.append(f"{x['value']} needs a check: {', '.join(x['needs_check'][:12])}"
                              + (" ..." if len(x["needs_check"]) > 12 else ""))
    r.data = {"parts": rows}
    return r


# ---------------------------------------------------------------- jobs

def jobs_cmd(ws, a):
    if a.action == "_run":
        return J.run(ws, a.id)
    r = Result("jobs")
    if a.action == "start":
        if a.kind == "verify":
            argv = [python(), "tools/verify.py"]
            j = J.start(ws, "verify", argv)
        elif a.kind == "part-check":
            argv = J.part_check_argv(ws, a.value or "")
            if not argv:
                raise Usage(f"unknown part {a.value!r} in {ws.parts}")
            j = J.start(ws, "part-check", argv, cwd=ws.parts)
        else:
            raise Usage("jobs start verify | part-check <Value>")
        r.findings.append(f"started {j['id']} ({' '.join(j['argv'])[:120]})")
    elif a.action == "resume":
        ids = J.resume(ws)
        r.findings.append(f"resumed {len(ids)}: {', '.join(ids)}" if ids else "nothing to resume")
    js = J.load(ws)
    r.counts.update({k: v for k, v in J.counts(js).items() if v})
    for j in reversed(js[-20:]):
        r.findings.append(f"{j['id']}: {j['state']}" + (f" · {j['verdict']}" if j.get("verdict") else "")
                          + f" · log {j['log']}")
    r.data = {"jobs": js}
    return r


# ---------------------------------------------------------------- doctor

SETUP_ENV = Path(__file__).resolve().parents[2] / "scripts" / "setup-env.sh"


def _ci_pin(root, key):
    wf = Path(root) / ".github" / "workflows" / "verify.yml"
    m = re.search(rf"^\s*{key}:\s*(\S+)", wf.read_text(encoding="utf-8") if wf.is_file() else "", re.M)
    return m.group(1) if m else ""


def _tool_version(argv):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        return (r.stdout + r.stderr).strip() if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def doctor(ws, a):
    """Read-only: is every tool this repo's scripts need installed at the version its CI pins? Never installs; the
    fix is plugin/scripts/setup-env.sh (Linux root). Does not touch docker: KiCad via docker counts as on demand."""
    r = Result("doctor")
    r.log = log_path(ws, "doctor")
    checks = {}

    def check(name, ok, detail):
        checks[name] = {"ok": bool(ok), "detail": detail}

    py = python()
    v = _tool_version([py, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"])
    check("python3.12", v == "3.12", f"{py}: {v or 'does not run'} (CI uses 3.12; $AGENTEDA_PYTHON or python3.12)")
    check("matplotlib", _tool_version([py, "-c", "import matplotlib"]) is not None, "import matplotlib with " + py)
    pin = _ci_pin(ws.root, "PCB_VERSION")
    if pin:
        found = {n: _tool_version([n, "--version"]) for n in ("pcb", f"pcb-{pin.lstrip('v')}") if shutil.which(n)}
        ok = any(pin.lstrip("v") in (o or "") for o in found.values())
        check(f"pcb {pin}", ok, "; ".join(f"{n}: {o}" for n, o in found.items()) or "pcb is not on PATH")
    else:
        check("pcb", shutil.which("pcb"), "pcb on PATH (no PCB_VERSION pin in .github/workflows/verify.yml)")
    check("pdftoppm", shutil.which("pdftoppm"), "poppler, renders schematic sheets")
    if ws.kind == "blocks":
        check("zsh", shutil.which("zsh"), "runs tools/schematic/*.sh")
        local = os.environ.get("KICAD_CLI") or shutil.which("kicad-cli") or Path(MAC_KICAD).is_file()
        wrapper = (ws.root / ".github" / "scripts" / "kicad-cli").is_file() and shutil.which("docker")
        check("kicad", local or wrapper,
              "kicad-cli found" if local else "on demand through docker (agenteda show starts it and pulls the image)"
              if wrapper else "no kicad-cli and no docker")
    bad = [n for n, c in checks.items() if not c["ok"]]
    r.counts = {"missing": len(bad)}
    r.findings = [f"{n}: {checks[n]['detail']}" for n in bad]
    r.broken = bool(bad)
    r.data = {"checks": checks, "setup_script": str(SETUP_ENV)}
    if bad:
        r.next = f"bash {SETUP_ENV} (Debian/Ubuntu as root; elsewhere install the tools listed)"
    with open(r.log, "a", encoding="utf-8") as f:
        f.write(json.dumps(checks, indent=1) + "\n")
    return r


# ---------------------------------------------------------------- show

DOCKERD_WAIT = 40  # seconds for a freshly started daemon to answer
PULL_WAIT = 600  # seconds for the one-time KiCad image pull
MAC_KICAD = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"


def _docker_up():
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _start_dockerd(log):
    """Start a daemon only where nothing else can: root with dockerd installed (a container). Docker Desktop and
    systemd hosts have no dockerd on this path or are not root, so they are left alone. True when it answers."""
    if not (hasattr(os, "geteuid") and os.geteuid() == 0 and shutil.which("dockerd")):
        return False
    with open(log, "a", encoding="utf-8") as f:
        f.write("$ dockerd  (started detached by agenteda show: no docker daemon was running)\n")
        f.flush()
        try:
            subprocess.Popen(["dockerd"], stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             start_new_session=True)
        except OSError:
            return False
    deadline = time.monotonic() + DOCKERD_WAIT
    while time.monotonic() < deadline:
        if _docker_up():
            return True
        time.sleep(1)
    return False


def find_kicad(ws, log):
    """(env for the repo tools, None) when a kicad-cli can run, else ({}, the reason). Order: $KICAD_CLI, PATH, the macOS
    app (the repo scripts' own default), then the repo's docker wrapper: start the daemon where that is safe, pull the
    pinned image when it is missing, so a fresh container needs no setup."""
    if os.environ.get("KICAD_CLI"):
        return {}, None
    if shutil.which("kicad-cli"):
        return {"KICAD_CLI": shutil.which("kicad-cli")}, None
    if Path(MAC_KICAD).is_file():
        return {}, None
    wrapper = ws.root / ".github" / "scripts" / "kicad-cli"
    if not wrapper.is_file():
        return {}, "no kicad-cli on PATH (install KiCad 10 or set KICAD_CLI)"
    if not shutil.which("docker"):
        return {}, "no kicad-cli on PATH and no docker for .github/scripts/kicad-cli"
    tag = os.environ.get("KICAD_IMAGE_TAG", "")
    if not tag:
        wf = ws.root / ".github" / "workflows" / "verify.yml"
        m = re.search(r"^\s*KICAD_IMAGE_TAG:\s*(\S+)", wf.read_text(encoding="utf-8") if wf.is_file() else "", re.M)
        tag = m.group(1) if m else ""
    if not tag:
        return {}, "no kicad-cli on PATH and no KICAD_IMAGE_TAG (env or .github/workflows/verify.yml)"
    if not _docker_up() and not _start_dockerd(log):
        return {}, "no kicad-cli on PATH and the docker daemon is not running (start Docker, or install KiCad 10)"
    image = f"kicad/kicad:{tag}"
    have = subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0
    if not have:
        rc, out = run_tool(ws, ["docker", "pull", "-q", image], log, timeout=PULL_WAIT)
        if rc != 0:
            return {}, f"docker could not pull {image}: {first_line(out) or 'see the log'}"
    return {"KICAD_CLI": str(wrapper), "KICAD_IMAGE_TAG": tag}, None


def show(ws, a):
    r = Result("show")
    r.log = log_path(ws, "show")
    if ws.kind != "blocks":
        raise Usage("show runs in an AgentEDA-Blocks checkout (bench sheets live there)")
    bench = ws.root / "benches" / a.bench
    if not bench.is_dir():
        raise Usage(f"no bench {a.bench}: {', '.join(p.name for p in sorted((ws.root / 'benches').glob('*/')))}")
    if a.what == "report":
        pdf = bench / "docs" / "design-analysis.pdf"
        r.findings.append(str(pdf))
        r.data = {"path": str(pdf)}
        r.broken = not pdf.is_file()
        return r
    r.label = L.report_labels(ws.root).get(a.bench) or None  # the bench's computed label line, as `status` shows it
    kc, why = find_kicad(ws, r.log)
    if why:
        r.broken = True
        r.next = why
        r.data = {"paths": []}
        return r
    if a.what == "pdf":
        rc, out = run_tool(ws, ["zsh", "tools/schematic/export_pdf.sh", f"benches/{a.bench}"], r.log, env=kc)
        pdfs = sorted((bench / "docs").glob("*.pdf"))
        r.broken = rc != 0
        r.findings += [str(p) for p in pdfs if p.name != "design-analysis.pdf"]
    else:
        render = ws.parts / "tools" / "schematic" / "render.sh"
        out_dir = ws.state / "renders" / a.bench
        out_dir.mkdir(parents=True, exist_ok=True)
        pro = sorted((bench / "eda").glob("*.kicad_pro"))
        if len(pro) != 1:
            raise Usage(f"expected one .kicad_pro in {bench / 'eda'}")
        rc, _ = run_tool(ws, ["zsh", str(render), str(pro[0].with_suffix(".kicad_sch")), str(out_dir)], r.log, env=kc)
        pngs = sorted(out_dir.glob("sheet-*.png"))
        r.broken = rc != 0 or not pngs
        if pngs and not r.broken:
            base = viewer.ensure(ws.state, ws.state / "renders")
            if base:
                url = f"{base}/{a.bench}"
                r.findings.append(url + "  (live: refreshes when the sheets are re-rendered)")
                r.data["url"] = url
                r.data["opened"] = False
                if not (a.no_open or os.environ.get("AGENTEDA_NO_OPEN") or viewer.watched(base)):
                    r.data["opened"] = bool(viewer.open_browser(url))
        r.findings += [str(p) for p in pngs]
    if r.broken:
        r.next = "kicad-cli failed; see the log"
    elif a.what == "sheets":
        r.next = "the link is live (a page already open updates itself); Read a PNG only to judge it"
    r.data["paths"] = [f for f in r.findings if not f.startswith("http")]
    return r
