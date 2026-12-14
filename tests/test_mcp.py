"""`droidctl mcp`: tools generated from the registry, a real stdio session, --install."""
import argparse
import json
import os
import subprocess
import sys

import pytest

from droidctl import cli, core, mcp
from tests.fakes import FakeAdb, FakeAgent

pytest.importorskip("mcp.server.lowlevel")


def _choices():
    parser = cli.build_parser()
    act = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    return act.choices


# --- the tool list is the command registry --------------------------------
def test_tool_list_matches_the_command_registry():
    choices = _choices()
    specs = {s["name"]: s for s in mcp.tool_specs()}
    expected = [name for name, command, _ in mcp.TOOLS
                if (command in choices) or (command is None and "press" in choices)]
    assert list(specs) == expected
    for s in specs.values():
        if s["command"] is None:
            continue
        fields = {dest for dest, _, _ in mcp._fields(choices[s["command"]], s["name"])}
        assert set(s["inputSchema"]["properties"]) == fields, s["name"]
        assert "json" not in fields and "help" not in fields


def test_the_small_tool_set_is_all_there():
    """PLAN.md: snapshot, tap, type, scroll, swipe, action, key, wait, launch, shot, logs, devices,
    plus doctor and diagnose (2026-12-13: an MCP-only agent could not tell why it was blocked)
    and crashes (2026-12-14: an app that crashed leaves no screen to read), and guide (2026-12-14: an
    MCP agent had no way to read the playbook; clients rarely read resources)."""
    names = [s["name"] for s in mcp.tool_specs()]
    assert names == ["snapshot", "tap", "type", "scroll", "swipe", "action", "key", "wait",
                     "launch", "shot", "logs", "crashes", "devices", "doctor", "diagnose", "guide"]


def test_descriptions_are_short():
    for s in mcp.tool_specs():
        assert s["description"] and len(s["description"]) <= 220, s["name"]
        assert s["description"].count(". ") <= 2, s["name"]


def test_tool_arguments_become_an_argv_the_cli_parses():
    parser = cli.build_parser()
    specs = {s["name"]: s for s in mcp.tool_specs()}
    cases = {
        "tap": {"ref": 4, "device": "X", "settle": 0},
        "type": {"target": "2", "content": "héllo \"quoted\" $HOME", "enter": True},
        "snapshot": {"find": "Wi-Fi", "layout": "flat", "max": 20},
        "scroll": {"direction": "down"},
        "wait": {"text": "Done", "timeout": 3},
        "launch": {"pkg": "com.android.settings"},
    }
    for name, args in cases.items():
        argv = mcp.build_argv(specs[name], args)
        ns = parser.parse_args(argv)
        assert ns.json is True
        for k, v in args.items():
            assert getattr(ns, k) == v, (name, k)


def test_key_maps_to_a_global_action_or_press():
    key = next(s for s in mcp.tool_specs() if s["name"] == "key")
    assert mcp.build_argv(key, {"key": "back"}) == ["back", "--json"]
    assert mcp.build_argv(key, {"key": "enter", "device": "X"}) == ["press", "enter", "-d", "X", "--json"]


def test_unknown_arguments_are_a_typed_error():
    from droidctl.core import UserError
    tap = next(s for s in mcp.tool_specs() if s["name"] == "tap")
    with pytest.raises(UserError) as e:
        mcp.build_argv(tap, {"bogus": 1})
    assert e.value.kind == "bad-args"


def test_errors_are_is_error_with_kind_text_and_shot_is_an_image(tmp_path):
    specs = {s["name"]: s for s in mcp.tool_specs()}
    blocks, structured, is_error = mcp.result_for(
        specs["tap"], {"ok": False, "error": {"kind": "stale-ref", "message": "gone", "hint": "re-run snapshot"}}, "", 1)
    assert is_error and blocks == [{"type": "text", "text": "stale-ref: gone\nre-run snapshot"}]
    img = tmp_path / "s.jpg"
    img.write_bytes(b"\xff\xd8\xff\xe0fakejpeg")
    blocks, structured, is_error = mcp.result_for(specs["shot"], {"ok": True, "path": str(img)}, "shot", 0)
    assert not is_error and [b["type"] for b in blocks] == ["text", "image"]
    assert blocks[1]["mimeType"] == "image/jpeg"


def test_the_guide_names_the_error_kinds():
    g = mcp.guide()
    assert "`stale-ref`" in g and "`ambiguous`" in g and "{kinds}" not in g


# --- a real stdio session (the official SDK's client) ---------------------
def test_stdio_session_against_fake_phones(tmp_path):
    import anyio
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    agent = FakeAgent()
    adb = FakeAdb({"AAA": agent})
    env = {k: v for k, v in os.environ.items() if not k.startswith("DROIDCTL_") and k != "ANDROID_SERIAL"}
    env.update(DROIDCTL_HOME=str(tmp_path), ANDROID_ADB_SERVER_PORT=str(adb.port), DROIDCTL_IDLE="60s")
    env["PYTHONPATH"] = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    async def session():
        params = StdioServerParameters(command=sys.executable, args=["-m", "droidctl", "mcp"], env=env)
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as s:
                init = await s.initialize()
                tools = await s.list_tools()
                guide = await s.read_resource("droidctl://guide")
                snap = await s.call_tool("snapshot", {"device": "AAA"})
                back = await s.call_tool("key", {"key": "back", "device": "AAA"})
                missing = await s.call_tool("snapshot", {"device": "NOPE"})
                return init, tools, guide, snap, back, missing

    try:
        init, tools, guide, snap, back, missing = anyio.run(session)
    finally:
        subprocess.run([sys.executable, "-m", "droidctl", "daemon", "stop"], env=env, capture_output=True)
        adb.close()
        agent.close()
    assert init.server_info.name == "droidctl"
    assert [t.name for t in tools.tools] == [s["name"] for s in mcp.tool_specs()]
    assert "snapshot" in guide.contents[0].text
    assert not snap.is_error
    assert snap.content[0].text.startswith("screen com.android.settings")
    assert snap.structured_content["ok"] is True and snap.structured_content["mode"] == "daemon"
    assert not back.is_error and back.structured_content["method"] == "back"
    assert missing.is_error and missing.content[0].text.startswith("no-device:")


# --- mcp --install ----------------------------------------------------------
@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(mcp.shutil, "which",
                        lambda name: "/opt/bin/droidctl" if name == "droidctl" else None)
    return tmp_path


def test_install_cursor_keeps_other_servers_and_backs_up(fake_home):
    path = fake_home / ".cursor" / "mcp.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "keep": 1}))
    dry = mcp.install("cursor", dry_run=True)
    assert dry["clients"][0]["action"] == "would add"
    assert "droidctl" not in json.loads(path.read_text())["mcpServers"]
    r = mcp.install("cursor")["clients"][0]
    assert r["action"] == "added" and r["kept"] == ["other"] and os.path.exists(r["backup"])
    doc = json.loads(path.read_text())
    assert doc["keep"] == 1 and doc["mcpServers"]["other"] == {"command": "x"}
    assert doc["mcpServers"]["droidctl"] == {"command": "/opt/bin/droidctl", "args": ["mcp"]}
    assert mcp.install("cursor")["clients"][0]["action"] == "already configured"


def test_install_never_clobbers_a_different_entry_without_force(fake_home):
    path = fake_home / ".claude.json"
    path.write_text(json.dumps({"mcpServers": {"droidctl": {"command": "old"}}, "projects": {}}))
    assert mcp.install("claude")["clients"][0]["action"] == "skipped"
    assert json.loads(path.read_text())["mcpServers"]["droidctl"] == {"command": "old"}
    assert mcp.install("claude", force=True)["clients"][0]["action"] == "added"
    assert json.loads(path.read_text())["mcpServers"]["droidctl"]["command"] == "/opt/bin/droidctl"


def test_install_codex_appends_a_toml_section_once(fake_home):
    path = fake_home / ".codex" / "config.toml"
    path.parent.mkdir()
    path.write_text('model = "o4"\n\n[mcp_servers.other]\ncommand = "x"\n')
    assert mcp.install("codex")["clients"][0]["action"] == "added"
    text = path.read_text()
    assert text.startswith('model = "o4"') and "[mcp_servers.other]" in text
    assert '[mcp_servers.droidctl]\ncommand = "/opt/bin/droidctl"\nargs = ["mcp"]' in text
    assert mcp.install("codex")["clients"][0]["action"] == "already configured"
    assert path.read_text() == text


def test_install_all_reports_each_client(fake_home):
    r = mcp.install("all", dry_run=True)
    assert [c["client"] for c in r["clients"]] == ["claude", "codex", "cursor"]
    assert not any((fake_home / p).exists() for p in (".claude.json", ".codex", ".cursor"))


def test_the_first_snapshot_of_a_session_is_full():
    seen = set()
    assert mcp.first_snapshot_full(["snapshot", "--json"], seen) == ["snapshot", "--full", "--json"]
    assert mcp.first_snapshot_full(["snapshot", "--json"], seen) == ["snapshot", "--json"]
    assert mcp.first_snapshot_full(["snapshot", "-d", "B", "--json"], seen)[1] == "--full"   # per device
    assert mcp.first_snapshot_full(["tap", "3", "--json"], set()) == ["tap", "3", "--json"]



def test_every_tool_is_annotated_and_input_tools_are_not_read_only():
    specs = {s["name"]: s for s in mcp.tool_specs()}
    for name, s in specs.items():
        ann = s["annotations"]
        assert set(ann) == {"readOnlyHint", "destructiveHint", "idempotentHint"}
        assert ann["readOnlyHint"] == (name in mcp.READ_ONLY_TOOLS)
    assert specs["tap"]["annotations"]["destructiveHint"] and specs["launch"]["annotations"]["destructiveHint"]
    assert not specs["scroll"]["annotations"]["destructiveHint"]


def test_diagnose_as_a_tool_can_not_fix():
    """--fix switches the backend and disables our service: the user's call in a terminal."""
    spec = next(s for s in mcp.tool_specs() if s["name"] == "diagnose")
    assert "fix" not in spec["inputSchema"]["properties"]
    with pytest.raises(core.UserError):
        mcp.build_argv(spec, {"fix": True})


def test_the_tool_list_can_be_trimmed():
    names = [s["name"] for s in mcp.tool_specs(env={mcp.TOOLS_ENV: "snapshot, tap,doctor"})]
    assert names == ["snapshot", "tap", "doctor"]
    with pytest.raises(core.UserError):
        mcp.tool_specs(env={mcp.TOOLS_ENV: "snapshot,teardown"})



def test_read_only_tools_take_no_option_that_writes():
    specs = {s["name"]: s for s in mcp.tool_specs()}
    assert "out_path" not in specs["shot"]["inputSchema"]["properties"]
    blocks, _, _ = mcp.result_for(specs["tap"], {"ok": False, "error": {
        "kind": "unconfirmed", "message": "m", "data": {"dispatched": "no"}}}, "", 1)
    assert blocks[0]["text"].endswith("dispatched: no")


def test_descriptions_keep_their_case():
    tap = next(s for s in mcp.tool_specs() if s["name"] == "tap")
    assert "ACTION_CLICK" in tap["description"] or "iOS" in tap["description"]


def test_every_guide_example_is_a_valid_tool_call():
    specs = {s["name"]: s for s in mcp.tool_specs()}
    for text in (mcp.guide(), mcp.instructions()):
        ex = mcp.guide_examples(text)
        assert ex
        for name, keys in ex:
            assert name in specs, name
            assert set(keys) <= set(specs[name]["inputSchema"]["properties"]), (name, keys)


def test_instructions_name_the_diagnosis_tools_and_fit():
    t = mcp.instructions()
    assert len(t) <= 1000 and "crashes" in t and "logs" in t and "iPhone" in t
    assert t.rstrip().endswith("resources.") or "guide" in t.splitlines()[-1]
    assert "--" not in t        # tool-call form, not CLI flags


def test_guide_tool_returns_a_topic():
    spec = next(s for s in mcp.tool_specs() if s["name"] == "guide")
    assert mcp.build_argv(spec, {"topic": "debug"})[:2] == ["guide", "debug"]
    assert spec["annotations"]["readOnlyHint"]


def test_topic_resources_list():
    import anyio
    from droidctl.guidance import GUIDE_TOPICS
    server = mcp.build_server(backend=object())
    h = server._request_handlers["resources/list"]
    res = anyio.run(lambda: h.handler(None, None))
    uris = {str(r.uri) for r in res.resources}
    assert "droidctl://guide" in uris
    assert {f"droidctl://guide/{t}" for t in GUIDE_TOPICS} <= uris


def test_when_clauses():
    d = {s["name"]: s["description"] for s in mcp.tool_specs()}
    for n in ("logs", "crashes", "wait", "launch", "shot"):
        assert any(w in d[n] for w in ("when", "after", "if")), n
    assert "Android" in d["crashes"]


def test_mcp_text_carries_warning_toast_and_between_calls():
    payload = {"ok": True, "text": "unchanged", "warning": "still loading after 8 s",
               "toast": "Saved", "between_calls": [{"type": "toast", "text": "Hi"}]}
    blocks, _, _ = mcp.result_for({"name": "tap"}, payload, "unchanged", 0)
    t = blocks[0]["text"]
    assert "warning: still loading" in t and 'toast: "Saved"' in t and 'toast "Hi"' in t


def test_mcp_text_does_not_repeat_a_warning():
    payload = {"ok": True, "warning": "W1", "text": "x"}
    blocks, _, _ = mcp.result_for({"name": "tap"}, payload, "x\n! W1", 0)
    assert blocks[0]["text"].count("W1") == 1


def test_crashes_advice_is_android_only():
    launch = next(s for s in mcp.tool_specs() if s["name"] == "launch")["description"]
    assert "crashes" in launch and "Android" in launch
    assert len(launch) <= 220 and launch.count(". ") <= 1
    t = mcp.instructions()
    assert len(t) <= 1000
    for line in t.splitlines():
        if "crashes" in line:
            assert "Android" in line, line


def test_guide_tool_text_starts_with_the_no_tool_note():
    spec = next(s for s in mcp.tool_specs() if s["name"] == "guide")
    blocks, payload, err = mcp.result_for(spec, {"ok": True, "topic": "debug", "text": "# debug\nbody"}, "# debug\nbody", 0)
    assert blocks[0]["text"].startswith("Commands without a tool here") and "expect, mark, watch" in blocks[0]["text"]
    assert payload["text"].startswith(mcp.GUIDE_NOTE)
