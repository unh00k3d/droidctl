# Agent Guidance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When something goes wrong, the agent sees the command that finds out why: through result hints, four Claude Code skills installed by `setup`, `droidctl guide <topic>`, `cheat` and MCP.

**Architecture:** Fix four bugs, then make hints name the next command. A new `droidctl/guidance.py` holds the playbook rows and topic metadata; topic bodies live in `droidctl/guides/*.md`. Everything agent-facing (skills, `guide`, MCP instructions/resources/tool, AGENTS.md blocks) is rendered from those, with drift tests. A new `droidctl/skills.py` installs/refreshes/uninstalls the skills with an ownership marker; `cmd_setup` calls it.

**Tech Stack:** Python 3.13, argparse, pytest (`.venv/bin/pytest`), the MCP Python SDK.

**Spec:** `docs/superpowers/specs/2026-12-14-agent-guidance-design.md`

## Global Constraints

- Commit straight to `main` (user preference); end every commit message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- `--json` on every new command; errors through `UserError` kinds in `ERROR_KINDS` (no new kinds).
- After changing a command, regenerate the AGENTS.md tables (`_command_table`, `_error_kind_table`); `tests/test_docs.py` must pass.
- Skill descriptions ≤ 1,024 chars. Core skill (rendered) ≤ today's size: 21,014 chars.
- Never overwrite a skill file the user edited or one without our marker (unless `--force`). Setup never fails because of skills.
- Skills install on every `cmd_setup` (explicit, `--ios`, and the auto-setup in `act.Session._setup`), unless `--no-skills`, `DROIDCTL_NO_SKILLS=1`, or `~/.claude` doesn't exist.
- No `crashes` suggestion on iOS (unsupported there). No per-action device call for the home check.
- Unit tests force `DROIDCTL_IOS_BACKEND=xcode` already (conftest); don't touch a phone in unit tests.
- Verified on the SM-N950F (API 28) only; don't claim API 30+ behaviour.

## Review Focus

1. **A user who edited their installed skill, then reruns setup** expects it untouched and told how to update. → Task 5 test `test_install_keeps_an_edited_skill`.
2. **A pre-existing `~/.claude/skills/droidctl/SKILL.md` from `skill install` before this change** (no marker) must not be clobbered by auto-setup. → Task 5 test `test_install_keeps_a_markerless_skill`.
3. **A read-only or full home dir** during auto-setup must not break the agent's command. → Task 5 test `test_setup_survives_a_skill_write_error`.
4. **A permission dialog or share sheet after a tap** must not suggest `crashes`. → Task 3 test `test_new_app_that_is_not_home_gets_no_crash_hint`.
5. **The MCP text gets the warning twice** (once already in a new-screen render). → Task 2 test `test_mcp_text_does_not_repeat_a_warning`.

---

### Task 1: CLI bugs: `tap --scroll` at a list end, hints citing repo docs

**Files:**
- Modify: `droidctl/act.py:1246` (`_scroll_into_view`), `droidctl/act.py:211` (`Session.adb_device`), `droidctl/act.py` `cmd_crashes` iOS branch
- Test: `tests/test_act.py`

**Interfaces:** Produces nothing new.

- [ ] **Step 1: Write the failing tests** in `tests/test_act.py`:

```python
def test_tap_scroll_at_a_list_end_fails_typed_not_internal(home, monkeypatch):
    """tap/long-press have no --one-way; reaching the end must not raise AttributeError."""
    s = session(monkeypatch, tree("duplicates_scroll-a"))
    s._client.act_replies = [{"performed": False}] * 4
    with pytest.raises(UserError) as e:
        act.cmd_tap(args(text="No such row", scroll=True))
    assert e.value.kind in ("not-found", "offscreen")

def test_ios_only_hints_name_commands_not_repo_docs():
    import inspect
    src = inspect.getsource(act)
    assert "IOS-INTEGRATION.md §6 lists" not in src and "planned source (IOS-HANDOFF.md)" not in src
```

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_act.py -k "list_end or repo_docs" -v` → both FAIL (AttributeError `one_way`; the strings are present).
- [ ] **Step 3: Implement.** `a.one_way` → `getattr(a, "one_way", False)`. Hint at :211 → `"droidctl guide ios lists what works on an iPhone"`. `cmd_crashes` iOS hint → `"on an iPhone, droidctl logs --pkg BUNDLE_ID shows its recent log lines"`.
- [ ] **Step 4: Run** `.venv/bin/pytest tests/test_act.py -v` → PASS.
- [ ] **Step 5: Commit** `fix: tap --scroll at a list end; hints name commands, not repo docs`.

### Task 2: MCP bugs: mangled descriptions, invalid guide example, text that drops cues

**Files:**
- Modify: `droidctl/mcp.py` (`tool_specs` :183, `GUIDE` item 2, `result_for`)
- Test: `tests/test_mcp.py`

**Interfaces:**
- Produces: `mcp.guide_examples(text: str) -> list[tuple[str, list[str]]]` (tool name, argument keys) for every `` `name {key: ...}` `` in a guide text; Task 6 reuses it on the new instructions.

- [ ] **Step 1: Write the failing tests:**

```python
def test_descriptions_keep_their_case():
    tap = next(s for s in mcp.tool_specs() if s["name"] == "tap")
    assert "ACTION_CLICK" in tap["description"] or "iOS" in tap["description"]

def test_every_guide_example_is_a_valid_tool_call():
    specs = {s["name"]: s for s in mcp.tool_specs()}
    ex = mcp.guide_examples(mcp.guide())
    assert ex
    for name, keys in ex:
        assert name in specs, name
        assert set(keys) <= set(specs[name]["inputSchema"]["properties"]), (name, keys)

def test_mcp_text_carries_warning_toast_and_between_calls():
    spec = {"name": "tap"}
    payload = {"ok": True, "text": "unchanged", "warning": "still loading after 8 s",
               "toast": "Saved", "between_calls": [{"type": "toast", "text": "Hi"}]}
    blocks, _, _ = mcp.result_for(spec, payload, "unchanged", 0)
    t = blocks[0]["text"]
    assert "warning: still loading" in t and 'toast: "Saved"' in t and 'toast "Hi"' in t

def test_mcp_text_does_not_repeat_a_warning():
    payload = {"ok": True, "warning": "W1", "text": "x"}
    blocks, _, _ = mcp.result_for({"name": "tap"}, payload, "x\n! W1", 0)
    assert blocks[0]["text"].count("W1") == 1
```

(Check the real `tap` help string first and assert on a word from it with an upper-case letter after the first character; `.capitalize()` lowercases it.)

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_mcp.py -v` → the four FAIL.
- [ ] **Step 3: Implement.** In `tool_specs`: `h[:1].upper() + h[1:]`. GUIDE item 2: `action {ref: 4, label: "Delete"}`. `guide_examples` with a regex over `` `(\w[\w-]*) \{([^}]*)\}` `` taking keys `(\w+):`. In `result_for` (success path only), append to the text, each only if its value isn't already a substring of it: `warning: <warning>`, `toast: "<toast>"`, and `between calls: ` + `"; ".join(daemon._fmt_between(b) ...)` (import the formatter; don't duplicate it).
- [ ] **Step 4: Run** `.venv/bin/pytest tests/test_mcp.py -v` → PASS.
- [ ] **Step 5: Commit** `fix(mcp): keep description case, valid guide example, warnings/toasts/between_calls in text`.

### Task 3: Hints that name the next command

**Files:**
- Modify: `droidctl/act.py` (`HANDLED_NO_CHANGE` :664, `finish` :668-770, `_after_launch` :2036-2045, `Session`)
- Test: `tests/test_act.py`

**Interfaces:**
- Produces: `Session.home_pkg -> str | None` (property, cached per session; Android only; `None` on iOS or when it can't be resolved). Resolved by `cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME` (last non-empty line, the part before `/`). Called only from `finish` when `new_screen` and the package changed.
- Produces: `act.CRASH_HINT = "the app may have crashed: droidctl crashes --pkg {pkg} --since 2m (then droidctl logs --pkg {pkg} --level E; more: droidctl guide debug)"`.

- [ ] **Step 1: Write the failing tests** (use the `session(..., shell=...)` helper to answer the resolve call; pick two fixtures from `tests/fixtures` whose packages differ, one standing in for the launcher):

```python
def test_landing_on_home_suggests_crashes(home, monkeypatch):
    # pre: the test app; post tree's pkg is what resolve-activity returns
    ...
    out = act.cmd_tap(args(target=str(ref)))
    assert out["new_screen"] and f"droidctl crashes --pkg {app_pkg}" in out["warning"]

def test_new_app_that_is_not_home_gets_no_crash_hint(home, monkeypatch):
    # same, but resolve-activity names some other launcher
    assert "crashes" not in (out.get("warning") or "")

def test_home_pkg_is_resolved_once(home, monkeypatch):
    # two landings → one resolve-activity shell call

def test_launch_timeout_hint_names_crashes(home, monkeypatch):
    # wait_for raises timeout → UserError timeout whose hint contains "droidctl crashes --pkg P --since 2m"

def test_handled_without_change_points_at_logs(home, monkeypatch):
    # existing handled-click setup → out["text"] contains "droidctl logs --pkg" and "do not tap again"
```

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_act.py -k "home or crash_hint or launch_timeout or points_at_logs" -v` → FAIL.
- [ ] **Step 3: Implement.** In `finish`: when `new_screen and not sess.ios and pre.get("pkg") and post.pkg != pre["pkg"] and post.pkg == sess.home_pkg`, append `CRASH_HINT.format(pkg=pre["pkg"])` to `out["warning"]` (join with `"; "` like `still_loading`). `_after_launch` timeout hint → `CRASH_HINT.format(pkg=pkg)`. `HANDLED_NO_CHANGE` gains `"; to see what the app did: droidctl logs --pkg {pkg} --level W"`, formatted with `post.pkg` where it's used.
- [ ] **Step 4: Run** `.venv/bin/pytest tests/test_act.py tests/test_toast.py -v` → PASS (fix any test that pinned the old texts).
- [ ] **Step 5: Commit** `feat: results name the next command (crashes on a landing home, logs after a handled click)`.

### Task 4: One guidance source, four topics, `droidctl guide`

**Files:**
- Create: `droidctl/guidance.py`, `droidctl/guides/core.md`, `droidctl/guides/debug.md`, `droidctl/guides/proxy.md`, `droidctl/guides/ios.md`, `tests/test_guidance.py`
- Delete: `droidctl/SKILL.md` (its text moves into the guides)
- Modify: `droidctl/cli.py` (`_skill_text`, `cmd_skill` print path, new `cmd_guide`/`render_guide`, parser, `__doc__` quick start), `pyproject.toml:42`, `MANIFEST.in`, `tests/test_docs.py`, `tests/test_packaging.py:38`, `droidctl/daemon.py` `READ_ONLY` (+`"guide"`)

**Interfaces:**
- Produces, in `droidctl/guidance.py`:
  - `Row = namedtuple("Row", "symptom run why platforms topic core mcp")` (`platforms` in `{"both","android","ios"}`; `core`/`mcp`: bool, shown in the core skill / the MCP instructions)
  - `PLAYBOOK: list[Row]`
  - `TOPICS: dict[str, dict]`: `{"core": {"skill": "droidctl", "description": ...}, "debug": {"skill": "droidctl-debug", ...}, "proxy": {"skill": "droidctl-proxy", ...}, "ios": {"skill": "droidctl-ios", ...}}`
  - `GUIDE_TOPICS = ("core", "debug", "proxy", "ios", "commands")`
  - `topic_text(name: str) -> str` (body without frontmatter; `commands` is generated)
  - `skill_text(name: str) -> str` (frontmatter `name`/`description` + `topic_text`)
  - `playbook_table(rows: list[Row]) -> str` (Markdown `| when you see | run |`)
  - `command_reference() -> str` (every command: usage line, then each option with its argparse help)
  - `commands_in(run: str) -> list[str]`: each backticked span in a row's `run` that starts with a parser command name (e.g. `"crashes --pkg PKG --since 5m"`)
  - `CORE_TABLE_HIDE = {"version", "cheat", "skill", "guide", "dump-fixture", "login", "logout", "daemon", "serve", "mcp", "ping"}`
- Placeholders the guides may use: `<!-- ERROR-KINDS -->`, `<!-- COMMANDS:core -->` (`cli._command_table(exclude=CORE_TABLE_HIDE)`), `<!-- PLAYBOOK:core -->` (rows with `core`), `<!-- PLAYBOOK:debug -->` (rows with topic `debug`).
- Produces in `cli.py`: `_command_table(exclude: set = frozenset()) -> str`; `cmd_guide(a) -> {"ok", "topic", "text"}`; `_skill_text()` now returns `guidance.skill_text("core")`.

**Content** (move, don't rewrite, today's SKILL.md text; then add):
- `core.md`: today's rules (1–6), tapping, setup/daemon/devices (incl. hardened apps / `diagnose`), the example block, then "## When the result looks wrong" with `<!-- PLAYBOOK:core -->` followed by "More: `droidctl guide debug` (crashes, logs, assertions), `droidctl guide proxy` (traffic), `droidctl guide ios` (iPhone), `droidctl guide commands` (every option)". Add to the rules: read every result (never `>/dev/null`), never `sleep` (actions settle; `wait`), timeouts are seconds while `--settle`/`--quiet` are ms. Fix the intro: the core table is not "the whole interface"; `droidctl guide commands` is. End with `<!-- COMMANDS:core -->`.
- `debug.md`: opens "Assumes the `droidctl` skill's rules (`droidctl guide core` prints them)." Then `<!-- PLAYBOOK:debug -->`, then a short section per tool: `crashes` (dropbox; outlives logcat; `--since`, `--kind`, `--full` for an ANR's body), `logs` (`--pkg` = that pid plus its crash-buffer stack in `crash`; `--level E/W`; `--tag`; `--marks`; marks never show in `--pkg` output, read `logs --marks` separately and line up by time), `mark`, `watch` / `wait --toast` (both only see events after they start: a toast from the action you just ran is in that result's `toast` or the next result's `between_calls`), `expect`, `current`, `where`, `shot` for evidence.
- `proxy.md`, `ios.md`: today's sections, each opening with the same "Assumes…" line; iOS runtime notes before signing setup.
- `TOPICS` descriptions (exact):
  - core: "Drive a real Android phone, emulator or iPhone from the shell through its accessibility tree: read the screen as elements with refs, tap/type/scroll by element (not coordinates), wait for UI state, launch apps, take screenshots, batch steps. Use whenever a task needs a phone: automating a flow, testing an app, reproducing a UI bug, or checking what a screen shows. Requires the `droidctl` CLI."
  - debug: "Find out why an Android or iPhone app crashed, froze, closed, restarted or did nothing, with droidctl: crash and ANR reports, the app's logcat, markers between steps, pushed events, and assertions on element state. Use when testing or verifying an app, reproducing a bug, reading logs/logcat, or when a droidctl result shows the home screen, a missing app, or no change."
  - proxy: "Capture or inspect one Android app's HTTP/API traffic with droidctl: route only that app through a per-app VPN to your proxy, mark steps, read failed requests, and restore the phone owner's own VPN setup afterwards. Use for API inspection, interception, pentesting, or network errors in an app under test."
  - ios: "Drive an iPhone with droidctl: guided setup (Trust, Developer Mode, Apple sign-in), signing errors, and how iOS differs (points not pixels, no system Back, pop-ups, typing, logs). Use when droidctl devices shows an iPhone, the task names one, or an error kind is signing, not-trusted or profile-expired."
- `PLAYBOOK` rows (exact commands; wording may be tightened; `core`=C, `mcp`=M):

| symptom | run | topic | platforms | C | M |
|---|---|---|---|---|---|
| an action's result shows the home screen, or the app you drove is gone | `crashes --pkg PKG --since 5m`; empty → `logs --pkg PKG --level E` | debug | android | ✓ | ✓ |
| launch failed with `timeout` | `crashes --pkg PKG --since 2m`, then `logs --pkg PKG --level E`; retry with `launch PKG --stop` only after | debug | android | ✓ | ✓ |
| an "isn't responding" dialog, or the app froze | `crashes --pkg PKG --kind anr --full`, then `logs --pkg PKG --level W` | debug | android | ✓ | |
| `handled:true` / unchanged but received, and you expected something | don't tap again; `logs --pkg PKG --level W` for what the app did | debug | both | ✓ | ✓ |
| a warning says the click was performed but nothing happened | check the screen, then `tap … --method gesture` once | core | android | ✓ | |
| not where you thought (`not-found` naming another screen) | `current`, then `back` or `launch PKG` | core | both | ✓ | |
| something loads after the action (spinner, "still loading") | `wait --role progress --gone` / `wait --text X` (seconds) | core | both | ✓ | ✓ |
| need pass/fail on a state | `expect --text X --checked` (… `--value`, `--gone`) | debug | both | ✓ | |
| several same-labelled controls (`ambiguous`) | a spatial locator (`--right-of`), `where REF` | core | both | ✓ | |
| target scrolled away (`offscreen`) | `tap --text X --scroll` / `scroll-to --text X` | core | both | ✓ | |
| blank screen, `no tree for app window` | `diagnose` | core | android | ✓ | ✓ |
| `not-installed`, `connection`, `no-device` | `doctor` (give its `next_steps` to the user) | core | both | ✓ | ✓ |
| `dispatched: maybe` / `unconfirmed` | `snapshot`, then repeat only if it visibly didn't happen | core | both | ✓ | ✓ |
| you'll need logs per step later | `mark "step"` before each step; `logs --marks` | debug | both | | |
| what happened while you weren't looking | the next result's `between_calls`; `watch --timeout 5` for what comes next | debug | both | | |
| need an app's traffic | `proxy on --app PKG`, `mark` per step, `proxy log --failed`, always `proxy off` | proxy | android | ✓ | |
| need a package name | `apps --filter TEXT` (matches package names on Android, display names on iOS) | core | both | ✓ | |

- [ ] **Step 1: Write the failing tests** in `tests/test_guidance.py`:

```python
import pytest
from droidctl import cli, core, guidance as G

def test_every_playbook_command_and_flag_exists():
    parser = cli.build_parser()
    for row in G.PLAYBOOK:
        for cmd in G.commands_in(row.run):            # helper: each `...` span starting with a command
            argv = cmd.replace("PKG", "p").replace("REF", "1").replace("X", "x").split()
            parser.parse_args(argv)                   # SystemExit = a stale row

@pytest.mark.parametrize("name", ["core", "debug", "proxy", "ios"])
def test_skill_frontmatter_and_size(name):
    text = G.skill_text(name)
    m = re.match(r"---\nname: (\S+)\ndescription: (.+?)\n---\n", text, re.S)
    assert m and m.group(1) == G.TOPICS[name]["skill"] and 80 < len(m.group(2)) <= 1024
    assert "<!--" not in text.split("\n---\n", 1)[1]

def test_core_is_not_bigger_than_before():
    assert len(G.skill_text("core")) <= 21014

def test_core_lists_every_error_kind_and_points_at_every_topic():
    t = G.skill_text("core")
    assert all(f"`{k}`" in t for k in core.ERROR_KINDS if k != "error")
    assert all(f"droidctl guide {n}" in t for n in ("debug", "proxy", "ios", "commands"))

def test_commands_reference_has_every_command_and_option_help():
    ref = G.topic_text("commands")
    for r in cli._surface():
        assert r["command"] in ref
    assert "--since" in ref and "phone-local time" in ref

def test_guide_command(capsys):
    out = cli.cmd_guide(argparse.Namespace(topic="debug", json=True))
    assert out["topic"] == "debug" and "crashes --pkg" in out["text"]
```

Retarget `tests/test_docs.py`: the `cli._command_table() in text` assertion moves to `G.topic_text("commands")` (the full table or reference is there); the frontmatter test checks `name: droidctl`. `tests/test_packaging.py:38`: `droidctl = ["guides/*.md"]`.

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_guidance.py tests/test_docs.py tests/test_packaging.py -v` → FAIL (no module).
- [ ] **Step 3: Implement** `guidance.py`, the four guides (content above), `guide` subcommand (`sub.add_parser("guide", parents=[jsonopt], help="what to run when: the playbook and topic guides (debug: crashes, logs, assertions; proxy; ios; commands: every option)")`, positional `topic`, `nargs="?"`, `choices=GUIDE_TOPICS`, default `core`), `render_guide` prints `text`. `render_cheat` ends with one dim line `guides: droidctl guide debug|proxy|ios|commands` (text mode only; `cheat --json` stays a list, where the `guide` row's help carries the same pointer). `__doc__` quick start gains `droidctl guide debug   # what to run when an app crashes or does nothing`. `pyproject`/`MANIFEST.in` ship `droidctl/guides/*.md`. Add `"guide"` to `daemon.READ_ONLY`. Regenerate the AGENTS.md command table.
- [ ] **Step 4: Run** `.venv/bin/pytest -q` → PASS. Also `make dist` and check the wheel lists `droidctl/guides/core.md` (update the Makefile check that names `droidctl/SKILL.md`).
- [ ] **Step 5: Commit** `feat: guidance source, four topic guides, droidctl guide`.

### Task 5: Skills: install, refresh, uninstall, and in setup

**Files:**
- Create: `droidctl/skills.py`, `tests/test_skills.py`
- Modify: `droidctl/cli.py` (`cmd_skill` install/uninstall, `skill` parser, `cmd_setup`, setup parser `--no-skills`, `_doctor`), `droidctl/act.py` `Session._setup` (pass `no_skills=False`, print the note), `tests/test_docs.py::test_skill_install_and_refuse_to_overwrite` (rewrite for four skills)

**Interfaces:**
- Consumes: `guidance.TOPICS`, `guidance.skill_text(name)`.
- Produces, in `droidctl/skills.py`:
  - `DEFAULT_ROOT = "~/.claude/skills"`
  - `marked(text: str) -> str`: inserts `<!-- droidctl-skill v=<__version__> sha=<sha256 of the body below the marker, first 16 hex> -->` on the line after the frontmatter's closing `---`
  - `status(path: str) -> str`: `"missing" | "current" | "stale" | "edited" | "foreign"` (foreign = no marker; edited = marker's sha ≠ body; stale = ours, unedited, ≠ what we'd write now)
  - `install(root: str, force: bool = False) -> dict`: `{"root", "installed": [names], "updated": [names], "current": [names], "kept": [{"name", "reason": "edited"|"foreign"}]}`; writes `<root>/<skill>/SKILL.md` for missing/stale, and for edited/foreign only with `force`
  - `uninstall(root: str) -> dict`: `{"removed": [names], "kept": [names]}`; removes a skill dir only if its SKILL.md has our marker and the dir holds nothing else
  - `install_default() -> dict | None`: `None` when `DROIDCTL_NO_SKILLS` is set or `~/.claude` doesn't exist; otherwise `install(DEFAULT_ROOT)`; an `OSError` becomes `{"warning": "could not write skills: <e>"}`
- Setup results gain `"skills": <install_default() result>` (omitted when `None`). The rendered setup output prints one line when anything was installed or updated: `installed droidctl skills into ~/.claude/skills (Claude Code loads them next session; --no-skills to skip)`, and one line per kept file: `kept your edited <path>; droidctl skill install --force updates it`.
- `Session._setup` (auto-setup) runs the same path; when `installed` or `updated` is non-empty it writes the line above to stderr (auto-setup has no result of its own to carry it).
- `doctor` adds a check `{"name": "skills", "ok": None, "detail": "<per-skill status>"}` (info, never a failure).

- [ ] **Step 1: Write the failing tests** in `tests/test_skills.py` (use `tmp_path`, `monkeypatch.setenv("HOME", ...)`):

```python
def test_fresh_install_writes_four_marked_skills(tmp_path)
    # install(str(tmp_path)) -> installed == ["droidctl","droidctl-debug","droidctl-proxy","droidctl-ios"]
    # each file starts with "---\nname: " and contains "<!-- droidctl-skill v="; status == "current"
def test_second_install_is_a_no_op(tmp_path)          # current == all four, installed == updated == []
def test_stale_skill_is_refreshed(tmp_path)            # write marked(old text) → updated == [name]
def test_install_keeps_an_edited_skill(tmp_path)       # append a line → kept reason "edited", file unchanged
def test_install_keeps_a_markerless_skill(tmp_path)    # today's unmarked SKILL.md → kept reason "foreign"
def test_force_overwrites_edited_and_foreign(tmp_path)
def test_uninstall_removes_only_ours(tmp_path)         # a foreign skill dir and a dir with an extra file stay
def test_install_default_skips_without_dot_claude(tmp_path, monkeypatch)   # -> None, nothing written
def test_install_default_respects_the_opt_out(tmp_path, monkeypatch)       # DROIDCTL_NO_SKILLS=1 -> None
def test_setup_survives_a_skill_write_error(tmp_path, monkeypatch)
    # make <root> a file → install_default() returns {"warning": ...}; cmd_setup on a fake device still returns ok
def test_setup_no_skills_flag(monkeypatch)              # --no-skills → no "skills" key, install_default not called
def test_auto_setup_installs_and_notes_on_stderr(monkeypatch, capsys)
```

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_skills.py -v` → FAIL.
- [ ] **Step 3: Implement** `skills.py`; `cmd_setup` becomes: `skills = None if a.no_skills else skills.install_default()` first (host-only, cheap; survives a device failure), then today's body (rename it `_setup_device(a)`), then attach `skills`. `skill` parser: `action` choices `("print", "install", "uninstall")`, help "print the core agent skill, or install/uninstall droidctl's four Claude Code skills". `setup` parser: `--no-skills` ("don't install or refresh droidctl's Claude Code skills; also DROIDCTL_NO_SKILLS=1"). Regenerate the AGENTS.md command table.
- [ ] **Step 4: Run** `.venv/bin/pytest -q` → PASS.
- [ ] **Step 5: Commit** `feat: setup installs droidctl's four Claude Code skills (marked, never over your edits)`.

### Task 6: MCP: instructions, `guide` tool, topic resources, when-clauses

**Files:**
- Modify: `droidctl/mcp.py` (`TOOLS`, `READ_ONLY_TOOLS`, `GUIDE`, `build_server` instructions/resources), `AGENTS.md` "## MCP" list
- Test: `tests/test_mcp.py`

**Interfaces:**
- Consumes: `guidance.PLAYBOOK` (rows with `mcp`), `guidance.topic_text`, `guidance.GUIDE_TOPICS`, `mcp.guide_examples` (Task 2).
- Produces: `mcp.instructions() -> str` ≤ 1,000 chars: one line "Android phone or iPhone automation: call `snapshot`, then act on its [refs].", then the `mcp` rows as "if <symptom> → <run>" lines in tool-call form, then "More: the `guide` tool (topics: debug, proxy, ios, commands) or the droidctl://guide resources." last.

- [ ] **Step 1: Write the failing tests:**

```python
def test_the_small_tool_set_is_all_there():   # update the pinned list: + "guide" at the end; docstring: why
def test_instructions_name_the_diagnosis_tools_and_fit():
    t = mcp.instructions()
    assert len(t) <= 1000 and "crashes" in t and "logs" in t and "iPhone" in t
    assert t.rstrip().endswith("resources.") or "guide" in t.splitlines()[-1]
def test_guide_tool_returns_a_topic():
    spec = next(s for s in mcp.tool_specs() if s["name"] == "guide")
    assert mcp.build_argv(spec, {"topic": "debug"})[:2] == ["guide", "debug"]
    assert spec["annotations"]["readOnlyHint"]
def test_topic_resources_list():               # the server lists droidctl://guide and droidctl://guide/<topic> for each GUIDE_TOPICS
def test_when_clauses():                       # logs, crashes, wait, launch, shot descriptions each contain "when" or "after" or "if"; crashes says Android
```

`test_descriptions_are_short` and `test_every_guide_example_is_a_valid_tool_call` (Task 2) must still pass; extend the latter to `mcp.instructions()`.

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_mcp.py -v` → FAIL.
- [ ] **Step 3: Implement.** `TOOLS` gains `("guide", "guide", "What to run when something goes wrong, by topic: debug (crashes, logs, assertions), proxy, ios, commands (every option).")` and when-clause overrides for logs ("…; use when an app misbehaves: pkg + level E/W"), crashes ("Android: … use when an app vanished or froze"), wait, launch, shot, each ≤ 220 chars and ≤ 2 ". ". `GUIDE` gains item 9 rendered from the `mcp` rows. Server `instructions=instructions()`; resources: `droidctl://guide` (the MCP GUIDE) plus `droidctl://guide/<topic>` for each topic from `guidance.topic_text`; `read_resource` serves them. `"guide"` into `READ_ONLY_TOOLS`. Update AGENTS.md's MCP tool list.
- [ ] **Step 4: Run** `.venv/bin/pytest -q` → PASS.
- [ ] **Step 5: Commit** `feat(mcp): playbook instructions, guide tool and topic resources`.

### Task 7: AGENTS.md agent-facing sections come from the guides

**Files:**
- Modify: `AGENTS.md`, `droidctl/guidance.py`, `tests/test_docs.py`
- Create: `scripts/gen_docs.py`

**Interfaces:**
- Consumes: `guidance.topic_text`, `guidance.playbook_table`.
- Produces: `guidance.render_agents_md(text: str) -> str`: replaces everything between `<!-- BEGIN guide:<name> -->` and `<!-- END guide:<name> -->` with the generated block; names `playbook` (all rows), `debug`, `proxy`, `ios`. `scripts/gen_docs.py` rewrites AGENTS.md in place with it and with the two existing tables.

- [ ] **Step 1: Write the failing test:**

```python
def test_agents_md_guide_blocks_are_current():
    text = _read("AGENTS.md")
    for name in ("playbook", "debug", "proxy", "ios"):
        assert f"<!-- BEGIN guide:{name} -->" in text
    assert G.render_agents_md(text) == text, "run: .venv/bin/python scripts/gen_docs.py"
```

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_docs.py -v` → FAIL.
- [ ] **Step 3: Implement.** In AGENTS.md: replace the bodies of "## iPhone (iOS 17+)", "## Proxy one app's traffic: `proxy`" and "## Wait and observe" with marker blocks (`ios`, `proxy`, `debug`), and add "## When the result looks wrong" with the `playbook` block after "## Act". Before replacing, diff each old AGENTS.md section against the matching guide and move anything only AGENTS.md had (e.g. `expect`'s examples, iOS details) into the guide, so nothing is lost. Then run the script.
- [ ] **Step 4: Run** `.venv/bin/pytest -q` → PASS.
- [ ] **Step 5: Commit** `docs: AGENTS.md agent sections generated from the guides`.

### Task 8: On-device check and records

**Files:**
- Modify: `PLAN.md` (Milestones: a dated entry), `CLAUDE.md` Status (one line: skills install on setup; `droidctl guide`)

- [ ] **Step 1:** With the SM-N950F attached (`DROIDCTL_SERIAL=<serial>`; `~/Android/Sdk/platform-tools` first on PATH), run `.venv/bin/python -m droidctl setup --json` and check `skills` in the result and the four files under `~/.claude/skills`. Run it again: all `current`.
- [ ] **Step 2:** `adb shell cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME` returns the Samsung launcher on API 28; record the output. If it doesn't, stop and report (the home check needs another source).
- [ ] **Step 3:** In the test app's `crash` scenario (TESTAPP.md), tap the crash button: the result's warning names `droidctl crashes --pkg <test app>`, and that command lists the crash.
- [ ] **Step 4:** On a long list, `tap --text "<no such row>" --scroll --json` ends `not-found`/`offscreen`, not `internal`.
- [ ] **Step 5:** Run the full suite (`.venv/bin/pytest -q`) and the e2e suite (`DROIDCTL_SERIAL=… .venv/bin/pytest tests/e2e -q`). Record the results in PLAN.md (dated 2026-12-14 or the actual date), note the benchmark is deferred (spec §9), commit `docs: agent guidance verified on the SM-N950F`, and push.
