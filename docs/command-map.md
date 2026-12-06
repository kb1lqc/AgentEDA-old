# Command map

Every tool in AgentEDA-Parts and AgentEDA-Blocks today, and the `agenteda` command that will own it (P1,
kb1lqc/AgentEDA#3). The command names come from `docs/plan.md` (C1, C2); the assignment was settled in P3
(kb1lqc/AgentEDA#5), when the CLI was built: see "Settled in P3" at the end. **P3** marks a command that exists now.

How to read the "Future" column:
- **`agenteda <cmd>`**: the command runs this tool, or replaces it.
- **step of `<cmd>`**: an internal step of that command, not called on its own.
- **mentor only**: a person runs it; agents never do (stamps, merges, release tags).
- **CI internal** or **hook**: stays a CI script or a Claude Code or git hook (the plugin, C3, installs hooks).
- **no command in plan rev 7**: the plan names no command for it yet; open item for P3.

## AgentEDA-Blocks

| Tool | What it does today | Future |
|---|---|---|
| `tools/verify.py` | The whole after-change chain (env, builds, reports, binding, sync) as one verdict | `agenteda verify` (**P3**) |
| `tools/verify.py --schematic <bench>` | Apply twice, netlist diff, classified ERC | `agenteda verify` (schematic gates) |
| `tools/preflight.py` | What CI runs, before a push, one verdict | `agenteda verify --ci` (**P3**) |
| `tools/check_env.py` | Environment and naming checks (pcb version, workspace, library checkout and dep tags, old repo names, rails, title blocks, passive size) | step of `agenteda verify` (verify.py runs it); `agenteda doctor` checks the tool versions CI pins |
| `tools/check_reports.py` | Regenerates each bench report in a copy and compares | step of `agenteda verify` |
| `tools/bind.py` | Binds each block's analysis to its design | step of `agenteda verify` |
| `blocks/<Block>/analysis.py` | Per-block worst-case analysis; writes the bench report, charts, `values.json` | step of `agenteda verify` (outputs via `agenteda export`) |
| `analysis/smoke.py` | The pinned library loads | step of `agenteda verify` |
| `analysis/md_pdf.py` | Design-analysis Markdown to PDF; `--check` for staleness | step of `agenteda export` |
| `tools/bump_library.py` | Moves the repo to a new Parts release (version pin and dependencies together) | `agenteda promote` (dependency bump) |
| `tools/equations.py` | Equation records: new, find, lint, check, dossier, probe, inline, index, page | `check`: step of `agenteda verify` (**P3**); record states feed `review list` and the report label; authoring stays this tool |
| `tools/equations.py review`, `tools/eq_review.py` | A person's equation stamp page and PR button | mentor only |
| `tools/eq_worked.py` | Worked-calculation cards for the review page | step of the equation review page |
| `tools/review_packet.py` | Library rows a block reads that lack a current human stamp | stays the CI artifact (HTML evidence); `agenteda review list` (**P3**) gives the same rows from `library-inputs.json` without rerunning analyses |
| `tools/schematic/check_sync.sh` | Every bench schematic matches its `.zen`; PDFs and stamps current | step of `agenteda verify` |
| `tools/schematic/export_pdf.sh` | Reproducible bench schematic PDF | `agenteda show <Bench> pdf` (**P3**); `agenteda export` (P8) |
| `tools/schematic/stamp_hash.py` | Title-block hash of each sheet's last content commit | step of `agenteda export` |
| `tools/schematic/update_notes.py` | Sheet notes from analysis values | step of `agenteda verify` (after the analysis) |
| `tools/schematic/passive_text.py` | Passive text stacks; `--check` | step of `agenteda verify` |
| `tools/schematic/canon.py` | Canonical item order for generated sheets | step of the sheet generators |
| `tools/schematic/stamp_block.py` | Copies a block's arranged sheet onto a board per instance | no command in plan rev 7 (P7 hierarchy) |
| `benches/<Block>/arrange_sheet.py` | Places, wires and annotates one bench sheet | no command in plan rev 7 (SCH track) |
| `tools/hook_post_edit.py` | `pcb fmt` on an edited `.zen` | called by the plugin's PostToolUse hook for the edited file's repo (**P3**; the repo settings no longer wire it) |
| `tools/git/pre-commit` | Refuses a commit with an out-of-sync schematic | hook (git) |
| `.github/scripts/release.py` | Creates the tags `pcb publish --check` proposes | `/agenteda:release` (mentor only) |
| `.github/scripts/summary.py` | GitHub job summary | CI internal |
| `.github/scripts/install-pcb.sh` | Installs the pinned `pcb` | CI internal; `agenteda doctor` checks the version; `plugin/scripts/setup-env.sh` installs it for an environment |
| `.github/scripts/kicad-cli` | `kicad-cli` from the pinned KiCad image | CI; `agenteda show` falls back to it, starting dockerd (root only) and pulling the image if needed |

## AgentEDA-Parts

| Tool | What it does today | Future |
|---|---|---|
| `tools/verify.py` | The whole after-change chain (lib.check, lib.zen, lib.readme, ds_review, builds, tests) | `agenteda verify` |
| `tools/scaffold.py` | New part directory | `agenteda part new`, `agenteda part quick` (`--quick`, `--stock-footprint`) (**P3**) |
| `tools/status.py` | Is a part safe to use (ledger only), with its label | `agenteda part status` (**P3**) |
| `python3 -m lib.check` | Validates `component.toml` files | step of `agenteda verify`; the `part-check` job of `agenteda jobs` (**P3**); `agenteda part check` (P4) |
| `tools/table_xcheck.py` | Cross-checks rows against text-layer tables | step of `agenteda part check` |
| `tools/risk_rank.py` | Ranks rows by the risk of a wrong value | step of `agenteda part check` |
| `tools/ds_index.py` | Datasheet index from the PDF text layer | step of `agenteda part check` (run as a job: `agenteda jobs`) |
| `tools/ds_review.py` | Datasheet review record per part | step of `agenteda part check` (run as a job: `agenteda jobs`) |
| `tools/pins_from_sym.py` | Pin table skeleton from a KiCad symbol | step of `agenteda part quick` (skeleton; `--pdf` checks names against the DS pin table) (**P3**); `agenteda cad import` (P4) |
| `python3 -m lib.catalog` | Capacitor series catalog from a manufacturer export; `export-check` | `agenteda series import` |
| `lib/series.py`, `lib/capacitor.py` | Series components and capacitor selection | used by `agenteda family new` and `agenteda series import` |
| `python3 -m lib.zen` | Generates each Zener wrapper | step of `agenteda part new` and `agenteda verify` |
| `python3 -m lib.readme` | Generates part READMEs and indexes | step of `agenteda verify` |
| `tools/equations.py` | Library equation records | no command in plan rev 7 |
| `tools/review.py` | A person's datasheet check page, stamp and PR button | mentor only; the default way to look at the rows is `agenteda review show` (reuses its `build_model`, statement cards and crops; evidence is built in a scratch root with `tools/ds_review.py --root`, never in the library checkout) |
| `tools/stamp.py` | Writes a person's stamp file entries for checked rows | a person only (any engineer, approved at the Claude Code prompt); `agenteda review start` opens the session branch first and `agenteda review pr` commits the session's stamp files, rebases (own file merged by union), pushes and opens one stamp-only PR that library CI merges by itself |
| `tools/check_stamps.py` | Every stamp a PR adds names the PR author | CI internal (P4 stamp hardening) |
| `tools/pr_status.py` | The PR review-status comment | CI internal |
| `tools/schematic/erc.sh` | KiCad ERC counts by category | step of `agenteda verify` (schematic gates) |
| `tools/schematic/netcmp.py` | Netlist diff | step of `agenteda verify` (schematic gates) |
| `tools/schematic/overlap.py` | Text-overlap and dangling checks | step of `agenteda verify` (schematic gates) |
| `tools/schematic/render.sh` | Sheets to PNG | `agenteda show <Bench> sheets` (**P3**) |
| `tools/schematic/place.py`, `kicad_sexpr.py` | Placement helpers and S-expression I/O | library for the sheet generators |
| `tools/hook_post_edit.py` | Formats `.zen`, checks an edited part | called by the plugin's PostToolUse hook (**P3**) |
| `tools/pre-commit` | Optional git hook | hook (git) |
| `.github/scripts/release.py` | Creates the tags `pcb publish --check` proposes | `/agenteda:release` (mentor only) |
| `.github/scripts/summary.py`, `install-pcb.sh` | Job summary; pinned `pcb` | CI internal |

## Commands in the plan with no tool today

`agenteda init`, `agenteda source search`, `agenteda part pinmux`, `agenteda family new` (partly `lib/series.py`),
`agenteda constraints check`, `agenteda constraints confirm`, `agenteda budget`, `agenteda netcheck`,
`agenteda faults`, `agenteda eco`, `agenteda serve`, `agenteda watch`, `agenteda release --provisional`.

## New in P3

| New in P3 | What it does | Command |
|---|---|---|
| AgentEDA-Parts `python3 -m lib.label` | Maturity labels and footprint state (`docs/spec/labels.md` there); stamps from a cached Parts `main` | `agenteda status` (**P3**) |
| AgentEDA-Parts `lib/land.py` | Land-pattern check against datasheet rows through a `[land]` map | feeds the labels |
| AgentEDA-Blocks `analysis/_label.py` | The report's label bullet and section | step of each `analysis.py` |

## Settled in P3

- **One CLI, one contract.** Every command prints one verdict line (`agenteda <cmd>: OK|BROKEN · <label> · counts`), at
  most 5 findings, a log path; `--json` (`agenteda.<cmd>/1`); exit 0, 1 (broken), 2 (usage). Logs and jobs live in
  `<git dir>/agenteda/`, never tracked.
- **`doctor` is read-only:** it checks the tools (python 3.12, matplotlib, `pcb` at the repo's CI pin, poppler, zsh and KiCad for
  Blocks) and prints the fix, `plugin/scripts/setup-env.sh` (Debian/Ubuntu as root, idempotent, pins read from the repos' CI
  files). It never installs. SessionStart adds one `[env]` line when it finds a gap (`AGENTEDA_NO_ENV_CHECK=1` skips it).
  `check_env.py` and `analysis/smoke.py` stay steps of `agenteda verify`.
- **`tools/equations.py` has no `agenteda` command:** its `check` is a step of `verify`; its record states feed the
  label and `review list`; authoring stays this tool (the plan's light DRAFT records are P4).
- **`review list`** reads `library-inputs.json` and the ledger (seconds); `review_packet.py` stays the CI artifact with
  page images (it reruns every analysis).
- **`jobs`:** v1 kinds `verify` and `part-check` are read-only, so they need no branch of their own.
- **Stay as they are:** `stamp_block.py` (P7), `arrange_sheet.py` (SCH: `sch place`), the release scripts
  (`/agenteda:release`, mentor only), the stamp tools (mentor only; the plugin denies them to agents).

