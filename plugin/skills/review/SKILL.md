---
name: review
description: List and look at what stands between a design and REVIEWED - library rows and equation records without a current human stamp, and footprints not VERIFIED - with `agenteda review list` (filters --by-cause, --layout-critical, --feeds) and `agenteda review show <Part>[:<key>] | --block <Bench> [--pdf <link or file>]` (the rows with their datasheet crops); you run the session in Claude Code, `agenteda review start` then `agenteda review pr` (one stamp-only PR), and the mentor approves each stamp command at the permission prompt. Use when asked what needs review, to review or stamp rows, what blocks a release label, or what layout depends on.
---
**Default way to review parts: in Claude Code, no browser page.**
1. `agenteda review list --feeds` names the rows. To look at them: `agenteda review show <Part>[:<key>]` or
   `agenteda review show --block <Bench>` (the block's rows: the same list `review list` gives).
2. The datasheet comes from the person, so they confirm it is the intended part. When the command prints "no local
   datasheet", read its "found on this machine" lines first (it searches Downloads and Desktop, or
   `AGENTEDA_DOC_DIRS`, by part Value and package code; never search by hand) and ask one message that lists every missing file (the "need" lines: the person may have to download them; for a package drawing web-search the vendor by package code and drawing number and give the link, never a guessed URL) for the link or file path (offer the library's `datasheet_url`, which it prints, as
   the suggestion), then rerun with `--pdf <link or file>` for that part. A hash that differs from the library pin is
   a note, not a stop.
3. The command opens each datasheet crop in the viewer (macOS: Safari; `$AGENTEDA_VIEWER` overrides; `--open none`
   only prints the paths). The person
   compares each row with its image and gives the verdict; keep the list in the chat. Read an image only if they ask.
   Open each row's images yourself (`open -a Safari <absolute paths>`; the full datasheet page too: `open -a Safari "file://<pdf>#page=N"`, from `.git/agenteda/review-root/.review-cache/`
   when `--open none` prints relative ones) and confirm the command succeeded, one row per turn.
   **Card format, every row:** `Part:key`, the datasheet filename and PDF page (from the row's cite), then the value and
   conditions. Add a "check" line only when the row has a real trap (sibling row, sign, condition). No image paths, no
   restated history, no next-row list. Acknowledge a verdict in one short line ("recorded, not stamped"; give the stamp
   command once per session). Output tokens are the cost: one row, one short card.
4. **You run the whole flow in Claude Code; never hand the mentor a CLI command.** The stamp is the mentor's approval of
   the exact command at the permission prompt, which is why a stamp stays theirs. The library working copy is
   `AgentEDA-Parts-dev` (a sibling of this repo); use absolute paths so no `cd` is needed.
   - Before the first stamp of a session: `agenteda --repo <Parts-dev> review start` (their session branch from `origin/main`).
   - When they say "stamp the ok rows": one plain command with exactly the rows they confirmed `ok` in chat:
     `python3 <Parts-dev>/tools/stamp.py --approved-in-claude-code <Part:key>... --root <Parts-dev>`. It must be one command:
     no `cd`, `&&`, `;`, pipe or env prefix (the hook then refuses it); without the flag the tool refuses under
     `CLAUDECODE`. The prompt shows it to them and their approval is the stamp. It changes only their own stamp file.
   - At the end: `agenteda --repo <Parts-dev> review pr` (one stamp-only PR; library CI merges it by itself); read the
     PR's checks and relay the verdict and URL.
   - Never write `verified`, never stamp a row they did not confirm, never run the library's browser review page.
   - A remark that a result "looks right" is not a stamp request for rows they were not shown; ask which rows.

**Footprints.** There is no `Part:footprint` stamp. A footprint's state (VERIFIED, DIFF, PLACEHOLDER, UNCHECKED) is computed
from the part's `[land]` map: the footprint is measured against land rows, which are ordinary rows with datasheet
crops and stamps. Review a footprint by showing the land rows (`agenteda review show <Part>`), then stamp those rows as
above. To let the mentor judge the footprint itself, prepare these in the scratch directory and show one per turn:
1. The datasheet page with the land-pattern table, opened in Safari.
2. A derived-versus-footprint table: pad sizes and centres computed by a script from the datasheet letters (inches to
   mm in the script, never in prose), next to the `.kicad_mod` values, each assumption about a letter's meaning marked
   INFERRED.
3. A drawing of the pads (SVG) from the footprint's own coordinates, with the axes stated.
4. If a vendor STEP exists (the datasheet links it; a new vendor domain needs the mentor's approval to fetch): a 3D
   render. `kicad-cli fp export` is 2D only and `kicad-cli pcb render` needs a board file, so write a throwaway board
   with the footprint and the model into the scratch directory only (add a small Edge.Cuts outline so the camera has
   something to frame), render top and isometric views, show them, then delete the board. It is never in the repo, no
   layout is done, and the hook's layout warning is expected: say why. State that pad alignment was judged by eye.

**Formulas, also in Claude Code** ("review the INA229 formulas"). Python 3.12 only (`.venv/bin/python`).
1. Cards: `python3 tools/equations.py page <Block> --out-dir <scratch dir>` in AgentEDA-Blocks (library formulas: the
   same with `<Value>` in AgentEDA-Parts-dev). Read the `.md` it writes and show one formula per turn: id, what it
   calculates, the worked case (inputs with units and sources, the steps with numbers, the result) and the sanity
   check. Every number comes from the page; never compute one. FIX_FIRST: show its findings; no verdict is asked.
2. They reply `ok` or say what is wrong; a wrong one becomes a fix, never a stamp.
3. "Stamp the ok formulas": on a fresh branch `review/<block>-eq-<login>-<date>` from `origin/main` (stamps go in
   their own PR), one plain `python3 tools/equations.py stamp --approved-in-claude-code <id>...` with exactly the
   ids they confirmed. The permission prompt shows it; their approval is the stamp.
4. `agenteda verify`, commit only the stamped `equations.toml` files, push, open the PR. CI checks that every new
   stamp names the PR author. Never run the browser review page (`equations.py` `review`).

Run `agenteda review list` with the filter that answers the question: `--by-cause` (no stamp, STALE, PDF_CHANGED,
machine stamp, footprint state, formula), `--layout-critical` (footprints, land rows, pinouts) or `--feeds` (which
block each item feeds). Relay the table.
