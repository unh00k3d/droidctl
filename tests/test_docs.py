"""Drift tests: the docs are generated from (or checked against) the code."""
import pathlib
import re

import pytest

from droidctl import cli, core, guidance as G

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _read(name):
    path = ROOT / name
    if not path.exists():
        pytest.skip(f"{name} is not part of the installed package")
    return path.read_text()


# --- AGENTS.md -------------------------------------------------------------
def test_agents_md_command_table_matches_the_parser():
    """AGENTS.md pastes the generated table. Regenerate with:
    python -c 'from droidctl.cli import _command_table; print(_command_table())'"""
    _, sep, rest = _read("AGENTS.md").partition("## All commands\n")
    assert sep, "AGENTS.md lost its '## All commands' heading"
    table = "\n".join(l for l in rest.splitlines() if l.startswith("|"))
    assert table == cli._command_table(), "AGENTS.md command table is stale"


def test_agents_md_error_kinds_match_the_registry():
    """Regenerate with: python -c 'from droidctl.cli import _error_kind_table; print(_error_kind_table())'"""
    _, sep, rest = _read("AGENTS.md").partition("## Error kinds\n")
    assert sep, "AGENTS.md lost its '## Error kinds' heading"
    section = rest.split("\n## ", 1)[0]
    table = "\n".join(l for l in section.splitlines() if l.startswith("|"))
    assert table == cli._error_kind_table(), "AGENTS.md error-kind table is stale"


def test_every_command_is_in_the_docs_table():
    table = cli._command_table()
    for r in cli._surface():
        assert f"| `{r['command']}" in table


def test_locator_folding_only_hides_what_the_docs_explain():
    """The table folds the shared locators into LOCATOR; the folded set must be exactly
    the locator group commands.py defines, or the docs would hide a real option."""
    tap = next(r for r in cli._surface() if r["command"] == "tap")
    assert all(o in tap["options"] for o in cli._LOCATOR_OPTS)
    assert "LOCATOR" in cli._doc_usage(tap)
    for o in tap["options"]:
        if o not in cli._LOCATOR_OPTS and o not in cli._UNIVERSAL_OPTS:
            assert o in cli._doc_usage(tap)


# --- the core skill (droidctl/guides/core.md) ------------------------------
def test_skill_has_frontmatter_with_a_description():
    text = cli._skill_text()
    m = re.match(r"---\nname: droidctl\ndescription: (.+?)\n---\n", text, re.S)
    assert m and len(m.group(1)) > 80


def test_skill_has_no_unfilled_placeholders_and_lists_every_error_kind():
    text = cli._skill_text()
    assert "<!--" not in text, "a generated placeholder was left unsubstituted"
    for kind in core.ERROR_KINDS:
        if kind != "error":
            assert f"`{kind}`" in text, f"the skill does not mention error kind {kind}"
    assert cli._command_table(exclude=G.CORE_TABLE_HIDE) in text


def test_the_commands_guide_has_the_full_table():
    assert cli._command_table() in G.topic_text("commands")


def test_skill_install_installs_four_skills_and_keeps_edits(tmp_path):
    import argparse
    names = ["droidctl", "droidctl-debug", "droidctl-proxy", "droidctl-ios"]

    def run(action, force=False):
        return cli.cmd_skill(argparse.Namespace(action=action, dir=str(tmp_path), force=force))
    assert run("install")["installed"] == names
    core = tmp_path / "droidctl" / "SKILL.md"
    assert "<!-- droidctl-skill v=" in core.read_text()
    core.write_text(core.read_text() + "mine\n")
    assert run("install")["kept"] == [{"name": "droidctl", "reason": "edited"}]   # no refusal
    assert run("install", force=True)["updated"] == ["droidctl"]
    assert run("uninstall")["removed"] == names


# --- the daemon must never be a surprise (PLAN "Making the daemon visible") --
@pytest.mark.parametrize("doc,heading", [("README.md", "## Background daemon"),
                                         ("AGENTS.md", "## Daemon")])
def test_daemon_sections_exist_and_name_the_opt_outs(doc, heading):
    text = _read(doc)
    assert heading in text, f"{doc} lost its daemon section"
    section = text.split(heading, 1)[1].split("\n## ", 1)[0]
    for env in ("DROIDCTL_NO_DAEMON", "DROIDCTL_AUTOSTART", "DROIDCTL_IDLE", "--no-daemon"):
        assert env in section, f"{doc} daemon section does not mention {env}"


def test_help_epilog_mentions_the_daemon():
    epilog = cli.build_parser().epilog
    assert "daemon" in epilog and "DROIDCTL_NO_DAEMON" in epilog


# --- security wording (PLAN: never "no permissions") -----------------------
def test_readme_states_the_permission_model_exactly():
    text = _read("README.md")
    assert ("requests no Android permissions (not even INTERNET); its capabilities come\n"
            "  from being enabled as an accessibility service, which setup does and teardown undoes"
            ) in text


def test_manifest_really_requests_no_permissions():
    manifest = ROOT / "android/agent/src/main/AndroidManifest.xml"
    if not manifest.exists():
        pytest.skip("android sources are not part of the installed package")
    import xml.etree.ElementTree as ET
    root = ET.parse(manifest).getroot()          # comments are dropped, only elements count
    assert not [e for e in root.iter() if e.tag.startswith("uses-permission")]


# --- licensing ---------------------------------------------------------------
def test_notice_credits_what_the_source_credits():
    notice = _read("NOTICE")
    src = "\n".join(p.read_text() for p in (ROOT / "droidctl").glob("*.py"))
    for project in ("Artemis", "Maestro", "appium-mcp", "android_world", "chromectl"):
        if project in src:
            assert project in notice, f"the source credits {project} but NOTICE does not"
    assert "AGPL" in notice and "not included" in notice.lower()


def test_every_error_kind_the_code_raises_is_registered():
    """A kind missing from ERROR_KINDS is undocumented in AGENTS.md (the iOS setup's `signing`,
    `not-trusted` and `profile-expired` were, until 2026-10-22)."""
    import ast
    import pathlib
    from droidctl.core import ERROR_KINDS
    from droidctl.ios import runner
    root = pathlib.Path(cli.__file__).parent
    raised = set()
    for p in root.rglob("*.py"):
        for n in ast.walk(ast.parse(p.read_text())):
            if not isinstance(n, ast.Call):
                continue
            name = getattr(n.func, "id", None) or getattr(n.func, "attr", None)
            pos = {"UserError": 1, "Need": 0}.get(name)
            if pos is None:
                continue
            args = [k.value for k in n.keywords if k.arg == "kind"] + n.args[pos:pos + 1]
            raised |= {a.value for a in args if isinstance(a, ast.Constant) and isinstance(a.value, str)}
    for text in ("has not been explicitly trusted", "profile has expired", "No Account for Team",
                 "maximum number of apps", "Timed out while enabling automation mode",
                 "Developer Mode is disabled", "encountered an error (x)"):
        raised.add(runner.classify_output(text)[0])
    assert raised - set(ERROR_KINDS) == set()


def test_agents_md_guide_blocks_are_current():
    text = _read("AGENTS.md")
    names = ("playbook", "debug", "proxy", "ios")
    for name in names:
        assert f"<!-- BEGIN guide:{name} -->" in text
        assert f"<!-- END guide:{name} -->" in text
    assert sorted(m[1] for m in G._BLOCK.findall(text)) == sorted(names)
    assert G.render_agents_md(text) == text, "run: .venv/bin/python scripts/gen_docs.py"
