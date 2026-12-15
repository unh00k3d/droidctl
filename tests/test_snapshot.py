"""The snapshot against REAL captured trees (tests/fixtures/trees, from the SM-N950F).

Every expectation here was checked against the raw tree by hand. Golden files
(tests/fixtures/snap) pin the exact text; these tests say *why* it looks that way.
Regenerate the goldens with: .venv/bin/python scripts/make_goldens.py
"""
import copy
import json
import pathlib

import pytest

from droidctl import cli, snapshot as S
from droidctl import spatial as sp

ROOT = pathlib.Path(__file__).resolve().parent
TREES = ROOT / "fixtures" / "trees"
SNAPS = ROOT / "fixtures" / "snap"
REAL = sorted(TREES.glob("real-*.json"))
TESTAPP = sorted(TREES.glob("testapp-*.json"))


def load(name):
    return json.loads((TREES / f"{name}.json").read_text())


def build(name, **kw):
    d = load(name)
    return S.build(d["tree"], activity=d["meta"].get("activity"), **kw)


def text(name, **opts):
    return S.render(build(name), S.Opts(**opts))


def el(snap, label):
    return next(e for e in snap.elements if e.label_full == label)


# --- properties of every real screen --------------------------------------
@pytest.mark.parametrize("path", REAL + TESTAPP, ids=lambda p: p.stem)
def test_every_real_screen_is_small_and_sane(path):
    d = json.loads(path.read_text())
    snap = S.build(d["tree"], activity=d["meta"].get("activity"))
    out = S.render(snap, S.Opts())
    assert S.est_tokens(out) < 2000, "PLAN: under 2k tokens per screen (estimate)"
    raw = S.est_tokens(json.dumps(d["tree"]))
    if raw > 1000:                     # the ratio means little on a five-node tree
        assert S.est_tokens(out) < raw / 10
    w, h = snap.screen[2], snap.screen[3]
    assert [e.ref for e in snap.elements] == list(range(1, len(snap.elements) + 1))
    for e in snap.elements:
        r = e.rect
        # inverted (clipped-away) and zero-area bounds never become elements
        assert r is not None and r[0] < r[2] and r[1] < r[3], e.label_full
        assert 0 <= r[0] and r[2] <= w and 0 <= r[1] and r[3] <= h
        assert sp.contains(r, e.tap) or r[2] - r[0] <= 1
    assert "Recents" not in out and "Battery charging" not in out, "system bars are dropped by default"


@pytest.mark.parametrize("path", REAL, ids=lambda p: p.stem)
def test_refs_do_not_depend_on_the_layout(path):
    d = json.loads(path.read_text())
    snap = S.build(d["tree"], activity=d["meta"].get("activity"))
    spatial = S.render(snap, S.Opts())
    flat = S.render(snap, S.Opts(layout="flat"))
    for e in snap.elements:
        assert f"[{e.ref}] {e.role}" in spatial
        assert f"[{e.ref}] {e.role}" in flat


@pytest.mark.parametrize("path", REAL, ids=lambda p: p.stem)
def test_signature_is_deterministic(path):
    d = json.loads(path.read_text())
    a = S.build(copy.deepcopy(d["tree"]), activity=d["meta"].get("activity"))
    b = S.build(copy.deepcopy(d["tree"]), activity=d["meta"].get("activity"))
    assert a.sig == b.sig and len(a.sig) == 4
    assert S.flat_lines(a) == S.flat_lines(b)


# --- Settings -------------------------------------------------------------
def test_settings_rows_merge_title_and_summary():
    out = text("real-settings-main")
    assert '[5] row "Connections · Wi-Fi, Bluetooth, Data usage, Flight mode"' in out
    assert "list 8/25 more↓" in out
    # rows scrolled below the navigation bar are invisible (inverted bounds)
    assert "Biometrics and security" not in out
    assert "keyboard=hidden" in out and "dialog=no" in out


def test_system_windows_come_back_with_system():
    snap = build("real-settings-main", system=True)
    labels = {e.label_full for e in snap.elements}
    assert {"Back", "Home", "Recents"} <= labels
    assert all(e.region == "system" for e in snap.elements if e.label_full in ("Back", "Home"))


def test_settings_top_bar_is_above_the_list():
    snap = build("real-settings-main")
    assert el(snap, "Search").region == "top bar"
    assert el(snap, "Settings").region == "top bar"
    assert el(snap, "Display · Brightness, Blue light filter, Home screen").region == "content"


def test_switch_rows_keep_both_controls_and_their_state():
    snap = build("real-settings-display")
    row = el(snap, "Adaptive brightness · On")
    sw = next(e for e in snap.elements if e.role == "switch" and e.label_full == "Adaptive brightness")
    assert row.role == "row" and "on" in sw.ann
    night = next(e for e in snap.elements if e.role == "switch" and e.label_full == "Night mode")
    assert "off" in night.ann
    spatial = S.render(snap, S.Opts())
    assert '[6] row "Adaptive brightness · On"   [7] switch on' in spatial   # label shown once per line
    assert '[7] switch  "Adaptive brightness"  on' in S.render(snap, S.Opts(layout="flat"))


def test_a_seekbar_is_a_control_not_a_scroll_container():
    snap = build("real-settings-display")
    sb = next(e for e in snap.elements if e.role == "seekbar")
    assert "range=4509/10000" in sb.ann
    assert sb.context == ("in", "Brightness")
    assert not any(e.role == "scroll" for e in snap.elements)


def test_single_choice_rows_adopt_their_checked_text_view():
    out = text("real-settings-screen-timeout")
    assert "[3] list 6/6" in out
    assert '[9] option "10 minutes" checked' in out
    assert out.count("checked") == 1
    assert "scroll" not in out, "a ScrollView whose content fits is plain layout"


def test_long_lists_count_and_partial_rows():
    snap = build("real-settings-apps-list")
    out = S.render(snap, S.Opts())
    assert "list 9/83 more↓" in out
    assert '[5] dropdown "All"' in out, "a Spinner is a dropdown, not a scroll container"
    assert '"Bixby Voice"' in out                         # partly visible
    assert "40.82 MB" not in out                          # its summary is below the fold
    assert '[13] row "Bixby Home · 11.69 MB"   [14] button "More settings"' in out


def test_keyboard_is_shown_occludes_and_is_not_listed():
    snap = build("real-settings-search-keyboard")
    out = S.render(snap, S.Opts())
    assert "keyboard=shown" in out
    assert "-- keyboard (y 1217-2094, covers 40%)" in out
    assert "Emojis" not in out and "Show predictive text" not in out
    assert '[2] input #search_src_text hint="Search" empty focused' in out
    for e in snap.elements:
        assert not sp.inter(e.rect, snap.keyboard), f"[{e.ref}] is under the keyboard"


def test_nested_icon_buttons_get_context_from_their_row():
    snap = build("real-settings-search-keyboard")
    rm = [e for e in snap.elements if e.res_id and e.res_id.endswith("remove_icon")]
    assert [e.context for e in rm] == [("in", "View security certificates"),
                                       ("in", "Install network certificates")]
    assert '[7] button (unlabeled, in "View security certificates") #remove_icon' in S.render(snap, S.Opts())


# --- Compose apps ---------------------------------------------------------
def test_sahibinden_compose_labels_and_regions():
    snap = build("real-sahibinden-home")
    out = S.render(snap, S.Opts())
    # desc-on-child: the clickable View's label lives on a child View
    assert '[3] button "action_0"' in out
    # unlabeled: guessed from the Compose test tag, plus the nearest text
    assert '[1] button drawer? (unlabeled, left of "sahibinden.com") #buttonDrawer' in out
    assert el(snap, "sahibinden.com").region == "top bar"
    fab = next(e for e in snap.elements if e.res_id == "floatButton")
    assert fab.region == "fab"
    # Compose nests a clickable inside the text field with the same bounds: one control
    inputs = [e for e in snap.elements if e.role == "input"]
    assert len(inputs) == 1 and inputs[0].label_full == "Kelime veya ilan numarası ile ara"
    assert "Emlak · Konut, İş Yeri, Arsa" in out                   # Unicode kept
    assert "Bebek & Çocuk" not in out                             # invisible summary
    assert "! overlap" in out                                     # the FAB sits on a row


def test_gdocs_tabs_bars_and_fab():
    snap = build("real-gdocs-home")
    out = S.render(snap, S.Opts())
    assert '[4] tab "Suggested" selected   [5] tab "Activity"' in out
    assert "-- bottom bar\n[12] tab \"Home\" selected" in out
    assert el(snap, "Toggle menu").region == "fab" and "off" in el(snap, "Toggle menu").ann
    assert "actions=[Expand, Collapse, Toggle]" in out
    assert "pager more→" in out
    # the CoordinatorLayout claims to scroll but spans the window: not a container
    assert not any(e.role in ("list", "scroll") for e in snap.elements)
    assert "user@example.com" in out                               # scrubbed at capture


def test_launcher_offscreen_icons_and_custom_actions():
    snap = build("real-launcher-home")
    out = S.render(snap, S.Opts())
    assert "My EE" not in out and "BT Sport" not in out           # next home page: inverted bounds
    assert '[8] button "Messages" actions=[Move item]   [9] button "Play Store" actions=[Move item]' in out
    assert el(snap, "Search").role == "widget" and "long-press" in el(snap, "Search").ann
    # the weather widget folds its same-size clickable child: no long-press-only claim
    assert "long-press" not in el(snap, "Weather · Tap for weather info").ann


def test_launcher_popup_is_in_the_launcher_window():
    # Samsung draws the icon popup inside the launcher's own window (no separate
    # window, no pane title), so it cannot be told apart as a "popup" region
    snap = build("real-launcher-icon-popup")
    assert not snap.dialog
    assert [e.label_full for e in snap.elements][:4] == [
        "Select items Button", "Remove from Home Button", "Disable Button", "App info"]


def test_camera_seekbar_and_empty_splash():
    assert '"Zoom" range=99/99' in text("real-opencamera-main")
    out = text("real-sahibinden-splash")
    assert "(no elements" in out


# --- options --------------------------------------------------------------
def test_find_in_max_geo_bounds_map():
    snap = build("real-settings-display")
    found = S.render(snap, S.Opts(find="NIGHT"))
    assert found.count("\n") == 2 and "Night mode" in found
    assert "(nothing matches" in S.render(snap, S.Opts(find="zzz"))
    within = S.render(snap, S.Opts(within=3, layout="flat"))
    assert "[3] list" in within and "Navigate up" not in within
    capped = S.render(snap, S.Opts(max=4))
    assert "… 12 more elements" in capped
    assert "@0,3 14x7" in S.render(snap, S.Opts(geo=True))
    assert "[0,63,147,210]" in S.render(snap, S.Opts(bounds=True))
    assert S.render(snap, S.Opts(map=True)).count("\n") > 25


def test_flat_has_no_regions_and_one_element_per_line():
    out = text("real-settings-display", layout="flat")
    assert "-- " not in out
    assert all(line.lstrip().startswith("[") for line in out.splitlines()[1:])


def test_no_rows_and_no_infer():
    snap = build("real-sahibinden-home")
    no_rows = S.render(snap, S.Opts(rows=False))
    assert all(line.count("] ") <= 1 for line in no_rows.splitlines() if line.lstrip().startswith("["))
    assert "drawer?" not in S.render(snap, S.Opts(infer=False))


# --- state, diff, where ---------------------------------------------------
def test_saved_state_carries_what_the_resolver_needs():
    snap = build("real-settings-display")
    st = S.to_state(snap, "SERIAL")
    assert st["sig"] == snap.sig and st["lines"] == S.flat_lines(snap)
    r = st["refs"]["7"]
    assert r["role"] == "switch" and r["handle"] and r["dump"] == snap.dump
    assert r["id"] == "android:id/switch_widget" and r["class"] == "android.widget.Switch"
    assert r["path"][0] is None or isinstance(r["path"][0], str)
    assert r["bounds"] and r["tap"] and r["parent"] == 3
    json.dumps(st)


def test_diff_reports_a_toggled_switch_and_nothing_else():
    d = load("real-settings-display")
    before = S.build(d["tree"], activity=d["meta"]["activity"])
    tree = copy.deepcopy(d["tree"])

    def find(n, handle):
        if n.get("handle") == handle:
            return n
        for c in n.get("children", ()):
            hit = find(c, handle)
            if hit:
                return hit
    for w in tree["windows"]:
        node = find(w.get("root", {}), 36) if w.get("root") else None   # the Night mode switch
        if node:
            node["flags"] = node["flags"] + ["checked"]
    after = S.build(tree, activity=d["meta"]["activity"])
    assert after.sig == before.sig
    changes = S.diff(S.to_state(before), after)
    assert len(changes) == 1 and changes[0].startswith('~ [11] switch  "Night mode"  on')
    assert S.diff(S.to_state(before), before) == []


def test_where_reports_box_region_and_neighbours():
    snap = build("real-settings-display")
    info = S.where(S.to_state(snap), 7)                   # the Adaptive brightness switch
    assert info["region"] == "content" and info["parent"] == 3
    assert info["inside"] == [6, 3]                       # its row, then its list
    assert "left" not in info["neighbours"]               # the row is around it, not beside it
    assert info["neighbours"]["above"]["ref"] == 4        # the Brightness row (its seekbar is inside it)
    assert info["neighbours"]["below"]["ref"] == 9
    left = S.where(S.to_state(snap), 2)["neighbours"]["left"]
    assert left["ref"] == 1 and left["label"] == "Navigate up"
    assert S.where(S.to_state(snap), 999) is None


# --- CLI ------------------------------------------------------------------
def test_cli_snapshot_from_a_fixture(capsys):
    cli.main(["snapshot", "--fixture", str(TREES / "real-settings-main.json"), "--json"])
    p = json.loads(capsys.readouterr().out)
    assert p["ok"] and p["screen"]["pkg"] == "com.android.settings" and p["total"] == 10
    e = p["elements"][4]
    assert e["ref"] == 5 and e["role"] == "row" and e["parent"] == 4 and e["handle"]


def test_cli_live_path_saves_state_diffs_and_where(monkeypatch, tmp_path, capsys):
    """The live path with the device swapped for a captured tree."""
    monkeypatch.setenv("DROIDCTL_HOME", str(tmp_path))
    trees = [load("real-settings-display")["tree"]]

    class FakeClient:
        def call(self, method, params=None, timeout=None):
            if method == "events":                  # the toast header's read: none here
                return {"events": [], "next": 0}
            assert method == "tree"
            return copy.deepcopy(trees[-1])

        def close(self):
            pass
    monkeypatch.setattr(cli.dev, "resolve_serial", lambda s: "SERIAL")
    monkeypatch.setattr(cli.dev, "connect", lambda serial: (FakeClient(), {}))
    cli.main(["snapshot"])
    first = capsys.readouterr().out
    assert "[7] switch on" in first
    assert (tmp_path / "snaps" / "SERIAL.json").exists()
    cli.main(["snapshot"])
    assert "unchanged (16 elements" in capsys.readouterr().out
    cli.main(["snapshot", "--diff"])
    assert capsys.readouterr().out.strip().endswith("unchanged")
    cli.main(["where", "7", "--json"])
    w = json.loads(capsys.readouterr().out)
    assert w["inside"] == [6, 3] and w["neighbours"]["below"]["ref"] == 9
    trees.append(load("real-settings-main")["tree"])
    cli.main(["snapshot", "--diff"])
    assert "(new screen: sig was" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["where", "99", "--json"])
    assert json.loads(capsys.readouterr().out)["error"]["kind"] == "not-found"


# --- goldens --------------------------------------------------------------
GOLDEN = sorted(SNAPS.glob("*.snap.txt"))


def test_every_real_fixture_has_goldens():
    names = {p.name for p in SNAPS.glob("*.txt")}
    for f in REAL + TESTAPP:
        assert f"{f.stem}.snap.txt" in names and f"{f.stem}.flat.txt" in names, \
            "run: .venv/bin/python scripts/make_goldens.py"


@pytest.mark.parametrize("golden", sorted(SNAPS.glob("*.txt")), ids=lambda p: p.name)
def test_golden(golden):
    stem, kind = golden.name.rsplit(".", 2)[0], golden.name.split(".")[-2]
    got = text(stem, layout="flat" if kind == "flat" else "spatial")
    assert got + "\n" == golden.read_text(), "run: .venv/bin/python scripts/make_goldens.py (and review the diff)"


# --- the test app: TESTAPP.md's "droidctl must" column, per scenario --------
# Trees captured by `make fixtures` (scripts/capture_fixtures.py) on the SM-N950F.
def labels(snap):
    return [e.label_full for e in snap.elements]


def test_testapp_splash_is_a_tiny_tree_with_a_progress():
    snap = build("testapp-splash")
    assert [e.role for e in snap.elements] == ["progress"]
    assert any(w.startswith("tiny tree") for w in snap.warnings)
    # a plain screen with a heading and a button is not "tiny"
    assert not any(w.startswith("tiny tree") for w in build("testapp-touch_only").warnings)


def test_testapp_spinner_forever_shows_its_progress():
    snap = build("testapp-spinner_forever")
    assert "progress" in [e.role for e in snap.elements]
    assert "(unlabeled" not in text("testapp-spinner_forever"), "a spinner needs no name"


def test_testapp_canvas_is_an_opaque_view():
    snap = build("testapp-canvas")
    assert not snap.elements
    assert any(w.startswith("opaque view") and "--point" in w for w in snap.warnings)


def test_testapp_slow_a11y_says_the_app_window_has_no_tree():
    """The agent returned the window without a root (and without degraded)."""
    assert any(w.startswith("no tree for app window s:slow_a11y") for w in build("testapp-slow_a11y").warnings)


def test_testapp_skeleton_and_disabled():
    assert labels(build("testapp-skeleton")) == ["Results", "Loading"]
    assert el(build("testapp-disabled_then_enabled"), "Submit").ann == ["disabled"]


def test_testapp_hidden_alpha_zero_and_zero_size_are_not_listed():
    assert labels(build("testapp-hidden_a11y")) == ["Hidden from a11y", "Visible"]   # noHideDescendants
    assert labels(build("testapp-alpha_zero")) == ["Alpha", "Visible"]           # Ghost: alpha 0
    assert labels(build("testapp-zero_size")) == ["Zero size", "Normal"]         # 0x0 and 1 px


def test_testapp_password_is_flagged_and_its_value_never_shown():
    e = next(e for e in build("testapp-password").elements if e.res_id and e.res_id.endswith("/password"))
    assert "password" in e.ann and e.role == "input" and e.label_full == ""


def test_testapp_overlay_covers_the_buy_button():
    snap = build("testapp-overlay_blocker")
    assert "covered" in el(snap, "Buy").ann


def test_testapp_partial_drops_the_5_percent_button():
    """Android pre-clips bounds to the viewport: 'Five' arrives as a 13 px strip
    flush with the scroller's edge, 'Thirty' as 79 px; the offscreen one is gone."""
    assert labels(build("testapp-partial")) == ["Partial visibility", "", "Full", "Thirty"]


def test_testapp_under_keyboard_lists_submit_as_covered():
    snap = build("testapp-under_keyboard")
    assert snap.keyboard is not None
    sub = el(snap, "Submit")
    assert "covered" in sub.ann and sub.node.kb
    assert sp.inter(sub.rect, snap.keyboard) == sub.rect


def test_testapp_system_bars_rows_are_content_and_taps_avoid_the_bars():
    snap = build("testapp-system_bars")
    rows = [e for e in snap.elements if e.label_full.startswith("Edge row")]
    assert rows and all(e.region == "content" for e in rows), "rows under the status/nav bar are not app bars"
    status, nav = 63, 2094
    for e in rows:
        assert status <= e.tap[1] < nav, (e.label_full, e.tap)
    assert el(snap, "Edge row 1").rect[1] == status              # clipped out of the status bar
    assert el(snap, "Edge row 16").rect[3] == nav                # and out of the navigation bar


def test_testapp_buttons_unlabeled_image_button_is_marked():
    line = next(l for l in text("testapp-buttons").splitlines() if "#mystery" in l)
    assert "(unlabeled" in line


def test_testapp_toggle_switch_label_drops_on_off():
    snap = build("testapp-toggle")
    sw = next(e for e in snap.elements if e.role == "switch")
    assert sw.label_full == "Wi-Fi" and "off" in sw.ann
    assert el(snap, "Remember me").ann == ["unchecked"]


def test_testapp_row_nested_star_stays_its_own_ref():
    snap = build("testapp-row_nested")
    row = el(snap, "Ada Lovelace · Lunch tomorrow?")
    stars = [e for e in snap.elements if e.label_full == "Star"]
    assert row.role == "row" and len(stars) == 5 and all(s.ref != row.ref for s in stars)


def test_testapp_custom_actions_and_swipe_only():
    assert el(build("testapp-custom_actions"), "Message 1").ann == ["actions=[Archive, Delete]"]
    assert "actions=" not in text("testapp-swipe_only_delete")


def test_testapp_slider_range():
    assert el(build("testapp-slider"), "Volume").ann == ["range=3/10"]


def test_testapp_spinner_is_a_dropdown_and_its_popups_are_popups():
    assert next(e for e in build("testapp-spinner_dropdown").elements if e.label_full == "Apple").role == "dropdown"
    for name, want in (("testapp-spinner_dropdown-spinner", ["Apple", "Banana", "Cherry"]),
                       ("testapp-spinner_dropdown-menu", ["Rename", "Duplicate", "Remove"])):
        snap = build(name)
        assert snap.dialog and {e.region for e in snap.elements} == {"popup"}
        assert [l for l in labels(snap) if l] == want, "shifted popup window bounds must not clip rows"


def test_testapp_popup_window_rect_comes_from_its_root():
    """Android 9 reports the PopupMenu window at [-42,461,473,839] but its root at
    [42,545,557,923] (shadow insets); the snapshot trusts the root."""
    snap = build("testapp-spinner_dropdown-menu")
    pop = next(w for w in snap.windows if w.kind == "popup")
    assert pop.rect == (42, 545, 557, 923)


def test_testapp_canvas_tabs_and_virtual_views():
    t = text("testapp-tabs_pager")
    assert '[1] tab "Alpha" selected' in t and "pager 1/3 more→" in t and "Beta content" not in t
    grid = text("testapp-virtual_views")
    assert "grid 5x7" in grid and '"October 14"' in grid


def test_testapp_form_hint_error_empty():
    t = text("testapp-form")
    assert '#name hint="Name" empty' in t
    assert 'error="Invalid email"' in t


def test_testapp_long_list_counts_and_stays_small():
    t = text("testapp-long_list")
    assert "list 14/1000 more↓" in t and S.est_tokens(t) < 2000


def test_testapp_duplicates_pairs_each_delete_with_its_item():
    snap = build("testapp-duplicates")
    d7 = [e for e in snap.elements if e.label_full == "Delete" and "Item 7" in S.context(e.node)]
    assert len(d7) == 1


def test_testapp_nested_scroll_lists_both_scrollables():
    snap = build("testapp-nested_scroll")
    outer = [e for e in snap.elements if e.role == "scroll"]
    carousel = [e for e in snap.elements if e.role == "pager" and e.label_full == "Carousel"]
    assert len(outer) == 1 and len(carousel) == 1
    assert carousel[0].container is outer[0]
    assert all(e.region == "content" for e in snap.elements), "stories are rows, not bars"


def test_testapp_dialogs_are_dialogs():
    for name in ("testapp-dialogs-alert", "testapp-dialogs-fullscreen", "testapp-back_confirm-exit"):
        snap = build(name)
        assert snap.dialog, name
        assert {e.region for e in snap.elements} == {"dialog"}, name
    assert "Exit?" in labels(build("testapp-back_confirm-exit"))
    sheet = build("testapp-dialogs-sheet")
    assert sheet.dialog and {e.region for e in sheet.elements} == {"sheet"}


def test_testapp_snackbar_action_is_tappable():
    snap = build("testapp-snackbar_toast-snackbar")
    assert el(snap, "UNDO").node.clickable and "Message archived" in labels(snap)


def test_testapp_permission_dialog_names_its_package():
    snap = build("testapp-permission-request")
    assert snap.pkg == "com.google.android.packageinstaller"
    assert {"Allow", "Deny"} <= set(labels(snap))


def test_testapp_keyboard_toggle_tracks_the_ime_and_never_lists_its_keys():
    hidden, shown = build("testapp-keyboard_toggle"), build("testapp-keyboard_toggle-kbd")
    assert hidden.keyboard is None and shown.keyboard is not None
    assert labels(hidden) == labels(shown), "IME nodes are never app elements"


def test_testapp_cart_regions_and_rows():
    t = text("testapp-cart")
    assert t.splitlines()[1] == "-- top bar" and "-- bottom bar" in t
    assert '[4] text "Wireless Mouse"   [5] button "−"   [6] text "1"   [7] button "+"' in t


def test_testapp_calendar_and_keypad_are_grids():
    assert "grid 6x7" in text("testapp-calendar")
    k = text("testapp-keypad")
    assert "grid 4x3 of button" in k and '"0"' in k


def test_testapp_photo_grid_labels_unlabeled_tiles_by_position():
    t = text("testapp-photo_grid")
    assert "?(row 2 col 1)" in t and "?(row 4 col 3)" in t
    flat = text("testapp-photo_grid", layout="flat")
    assert '(unlabeled, at "row 3 col 2")' in flat


def test_testapp_unlabeled_icons_infer_from_ids():
    t = text("testapp-unlabeled_icons")
    for guess in ("share?", "delete?", "edit?", "more?"):
        assert guess in t


def test_testapp_label_left_form_uses_the_visual_label():
    t = text("testapp-label_left_form")
    assert 'input (unlabeled, right of "Email") #f_email' in t
    assert "f email?" not in t


def test_testapp_fab_sheet_regions():
    snap = build("testapp-fab_sheet_drawer")
    assert el(snap, "Add").region == "fab"
    assert el(snap, "Filters").region == "sheet" and el(snap, "Favorites only").region == "sheet"


def test_testapp_rtl_reading_order_follows_the_screen():
    first = text("testapp-rtl").splitlines()[2]
    assert first.index("share?") < first.index('"Cart (4)"') < first.index('"Back"')


# --- degraded dumps (agent protocol 3: partial trees, never the previous screen) ---
def test_a_partial_tree_is_the_current_screen_and_says_it_is_partial():
    """huge_tree overruns the 2 s budget: the agent returns what it read of the
    CURRENT window (breadth-first), marked degraded, never an older tree."""
    snap = build("testapp-huge_tree")
    assert snap.title == "s:huge_tree"
    assert snap.degraded == "timeout" and snap.unread == 1
    main = next(w for w in snap.windows if w.kind == "main")
    assert main.id in snap.incomplete
    assert "degraded=timeout" in S.header(snap)
    assert any(w.startswith("degraded tree (timeout, 1 subtree unread)") for w in snap.warnings)
    assert el(snap, "L1.1").role == "text"          # what was read is still listed


def test_a_rootless_app_window_is_degraded_no_root():
    snap = build("testapp-slow_a11y")
    app = next(w for w in snap.windows if w.type == "application")
    assert snap.degraded == "no-root" and app.id in snap.incomplete
    assert any("no tree for app window s:slow_a11y" in w for w in snap.warnings)
    assert any(w.startswith("degraded tree (no-root)") for w in snap.warnings)


def test_complete_trees_have_no_incomplete_windows():
    for name in ("real-settings-main", "testapp-counter"):
        snap = build(name)
        assert snap.degraded is None and not snap.incomplete and snap.unread == 0


def test_the_ten_percent_rule_uses_the_views_unclipped_size():
    """Agent protocol 3 reports a clipped View's full size: TESTAPP `partial`'s
    "Five" is a 13 px strip of a 262 px button (5%): dropped; "Thirty" (30%) stays."""
    d = load("testapp-partial")
    five = next(n for n in _nodes(d["tree"]) if n.get("text") == "Five")
    assert five.get("size") and five["size"][1] > 10 * (five["bounds"][3] - five["bounds"][1]) / 2
    snap = build("testapp-partial")
    labels = [e.label for e in snap.elements]
    assert "Thirty" in labels and "Five" not in labels
    frac = {}
    for root in snap.roots:
        stack = [root]
        while stack:
            n = stack.pop()
            if n.raw.get("text") in ("Five", "Thirty"):
                frac[n.raw["text"]] = n.frac
            stack.extend(n.children)
    assert frac["Five"] < 0.1 < frac["Thirty"] < 0.5      # measured against the full size, not the strip


def test_without_a_size_the_edge_sliver_fallback_still_drops_a_prescrolled_strip():
    """Older captures (agent < 3) have no size: the scroller-edge heuristic decides."""
    d = json.loads((ROOT / "fixtures" / "resolve" / "partial-a.json").read_text())
    assert not any(n.get("size") for n in _nodes(d["tree"]))
    labels = [e.label for e in S.build(d["tree"]).elements]
    assert "Thirty" in labels and "Five" not in labels


def _nodes(tree):
    for w in tree["windows"]:
        stack = [w["root"]] if w.get("root") else []
        while stack:
            n = stack.pop()
            yield n
            stack.extend(n.get("children", ()))


def test_an_open_drawer_is_its_own_region():
    """DrawerLayout hides the main content from a11y when the drawer opens, so the
    drawer is the only (index 0) child; the region must still be `drawer`."""
    s = S.build(load("testapp-fab_sheet_drawer-drawer")["tree"])
    assert {e.region for e in s.elements} == {"drawer"}


def test_a_window_without_bounds_after_a_rebind_is_the_main_screen():
    """Right after the service is re-bound, Android 9 lists no application window;
    the agent falls back to rootInActiveWindow (no bounds, no title). That window is
    the screen, not a dialog, and its elements are listed."""
    s = S.build(load("testapp-buttons-rebound")["tree"])
    assert not s.dialog
    assert [e.label_full for e in s.elements][:2] == ["Buttons", "Save"]


@pytest.mark.parametrize("input_type,secret", [
    (18, True),      # number | number_password (a real app login, no isPassword flag)
    (129, True),     # text | password
    (225, True),     # text | web_password
    (145, False),    # text | visible_password: shown on screen, not a secret
    (2, False), (1, False), (3, False), (None, False),
])
def test_password_input_types_are_secrets(input_type, secret):
    raw = {"class": "android.widget.EditText", "text": "654321", "inputType": input_type}
    assert S.is_password(raw) is secret
    masked = S.mask_secret(raw)
    assert (masked["text"] == "•" * 6) is secret
    assert raw["text"] == "654321"          # the device tree itself is not mutated


def test_a_password_hint_is_not_masked():
    raw = {"text": "Password", "hint": "Password", "inputType": 18, "flags": ["showingHint"]}
    assert S.mask_secret(raw)["text"] == "Password"


def test_a_prompt_in_a_numeric_field_is_a_hint_not_a_secret():
    raw = {"text": "Enter the code received by SMS", "inputType": 18, "flags": ["editable", "focused"]}
    m = S.mask_secret(raw)
    assert m["text"] == raw["text"] and m["hint"] == raw["text"] and "showingHint" in m["flags"]
    assert S.mask_secret(dict(raw, text="654321"))["text"] == "•" * 6


def test_a_saved_ref_remembers_it_is_a_password():
    """`type REF` on the fast path works from the saved record, which must say
    the field is secret (else the readback compares bullets to the clear text)."""
    snap = build("testapp-password")
    recs = [S.ref_record(e, snap) for e in snap.elements if e.role == "input"]
    assert any(r["password"] for r in recs) and not all(r["password"] for r in recs)


def test_bidi_marks_are_dropped_but_zwj_is_kept():
    padded = "Use Device Settings ‎‏‎‎‏ OFF"
    assert S._clean(padded) == "Use Device Settings OFF"
    assert S._clean("Values \u200b\u200bof") == "Values of"
    family = "\U0001F468‍\U0001F469‍\U0001F467"
    assert S._clean(family) == family


def test_a_closing_activity_window_is_recognised_as_leaving():
    """Right after `back` the closing activity window stays in the list, stacked
    over the returning one, unfocused (real capture: Settings > Display > back).
    A locator on such a frame matched the old screen (a real app)."""
    d = load("real-settings-back-transition")
    assert S.leaving_windows(d["tree"]) == {695}
    assert S.build(d["tree"]).leaving == {695}


def test_no_settled_real_screen_is_mistaken_for_a_transition():
    for path in sorted(TREES.glob("*.json")):
        if path.stem == "real-settings-back-transition":
            continue
        tree = json.loads(path.read_text())["tree"]
        assert not S.leaving_windows(tree), path.stem


def test_cli_json_is_timestamped_in_process(capsys):
    cli.main(["snapshot", "--fixture", str(TREES / "real-settings-main.json"), "--json"])
    p = json.loads(capsys.readouterr().out)
    assert p["t_start"].endswith("Z") and p["t_start"] <= p["t_end"] and p["elapsed_ms"] >= 0
    with pytest.raises(SystemExit):
        cli.main(["snapshot", "--fixture", "/nonexistent.json", "--json"])
    e = json.loads(capsys.readouterr().out)
    assert e["ok"] is False and e["error"]["kind"] == "not-found" and e["t_start"].endswith("Z")


def test_a_screen_seen_only_in_part_is_printed_in_full_next_time(monkeypatch, tmp_path, capsys):
    """`snapshot --find X` shows a few lines; the next plain `snapshot` of the same
    screen used to say `unchanged` and hide the rest (RCA 2026-10-07, issue 7)."""
    monkeypatch.setenv("DROIDCTL_HOME", str(tmp_path))
    tree = load("real-settings-display")["tree"]

    class FakeClient:
        def call(self, method, params=None, timeout=None):
            if method == "events":
                return {"events": [], "next": 0}
            return copy.deepcopy(tree)

        def close(self):
            pass
    monkeypatch.setattr(cli.dev, "resolve_serial", lambda s: "SERIAL")
    monkeypatch.setattr(cli.dev, "connect", lambda serial: (FakeClient(), {}))
    cli.main(["snapshot", "--find", "Font"])
    capsys.readouterr()
    cli.main(["snapshot"])
    out = capsys.readouterr().out
    assert "unchanged" not in out and "[7] switch on" in out
    cli.main(["snapshot"])
    assert "unchanged (16 elements" in capsys.readouterr().out     # now it has been seen


def test_shot_takes_its_output_path_positionally():
    a = cli.build_parser().parse_args(["shot", "/tmp/x.png"])
    assert a.out_path == "/tmp/x.png" and a.out is None


def test_system_crash_dialog_holding_the_input_is_the_screen():
    """Real capture (SM-N950F): "keeps stopping" is a small `system` window of package `android`,
    focused. Skipped like other system windows, the screen read as empty and its buttons were
    unreachable; it is a dialog, and the screen is it."""
    snap = S.build(json.loads((TREES / "real-testapp-crash-dialog.json").read_text())["tree"])
    assert snap.pkg == "android" and snap.dialog
    assert {e.label_full for e in snap.elements if e.role == "button"} == {"App info", "Close app"}
