# Workspace, review and stamps for a team

Status: **planned** (mentor decision T1, 2026-12-05). This page is the target. Until a step below is marked done, the
specs in AgentEDA-Parts (`docs/spec/review.md`, `docs/spec/labels.md`) and AgentEDA-Blocks (`docs/spec/equations.md`,
`docs/spec/blocks.md`) describe what the tools do today; each implementation PR changes its spec and code together.

The problem it solves: a stamp counts only after review, PR, merge **and** a release tag that Blocks then pins. With
ten or more engineers on one library that is a queue behind one person, and a stamp is invisible to everyone,
its author included, until someone tags.

## Rules

### Stamps
1. **A stamp counts once it is on `main`.** It is a person's check of a row hash, so it depends on the row's content,
   never on a tag. `REVIEWED` no longer requires "the part is released".
2. **Anyone may stamp, the author included.** A stamp is a human check of what an agent or script parsed. Agents
   never stamp; the person approves each stamp at the Claude Code permission prompt.
3. **Stamps live in git**, one file per reviewer per part, outside the package folder (rule 4):
   - Parts: `review/<Mfr>/<Value>/stamps/<login>.toml`, a table keyed by row, sorted; each entry holds the row hash
     and the date.
   - Blocks: `stamps/blocks/<Block>/<login>.toml` for a block's formulas, `stamps/equations/<login>.toml` for shared
     topics.
   - A person edits only their own file, so two people's stamp PRs never conflict. `agenteda review` rebases its own
     branch before pushing and resolves its own file by union (stamps are a set).
   - Several people may stamp one row; any one current human stamp counts.
   - **Revoke:** a `[revoke.<row-key>]` entry in the revoker's own file (`target = "<login> <row-hash12>"`,
     `reason`). A revoked stamp stops counting. Anyone may revoke.
4. **Review state is outside every `pcb` package.** The stamp files, the generated ledger (`review.toml`) and
   `export_check.toml` move from `components/<Mfr>/<Value>/review/` to `review/<Mfr>/<Value>/`, and part READMEs carry
   no stamp or review status (`agenteda status` and the review page show it). No committed file holds anything a stamp
   decides: the ledger keeps row hashes, never a stamp or its state, and `docs/PARTS.md` carries no status, so a
   stamp PR is stamp files only (fix 2026-12-06: before it, CI failed a stamp-only PR on a stale ledger and the
   auto-merge classed one with the ledger as manual). Evidence (2026-12-05, `pcb` 0.4.105):
   - A file added under `components/Murata/GCM188/review/` made `pcb publish --check` list GCM188 for a new tag; the
     same file under a root `review/Murata/GCM188/` did not.
   - The `pcb` binary has no exclude option; any file in a component folder (README, component.toml, review/) is
     package content.
5. **One review session, one PR.** `agenteda review` collects the stamps approved in a session and opens one
   stamp-only PR. It **auto-merges** when CI proves: only the PR author's own stamp files changed, entries were only
   added (or revokes added), and every stamped row hash matches the row on `main`.
6. **Migration, once per repo:** a script moves each `verified = "human:<login> ..."` into `<login>.toml`; a test shows
   every label and count is identical before and after. Then the legacy format is no longer read and `lib.check`
   fails on a leftover `verified` key.

### Where a design reads what
7. **Circuit and analysis read each part at the tag `pcb.toml` pins**, from `pcb`'s cache
   (`~/.pcb/cache/github.com/<owner>/AgentEDA-Parts/components/<Mfr>/<Value>/<version>/`, which holds the whole
   component folder). `PARTS_VERSION` sets only the tools and docs version; the clean sibling Parts checkout is no
   longer needed.
8. **Labels read stamps from `main`** of Parts (rows) and Blocks (formulas), fetched and cached. A stamp counts only if
   its row hash equals the row at the pinned tag. Each report records the stamp-source commit SHA. Offline: the last
   cache, with a WARN giving its age and SHA; never a failure.
   - Parts rows (done): `agenteda status` fetches Parts `main`, caches its `review/` tree by commit
     (`~/.cache/agenteda/stamps/<owner>-<repo>/<sha>/`) and runs `lib.label` with `AGENTEDA_STAMPS_FROM` and
     `AGENTEDA_STAMPS_SHA` (Parts `docs/spec/stamps.md`, "Stamp source"); `--json` gives `data.stamp_source`.
   - Blocks formulas and the report's SHA line come with step 5, which moves Blocks analysis onto the pinned parts.

### Merging and tags
9. **Part PRs auto-merge on green CI.** A DRAFT part must be useful at once; the label says how far to trust it.
   Exception: a PR that lapses a current human stamp needs one approval from any engineer.
10. **Lapsed stamps:** CI comments on the PR with the lapsed rows and the `agenteda review` command, and the part's
    CODEOWNERS are notified. Never a merge block; the label drops.
11. **Component tags are automatic.** `release.yml` runs on every push to `main` and creates the tags
    `pcb publish --check` asks for. Stamp-only merges create none (rule 4). A library tag `vX.Y.Z` stays a manual
    milestone (mentor only).

### Outdated parts
12. **`agenteda outdated [<Block>...] [--all]`** (skill and command; `status` and the session brief show a count).
    Runs in any repo with a `pcb.toml` and follows board → block → part pins; no central scan. Levels:
    1. a changed row that an analysis reads;
    2. a changed pinout or `[land]` row;
    3. any other change.
    Each line names the part, pinned and latest tags and the changed rows. Warnings only: never a failed gate or a
    changed label. Level 1 and 2 also show in `verify` and in the report's open items.
13. **`agenteda outdated --update <Part|Block>`:** a branch, the pin bump, the analyses re-run, a PR with the
    `values.json` and label diff table. A person merges it. No bot bumps.

### Boards
14. **One git repo per board.** Blocks keeps blocks and benches; FourStringSwitchMonitor moves out with its history
    (`git filter-repo`), then Blocks removes it by PR.
15. **One-off circuits are local modules in the board repo.** A block is a deliberately designed reusable sheet (like
    an Altium managed sheet); a local module is never promoted to one just because it is reused.
16. **Non-library parts are allowed** on a board; they keep it DRAFT (as today).
17. **Board tools live in the `agenteda` CLI** (`board_label`, `stamp_block`, board verify), versioned with the
    plugin, so no board repo copies them.
18. **`agenteda board new <Name>`** creates `boards/<Name>/` from a template: `pcb.toml`, `<Name>.zen`, `analysis.py`,
    `spec.md`, a short `CLAUDE.md` pointing here, `CODEOWNERS`, and CI (verify, board label, `agenteda outdated`). It
    asks once before creating the private GitHub repo.

## Folder layout

```
~/agenteda/                    workspace root, not a repo
  AgentEDA/                    plugin, CLI, this page
  AgentEDA-Parts-dev/          library working copy   (role: parts)
  AgentEDA-Blocks/             blocks and benches     (role: blocks)
  boards/
    FourStringSwitchMonitor/   its own repo           (role: board)
    <NextBoard>/
```

`agenteda setup` asks for your roles (board, blocks, parts) and clones only those repos. A board engineer needs only
`AgentEDA` and the board; pinned Parts and Blocks come from the `pcb` cache.

## Order of work

| Step | Repo | What | Done |
|---|---|---|---|
| 1 | Parts | Move review state to `review/<Mfr>/<Value>/`, per-login stamp files, revokes, migration with identical-label test; README status out; `REVIEWED` without release | Parts #90; stamp state out of the ledger: Parts #93 |
| 2 | Parts | `check_stamps.py`: own-file, append-only, hash-match; auto-merge for stamp-only PRs; lapsed-stamp comment; part-PR auto-merge with the lapse exception | Parts #91 |
| 3 | Parts | `release.yml` on push to `main` | Parts #92 (first tag run waits for a `components/**` merge) |
| 4 | AgentEDA | `agenteda review` session batching and one PR; labels read stamps from `main` with cache and SHA | AgentEDA #41 (`agenteda review start` / `pr`); Parts labels from `main`: AgentEDA #42 with Parts #94 (rule 8 notes) |
| 5 | Blocks | Formula stamps in `stamps/`; analysis reads parts from the `pcb` cache at the pin; `PARTS_VERSION` narrowed | MVP: Parts v0.14.0 pinned (Blocks #50); block tags on push to `main` (Blocks #51); formula stamps in per-login files, report records the `stamps/` commit, stamp-only PRs auto-merge (Blocks #52). Later: analysis from the `pcb` cache (needs Parts #95 and a library tag); labels read formula stamps live from `main` |
| 6 | AgentEDA | `agenteda outdated` and `--update` | |
| 7 | AgentEDA | Board tools into the CLI; `agenteda board new`; `setup` roles | |
| 8 | Blocks | FourStringSwitchMonitor to its own repo | |

Branch protection on each `main` must allow the auto-merge paths in steps 2, 3 and 5 and nothing else; the mentor sets it.

**Minimum viable for a team (2026-12-06, mentor):** steps 1 to 5 as marked above. With them, ten people can stamp rows
and formulas at once (own files, no conflicts), stamps count on `main` without a tag, stamp-only PRs merge themselves,
and component and block tags are automatic. Steps 6 to 8 are conveniences for many boards and wait until a second
board or engineer needs them; until then `pcb add` bumps pins by hand and FourStringSwitchMonitor stays in Blocks.
