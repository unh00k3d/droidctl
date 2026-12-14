"""The guidance source (droidctl/guidance.py + droidctl/guides/*.md): the playbook must name
real commands and flags, every skill is well-formed, and the core stays small."""
import argparse
import re
import shlex

import pytest

from droidctl import cli, core, guidance as G

# placeholders a playbook `run` span may use, and a parseable value for each; `…` stands for
# "the locator you already used", so it becomes a real locator, not a positional
_PLACEHOLDERS = [(r"…", "--text x"), (r"\bPKG\b", "com.example.app"), (r"\bREF\b", "1"),
                 (r"\bTEXT\b", "x"), (r"\b[XYV]\b", "x")]


def _argv(span):
    for pat, val in _PLACEHOLDERS:
        span = re.sub(pat, val, span)
    return shlex.split(span)


def test_every_playbook_command_and_flag_exists():
    parser = cli.build_parser()
    checked = 0
    for row in G.PLAYBOOK:
        spans = G.commands_in(row.run)
        assert spans, f"row {row.symptom!r} names no command"
        for cmd in spans:
            parser.parse_args(_argv(cmd))             # SystemExit = a stale row
            checked += 1
        # a bare `--flag` span would go unchecked: name it inside a whole command instead
        assert not [s for s in re.findall(r"`([^`]+)`", row.run) if s.startswith("-")], row.run
    assert checked >= len(G.PLAYBOOK)


def test_playbook_rows_are_well_formed():
    for row in G.PLAYBOOK:
        assert row.platforms in {"both", "android", "ios"} and row.topic in G.TOPICS
        assert isinstance(row.core, bool) and isinstance(row.mcp, bool) and row.why
    # crashes is Android-only: no row may suggest it on an iPhone
    for row in G.PLAYBOOK:
        if any(c.split()[0] == "crashes" for c in G.commands_in(row.run)):
            assert row.platforms == "android", row.symptom
    table = G.playbook_table([r for r in G.PLAYBOOK if r.platforms == "android"][:1])
    assert table.startswith("| when you see | run |\n|---|---|\n") and "Android" in table


def test_commands_in_takes_only_command_spans():
    assert G.commands_in("`crashes --pkg PKG --since 5m`; empty → `logs --pkg PKG --level E`") == \
        ["crashes --pkg PKG --since 5m", "logs --pkg PKG --level E"]
    assert G.commands_in("the next result's `between_calls`") == []


@pytest.mark.parametrize("name", ["core", "debug", "proxy", "ios"])
def test_skill_frontmatter_and_size(name):
    text = G.skill_text(name)
    m = re.match(r"---\nname: (\S+)\ndescription: (.+?)\n---\n", text, re.S)
    assert m and m.group(1) == G.TOPICS[name]["skill"] and 80 < len(m.group(2)) <= 1024
    assert "<!--" not in text.split("\n---\n", 1)[1]


@pytest.mark.parametrize("name", ["debug", "proxy", "ios"])
def test_topics_assume_the_core_rules(name):
    assert G.topic_text(name).startswith("Assumes the `droidctl` skill's rules (`droidctl guide core` prints them).")


def test_core_is_not_bigger_than_before():
    assert len(G.skill_text("core")) <= 21014


def test_core_lists_every_error_kind_and_points_at_every_topic():
    t = G.skill_text("core")
    assert all(f"`{k}`" in t for k in core.ERROR_KINDS if k != "error")
    assert all(f"droidctl guide {n}" in t for n in ("debug", "proxy", "ios", "commands"))


def test_core_command_table_hides_only_the_listed_commands():
    t = G.topic_text("core")
    for r in cli._surface():
        assert (f"| `{r['command']}" in t) == (r["command"] not in G.CORE_TABLE_HIDE), r["command"]


def test_commands_reference_has_every_command_and_option_help():
    ref = G.topic_text("commands")
    for r in cli._surface():
        assert r["command"] in ref
    assert "--since" in ref and "phone-local time" in ref


def test_guide_examples_parse():
    """Every `droidctl ...` command the guides show (code blocks and inline spans) parses."""
    parser = cli.build_parser()
    for name in G.GUIDE_TOPICS[:-1]:
        text = G.topic_text(name)
        cmds = re.findall(r"`droidctl ([^`]+)`", text)
        for block in re.findall(r"```bash\n(.*?)```", text, re.S):
            for line in block.splitlines():
                if "droidctl " in line:
                    cmds.append(line.split("droidctl ", 1)[1].split("  #", 1)[0].split(" # ", 1)[0])
        assert cmds, name
        names = set(next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction)).choices)
        for c in cmds:
            if " " not in c:                          # prose naming a command: `droidctl mark`
                assert c in names, c
                continue
            # usage-style spans (`proxy on --app PKG [--to URL]`): the optional parts are dropped
            parser.parse_args(_argv(re.sub(r" \[[^\]]*\]", "", c)))


def test_guide_command():
    out = cli.cmd_guide(argparse.Namespace(topic="debug", json=True))
    assert out["ok"] and out["topic"] == "debug" and "crashes --pkg" in out["text"]
    assert cli.cmd_guide(argparse.Namespace(topic=None, json=True))["topic"] == "core"
    args = cli.build_parser().parse_args(["guide"])
    assert args.topic == "core"
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["guide", "nope"])


def test_guide_runs_without_the_daemon(monkeypatch, capsys):
    """The CLI prints a guide in-process (no daemon started); a daemon still answers it for
    MCP's Client.run, which has no passthrough handling for LOCAL commands."""
    from droidctl import client
    assert "guide" in client.NO_DAEMON and "guide" not in client.LOCAL
    monkeypatch.delenv("DROIDCTL_NO_DAEMON", raising=False)
    monkeypatch.setattr(client, "ensure_daemon", lambda *a, **k: pytest.fail("started a daemon"))
    monkeypatch.setattr(client, "_Conn", lambda *a, **k: pytest.fail("connected to a daemon"))
    client.main(["guide", "debug"])
    assert "crashes --pkg" in capsys.readouterr().out


def test_skill_print_is_the_core_skill():
    assert cli._skill_text() == G.skill_text("core")


def test_help_and_cheat_point_at_the_guides():
    assert "droidctl guide debug|proxy|ios|commands" in cli.build_parser().epilog
    guide = next(r for r in cli.cmd_cheat(None) if r["command"] == "guide")
    assert "debug" in guide["help"] and "commands" in guide["help"]
