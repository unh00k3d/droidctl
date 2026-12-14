import argparse
import os

import pytest

from droidctl import cli, guidance, skills

NAMES = ["droidctl", "droidctl-debug", "droidctl-proxy", "droidctl-ios"]


@pytest.fixture(autouse=True)
def _skills_on(monkeypatch, tmp_path):
    monkeypatch.delenv("DROIDCTL_NO_SKILLS", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


def p(root, name):
    return os.path.join(str(root), name, "SKILL.md")


def test_fresh_install_writes_four_marked_skills(tmp_path):
    out = skills.install(str(tmp_path))
    assert out["installed"] == NAMES
    for n in NAMES:
        t = open(p(tmp_path, n)).read()
        assert t.startswith("---\nname: ") and "<!-- droidctl-skill v=" in t
        assert skills.status(p(tmp_path, n)) == "current"


def test_second_install_is_a_no_op(tmp_path):
    skills.install(str(tmp_path))
    out = skills.install(str(tmp_path))
    assert out["current"] == NAMES and out["installed"] == out["updated"] == []


def test_stale_skill_is_refreshed(tmp_path):
    skills.install(str(tmp_path))
    old = guidance.skill_text("debug") + "old line\n"
    open(p(tmp_path, "droidctl-debug"), "w").write(skills.marked(old))
    assert skills.status(p(tmp_path, "droidctl-debug")) == "stale"
    out = skills.install(str(tmp_path))
    assert out["updated"] == ["droidctl-debug"]
    assert skills.status(p(tmp_path, "droidctl-debug")) == "current"


def test_install_keeps_an_edited_skill(tmp_path):
    skills.install(str(tmp_path))
    f = p(tmp_path, "droidctl")
    open(f, "a").write("my note\n")
    before = open(f).read()
    out = skills.install(str(tmp_path))
    assert out["kept"] == [{"name": "droidctl", "reason": "edited"}]
    assert open(f).read() == before


def test_install_keeps_a_markerless_skill(tmp_path):
    f = p(tmp_path, "droidctl")
    os.makedirs(os.path.dirname(f))
    open(f, "w").write(cli._skill_text())
    out = skills.install(str(tmp_path))
    assert out["kept"] == [{"name": "droidctl", "reason": "foreign"}]
    assert out["installed"] == NAMES[1:]


def test_force_overwrites_edited_and_foreign(tmp_path):
    skills.install(str(tmp_path))
    open(p(tmp_path, "droidctl"), "a").write("x\n")
    open(p(tmp_path, "droidctl-ios"), "w").write("mine")
    out = skills.install(str(tmp_path), force=True)
    assert out["updated"] == ["droidctl", "droidctl-ios"] and out["kept"] == []
    assert skills.status(p(tmp_path, "droidctl")) == "current"


def test_uninstall_removes_only_ours(tmp_path):
    skills.install(str(tmp_path))
    open(p(tmp_path, "droidctl-ios"), "w").write("mine")
    open(os.path.join(str(tmp_path), "droidctl-proxy", "extra.txt"), "w").write("x")
    out = skills.uninstall(str(tmp_path))
    assert out["removed"] == ["droidctl", "droidctl-debug"]
    assert out["kept"] == ["droidctl-proxy", "droidctl-ios"]
    assert os.path.exists(p(tmp_path, "droidctl-ios"))


def test_install_default_skips_without_dot_claude(tmp_path):
    assert skills.install_default() is None
    assert not (tmp_path / "home" / ".claude").exists()


def test_install_default_installs_with_dot_claude(tmp_path):
    (tmp_path / "home" / ".claude").mkdir(parents=True)
    out = skills.install_default()
    assert out["installed"] == NAMES
    assert os.path.exists(tmp_path / "home" / ".claude" / "skills" / "droidctl" / "SKILL.md")


def test_install_default_respects_the_opt_out(tmp_path, monkeypatch):
    (tmp_path / "home" / ".claude").mkdir(parents=True)
    monkeypatch.setenv("DROIDCTL_NO_SKILLS", "1")
    assert skills.install_default() is None


def _fake_device(monkeypatch):
    monkeypatch.setattr(cli, "_setup_device", lambda a: {"ok": True, "serial": "S"})
    monkeypatch.setattr(cli, "_ios_setup_wanted", lambda a: False)
    monkeypatch.setattr(cli, "_ask_for_iphone", lambda a: False)


def test_setup_survives_a_skill_write_error(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "skills").write_text("a file, not a directory")
    _fake_device(monkeypatch)
    out = cli.cmd_setup(argparse.Namespace(device=None, json=True))
    assert out["ok"] and "could not write skills" in out["skills"]["warning"]


def test_setup_no_skills_flag(monkeypatch):
    _fake_device(monkeypatch)
    monkeypatch.setattr(skills, "install_default", lambda: pytest.fail("called"))
    out = cli.cmd_setup(argparse.Namespace(device=None, json=True, no_skills=True))
    assert "skills" not in out


def test_setup_attaches_skills(tmp_path, monkeypatch):
    (tmp_path / "home" / ".claude").mkdir(parents=True)
    _fake_device(monkeypatch)
    out = cli.cmd_setup(argparse.Namespace(device=None, json=True))
    assert out["skills"]["installed"] == NAMES


def test_auto_setup_installs_and_notes_on_stderr(tmp_path, monkeypatch, capsys):
    from droidctl import act
    (tmp_path / "home" / ".claude").mkdir(parents=True)
    _fake_device(monkeypatch)
    s = act.Session.__new__(act.Session)
    s.serial = "S"
    s._setup()
    err = capsys.readouterr().err
    assert "installed droidctl skills into ~/.claude/skills" in err
    s._setup()
    assert capsys.readouterr().err == ""


def test_doctor_skills_check_is_info_only(tmp_path):
    res = cli.doctor_verdict({"ok": True, "checks": [{"name": "skills", "ok": None, "detail": "x"}]})
    assert res["verdict"] == "ready"


def test_install_keeps_a_frontmatter_edit(tmp_path):
    skills.install(str(tmp_path))
    f = p(tmp_path, "droidctl")
    text = open(f).read().replace("description:", "description: MINE ", 1)
    open(f, "w").write(text)
    assert skills.status(f) == "edited"
    assert skills.install(str(tmp_path))["kept"] == [{"name": "droidctl", "reason": "edited"}]
    assert open(f).read() == text


def test_uninstall_keeps_an_edited_skill(tmp_path):
    skills.install(str(tmp_path))
    open(p(tmp_path, "droidctl"), "a").write("mine\n")
    out = skills.uninstall(str(tmp_path))
    assert "droidctl" in out["kept"] and "droidctl" not in out["removed"]
    assert os.path.exists(p(tmp_path, "droidctl"))


def test_install_default_turns_any_error_into_a_warning(tmp_path, monkeypatch):
    (tmp_path / "home" / ".claude").mkdir(parents=True)
    monkeypatch.setattr(skills, "_write", lambda *a: (_ for _ in ()).throw(UnicodeEncodeError("ascii", "x", 0, 1, "bad")))
    assert "could not write skills" in skills.install_default()["warning"]
    _fake_device(monkeypatch)
    assert cli.cmd_setup(argparse.Namespace(device=None, json=True))["ok"]


def test_render_skills_lines(capsys):
    cli._render_skills({"skills": {"root": "/r", "installed": ["droidctl"], "updated": [], "current": [],
                                   "kept": [{"name": "droidctl-debug", "reason": "edited"},
                                            {"name": "droidctl-ios", "reason": "foreign"}]}})
    out = " ".join(capsys.readouterr().out.split())
    assert "installed droidctl skills into ~/.claude/skills" in out
    assert "kept your edited /r/droidctl-debug/SKILL.md; droidctl skill install --force updates it" in out
    assert "kept /r/droidctl-ios/SKILL.md (not written by this droidctl); droidctl skill install --force replaces it" in out


@pytest.mark.parametrize("val", ["", "0", "false", "No"])
def test_opt_out_ignores_falsy_values(tmp_path, monkeypatch, val):
    (tmp_path / "home" / ".claude").mkdir(parents=True)
    monkeypatch.setenv("DROIDCTL_NO_SKILLS", val)
    assert skills.install_default()["installed"] == NAMES


def test_setup_device_failure_still_reports_the_skills(tmp_path, capsys, monkeypatch):
    (tmp_path / "home" / ".claude").mkdir(parents=True)
    from droidctl.core import UserError

    def boom(a):
        raise UserError("no phone", "no-device")
    monkeypatch.setattr(cli, "_setup_device", boom)
    with pytest.raises(UserError):
        cli.cmd_setup(argparse.Namespace(device=None, json=True))
    assert "installed droidctl skills" in capsys.readouterr().err


def test_auto_setup_note_names_the_real_opt_out(tmp_path, capsys, monkeypatch):
    from droidctl import act
    monkeypatch.setattr(cli, "cmd_setup", lambda a: {"skills": {"installed": NAMES}})
    s = act.Session.__new__(act.Session)
    s.serial = None
    s._setup()
    err = capsys.readouterr().err
    assert "DROIDCTL_NO_SKILLS=1" in err and "droidctl skill uninstall" in err and "--no-skills" not in err
