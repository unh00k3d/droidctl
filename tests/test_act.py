"""The action policy, against a scripted agent and REAL trees (tests/fixtures/resolve).

The fake agent only scripts *replies* (performed, clicked_event, which real tree
comes back after the settle); every tree is a real capture from the phone. The
one exception is marked: a copy of a real tree with one field's text set, to
stand for "the field took the text".
"""
import argparse
import re
import copy
import json
import pathlib

import pytest

from droidctl import act
from droidctl import snapshot as S
from droidctl.core import UserError

FIX = pathlib.Path(__file__).resolve().parent / "fixtures" / "resolve"


def tree(name):
    return json.loads((FIX / f"{name}.json").read_text())["tree"]


class FakeClient:
    """Scripted agent: records every call; `act_replies` / `gesture_replies` are queues."""

    def __init__(self, current, gen=None):
        self.current = current                 # what `tree` returns right now
        self.gen_value = gen if gen is not None else current.get("gen")
        self.calls = []
        self.act_replies = []
        self.gesture_replies = []
        self.clip = "old clip"
        self.port = 0

    def gen(self):
        self.calls.append(("gen",))
        return {"gen": self.gen_value}

    def tree(self, not_important=False, timeout=10.0):
        self.calls.append(("tree",))
        return self.current

    def act(self, dump, handle, action=None, custom=None, args=None, settle=None, force=False, event_ms=None):
        self.calls.append(("act", dump, handle, action or custom, args, bool(settle), force))
        r = self.act_replies.pop(0) if self.act_replies else {"performed": True}
        if isinstance(r, Exception):
            raise r
        if r.get("tree") is not None:
            self.current = r["tree"]
        return dict(r)

    def gesture(self, type, points, ms=None, settle=None):
        self.calls.append(("gesture", type, [list(p) for p in points]))
        r = self.gesture_replies.pop(0) if self.gesture_replies else {"performed": True}
        if r.get("tree") is not None:
            self.current = r["tree"]
        return dict(r)

    def clipboard(self, set=None):
        self.calls.append(("clipboard", set))
        prev, self.clip = self.clip, set
        return {"previous": prev, "set": True}

    def wait_idle(self, quiet_ms=150, timeout_ms=2000):
        return {"idle": True, "ms": 1, "events": []}

    def call(self, method, params=None, timeout=10.0):
        self.calls.append((method,))
        return {}

    def close(self):
        pass

    def count(self, kind, what=None):
        return sum(1 for c in self.calls if c[0] == kind and (what is None or c[3 if kind == "act" else 1] == what))


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("DROIDCTL_HOME", str(tmp_path))
    act.close_sessions()
    yield tmp_path
    act.close_sessions()


def session(monkeypatch, pre_tree, shell=None):
    """A Session whose snapshot state is `pre_tree` (as if `snapshot` just ran)."""
    s = act.Session("FAKE")
    s._client = FakeClient(pre_tree)
    s.info = {"sdk": 28, "versionCode": 2, "screen": {"w": 1080, "h": 2220}}
    s.save(S.build(pre_tree))
    s.shell_calls = []
    s.shell = lambda *cmd, **kw: (s.shell_calls.append(cmd), shell(cmd) if shell else "")[1]
    monkeypatch.setattr(act, "session_for", lambda a: s)
    return s


def args(**kw):
    base = dict(device="FAKE", json=True, target=None, ref=None, id=None, text=None, desc=None, cls=None,
                role=None, index=None, right_of=None, left_of=None, above=None, below=None, near=None,
                point=None, double=False, method="auto", settle=None, expect_change=False,
                no_auto_setup=True)
    base.update(kw)
    return argparse.Namespace(**base)


def ref_of(snap_tree, role, label):
    s = S.build(snap_tree)
    return next(e.ref for e in s.elements if e.role == role and e.label_full == label)


def plus_ref():
    # the "+" on the Wireless Mouse row (the first "+")
    s = S.build(tree("cart_inc-a"))
    return next(e.ref for e in s.elements if e.label_full == "+")


# --- tap policy -------------------------------------------------------------
def test_click_with_its_event_is_done_no_fallback(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": tree("cart_inc-b")}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert out["method"] == "action" and out["changed"] is True
    assert out["target"]["tier"] == 0                      # fast path: dump and gen unchanged
    assert s._client.count("act") == 1 and s._client.count("gesture") == 0
    assert any(line[0] in "+~" and '"2"' in line for line in out["diff"])


def test_performed_without_event_but_screen_changed_is_not_retried(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.act_replies = [{"performed": True, "clicked_event": False, "tree": tree("cart_inc-b")}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert out["method"] == "action" and out["changed"]
    assert s._client.count("gesture") == 0


def test_silent_click_is_never_tapped_again(home, monkeypatch):
    """performed:true means the handler ran; a gesture on top would run it twice."""
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.act_replies = [{"performed": True, "clicked_event": False, "tree": tree("cart_inc-a")}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert out["method"] == "action" and "warning" in out and not out["changed"]
    assert s._client.count("gesture") == 0
    assert s._client.count("act") == 1


def test_a_handled_click_with_no_visible_effect_says_so(home, monkeypatch):
    """Spatial A/B: agents read a bare "unchanged" as a miss and tapped again (12 of 13
    failures). A click the app received must read as done."""
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": tree("cart_inc-a")}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert out["handled"] is True and not out["changed"] and "warning" not in out
    assert "do not tap again" in out["text"] and "\nunchanged\n" not in out["text"] + "\n"
    silent = session(monkeypatch, tree("cart_inc-a"))
    silent._client.act_replies = [{"performed": True, "clicked_event": False, "tree": tree("cart_inc-a")}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert "handled" not in out and out["text"].endswith("unchanged")


def test_not_performed_falls_back_once(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.act_replies = [{"performed": False, "available": []}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert out["method"] == "gesture-fallback"
    assert s._client.count("gesture") == 1


def test_no_fallback_when_the_click_took_the_screen_away(home, monkeypatch):
    """performed:false after the app crashed: the old coordinates now belong to
    another screen (measured: the launcher), so no positional tap."""
    s = session(monkeypatch, tree("cart_inc-a"))
    other = json.loads((FIX.parent / "trees" / "real-launcher-home.json").read_text())["tree"]
    s._client.act_replies = [{"performed": False, "available": [], "tree": other}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert out["method"] == "action" and "not tapping by position" in out["warning"]
    assert s._client.count("gesture") == 0


def test_method_action_never_falls_back(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.act_replies = [{"performed": True, "clicked_event": False, "tree": tree("cart_inc-a")}]
    out = act.cmd_tap(args(target=str(plus_ref()), method="action"))
    assert out["method"] == "action" and out["changed"] is False
    assert s._client.count("gesture") == 0


def test_method_gesture_only_taps(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.gesture_replies = [{"performed": True, "tree": tree("cart_inc-b")}]
    out = act.cmd_tap(args(target=str(plus_ref()), method="gesture"))
    assert out["method"] == "gesture"
    assert s._client.count("act") == 0 and s._client.count("gesture") == 1


def test_expect_change_turns_no_change_into_an_error(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": tree("cart_inc-a")}]
    with pytest.raises(UserError) as e:
        act.cmd_tap(args(target=str(plus_ref()), expect_change=True))
    assert e.value.kind == "no-change"
    assert s._client.count("gesture") == 0                 # a clicked event means handled: no retry


def test_stale_fast_path_handle_is_resolved_again_before_acting(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.act_replies = [UserError("act: stale dump", "stale-ref"),
                             {"performed": True, "clicked_event": True, "tree": tree("cart_inc-b")}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    acts = [c for c in s._client.calls if c[0] == "act"]
    assert len(acts) == 2                                   # the first never ran on the device
    assert out["target"]["tier"] != 0 and out["method"] == "action"


def test_a_moved_screen_skips_the_fast_path(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.gen_value = (s.state["gen"] or 0) + 5         # something changed since the snapshot
    s._client.current = tree("cart_inc-b")
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": tree("cart_inc-b")}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert out["target"]["tier"] in (1, 2, 3, 4)
    act_call = next(c for c in s._client.calls if c[0] == "act")
    assert act_call[1] == S.build(tree("cart_inc-b")).dump  # acted in the fresh dump


def test_locator_is_unique_or_ambiguous(home, monkeypatch):
    session(monkeypatch, tree("cart_inc-a"))
    with pytest.raises(UserError) as e:
        act.cmd_tap(args(text="+"))                        # three "+" buttons
    assert e.value.kind == "ambiguous"


def test_spatial_locator_picks_the_right_row(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": tree("cart_inc-b")}]
    out = act.cmd_tap(args(text="+", right_of="Wireless Mouse"))
    assert out["method"] == "action"
    assert out["target"]["element"]["label"] == "+"
    b = out["target"]["element"]["bounds"]
    mouse = next(e for e in S.build(tree("cart_inc-a")).elements if e.label_full == "Wireless Mouse")
    assert b[1] < mouse.rect[3] and b[3] > mouse.rect[1]    # same row as Wireless Mouse


def test_point_is_an_explicit_gesture(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    out = act.cmd_tap(args(point="100,200"))
    assert out["method"] == "gesture"
    assert [c for c in s._client.calls if c[0] == "gesture"][0][2] == [[100, 200]]


def test_no_target_is_bad_args(home, monkeypatch):
    session(monkeypatch, tree("cart_inc-a"))
    with pytest.raises(UserError) as e:
        act.cmd_tap(args())
    assert e.value.kind == "bad-args"


def test_unknown_ref_is_stale(home, monkeypatch):
    session(monkeypatch, tree("cart_inc-a"))
    with pytest.raises(UserError) as e:
        act.cmd_tap(args(target="999"))
    assert e.value.kind == "stale-ref"


# --- type ladder --------------------------------------------------------------
def with_text(t, text):
    """A copy of a REAL tree with the message field's text set (the field took the text)."""
    t = copy.deepcopy(t)

    def walk(n):
        if (n.get("id") or "").endswith(":id/message"):
            n["text"] = text
            n["flags"] = [f for f in n.get("flags", []) if f != "showingHint"]
        for c in n.get("children", []):
            walk(c)
    for w in t["windows"]:
        if w.get("root"):
            walk(w["root"])
    return t


def type_args(**kw):
    base = dict(content="Merhaba dünya 😀", append=False, clear=False, enter=False, stdin=False, file=None)
    base.update(kw)
    return args(**base)


def test_type_uses_set_text_first_and_reads_back(home, monkeypatch):
    t0 = tree("under_keyboard-a")
    s = session(monkeypatch, t0)
    done = with_text(t0, "Merhaba dünya 😀")
    s._client.act_replies = [{"performed": True, "tree": done}]
    out = act.cmd_type(type_args(id="message"))
    assert out["method"] == "set_text" and out["value"] == "Merhaba dünya 😀" and out["verified"]
    assert [c[3] for c in s._client.calls if c[0] == "act"] == ["set_text"]
    assert s._client.count("clipboard") == 0


def test_type_ladder_order_when_the_field_ignores_everything(home, monkeypatch):
    t0 = tree("under_keyboard-a")
    s = session(monkeypatch, t0)
    s._client.act_replies = [{"performed": True, "tree": t0}] + [{"performed": True}] * 5
    with pytest.raises(UserError) as e:
        act.cmd_type(type_args(id="message", content="hello"))
    assert e.value.kind == "no-change"
    order = [c[3] if c[0] == "act" else c[0] for c in s._client.calls if c[0] in ("act", "clipboard")]
    assert order[0] == "set_text"
    assert "paste" in order and order.index("paste") > order.index("set_text")
    # the clipboard was set for the paste and then restored
    clips = [c[1] for c in s._client.calls if c[0] == "clipboard"]
    assert clips[0] == "hello" and clips[-1] == "old clip"
    # ASCII text: the last rung is adb input text
    assert any(cmd[:2] == ("input", "text") for cmd in s.shell_calls)
    steps = [x["method"] for x in e.value.data["steps"]]
    assert steps == ["set_text", "paste", "input"]


def test_type_never_uses_adb_input_for_non_ascii(home, monkeypatch):
    t0 = tree("under_keyboard-a")
    s = session(monkeypatch, t0)
    s._client.act_replies = [{"performed": True, "tree": t0}] + [{"performed": True}] * 5
    with pytest.raises(UserError):
        act.cmd_type(type_args(id="message", content="ğüş"))
    assert not any(cmd[:2] == ("input", "text") for cmd in s.shell_calls)


def test_type_accepts_a_field_that_reformats(home, monkeypatch):
    t0 = tree("under_keyboard-a")
    s = session(monkeypatch, t0)
    shown = with_text(t0, "(555) 123")
    s._client.act_replies = [{"performed": True, "tree": shown}]
    out = act.cmd_type(type_args(id="message", content="555123"))
    assert out["method"] == "set_text" and out["value"] == "(555) 123"
    # same digits, punctuation added by the field's formatter: verified, no warning
    assert out["verified"] is True and not out.get("warning")
    assert s._client.count("clipboard") == 0                # changed, so not "ignored": no retyping


def test_enter_below_api_30_is_keyevent_66(home, monkeypatch):
    t0 = tree("under_keyboard-a")
    s = session(monkeypatch, t0)
    done = with_text(t0, "q")
    s._client.act_replies = [{"performed": True, "tree": done}]
    out = act.cmd_type(type_args(id="message", content="q", enter=True))
    assert ("input", "keyevent", "66") in s.shell_calls
    assert s._client.count("act", "focus") == 0            # this field already has input focus
    assert out["steps"][-1] == {"method": "enter", "via": "keyevent", "focused": True}


def _unfocused(t):
    t = json.loads(json.dumps(t))

    def walk(n):
        if n.get("flags"):
            n["flags"] = [f for f in n["flags"] if f != "focused"]
        for c in n.get("children", []):
            walk(c)
    for w in t["windows"]:
        if w.get("root"):
            walk(w["root"])
    return t


def test_enter_focuses_the_field_before_the_text_below_api_30(home, monkeypatch):
    """A key event goes to the input focus, which ACTION_SET_TEXT does not give, so
    --enter went nowhere (a real app calculator). Focus comes BEFORE the text:
    that field rewrote "250" to "25" when it gained focus after being filled."""
    t0 = _unfocused(tree("under_keyboard-a"))
    s = session(monkeypatch, t0)
    s._client.act_replies = [{"performed": True},                                   # focus
                             {"performed": True, "tree": with_text(tree("under_keyboard-a"), "q")}]
    out = act.cmd_type(type_args(id="message", content="q", enter=True))
    acts = [c[3] for c in s._client.calls if c[0] == "act"]
    assert acts[:2] == ["focus", "set_text"] and acts.count("focus") == 1
    assert [x["method"] for x in out["steps"]] == ["focus", "set_text", "enter"]
    assert out["steps"][-1] == {"method": "enter", "via": "keyevent", "focused": True}
    assert ("input", "keyevent", "66") in s.shell_calls


# --- result shape -------------------------------------------------------------
def test_result_shape(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": tree("cart_inc-b"),
                              "events": [{"type": "clicked", "class": "android.widget.Button"},
                                         {"type": "toast", "text": "Saved!"},
                                         {"type": "window_content", "n": 3}]}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    for k in ("ok", "changed", "method", "diff", "refs", "toast", "events", "screen", "text", "target"):
        assert k in out
    assert out["toast"] == "Saved!"
    assert [e["type"] for e in out["events"]] == ["clicked", "toast"]   # churn filtered out
    assert len(out["diff"]) <= act.DIFF_MAX
    # the new snapshot is saved: the next ref resolves on the fast path
    assert s.state["dump"] == S.build(tree("cart_inc-b")).dump


def test_mark_boxes_scale_with_the_image(home):
    state = S.to_state(S.build(tree("cart_inc-a")), "X")
    w, h = state["screen"][2], state["screen"][3]
    full = dict(act.mark_boxes(state, w, h))
    half = dict(act.mark_boxes(state, w // 2, h // 2))
    ref = next(iter(full))
    assert all(abs(a / 2 - b) <= 1 for a, b in zip(full[ref], half[ref]))
    assert full[ref] == tuple(state["refs"][str(ref)]["bounds"])


def test_scroll_at_the_edge_reports_it_and_never_swipes(home, monkeypatch):
    """The list scrolls (scroll_forward) but not up: it is at the start. The old
    fallback swiped anyway, which in a pager or pull-to-refresh does something else."""
    t = json.loads((FIX.parent / "resolve" / "long_list_scroll-a.json").read_text())["tree"]
    s = session(monkeypatch, t)
    lst = next(e.ref for e in S.build(t).elements if e.node.scrollable)
    out = act.cmd_scroll(args(ref=lst, direction="up"))
    assert out["edge"] == "start" and not out["changed"] and "warning" in out
    assert s._client.count("gesture") == 0 and s._client.count("act") == 0


def test_gesture_taps_settle_longer_unless_told():
    """No clicked event anchors a gesture's settle, and an activity the app starts
    after the tab's own feedback came after 150 ms of quiet (a real app tabs)."""
    base = act._settle(args())
    assert act._tap_settle(args(), base)["quiet_ms"] == act.GESTURE_TAP_QUIET_MS
    assert act._tap_settle(args(), base)["timeout_ms"] == base["timeout_ms"]
    told = act._settle(args(settle=80))
    assert act._tap_settle(args(settle=80), told)["quiet_ms"] == 80     # --settle wins
    assert act._tap_settle(args(settle=0), None) is None                 # --settle 0: none


def test_a_settled_no_root_frame_is_read_again(home, monkeypatch):
    """After `back` the returning activity's root was not fetched in time
    (degraded: no-root) and no later event re-dumped it: the result showed an
    empty screen (a real app, 4 in 5). finish() reads again, bounded."""
    rootless = dict(_trees("testapp-slow_a11y")[0], ms=120)   # a quick no-root: window not ready
    assert rootless.get("reason") == "no-root"
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.current = tree("cart_inc-b")                  # what a fresh read returns
    s._client.tree = lambda **kw: tree("cart_inc-b")
    out = act.finish(s, args(), "back", {"performed": True, "tree": rootless},
                     act._pre_lines(s, None))
    assert out["screen"]["sig"] == S.build(tree("cart_inc-b")).sig
    assert not S.build(tree("cart_inc-b")).degraded


def test_session_tree_reads_past_an_activity_transition(home, monkeypatch):
    """A tree read mid-transition shows two screens; Session.tree() reads again
    (bounded) until the closing window is gone (real Settings back transition)."""
    mid = _trees("real-settings-back-transition")[0]
    done = tree("cart_inc-a")
    s = session(monkeypatch, done)
    frames = [mid, mid, done]
    s._client.tree = lambda **kw: frames.pop(0) if frames else done
    assert s.tree() is done and not frames


def test_a_slow_no_root_frame_is_not_read_again(home, monkeypatch):
    """A slow no-root dump is a busy app (ui_hang): re-reading only delays the answer."""
    rootless = _trees("testapp-slow_a11y")[0]                  # ms 1504
    s = session(monkeypatch, tree("cart_inc-a"))
    calls = []
    s._client.tree = lambda **kw: calls.append(1) or tree("cart_inc-b")
    out = act.finish(s, args(), "back", {"performed": True, "tree": rootless}, act._pre_lines(s, None))
    assert not calls and "degraded" in out["text"]


def test_swipe_points_scroll_down_moves_the_finger_up():
    (x0, y0), (x1, y1) = act._swipe_points("down", (0, 0, 1000, 2000))
    assert y1 < y0 and x0 == x1


def test_run_collects_step_results_and_stops_on_failure(home, monkeypatch):
    out = act.cmd_run(argparse.Namespace(step=["version", "tap", "version"], file=None,
                                         keep_going=False, device=None, json=True, no_auto_setup=True))
    assert out["ran"] == 2 and out["failed"] == 1 and out["ok"] is False
    assert out["results"][1]["error"]["kind"] in ("bad-args", "no-device")


def test_an_empty_clipboard_is_cleared_again_after_the_paste(home, monkeypatch):
    t0 = tree("under_keyboard-a")
    s = session(monkeypatch, t0)
    s._client.clip = None                              # nothing on the clipboard before
    s._client.act_replies = [{"performed": True, "tree": t0}] + [{"performed": True}] * 5
    with pytest.raises(UserError):
        act.cmd_type(type_args(id="message", content="hello"))
    clips = [c[1] for c in s._client.calls if c[0] == "clipboard"]
    assert clips[0] == "hello" and clips[-1] == ""    # our text never stays on the clipboard


def test_a_password_never_goes_through_the_clipboard(home, monkeypatch):
    t0 = json.loads((FIX.parent / "trees" / "testapp-password.json").read_text())["tree"]
    s = session(monkeypatch, t0)
    s._client.act_replies = [{"performed": False, "tree": t0}] + [{"performed": True}] * 5
    with pytest.raises(UserError) as e:
        act.cmd_type(type_args(id="password", content="hunter22"))
    assert s._client.count("clipboard") == 0
    steps = e.value.data["steps"]
    assert any(x.get("skipped") for x in steps if x["method"] == "paste")


def test_digits_after_a_locator_are_the_text_not_a_ref(home, monkeypatch):
    """`type --id otp1 123456`: an all-digit text must not be read as ref 123456."""
    t0 = tree("under_keyboard-a")
    s = session(monkeypatch, t0)
    s._client.act_replies = [{"performed": True, "tree": t0}]
    a = type_args(id="message", target="123456", content=None)
    with pytest.raises(UserError):          # the fake field never changes: no-change, not bad-args
        act.cmd_type(a)
    assert a.content == "123456" and a.target is None
    sets = [c for c in s._client.calls if c[0] == "act" and c[3] == "set_text"]
    assert sets and sets[0][4]["text"] == "123456"


# --- logs: a crashed app's stack comes from the crash buffer ----------------------
def test_crash_blocks_pick_the_package_crash_by_its_pid():
    """Captured from the SM-N950F after TESTAPP `crash`: the stack lines don't name
    the package, only the `Process: <pkg>, PID: N` line does."""
    import pathlib
    log = (pathlib.Path(__file__).parent / "fixtures" / "logs" / "crash-buffer.txt").read_text()
    lines = act.crash_blocks(log, "dev.droidctl.testapp")
    text = "\n".join(lines)
    assert "FATAL EXCEPTION" in text and "deliberate crash" in text
    assert len(lines) > 5 and all(" E AndroidRuntime" in x for x in lines)
    assert act.crash_blocks(log, "com.example.other") == []
    assert act.crash_blocks("", "dev.droidctl.testapp") == []


@pytest.mark.parametrize("val,target,same", [
    ("(555) 123 45 67", "5551234567", True),
    ("+90 555 123 45 67", "+905551234567", True),
    ("555123456", "5551234567", False),         # a length limit ate a digit
    ("Ada 5551234567", "5551234567", False),    # letters: not a formatter
    ("hello", "hello", False),                  # not numeric at all (plain equality handles it)
])
def test_formatted_digits_count_as_the_typed_value(val, target, same):
    assert act._same_digits(val, target) is same


def test_an_activity_event_with_a_lagging_window_list_is_caught_up(home, monkeypatch):
    """Android 9: the new activity's window_state arrives inside the settle, but the
    settled tree still shows the old screen (a real app: Home tab). The result
    must report the new screen, not `unchanged`."""
    s = session(monkeypatch, tree("cart_inc-a"))
    ev = {"type": "window_state", "class": "com.example.DashboardActivity", "seq": 7}
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": tree("cart_inc-a"),
                              "events": [ev]}]
    later = tree("cart_inc-b")
    real_tree = s._client.tree
    s._client.tree = lambda **kw: (real_tree(**kw), later)[1]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert out["changed"] and out["method"] == "action"


def test_no_catch_up_without_an_activity_event(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": tree("cart_inc-a"),
                              "events": [{"type": "clicked", "seq": 3}]}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert not out["changed"] and s._client.count("tree") == 0


def test_catch_up_waits_past_a_rootless_frame(home, monkeypatch):
    """The first re-read can be the new activity with no root yet (degraded):
    that is a different sig, but not the screen to report."""
    s = session(monkeypatch, tree("cart_inc-a"))
    ev = {"type": "window_state", "class": "com.example.DashboardActivity", "seq": 7}
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": tree("cart_inc-a"),
                              "events": [ev]}]
    rootless = json.loads((FIX.parent / "trees" / "testapp-slow_a11y.json").read_text())["tree"]
    frames = [rootless, tree("cart_inc-b")]
    s._client.tree = lambda **kw: frames.pop(0) if len(frames) > 1 else frames[0]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert out["changed"] and not out.get("screen_warnings")


def _wait_args(**kw):
    base = dict(device="FAKE", json=True, text=None, id=None, desc=None, role="progress", gone=True,
                exact=False, activity=None, toast=None, window=None, pkg=None, timeout=2.0,
                no_auto_setup=True)
    base.update(kw)
    return argparse.Namespace(**base)


def _trees(*names):
    return [json.loads((FIX.parent / "trees" / f"{n}.json").read_text())["tree"] for n in names]


def test_wait_role_gone_passes_a_rootless_frame_and_ends_when_the_spinner_goes(home, monkeypatch):
    """A bare spinner (no text, no id) is only reachable by role (a real app login)."""
    frames = _trees("testapp-spinner_forever", "testapp-slow_a11y", "testapp-cart")
    s = session(monkeypatch, frames[0])
    s._client.tree = lambda **kw: frames.pop(0) if len(frames) > 1 else frames[0]
    out = act.cmd_wait(_wait_args())
    assert out["matched"] and not frames[1:]                  # consumed up to the loaded screen
    assert s.state["sig"] == S.build(frames[0]).sig           # the next ref resolves against it


def test_wait_role_shows_the_screen_it_saved(home, monkeypatch):
    """The saved state is what the next snapshot calls "unchanged", so the wait
    has to show every element of it, not just the header (a real app tour)."""
    frames = _trees("testapp-spinner_forever", "testapp-cart")
    s = session(monkeypatch, frames[0])
    s._client.tree = lambda **kw: frames.pop(0) if len(frames) > 1 else frames[0]
    out = act.cmd_wait(_wait_args())
    loaded = S.build(frames[0])
    assert S.render(loaded, S.Opts()) in out["text"]
    assert all(f"[{e.ref}]" in out["text"] for e in loaded.elements)


def test_wait_role_times_out_on_a_spinner_that_never_ends(home, monkeypatch):
    s = session(monkeypatch, _trees("testapp-spinner_forever")[0])
    with pytest.raises(UserError) as e:
        act.cmd_wait(_wait_args(timeout=0.5))
    assert e.value.kind == "timeout"


def test_wait_role_refuses_device_side_conditions(home, monkeypatch):
    s = session(monkeypatch, _trees("testapp-cart")[0])
    with pytest.raises(UserError) as e:
        act.cmd_wait(_wait_args(id="spinner"))
    assert e.value.kind == "bad-args"


def test_an_off_screen_is_screen_off_not_not_found(home, monkeypatch):
    """Node actions aren't user activity; a long session lets the screen time out
    (tap-accuracy bench, SM-N950F). Every locator then 'found nothing'."""
    off = copy.deepcopy(tree("cart_inc-a"))
    off["screen"]["on"] = False
    s = session(monkeypatch, off)
    with pytest.raises(UserError) as e:
        act.cmd_tap(args(text="Checkout"))
    assert e.value.kind == "screen-off" and "KEYCODE_WAKEUP" in e.value.hint
    locked = copy.deepcopy(tree("cart_inc-a"))
    locked["screen"]["locked"] = True
    s = session(monkeypatch, locked)
    with pytest.raises(UserError) as e:
        act.cmd_tap(args(text="No such thing"))
    assert e.value.kind == "screen-off" and "locked" in str(e.value)
    assert "screen=locked" in S.header(S.build(locked))


# --- RCA 2026-10-07 (a hardened finance app session) --------------------------
TREES = FIX.parent / "trees"


def real(name):
    return json.loads((TREES / f"{name}.json").read_text())["tree"]


def test_scroll_to_uses_the_targets_own_container_and_side():
    """A target the tree holds below the fold is scrolled in by its scrollable
    ancestor, towards the side it lies on (not "the main list, down")."""
    snap = S.build(real("testapp-nested_scroll"))
    cont, direction = act._scroll_plan(snap, {"text": "Story 12"}, None)
    hidden = next(n for n in act.R._walk_all(snap) if n.own_label() == "Story 12")
    assert cont.node in hidden.ancestors() and cont.node.scrollable
    assert direction == "down"
    assert act._scroll_plan(snap, {"text": "Story 12"}, "up")[1] == "up"     # --direction wins


def test_scroll_to_follows_a_pagers_axis():
    """With nothing to aim at, a pager/tab strip scrolls sideways, not down."""
    snap = S.build(real("testapp-tabs_pager"))
    cont, direction = act._scroll_plan(snap, {"text": "Page Gamma content"}, None)
    assert cont.role == "pager" and direction == "right"


def test_scroll_to_acts_on_the_pager_sideways(home, monkeypatch):
    t = real("testapp-tabs_pager")
    s = session(monkeypatch, t)
    s._client.act_replies = [{"performed": False}, {"performed": False}]
    with pytest.raises(UserError) as e:
        act.cmd_scroll_to(args(text="Page Gamma content", direction=None, one_way=False, max_scrolls=3))
    assert e.value.kind == "not-found"
    first = next(c for c in s._client.calls if c[0] == "act")
    assert first[3] in ("scroll_right", "scroll_forward")


def test_scroll_with_nothing_scrollable_fails_instead_of_swiping(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    with pytest.raises(UserError) as e:
        act.cmd_scroll(args(direction="down"))
    assert e.value.kind == "not-found" and e.value.data["reason"] == "no-scrollable"
    assert "swipe up" in e.value.hint
    assert s._client.count("gesture") == 0 and s._client.count("act") == 0


def test_scroll_to_with_nothing_scrollable_says_so(home, monkeypatch):
    session(monkeypatch, tree("cart_inc-a"))
    with pytest.raises(UserError) as e:
        act.cmd_scroll_to(args(text="Nope", direction=None, one_way=False, max_scrolls=5))
    assert e.value.data["reason"] == "no-scrollable" and "nothing on it scrolls" in str(e.value)


def test_not_found_names_the_screen_and_suggests_scroll(home, monkeypatch):
    session(monkeypatch, tree("duplicates_scroll-a"))
    with pytest.raises(UserError) as e:
        act.cmd_tap(args(text="No such thing"))
    assert e.value.kind == "not-found" and "--scroll" in e.value.hint
    assert e.value.data["pkg"] == S.build(tree("duplicates_scroll-a")).pkg
    assert " on " in str(e.value)


def test_tap_scroll_scrolls_the_target_in_then_taps(home, monkeypatch):
    """"Item 16" is below the fold in -a and on screen in -b."""
    s = session(monkeypatch, tree("duplicates_scroll-a"))
    with pytest.raises(UserError):
        act.cmd_tap(args(text="Item 16"))                  # not on screen: offscreen
    s._client.act_replies = [{"performed": True, "tree": tree("duplicates_scroll-b")}]
    out = act.cmd_tap(args(text="Item 16", scroll=True))
    acts = [c[3] for c in s._client.calls if c[0] == "act"]
    assert acts == ["scroll_down"] or acts == ["scroll_forward"]
    # a bare text row has no clickable node: the existing centre tap, inside the new frame
    assert s._client.count("gesture") == 1
    assert out["target"]["scrolls"] == 1 and out["target"]["element"]["label"] == "Item 16"


def test_scroll_needs_a_locator(home, monkeypatch):
    session(monkeypatch, tree("cart_inc-a"))
    with pytest.raises(UserError) as e:
        act.cmd_tap(args(target="3", scroll=True))
    assert e.value.kind == "bad-args"


def test_ambiguous_lists_where_each_candidate_is(home, monkeypatch):
    """Still an error, never a pick; but look-alikes can be told apart."""
    session(monkeypatch, tree("cart_inc-a"))
    with pytest.raises(UserError) as e:
        act.cmd_tap(args(text="+"))
    assert e.value.kind == "ambiguous"
    assert str(e.value).count("@") == e.value.data["count"]
    assert all(c["region"] for c in e.value.data["candidates"])


def wait_args(**kw):
    base = dict(idle=False, quiet=None, text=None, id=None, desc=None, role=None, activity=None,
                window=None, pkg=None, toast=None, gone=False, exact=False, timeout=2.0)
    base.update(kw)
    return args(**base)


def test_wait_idle(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    out = act.cmd_wait(wait_args(idle=True))
    assert out["idle"] and out["quiet_ms"] == act.IDLE_QUIET_MS
    s._client.wait_idle = lambda q, t: {"idle": False, "ms": t}
    with pytest.raises(UserError) as e:
        act.cmd_wait(wait_args(idle=True))
    assert e.value.kind == "timeout"
    with pytest.raises(UserError) as e:
        act.cmd_wait(wait_args(idle=True, text="x"))
    assert e.value.kind == "bad-args"


def test_mark_writes_a_quoted_logcat_line(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    out = act.cmd_mark(args(label="step 3; login 'ok'"))
    assert s.shell_calls == [("log", "-t", "droidctl-mark", "'step 3; login '\"'\"'ok'\"'\"''")]
    assert out["label"] == "step 3; login 'ok'"


def test_scroll_to_result_is_not_counted_as_seen(home, monkeypatch):
    """scroll-to prints one line; the next `snapshot` must print the screen, not `unchanged`."""
    s = session(monkeypatch, tree("duplicates_scroll-a"))
    s._client.act_replies = [{"performed": True, "tree": tree("duplicates_scroll-b")}]
    act.cmd_scroll_to(args(text="Item 16", direction=None, one_way=False, max_scrolls=3))
    assert S.load_state("FAKE")["shown"] is False


# --- bug RCA 2026-10-07 (a hardened finance app login) ------------------------
def _with_focus(t, handle):
    """A copy of a real tree with input focus on node ``handle`` (the one marked edit
    this file allows: it stands for "that field took focus")."""
    t = copy.deepcopy(t)

    def walk(n):
        if isinstance(n, dict):
            if n.get("handle") == handle:
                n["flags"] = sorted(set(n.get("flags", [])) | {"focused"})
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(t)
    return t


def test_type_never_injects_keys_while_another_field_has_focus(home, monkeypatch):
    """set_text refused, the username field holds focus, and the password field won't
    take it: `adb input text` would type the password into the username. Skip it, fail loudly."""
    t0 = _with_focus(real("testapp-password"), 19)          # username focused
    s = session(monkeypatch, t0)
    s._client.act_replies = [{"performed": False, "tree": t0}] + [{"performed": True, "tree": t0}] * 4
    with pytest.raises(UserError) as e:
        act.cmd_type(type_args(id="password", content="secret"))
    assert e.value.kind == "no-change" and "tap it" in e.value.hint
    assert not any(c[0] == "input" for c in s.shell_calls)
    assert [c[3] for c in s._client.calls if c[0] == "act"][1:] == ["focus", "click"]
    assert any(x.get("skipped") for x in e.value.data["steps"] if x["method"] == "input")


def test_type_injects_keys_once_the_field_itself_has_focus(home, monkeypatch):
    t0 = real("testapp-password")
    focused = _with_focus(t0, 20)                             # the password field took focus
    s = session(monkeypatch, t0)
    s._client.act_replies = [{"performed": False, "tree": t0}, {"performed": True, "tree": focused}]
    with pytest.raises(UserError):                            # the fake can't really type
        act.cmd_type(type_args(id="password", content="secret"))
    assert any(c[:2] == ("input", "text") for c in s.shell_calls)
    assert [c[3] for c in s._client.calls if c[0] == "act"] == ["set_text", "focus"]


def test_type_text_is_a_locator_not_the_content(home, monkeypatch):
    session(monkeypatch, real("testapp-password"))
    with pytest.raises(UserError) as e:
        act.cmd_type(type_args(id="username", text="514524", content=None))
    assert e.value.kind == "bad-args" and "locator" in str(e.value)


def test_a_lone_unknown_number_is_explained(home, monkeypatch):
    session(monkeypatch, real("testapp-password"))
    with pytest.raises(UserError) as e:
        act.cmd_type(type_args(target="514524", content=None))
    assert e.value.kind == "bad-args" and "type REF 514524" in e.value.hint


def test_two_fields_with_one_id_are_ambiguous_for_type(home, monkeypatch):
    """Never a silent no-op: the resolver refuses to pick (here: the six OTP boxes by class)."""
    session(monkeypatch, real("testapp-otp"))
    with pytest.raises(UserError) as e:
        act.cmd_type(type_args(cls="EditText", content="1"))
    assert e.value.kind == "ambiguous" and e.value.data["count"] == 6


def test_logs_filter_by_tag_and_marks(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    calls = []
    s.logcat = lambda *cmd, **kw: (calls.append(cmd), "")[1]
    monkeypatch.setattr(act, "get_session", lambda serial, auto_setup=True: s)
    monkeypatch.setattr(act.dev, "resolve_serial", lambda d: "FAKE")
    act.cmd_logs(args(max=50, pkg=None, level=None, tag=None, marks=True))
    assert calls[-1][-2:] == ("droidctl-mark:V", "*:S")
    assert "-t" not in calls[-1]          # -t counts lines before the filter (Galaxy S25)
    act.cmd_logs(args(max=50, pkg=None, level="W", tag=["A", "B"], marks=False))
    assert calls[-1][-3:] == ("A:W", "B:W", "*:S")
    act.cmd_logs(args(max=50, pkg=None, level="E", tag=None, marks=False))
    assert calls[-1][-1] == "*:E"
    act.cmd_logs(args(max=50, pkg=None, level=None, tag=None, marks=False))
    assert calls[-1][-2:] == ("-t", "50")  # unfiltered: the cheap tail


# --- on-device findings 2026-10-08 (Galaxy S25, API 35, Backend B) ------------
def test_action_results_show_the_numbers_that_were_saved(home, monkeypatch):
    """The diff of a result was rendered before carry_refs renumbered the screen:
    "Item 16" read [30] in the result and [34] in the state, so `tap 30` from that
    result acted on another element."""
    import re
    s = session(monkeypatch, tree("duplicates_scroll-a"))
    s._client.act_replies = [{"performed": True, "tree": tree("duplicates_scroll-b")}]
    out = act.cmd_scroll(args(direction="down"))
    saved = {str(r["label"]): int(k) for k, r in S.load_state("FAKE")["refs"].items()}
    shown = {m.group(2): int(m.group(1)) for line in out["diff"]
             for m in [re.match(r'^[+~] \[(\d+)\] \S+\s+"([^"]*)"', line)] if m}
    assert shown and all(saved.get(lab) == n for lab, n in shown.items() if lab != "Delete")


def test_default_scroll_follows_the_direction_axis():
    """`scroll down` must not pick a sideways pager because it is the largest scrollable
    (a news screen: it switched tabs instead of scrolling the list)."""
    snap = S.build(real("testapp-nested_scroll"))
    assert not S.is_horizontal(act._main_scroller(snap, "down").node)
    assert S.is_horizontal(act._main_scroller(snap, "left").node)
    assert act._main_scroller(S.build(real("testapp-tabs_pager")), "down") is None


def test_scrolling_a_pager_up_or_down_is_refused(home, monkeypatch):
    t = real("testapp-tabs_pager")
    s = session(monkeypatch, t)
    pager = next(e.ref for e in S.build(t).elements if e.role == "pager")
    with pytest.raises(UserError) as e:
        act.cmd_scroll(args(ref=pager, direction="down"))
    assert e.value.kind == "bad-args" and "sideways" in str(e.value)
    assert s._client.count("act") == 0


def test_an_id_less_input_keeps_its_number_when_its_text_changes():
    """Apps that strip resource ids: the field is known by class + hint, not by its
    value. Records from a real capture; only the id and the value are changed here."""
    snap = S.build(real("testapp-unicode"))
    e = next(x for x in snap.elements if x.role == "input")
    before = dict(S.ref_record(e, snap), id=None)
    after = dict(before, label="ADESE", text="ADESE")
    others = {r: dict(S.ref_record(x, snap)) for r, x in enumerate(snap.elements, 100) if x is not e}
    pairs = S.match_refs({e.ref: before, **others}, [after, *others.values()])
    assert pairs[e.ref] == 0
    # and the resolver finds it (same screen, tier 3) instead of "gone"
    state = S.to_state(snap)
    state["refs"][str(e.ref)].update(id=None)
    res = act.R.resolve_in(state["refs"][str(e.ref)], state, snap, e.ref)
    assert res.elem is e


def test_overlap_warnings_name_the_carried_numbers():
    t = real("testapp-fab_sheet_drawer")
    prev = S.to_state(S.build(t))
    prev["refs"] = {str(int(k) + 100): v for k, v in prev["refs"].items()}
    prev["next_ref"] = 200
    snap = S.build(t)
    S.carry_refs(prev, snap)
    refs = {e.ref for e in snap.elements}
    nums = [int(x) for w in snap.warnings if w.startswith("overlap") for x in re.findall(r"\[(\d+)\]", w)]
    assert nums and all(n in refs for n in nums)


def test_an_endless_carousel_shows_no_fake_count():
    """A real capture's pager given the size an endless carousel reports (Integer.MAX_VALUE,
    seen on the Galaxy S25): the count and percentage were meaningless."""
    t = copy.deepcopy(real("testapp-tabs_pager"))
    snap = S.build(t)
    pager = next(e for e in snap.elements if e.role == "pager")
    pager.node.raw["collection"] = {"rows": 1, "cols": 2 ** 31 - 1}
    info = S._list_info(pager)
    assert "2147483647" not in info and "%" not in info


# --- run: variables, secrets, and no typed password in the echo -----------------
def _run(argv):
    from droidctl import cli
    a = cli.build_parser().parse_args(["run", *argv])
    return act.cmd_run(a)


def test_run_secret_from_a_file_never_comes_back(home, monkeypatch, tmp_path):
    """A secret typed into the wrong (plain) field: the field's error echoes the value, the
    redaction pass must still hide it everywhere in the result."""
    session(monkeypatch, real("testapp-password"))
    sec = tmp_path / "secrets"
    sec.write_text("# test\nPW=hunter22\n")
    out = _run(["--secret-file", str(sec), "--var", "USER=enes", "--keep-going",
                "--step", "type --id username ${PW}", "--step", "type --id password ${PW}"])
    blob = json.dumps(out)
    assert "hunter22" not in blob
    assert out["results"][0]["cmd"] == "type --id username ${PW}"    # the echo shows the name
    pastes = [x for x in out["results"][0]["error"]["data"]["steps"] if x["method"] == "paste"]
    assert pastes and pastes[0].get("skipped")                       # a secret never hits the clipboard


def test_run_redacts_a_secret_the_field_echoes_back(home, monkeypatch):
    t0 = tree("under_keyboard-a")
    s = session(monkeypatch, t0)
    s._client.act_replies = [{"performed": True, "tree": with_text(t0, "hunter22")}]
    out = _run(["--secret", "PW=hunter22", "--step", "type --id message ${PW}"])
    assert out["ok"] and "hunter22" not in json.dumps(out)
    assert out["results"][0]["result"]["value"] == "***"


def test_run_hides_a_literal_password_typed_into_a_password_field(home, monkeypatch):
    s = session(monkeypatch, real("testapp-password"))
    s._client.act_replies = [{"performed": False, "tree": real("testapp-password")}] + [{"performed": True}] * 5
    out = _run(["--step", "type --id password hunter22"])
    assert "hunter22" not in json.dumps(out)
    assert out["results"][0]["cmd"] == "type --id password ***"


def test_run_variables_substitute_after_shlex_and_unknown_ones_fail(home, monkeypatch):
    session(monkeypatch, real("testapp-password"))
    out = _run(["--var", "MSG=two words", "--step", "type --id username ${NOPE}"])
    err = out["results"][0]["error"]
    assert err["kind"] == "bad-args" and "${NOPE}" in err["message"]
    assert act._substitute(["${MSG}", "a${MSG}b"], {"MSG": "two words"}) == ["two words", "atwo wordsb"]
    assert act._substitute(["$${MSG}", "$${NOPE}"], {"MSG": "x"}) == ["${MSG}", "${NOPE}"]   # escaped
    with pytest.raises(UserError):
        _run(["--var", "1BAD=x", "--step", "back"])


# --- snapshot --system: later builds keep the bars ---------------------------------
def test_a_system_snapshot_stays_system_for_actions_and_refs(home, monkeypatch):
    """Found 2026-10-08: after `snapshot --system` the next action's diff listed every
    status/navigation-bar element as removed, and their refs stopped resolving."""
    t = real("real-settings-main")
    s = session(monkeypatch, t)
    s.save(S.build(t, system=True))
    assert s.state["system"] is True
    post = s.build(t)
    assert S.diff(s.state, post) == []                       # unchanged, not "- text 10:52" ...
    sys_ref = next(e.ref for e in post.elements if e.region == "system")
    res = act.R.resolve_ref(s.state, sys_ref, t)
    assert res.snap.system and res.handle is not None
    s.save(S.build(t))                                        # a plain snapshot ends it
    assert s.state["system"] is False and not s.build(t).system


# --- uncertain input: data.dispatched and the `unconfirmed` quarantine ------------
def test_a_refusal_before_any_input_says_dispatched_no(home, monkeypatch):
    session(monkeypatch, real("testapp-overlay_blocker"))
    out = _run(["--step", "tap --role button"])
    err = out["results"][0]["error"]
    assert err["kind"] == "ambiguous" and err["data"]["dispatched"] == "no"


def test_input_lost_mid_call_quarantines_until_a_snapshot(home, monkeypatch):
    """A dropped link mid-tap: the tap may have run. The next input is refused (a second
    submit is worse than one more snapshot) until the screen has been looked at."""
    t0 = real("testapp-password")
    s = session(monkeypatch, t0)
    lost = UserError("act: the agent's service went away mid-request", "connection",
                     data={"maybe_performed": True, "method": "act"})
    s._client.act_replies = [lost]
    s.close = lambda: None                                 # the fake stands for the reconnected link
    out = _run(["--keep-going", "--step", "tap --id username", "--step", "tap --id username"])
    first, second = (r["error"] for r in out["results"])
    assert first["kind"] == "connection" and first["data"]["dispatched"] == "maybe"
    assert second["kind"] == "unconfirmed" and second["data"]["dispatched"] == "no"
    assert s._client.count("act") == 1                     # the second tap never reached the phone
    s.save(S.build(t0))                                    # what a snapshot does
    assert "unconfirmed" not in act.dev.device_state("FAKE")
    act.cmd_tap(args(id="username"))
    assert s._client.count("act") == 2


def test_a_completed_input_says_dispatched_yes(home, monkeypatch):
    t0 = real("testapp-password")
    s = session(monkeypatch, t0)
    s._client.act_replies = [{"performed": True, "tree": t0}] + [UserError("boom", "device")]
    act.dispatch_reset()
    act.cmd_tap(args(id="username"))
    e = act.stamp_dispatched(UserError("later", "no-change"), "tap")
    assert e.data["dispatched"] == "yes"



def test_adb_input_is_refused_while_unconfirmed(home, monkeypatch):
    """`press enter` goes out as adb `input keyevent`: the likeliest double submit must be gated too."""
    s = session(monkeypatch, real("testapp-password"))
    sent = []
    s.shell = act.Session.shell.__get__(s)                 # the real gate, over a recording transport
    s._run = lambda line, label, timeout, check: sent.append(line) or ""
    act.dev.update_device_state("FAKE", unconfirmed={"method": "act", "kind": "connection", "at": 1})
    with pytest.raises(UserError) as e:
        s.shell("input", "keyevent", "66")
    assert e.value.kind == "unconfirmed" and sent == []
    s.shell("getprop", "ro.build.version.sdk")             # not input: never gated
    act.clear_unconfirmed("FAKE")
    s.shell("input", "keyevent", "66")
    assert sent == ["getprop ro.build.version.sdk", "input keyevent 66"]


def test_dispatched_is_only_stamped_on_input_commands():
    act.dispatch_reset()
    assert act.stamp_dispatched(UserError("x", "adb"), "install").data is None
    assert act.stamp_dispatched(UserError("x", "adb"), "press").data["dispatched"] == "no"


# --- expect: presence and state, from the snapshot's own facts (real trees) ---------
def expect_args(**kw):
    base = dict(checked=None, enabled=None, focused=None, selected=None, empty=None, value=None,
                gone=False, timeout=0.0)
    base.update(kw)
    return args(**base)


def _expect_fails(**kw):
    with pytest.raises(UserError) as e:
        act.cmd_expect(expect_args(**kw))
    assert e.value.kind == "assertion-failed", e.value
    return e.value


def test_expect_switch_states(home, monkeypatch):
    s = session(monkeypatch, real("real-settings-display"))
    out = act.cmd_expect(expect_args(role="switch", text="Adaptive brightness", checked=True))
    assert out["passed"] and out["actual"]["checked"] is True
    e = _expect_fails(role="switch", text="Night mode", checked=True)
    assert e.data["reason"] == "state" and e.data["actual"]["checked"] is False
    assert "not checked" in str(e)
    act.cmd_expect(expect_args(role="switch", text="Night mode", checked=False))
    assert s._client.count("act") == 0 and s._client.count("gesture") == 0   # never acts


def test_expect_slider_value_and_not_checkable(home, monkeypatch):
    session(monkeypatch, real("real-settings-display"))
    act.cmd_expect(expect_args(role="seekbar", value="4509"))
    assert _expect_fails(role="seekbar", value="10").data["actual"]["value"] == "4509"
    assert _expect_fails(role="seekbar", checked=True).data["reason"] == "no-such-state"


def test_expect_enabled_and_disabled(home, monkeypatch):
    session(monkeypatch, real("testapp-disabled_then_enabled"))
    act.cmd_expect(expect_args(text="Submit", enabled=False))
    assert _expect_fails(text="Submit", enabled=True).data["actual"]["enabled"] is False


def test_expect_inputs(home, monkeypatch):
    session(monkeypatch, real("testapp-form"))
    act.cmd_expect(expect_args(text="Name", empty=True))
    act.cmd_expect(expect_args(text="Email", value="not-an-email", empty=False))
    assert _expect_fails(text="Email", value="a@b.c").data["actual"]["value"] == "not-an-email"


def test_expect_never_reads_a_password(home, monkeypatch):
    session(monkeypatch, real("testapp-form_compose"))
    act.cmd_expect(expect_args(text="Password", empty=True))
    with pytest.raises(UserError) as e:
        act.cmd_expect(expect_args(text="Password", value="hunter22"))
    assert e.value.kind == "bad-args"


def test_expect_presence_and_gone(home, monkeypatch):
    session(monkeypatch, real("real-settings-display"))
    act.cmd_expect(expect_args(role="switch", text="Night mode"))
    act.cmd_expect(expect_args(text="No such row", gone=True))
    assert _expect_fails(text="No such row").data["reason"] == "missing"
    assert _expect_fails(role="switch", text="Night mode", gone=True).data["reason"] == "present"
    assert _expect_fails(text="Night mode", gone=True).data["reason"] == "present"   # row + switch
    with pytest.raises(UserError) as e:                      # one of several: never a guess
        act.cmd_expect(expect_args(role="switch", checked=False))
    assert e.value.kind == "ambiguous"


def test_expect_polls_until_the_screen_gets_there(home, monkeypatch):
    """--timeout: the row goes away once the device settles (the next real screen)."""
    s = session(monkeypatch, real("real-settings-display"))
    nxt = real("real-settings-main")

    def idle(quiet_ms=150, timeout_ms=2000):
        s._client.current = nxt
        return {"idle": True, "ms": 1, "events": []}
    s._client.wait_idle = idle
    out = act.cmd_expect(expect_args(text="Night mode", gone=True, timeout=2.0))
    assert out["passed"]


def test_expect_in_run_is_typed_and_not_stamped(home, monkeypatch):
    session(monkeypatch, real("real-settings-display"))
    out = _run(["--keep-going", "--step", "expect --role switch --text 'Night mode' --unchecked --timeout 0",
                "--step", "expect --text 'No such row' --timeout 0"])
    ok, bad = out["results"]
    assert ok["ok"] and ok["result"]["text"].startswith("ok: ")
    assert bad["error"]["kind"] == "assertion-failed" and "dispatched" not in bad["error"]["data"]

# --- crashes (the dropbox; parser tests in test_crashes.py) -------------------
def _dropbox_output():
    from tests.test_crashes import phone_output
    return phone_output()


from droidctl import crashes as crashes_mod  # noqa: E402


def test_cmd_crashes_reads_every_tag_in_one_shell_call(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    calls = []
    s.shell = lambda *cmd, **kw: (calls.append(cmd), _dropbox_output())[1]
    monkeypatch.setattr(act, "get_session", lambda serial, auto_setup=True: s)
    monkeypatch.setattr(act.dev, "resolve_serial", lambda d: "FAKE")
    out = act.cmd_crashes(args(pkg="dev.droidctl.testapp", since=None, kind=None, max=20, full=False))
    assert len(calls) == 1 and all(t in calls[0][0] for t in crashes_mod.TAGS)
    assert out["crashes"][0]["pid"] == 28070 and "deliberate crash" in out["text"]
    act.cmd_crashes(args(pkg=None, since=None, kind=["anr"], max=20, full=False))
    assert "data_app_anr" in calls[-1][0] and "data_app_crash" not in calls[-1][0]


def test_cmd_crashes_on_an_iphone_is_unsupported_not_empty(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    monkeypatch.setattr(act.dev, "is_ios", lambda serial: True)
    monkeypatch.setattr(act, "get_session", lambda serial, auto_setup=True: s)
    monkeypatch.setattr(act.dev, "resolve_serial", lambda d: "FAKE")
    with pytest.raises(UserError) as e:
        act.cmd_crashes(args(pkg=None, since=None, kind=None, max=20, full=False))
    assert e.value.kind == "unsupported"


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


# --- hints that name the next command ----------------------------------------
RESOLVE = "cmd package resolve-activity"
APP_PKG = "dev.droidctl.testapp"


def _launcher_shell(pkg):
    return lambda cmd: (f"priority=0 preferredOrder=0\n{pkg}/.Home\n" if " ".join(cmd).startswith(RESOLVE) else "")


def _landing(monkeypatch, launcher_pkg, post="real-launcher-home"):
    """Tap '+' in the test app; the app is gone and `post` (another package) is on screen."""
    s = session(monkeypatch, tree("cart_inc-a"), shell=_launcher_shell(launcher_pkg))
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": _fx(post)}]
    return s


def _fx(name):
    t = json.loads((FIX.parent / "trees" / f"{name}.json").read_text())
    return t.get("tree", t)


def test_landing_on_home_suggests_crashes(home, monkeypatch):
    _landing(monkeypatch, "com.sec.android.app.launcher")
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert out["new_screen"] and f"droidctl crashes --pkg {APP_PKG}" in out["warning"]
    assert "droidctl guide debug" in out["warning"]


def test_new_app_that_is_not_home_gets_no_crash_hint(home, monkeypatch):
    _landing(monkeypatch, "com.some.other.launcher")
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert out["new_screen"] and "crashes" not in (out.get("warning") or "")


def test_unresolvable_home_gets_no_crash_hint(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"), shell=lambda cmd: "No activity found")
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": _fx("real-launcher-home")}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert out["new_screen"] and "crashes" not in (out.get("warning") or "")
    assert s.home_pkg is None


def test_home_pkg_is_resolved_once(home, monkeypatch):
    s = _landing(monkeypatch, "com.sec.android.app.launcher")
    act.cmd_tap(args(target=str(plus_ref())))
    s._client.current = tree("cart_inc-a")
    s.save(S.build(tree("cart_inc-a")))
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": _fx("real-launcher-home")}]
    act.cmd_tap(args(target=str(plus_ref())))
    assert sum(1 for c in s.shell_calls if " ".join(c).startswith(RESOLVE)) == 1


def test_no_device_call_when_the_screen_does_not_change_package(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"), shell=_launcher_shell("x"))
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": tree("cart_inc-b")}]
    act.cmd_tap(args(target=str(plus_ref())))
    assert not any(" ".join(c).startswith(RESOLVE) for c in s.shell_calls)


def test_launch_timeout_hint_names_crashes(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"), shell=lambda cmd: "package:" if cmd[0] == "pm" else "")
    s._client.call = lambda m, params=None, timeout=10.0, **kw: (_ for _ in ()).throw(
        UserError("no window", "timeout")) if m == "wait_for" else {}
    la = argparse.Namespace(device="FAKE", json=True, pkg="com.example.app", stop=False, clear=False,
                            activity="com.example.app/.Main", timeout=0.1, settle=None, no_auto_setup=True)
    with pytest.raises(UserError) as e:
        act.cmd_launch(la)
    assert e.value.kind == "timeout"
    assert "droidctl crashes --pkg com.example.app --since 5m" in e.value.hint


def test_handled_without_change_points_at_logs(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": tree("cart_inc-a")}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert f"droidctl logs --pkg {APP_PKG}" in out["text"] and "do not tap again" in out["text"]


def _navigation_session(monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"), shell=_launcher_shell("com.sec.android.app.launcher"))
    home_tree = _fx("real-launcher-home")
    s._client.current = home_tree
    s._client.call = lambda m, params=None, timeout=10.0, **kw: (
        {"performed": True, "tree": home_tree} if m == "global_action" else {})
    return s


def test_home_command_landing_on_home_gets_no_crash_hint(home, monkeypatch):
    s = _navigation_session(monkeypatch)
    out = act.cmd_home(args())
    assert out["new_screen"] and "crashes" not in (out.get("warning") or "")
    assert not any(" ".join(c).startswith(RESOLVE) for c in s.shell_calls)


def test_back_out_of_the_app_gets_no_crash_hint(home, monkeypatch):
    _navigation_session(monkeypatch)
    out = act.cmd_back(args())
    assert out["new_screen"] and "crashes" not in (out.get("warning") or "")


def test_press_home_key_gets_no_crash_hint(home, monkeypatch):
    s = _navigation_session(monkeypatch)
    out = act.cmd_press(args(key="KEYCODE_HOME"))
    assert out["new_screen"] and "crashes" not in (out.get("warning") or "")
    assert out["code"] == "KEYCODE_HOME"


def test_not_performed_into_another_package_does_not_tap_by_position(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    s._client.act_replies = [{"performed": False, "tree": _fx("real-launcher-home")}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert "the screen is now com.sec.android.app.launcher" in out["warning"]
    assert s._client.count("gesture") == 0


def test_landing_on_the_crash_dialog_suggests_crashes(home, monkeypatch):
    """Real capture (SM-N950F): the test app's Crash button leaves com.android.systemui
    (the "has stopped" dialog) on screen, not the launcher; home is not even resolved."""
    s = session(monkeypatch, tree("cart_inc-a"), shell=_launcher_shell("com.sec.android.app.launcher"))
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": _fx("real-testapp-crash-dialog")}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert out["screen"]["pkg"] == "android" and out["screen"]["dialog"]
    assert f"droidctl crashes --pkg {APP_PKG}" in out["warning"]
    assert '"Close app"' in out["text"]           # the dialog's buttons are on the result's screen
    assert not any(" ".join(c).startswith(RESOLVE) for c in s.shell_calls)


def test_android_package_without_the_crash_dialog_gets_no_hint(home, monkeypatch):
    """A share sheet / "Open with" is drawn by package `android` too, but has no android:id/aerr_*
    views. A real tree (Settings) with that package treated as a crash surface: no hint."""
    s = session(monkeypatch, tree("cart_inc-a"), shell=_launcher_shell("com.sec.android.app.launcher"))
    settings = _fx("real-settings-main")
    assert "aerr_" not in json.dumps(settings)
    monkeypatch.setattr(act, "CRASH_SURFACES", frozenset({"com.android.settings"}))
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": settings}]
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert out["screen"]["pkg"] == "com.android.settings"
    assert "crashes" not in (out.get("warning") or "")


def _crash_tap_session(monkeypatch, pre_tree, reads):
    """Tap on `pre_tree` whose reply is the real first frame after the Crash tap (SM-N950F: the app's
    window rootless under its title 's:crash', no dialog yet); later reads return `reads` in turn."""
    s = session(monkeypatch, pre_tree, shell=_launcher_shell("com.sec.android.app.launcher"))
    early = _fx("real-testapp-crash-early")
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": early}]
    later = list(reads)
    calls = []

    def read(*x, **kw):
        calls.append(1)
        if later:
            nxt = later.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            s._client.current = nxt
        return s._client.current
    s.tree = read
    monkeypatch.setattr(act, "CRASH_DIALOG_WAIT_S", 1.0)
    return s, calls


def _crash_button(pre_tree):
    return next(e.ref for e in S.build(pre_tree).elements if e.label_full == "Crash" and e.role != "heading")


def test_crash_dialog_that_is_drawn_late_still_gets_the_hint(home, monkeypatch):
    """Live (SM-N950F, 2026-12-15): the first read after the Crash tap has the app's window rootless
    under the crashed screen's title and no dialog; the dialog (android, aerr_*) comes later."""
    pre = _fx("testapp-crash")
    dialog = _fx("real-testapp-crash-dialog")
    s, calls = _crash_tap_session(monkeypatch, pre, [_fx("real-testapp-crash-early"), dialog])
    out = act.cmd_tap(args(target=str(_crash_button(pre))))
    assert f"droidctl crashes --pkg {APP_PKG}" in out["warning"]
    assert len(calls) >= 2                        # the dialog was found by reading again
    # the result is the dialog, not the empty frame before it, and the next action resolves on it
    assert out["screen"]["pkg"] == "android" and '"Close app"' in out["text"]
    assert s.state["pkg"] == "android"


def test_first_crash_without_a_dialog_gets_the_hint(home, monkeypatch):
    """Live (SM-N950F, 2026-12-15): Android 9 shows "keeps stopping" only for a repeat crash within
    60 s. A first crash leaves the rootless window, then the launcher (~1 s after the tap), no dialog."""
    pre = _fx("testapp-crash")
    s, calls = _crash_tap_session(monkeypatch, pre, [_fx("real-testapp-crash-first-home")])
    out = act.cmd_tap(args(target=str(_crash_button(pre))))
    assert f"droidctl crashes --pkg {APP_PKG}" in out["warning"]
    assert out["screen"]["pkg"] == "com.sec.android.app.launcher" and out["refs"] > 0


def test_dying_window_that_goes_elsewhere_gets_no_hint(home, monkeypatch):
    """The rootless window went away and an ordinary app (not home, no dialog) is up: no hint, and
    the wait stops at once."""
    pre = _fx("testapp-crash")
    s, calls = _crash_tap_session(monkeypatch, pre, [_fx("real-settings-main"), _fx("real-testapp-crash-dialog")])
    out = act.cmd_tap(args(target=str(_crash_button(pre))))
    assert "crashes" not in (out.get("warning") or "")
    assert len(calls) == 1


def test_not_performed_crash_names_the_screen_that_followed(home, monkeypatch):
    """Live: a crash makes ACTION_CLICK report performed:false; the warning named the empty frame
    between (com.android.systemui), not the screen the result shows."""
    pre = _fx("testapp-crash")
    s, calls = _crash_tap_session(monkeypatch, pre, [_fx("real-testapp-crash-first-home")])
    s._client.act_replies[0]["performed"] = False
    out = act.cmd_tap(args(target=str(_crash_button(pre))))
    assert "the screen is now com.sec.android.app.launcher" in out["warning"]
    assert "systemui" not in out["warning"]
    assert f"droidctl crashes --pkg {APP_PKG}" in out["warning"]
    assert s._client.count("gesture") == 0


def test_close_app_on_the_crash_dialog_is_not_a_crash(home, monkeypatch):
    """Live: "Close app" on the dialog lands on the launcher; that dismissed a system dialog."""
    dialog = _fx("real-testapp-crash-dialog")
    s = session(monkeypatch, dialog, shell=_launcher_shell("com.sec.android.app.launcher"))
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": _fx("real-launcher-home")}]
    close = next(e.ref for e in S.build(dialog).elements if e.label_full == "Close app")
    out = act.cmd_tap(args(target=str(close)))
    assert out["screen"]["pkg"] == "com.sec.android.app.launcher"
    assert "crashes" not in (out.get("warning") or "")


def test_rootless_window_of_another_app_costs_no_wait(home, monkeypatch):
    """Entering an app whose tree can't be read leaves a rootless application window too, but under
    that app's title, not the screen the tap ran on: no 2 s of re-reads, no hint."""
    pre = tree("cart_inc-a")
    s, calls = _crash_tap_session(monkeypatch, pre, [])
    out = act.cmd_tap(args(target=str(plus_ref())))
    assert "crashes" not in (out.get("warning") or "")
    assert calls == []


def test_a_failed_read_while_waiting_for_the_dialog_only_drops_the_hint(home, monkeypatch):
    pre = _fx("testapp-crash")
    s, calls = _crash_tap_session(monkeypatch, pre, [_fx("real-testapp-crash-early"),
                                                     UserError("gone", "connection")])
    out = act.cmd_tap(args(target=str(_crash_button(pre))))
    assert out["ok"] and "crashes" not in (out.get("warning") or "")


def test_crash_check_reads_the_tree_the_catch_up_read(home, monkeypatch):
    """The settled reply still showed the old screen and the events said it moved on: the catch-up
    read is the screen the result reports, so the crash check reads that tree, not the reply's."""
    pre = _fx("testapp-crash")
    s = session(monkeypatch, pre, shell=_launcher_shell("com.sec.android.app.launcher"))
    s._client.act_replies = [{"performed": True, "clicked_event": True, "tree": pre,
                              "events": [{"type": "window_state", "class": "dev.droidctl.testapp.OtherActivity"}]}]
    dialog = _fx("real-testapp-crash-dialog")
    s.tree = lambda *x, **kw: dialog
    out = act.cmd_tap(args(target=str(_crash_button(pre))))
    assert out["screen"]["pkg"] == "android"
    assert f"droidctl crashes --pkg {APP_PKG}" in out["warning"]


def test_crash_dialog_detection_reads_the_raw_windows():
    assert act._has_crash_dialog(_fx("real-testapp-crash-dialog"))
    assert not act._has_crash_dialog(_fx("real-settings-main"))


def test_scroll_pre_carries_the_package(home, monkeypatch):
    """The crash hint needs the package the agent was in before the action."""
    s = session(monkeypatch, tree("cart_inc-a"))
    seen = []
    orig = act.finish
    monkeypatch.setattr(act, "finish", lambda sess, a, m, r, pre, *x, **k: (seen.append(pre), orig(sess, a, m, r, pre, *x, **k))[1])
    try:
        act.cmd_scroll(args(ref=None, target=None, direction="down"))
    except Exception:
        pass
    assert all(p.get("pkg") for p in seen)


def test_notifications_command_gets_no_crash_hint(home, monkeypatch):
    s = session(monkeypatch, tree("cart_inc-a"))
    dialog = _fx("real-testapp-crash-dialog")
    s._client.current = dialog
    s._client.call = lambda m, params=None, timeout=10.0, **kw: (
        {"performed": True, "tree": dialog} if m == "global_action" else {})
    out = act.cmd_notifications(args())
    assert out["new_screen"] and "crashes" not in (out.get("warning") or "")
