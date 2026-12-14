"""`droidctl crashes`: the phone's dropbox, parsed from real `dumpsys dropbox --print TAG`
captures (SM-N950F, API 28; whole entries, only the test app's and stock system apps')."""
import pathlib

import pytest

from droidctl import crashes as C
from droidctl.core import UserError

FIX = pathlib.Path(__file__).parent / "fixtures" / "dropbox"
CLOCK = "2026-12-14 12:01:19 +0300"        # the phone's `date` when the captures were made
FILES = ["data_app_crash.txt", "system_app_crash.txt", "system_app_anr.txt",
         "system_app_native_crash.txt", "empty.txt"]


def phone_output(*names):
    return CLOCK + "\n" + "".join((FIX / n).read_text() for n in (names or FILES))


def test_the_test_apps_crash_is_one_record_with_its_exception_and_stack():
    recs, total, now = C.collect(phone_output("data_app_crash.txt"))
    assert total == 1 and now == "2026-12-14T12:01:19+03:00"
    r = recs[0]
    assert r["kind"] == "crash" and r["package"] == "dev.droidctl.testapp" and r["pid"] == 28070
    assert r["time"] == "2026-12-14T11:59:20+03:00"
    assert r["summary"] == "java.lang.RuntimeException: droidctl testapp: deliberate crash"
    assert r["stack"][0].startswith("at dev.droidctl.testapp.G1.crash")
    assert len(r["stack"]) == C.STACK_LINES          # capped; --full has it all
    assert r["foreground"] is True and r["system"] is False and r["version"] == "v1 (0.1.0)"
    full = C.record(C.parse_entries((FIX / "data_app_crash.txt").read_text())[0], full=True)
    assert len(full["stack"]) > C.STACK_LINES and "ZygoteInit" in full["body"]


def test_an_anr_has_its_subject_no_pid_and_no_cpu_table():
    recs, _, _ = C.collect(phone_output("system_app_anr.txt"))
    vending = [r for r in recs if r["package"] == "com.android.vending"][0]
    assert vending["kind"] == "anr" and vending["system"] is True
    assert vending["pid"] is None                      # dropbox says PID: 0 for ANRs
    assert vending["summary"].startswith("Broadcast of Intent { act=com.google.android.finsky")
    assert "stack" not in vending and "CPU usage" not in C.render(recs, len(recs))


def test_a_native_crash_has_its_signal_and_frames():
    recs, _, _ = C.collect(phone_output("system_app_native_crash.txt"))
    cal = [r for r in recs if r["package"] == "com.android.providers.calendar"][0]
    assert cal["kind"] == "native" and cal["pid"] == 10324
    assert cal["summary"] == "signal 11 (SIGSEGV), code 1 (SEGV_MAPERR), fault addr 0x18"
    assert cal["stack"] and all(x.startswith("#") for x in cal["stack"])


def test_filters_pkg_kind_since_and_max_keep_the_newest():
    out = phone_output()
    recs, total, _ = C.collect(out)
    assert total == 11 and [r["time"] for r in recs] == sorted(r["time"] for r in recs)
    assert {r["kind"] for r in recs} == {"crash", "anr", "native"}
    only, _, _ = C.collect(out, pkg="dev.droidctl.testapp")
    assert [r["pid"] for r in only] == [28070]
    gms, _, _ = C.collect(out, pkg="com.google.android.gms")       # its :persistent etc. processes
    assert gms and all(r["process"].split(":")[0] == "com.google.android.gms" for r in gms)
    anrs, _, _ = C.collect(out, kinds={"anr"})
    assert len(anrs) == 2 and {r["kind"] for r in anrs} == {"anr"}
    recent, _, _ = C.collect(out, since="10m")                     # from the phone's clock, not the host's
    assert [r["package"] for r in recent] == ["dev.droidctl.testapp"]
    at, _, _ = C.collect(out, since="2026-12-02 11:50")
    assert at and all(r["time"] >= "2026-12-02T11:50" for r in at)
    newest, total, _ = C.collect(out, max_n=3)
    assert total == 11 and len(newest) == 3 and newest[-1]["package"] == "dev.droidctl.testapp"
    assert C.render(newest, total).startswith("(the newest 3 of 11")


def test_no_entries_is_an_empty_list_but_an_unknown_format_is_an_error():
    recs, total, _ = C.collect(phone_output("empty.txt"))
    assert recs == [] and total == 0 and C.render(recs, total) == "(no crashes)"
    with pytest.raises(UserError) as e:
        C.collect(CLOCK + "\nsomething else entirely\n")
    assert e.value.kind == "unsupported"
    broken = (FIX / "data_app_crash.txt").read_text().replace("2026-12-14 11:59:20 data_app_crash", "garbled")
    with pytest.raises(UserError):
        C.collect(CLOCK + "\n" + broken)


def test_since_rejects_nonsense():
    with pytest.raises(UserError) as e:
        C.collect(phone_output("empty.txt"), since="yesterday-ish")
    assert e.value.kind == "bad-args"
