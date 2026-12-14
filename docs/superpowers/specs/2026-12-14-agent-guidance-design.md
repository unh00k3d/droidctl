# Agent guidance: telling agents what they can do, when they need it

Date: 2026-12-14. Status: design, awaiting approval.

## Why

Agents driving phones with droidctl don't use most of what it offers. The audit
(a 7-agent read-only workflow, 2026-12-14) measured it:

- **Field transcripts** (uni-mobile, pentest-team; ~1,900 droidctl calls, all CLI through
  Bash, no MCP): agents never used `mark`, `diagnose`, `expect` or `crashes`; `watch` 3 times,
  `where` twice. They slept instead of waiting (570 sleeps in 334 of 660 commands), threw
  action results away (`>/dev/null` in 414 commands, which once hid a landing on systemui),
  and grepped logcat noise by hand for crashes instead of `logs --level E`.
- **The skill was not installed** for any of them. They learned from `cheat` (20 calls),
  `--help` (~17) and an orchestrator brief that never named `logs` or `crashes`.
- **The docs teach how, not when.** SKILL.md mentions `logs` only as "read back marks";
  `crashes`, `watch`, `current`, `where` appear only in the generated table. The MCP guide
  never mentions `logs` or `crashes`, and the MCP `instructions` line (the only text most
  clients inject) names no observation tool. The skill's description has no crash, log,
  traffic or verify trigger, so it may not even load for "why does the app crash".
- **Result text changes behaviour; docs barely do.** In the benchmark, the `handled:true`
  wording fix took failures from 12 to 0 and cut verification calls after the last action
  from 146 snapshots / 41 shots to 39 / 3. Agents follow hints.

The goal: at the moment something goes wrong, the agent sees the command that finds out why,
whichever way it learned droidctl (installed skills, `cheat`, `--help`, an error hint, MCP).

## Goals

1. Every result or error that signals trouble names the next command to run.
2. Four Claude Code skills, each with a precise trigger description, installed by default
   during `droidctl setup`.
3. The same guidance reachable without any skill: `droidctl guide <topic>`, `cheat`, MCP.
4. One source for the guidance, so SKILL files, MCP text and AGENTS.md cannot drift.
5. A measured effect (CLAUDE.md: measure, don't assume), as a later, separate piece of work:
   it does not gate shipping (user decision 2026-12-14). Ship the fixes, hints and skills
   first; keep the skills unless the numbers later show harm.

## Non-goals

- New MCP tools for `expect`, `current`, `watch`, `where`, `mark`, `run`, `proxy`, `apps`
  (the audit found them missing). MCP stays "small on purpose"; the only new MCP tool is
  `guide`. A follow-up if MCP usage ever shows up. *(my call)*
- A structured/parsed logcat (the original idea in this conversation). Parked: first see
  whether agents use the existing `logs` once they know it.
- iOS crash reports for `crashes`.
- Skills for agents other than Claude Code (Codex, Cursor). `droidctl guide` covers them.

## Anti-goals (a failure even if it works)

- Guidance that teaches a wrong habit. The playbook must be checked against the code (see
  "Playbook corrections").
- A pointer the agent has to follow to learn its *first* step. Every symptom row gives the
  command to run now; topics hold the depth.
- Overwriting a skill file the user edited, or writing to `~/.claude` without saying so.
- A bigger always-loaded core than today's ~5.3k tokens (estimate).

## Approaches considered

- **A. Restructure the one SKILL.md in place** (symptom table, new description, slimmer
  iOS and table). Least code, but everything loads every time and MCP stays hand-written.
- **B. Core SKILL.md plus sibling topic files** read on demand. Pointers inside a file are
  read once at load and forgotten mid-task.
- **C. Separate specialised skills.** Each skill's description stays in the agent's context
  all session, so `droidctl-debug` can trigger twenty steps in when the app dies. Costs
  ~300 chars per extra description in every session, and install/update multiplies.
- **Picked: C as a hybrid.** Four skills generated from one source, the same text through
  `droidctl guide <topic>` for agents without skills, and the hint/result-text fixes
  underneath both. The user asked for specialised skills; the hint fixes are there because
  the agents we observed had no skills at all.

## Design

### 1. Bugs fixed first *(my call to include them: the docs would otherwise document around them)*

- `tap/long-press --scroll` crashes with `AttributeError: one_way` (`act.py:1246` reads
  `a.one_way`; only `scroll-to` defines it, `commands.py:101`). Field agents stopped using
  `--scroll` because of it. Reproduce on a device before fixing.
- The MCP guide's example `action {ref: 4, name: "Delete"}` is invalid (the field is
  `label`). Add a test that every GUIDE example passes `mcp.build_argv`.
- MCP tool descriptions are lowercased by `.capitalize()` (`mcp.py:183`).
- MCP text output drops `warning`, `toast` and `between_calls` on the unchanged/diff path
  (`daemon.py:801-815`, `act.py:732-735`): exactly the cues that should send an agent to
  `logs`/`crashes`. Put them in the text.
- Two hints cite repo docs an installed agent can't read (`act.py:211`, `act.py:2328`).

### 2. Hints and result text name the next command

- `launch` timeout: `crashes --pkg P --since 2m`, then `logs --pkg P --level E`.
- An action lands on the launcher (`new_screen` and `screen.pkg` is the launcher; the home
  package comes from resolving the HOME intent once per session and caching it, so no
  per-action device call *(my call)*), or the
  "the screen is now <launcher>; not tapping by position" warning: suggest `crashes --pkg P`.
  **Not** on any package change: permission dialogs, share sheets, browser hand-offs and
  sign-in all change the package without a crash, and `crashes` costs a `dumpsys` (60 s cap).
- `handled:true` / no visible change: "don't tap again; `logs --pkg P --level W` shows what
  the app did".
- Where a topic has the depth, the hint may end with `more: droidctl guide <topic>` (a
  command, so it works with or without skills installed).
- iOS: no `crashes` suggestion (unsupported there).

### 3. One guidance source

- A data module (e.g. `droidctl/guidance.py`) holds the **playbook**: rows of
  `{symptom, run, why, platforms, topic}`, and the **topic list** with each topic's trigger
  description. Topic bodies are Markdown files shipped in the package (e.g.
  `droidctl/guides/{core,debug,proxy,ios}.md`), with the existing generated placeholders
  (`<!-- COMMANDS -->`, `<!-- ERROR-KINDS -->`) plus a new `<!-- PLAYBOOK -->`.
- Everything below is rendered from it: the four skills, `droidctl guide`, the MCP
  instructions/resources/`guide` tool, `cheat`'s guides line, and AGENTS.md.
- **AGENTS.md** keeps its repo-only sections (architecture, development) hand-written, but
  its agent-facing sections (playbook, iPhone, proxy, debugging) are assembled from the
  topic files, with a drift test, so Goal 4 holds. *(my call)*

### 4. The four skills

| skill | loads when | holds |
|---|---|---|
| `droidctl` | any task that needs an Android phone, emulator or iPhone | rules (refs, read every result, never re-tap after `handled`/`maybe`, never sleep, never `>/dev/null`), the symptom table (top ~12 rows), setup/daemon/devices, hardened apps (`diagnose`), a trimmed command table, error kinds, "timeouts are seconds, `--settle`/`--quiet` are ms" |
| `droidctl-debug` | an app crashed, froze, closed, restarted or did nothing; testing, verifying or asserting; reproducing a bug; reading logs/logcat | `crashes`, `logs` (`--pkg` crash stack, `--level`, `--tag`), `mark`, `watch`, `expect`, `wait`, `current`, `where`, `shot` for evidence; the full debug playbook |
| `droidctl-proxy` | inspecting, intercepting or capturing an app's HTTP/API traffic | today's proxy section, `mark` per step, `proxy log --failed`, always `proxy off` |
| `droidctl-ios` | an iPhone (`devices` shows ios, the task names one, or a `signing`/`not-trusted` error) | today's iPhone section; signing setup text stays, but the runtime notes come first |

- Each specialised skill opens with one line: it assumes the `droidctl` skill's rules
  (and `droidctl guide` prints them if not loaded).
- Descriptions are written as triggers and stay under the 1,024-char cap (test it).
- Core size target ≤ today's ~5.3k tokens; aim lower (the audit's outline estimated
  ~2.6–3.2k). The full command table with option help moves to `droidctl guide commands`
  (fixing the "you never need --help" claim, which today is false: the table has option
  names only).

### 5. `droidctl guide [TOPIC]`

- Prints a topic (`core` by default; `debug`, `proxy`, `ios`, `commands`); `--json` gives
  `{topic, text}`. No device, no daemon. `skill print` stays as an alias of `guide core`.
- `cheat` gains one line: `guides: droidctl guide debug|proxy|ios|commands`. `--help`'s
  epilog says the same.

### 6. MCP

- `instructions`: rendered from the playbook's top rows (~8 "if X → Y" rows first, the guide
  pointer last, under ~1k chars, so truncation keeps the rows). It says "Android or iPhone".
- New tool `guide {topic}` (read-only, tiny schema): clients rarely read resources, but
  models call tools.
- Resources `droidctl://guide/<topic>` from the same text; `droidctl://guide` stays as core.
- When-clauses in `TOOLS` descriptions for `logs`, `crashes` (Android only), `wait`,
  `launch`, `shot`, within the existing length test.
- `tests/test_mcp.py` pins the tool list: add `guide`, update AGENTS.md's MCP list.

### 7. Install by default in `setup`

- `droidctl setup` (Android and `--ios`) installs or refreshes the four skills into
  `~/.claude/skills/<name>/SKILL.md` and says so in its result. **This includes the
  auto-setup a first device command triggers** (user decision 2026-12-14): the observed
  agents never ran `setup` themselves, so auto-setup is the only way skills reach them.
  They load from the next session on; the result line says
  "installed droidctl skills into ~/.claude/skills".
- Skipped when `~/.claude` doesn't exist (no Claude Code on this host). *(my call)*
- `--no-skills` opts out; `DROIDCTL_NO_SKILLS=1` too, for scripted setups.
- **Ownership:** each generated file carries a marker (an HTML comment with the droidctl
  version and a hash of the body). setup overwrites a file only if its marker is present
  and its body still matches the hash (so: ours and unedited). An edited file, or one
  without a marker (installs from before this change), is left alone and reported
  ("run `droidctl skill install --force` to update"). Setup never fails because of skills:
  a write error is a warning.
- `skill install` installs all four (same ownership rule unless `--force`); new
  `skill uninstall` removes only directories whose file carries our marker.
- `teardown` leaves skills alone: it restores the phone, and skills live on the host.
  *(my call)*
- `doctor` reports the skills' state (missing, current, stale, edited) as info, not a
  failure.

### 8. Playbook corrections (the critic found these in the draft; they must not ship)

- `wait --toast` and `watch` only see events after they start (`Actions.kt:317`;
  `cmd_wait` passes no `since`): a toast from the tap that just ran is in that action's
  `toast` / the next result's `between_calls`, not in a later `wait --toast`.
- `logs --pkg` filters by the app's pid, so `mark` lines never appear in it; read
  `logs --marks` separately and line them up by time.
- `crashes` for an ANR gives only the subject line; the body needs `--full`.
- `watch` works on iOS; `wait --toast/--activity` don't.
- `apps --filter` matches package names only on Android (display names on iOS).
- iOS `logs` never fills `crash`; on iOS it's a 2 s window or the daemon's history.

### 9. Verification

- Drift tests: every playbook row's command and flags exist in the parser; every topic is
  installed and reachable by `guide`; every GUIDE/instructions example passes
  `build_argv`; descriptions under 1,024 chars; generated files match the source;
  `test_docs.py:68` retargeted (the full table now lives in `guide commands`, not the core).
- Unit tests for setup's skill install: fresh, refresh, edited file kept, no marker kept,
  no `~/.claude`, `--no-skills`, write error is a warning.
- Packaging: the wheel carries `droidctl/guides/*.md`; `test_packaging.py` checks it.
- **Measurement (later, its own plan; not urgent, user decision 2026-12-14):** add crash and no-op tasks to the benchmark with test-app DTA ground
  truth. TESTAPP.md's `crash` scenario exists; add an ANR scenario and a "did nothing"
  scenario (a test-app build and reinstall on the SM-N950F). *(my call)* Metric:
  calls from the first trouble signal to a correct diagnosis, plus task success.
  Arms *(my call)*: (0) today, (1) hints only, no skill (the field population),
  (2) hints + skills installed in a clean Claude config dir and run with `claude -p`,
  not pasted into the prompt (`bench/spatial.py:379` pastes today), so the
  description-triggering argument for separate skills is what gets tested.
  Record the numbers in PLAN.md.

## Left to the builder

- Module and file names, the playbook data shape, the marker format.
- Exact hint and description wording (within the rules above).
- Which playbook rows make the core's top 12 and the MCP top 8.
- Order of work, as long as the bugs (§1) and hints (§2) land before the skills.
