# droidctl — agent-first Android CLI (plan v3: own APK from day one)
_Last updated 2026-10-07. Companion specs: `TESTAPP.md` (edge-case test app), `research/` (prior-art reports). Specs to be written during the build: `android/agent/PROTOCOL.md` (M1), `DAEMON.md` (M6)._

## Decisions at a glance
| topic | decision |
|---|---|
| repo | new sibling repo `~/Documents/droidctl`, MIT, same conventions as chromectl |
| platform (v1) | physical Android phones; emulators should work but aren't the focus; iOS is future work |
| device side | **our own accessibility-service APK** (Kotlin, no deps, no INTERNET permission) from day one; no uiautomator2/Appium |
| host side | Python: a resident **daemon** holds all logic and state, plus a thin CLI client that auto-starts it; optional Go thin client later (gated by measurement) |
| interfaces | CLI + skill (default for shell agents), a real **MCP server** (`droidctl mcp`), raw JSON-RPC (`serve --stdio`, unix socket, `Client`) |
| core behaviour | compact snapshot with refs; refs are re-resolved locators; node actions, not coordinates; every action verified with a diff |
| layout | spatial layer (regions, rows, grids, inferred labels, opt-in geo/map/marks) **provisional until benchmarked** |
| testing | purpose-built edge-case test app with logcat ground truth, golden fixtures, coverage gate, benchmarks |


## Context
Appium is slow and noisy for agents. Full UI dumps (30–100k tokens) make agents worse, and screenshot/coordinate tools like mobile-mcp mis-tap and eat context. `droidctl` is a sibling of chromectl with the same conventions: `--json` everywhere, typed `error.kind`, `run` batching, `cheat`/`skill`, and one AGENTS.md as the whole interface.

Core ideas:
1. **Compact snapshot**: actionable or labelled elements only, with refs, at about 1–2k tokens per screen.
2. **Refs are locators, not coordinates**: re-resolved against the live UI and acted on through **accessibility actions on the node itself**. Every action reports what changed.

**Decision (v3):** build our own small accessibility-service APK from the start, instead of uiautomator2. Research (see `research/`) showed that uiautomator2:
- can't click by node;
- kills its server when Python exits, costing 1–3 s per call;
- has no scroll/editable/window info;
- blocks on waits.

No existing tool clicks by element; all of them end in coordinate taps. Owning the device side is what makes the core ideas possible.

Alternative considered: a scrcpy-style `app_process` jar using UiAutomation. It needs no install or settings change, but it conflicts with Appium/u2, dies on reboot, and has no persistent event stream. Rejected as the *default*, but retained as a designed **fallback backend** (see "Device backends") — it reaches apps that hide from an enabled a11y service, and devices where one can't be enabled, over the same ADB trust boundary.

## Architecture: thin device, smart host
```
clients: droidctl CLI (thin) | droidctl mcp | serve --stdio | Client()/SDK
                     │  ~/.droidctl/d.sock (unix, 0600, NDJSON JSON-RPC)
                     ▼
droidctl daemon (Python, host)                  droidctl-agent.apk (Kotlin, phone)
 run / --json / errors / registry                AccessibilityService
 snapshot: prune, refs, format, diff  <-- raw -- tree: full-fidelity JSON of all windows
 resolve: fingerprint -> handle        tree      handles: id -> AccessibilityNodeInfo (per generation)
 act: verify, settle, fallback policy  -- act -> actions: ACTION_CLICK/SET_TEXT/SCROLL/custom, gestures
 cache + event ring (per device)     <- events-- events: generation counter, clicks, toasts, window changes
      one persistent socket per device == adb forward tcp:N localabstract:droidctl == LocalServerSocket
      (adb/adbutils only for setup and reconnects, never on the hot path)
```
- **The device side is dumb and fast.** It dumps raw data, performs actions on handles and records events.
- **The logic lives in Python on the host**: pruning, formatting, resolving and verify policy. It is testable offline against captured raw trees, and changing it doesn't require reinstalling the APK.

### Transport and security
- **Socket:** `LocalServerSocket("droidctl")` (abstract unix socket), reached with `adb forward tcp:N localabstract:droidctl`, carrying newline-delimited JSON-RPC 2.0 (requests plus server-pushed notifications). The daemon keeps one persistent connection per device. In `--no-daemon` mode each CLI call opens its own connection, and `run` keeps one open for all steps.
- **Auth is by peer UID.** Accept only `getPeerCredentials().uid` ∈ {2000 (shell), 0 (root: adbd after `adb root` or on rooted/custom-ROM devices; anything already running as root on the phone is unrestricted anyway)}. adbd runs as shell on production builds, so only adb-forwarded connections get through and other apps on the phone are rejected. No token needed. **Verify on the user's phone in M1**; fall back to an adb-broadcast token (Artemis scheme) if needed.
- **The APK declares no `INTERNET` permission** (in fact no `<uses-permission>` at all), so it provably can't send data anywhere. Its power comes from being *enabled as an accessibility service* (which `setup` does and `teardown` undoes), not from a manifest permission; `BIND_ACCESSIBILITY_SERVICE` only restricts who may bind to it (the system). The README must say exactly this, not "no permissions".
- **Versioning:** the host bundles the APK and compares `versionCode` from `ping`. If they differ, it auto-upgrades with `install -r` (same committed debug key).

### Service config (`res/xml/accessibility_service.xml`)
- `typeAllMask`, `flagRetrieveInteractiveWindows`, `flagReportViewIds`, `flagIncludeNotImportantViews` (toggleable per dump).
- `canRetrieveWindowContent`, `canPerformGestures`, `canTakeScreenshot` (API 30+).
- `notificationTimeout=50`, `isAccessibilityTool=true` (so `accessibilityDataSensitive` views stay visible on API 34+).
- minSdk 26, targetSdk 35. Kotlin, **no AndroidX or other dependencies**. Target APK size under 100 KB.

## Device API (JSON-RPC methods)
| method | what |
|---|---|
| `ping` | version, sdk, device model, screen size and density, service state, current generation |
| `tree {not_important?, windows?}` | full-fidelity tree of **all** windows (see schema); returns `gen` and handles |
| `act {handle, gen, action, args, settle?}` | `node.refresh()`, check it is still visible and enabled, then `performAction`; returns `{performed, clicked_event}`. With `settle {quiet_ms, timeout_ms}` it also waits for idle and returns the **new tree in the same response** (one round trip for tap-and-see) |
| `gen` | the current content generation counter, a cheap check for cache validity |
| `gesture {type: tap/long/swipe/pinch/path, points, ms}` | `dispatchGesture`; waits for its completion callback |
| `global {name}` | back, home, recents, notifications, quick_settings, power_dialog, lock, screenshot, split |
| `wait_idle {quiet_ms, timeout_ms}` | blocks until no content-change events for `quiet_ms`; returns events seen |
| `wait_for {text\|id\|gone\|activity\|toast\|window, timeout_ms}` | blocks on the device until the condition holds (no host polling) |
| `subscribe {events:[…]}` / `unsubscribe` | push JSON-RPC notifications (toast, window, content, ime, crash, clicked) on this connection |
| `events {since}` | ring buffer: clicked, text-changed, window-state/content-changed, toasts, announcements, IME show/hide |
| `screenshot {scale, quality, crop?}` | API 30+ `takeScreenshot`, downscaled JPEG made on the device; error `secure-window` on FLAG_SECURE; host falls back to `screencap` |
| `current` | foreground package/activity (from window-state events) and whether the keyboard is shown |

**Raw node schema.** For each node:
- `handle`, `window {id, type, layer, title}`, `class`, `pkg`, `id` (viewIdResourceName), `uid` (API 33 `getUniqueId`);
- `text`, `desc`, `hint`, `error`, `state` (stateDescription 30+), `tooltip`, `pane`;
- `bounds` (screen), `visible`, `drawingOrder`;
- `flags`: clickable, longClickable, checkable, checked, focusable, focused, selected, enabled, editable, password, scrollable, heading, showingHint;
- `actions` (standard ids + **custom action labels**);
- `collection {rows, cols}` / `item {row, col}`, `range {min, max, cur}`, `inputType`;
- `children`.

This fills every gap the research found in uiautomator2's XML: scroll hints come from the SCROLL_FORWARD/BACKWARD actions, list size from `collection`, plus editable and window types.

**Handles:** each `tree` call bumps a dump id and maps handle → `AccessibilityNodeInfo` for the latest dump only. `act` with an old dump id fails with `stale` instead of acting on the wrong node.

**Robustness:**
- Each tree read has a 2 s budget. If exceeded, it returns the last good tree with `degraded:true` (Portal idea).
- A null root is retried once.
- Every call on the device is wrapped so the service never crashes.
- **Found 2026-09-28 (dropbox, agents 0.2.0–0.4.1, 5 crashes over two days):** event compaction mutated an event's JSON while a subscriber thread serialized it (`ConcurrentModificationException`), which killed the whole process ("droidctl agent keeps stopping" over the user's app) and, on a connection thread, dropped that connection (the unexplained `connection` miss in the first tap-accuracy run). Fixed in 0.4.2: published events are immutable (compaction replaces the entry with a copy), subscriber threads catch everything, and an uncaught exception on any `droidctl-*` thread only ends that thread. Not reproducible by stress (`bench/event_stress.py`: 6 subscribers + `events` reads while flinging a list; the window is microseconds), so the fix rests on the recorded stack; the stress run stays as a regression check.
- **A service Android stopped restarting** (after repeated crashes it stays listed in `enabled_accessibility_services` with no process) is rebound by `setup` (write the list without ours, then with ours appended; every other entry keeps its exact text and order), and commands run that automatically (`not-bound`). Verified on the SM-N950F after the crash above.

## Device backends (pluggable) — both built (B: 2026-09-28, agent 0.4.0)
The host (snapshot, resolve, act, daemon) is already pure and speaks only to a device that implements the JSON-RPC methods above (`PROTOCOL.md`). That contract is the seam: anything that answers `ping`/`tree`/`act`/`gesture`/`global`/`events`/`wait_*`/`current`/`screenshot` is a **backend**, and the host doesn't care which. v1 ships one backend; a second is designed here and gated on demand.

**Backend A — a11y service (v1, default).** Our APK's `AccessibilityService` over the abstract socket. Persistent, pushes events, no ADB session held open, survives reboot (rebinds). Its power comes from being *enabled*, which is exactly the signal some apps defend against (below).

**Backend B — UiAutomation over ADB (fallback, built 2026-09-28).** A tiny droidctl dex/jar launched with `app_process` as shell (uid 2000), holding a `UiAutomation` (scrcpy/uiautomator-style). **It implements the same `PROTOCOL.md` wire contract**, so snapshot/resolve/act/the daemon are unchanged — the only new host code is backend selection in `device.py` and a launcher (push dex, `CLASSPATH=… app_process /system/bin <Main>`, forward its socket). No APK install, **no accessibility service enabled, no setting changed.**

**Why B is a legitimate second mechanism, not evasion.** `UiAutomation` is obtainable only as the shell uid via ADB; a normal installed app cannot get one that inspects other apps. So Backend B requires USB debugging + an authorized host key + physical access — the same trust boundary droidctl already lives behind, and **not a malware-reusable path** (a remote trojan has no ADB). This is the opposite of the a11y vector, which malware *can* abuse. Backends must never *hide* an enabled service, hook a detection check, or spoof the environment — that would be defeating an anti-fraud control, and is out of scope for droidctl.

**Capability parity (both read the same `AccessibilityNodeInfo`):** tree of all windows, node actions (click/set_text/scroll/custom), collection/range/uid — all equal. **Differences that matter:**
| aspect | A: a11y service | B: UiAutomation/app_process |
|---|---|---|
| install / setup | install APK, enable service (writes a setting) | push dex, run `app_process`; nothing enabled |
| persistence | permanent; rebinds after reboot | dies on reboot / when the detached process is killed |
| event stream | native push (subscribe) | `setOnAccessibilityEventListener` only while the process lives; the daemon's dirty-flag cache falls back to polling or a detached long-lived process |
| conflicts | Appium/u2 suppress it (`suppressed`) | **it** conflicts with Appium/u2 (one UiAutomation at a time) |
| gestures | `dispatchGesture` | `injectInputEvent` |
| screenshot | `takeScreenshot` (30+); FLAG_SECURE → `secure-window` | privileged capture (verify FLAG_SECURE behaviour on-device; do **not** assume it bypasses it) |
| mutually exclusive? | — | **on a hardened app the a11y service must be OFF for B to see the UI** — the two backends don't run together there |

**Measured 2026-09-27 (SM-N950F, a hardened production app, welcome screen):** with our a11y service **enabled**, both droidctl and a plain `uiautomator dump` saw an empty app window (7 container nodes, `null root` on the login screen). With the service **disabled**, `uiautomator dump` saw the full tree (38 nodes: "Login", "Exchange Rates", …), reproduced twice. So the app hides its UI from *all* accessibility clients when an unknown service is enabled; it does not defend against the ADB/UiAutomation harness (out of its threat model). Its QA build has no such check. Implication: Backend B would drive such apps only with Backend A off, and **automating a production banking app should still be cleared with its owner** — the QA build is the sanctioned target.

**The hard parts (must be understood before building).** Backend B is easy to get *working* and hard to make *good*; these four are where the effort goes, and none of them exists for Backend A:

1. **Lifecycle / keep-warm vs. politeness.** The APK service is persistent and system-managed; the `app_process` process is neither. It **dies on reboot and if killed**, so the daemon must detect a dead Backend B (a failed `ping`) and relaunch it (re-run `app_process`; the dex is already in `/data/local/tmp`). And while its `UiAutomation` is connected it **suppresses other a11y services** (TalkBack, our own Backend A). So: keep it warm between calls (fast, but it monopolises UiAutomation and blocks Backend A) vs. tear it down each call (polite, but pays ~200–400 ms startup and loses events). Likely answer: daemon keeps one warm per device with an idle timeout, relaunch on ping failure. `UiAutomation.connect(FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES)` (API 29+, **absent on the API 28 dev phone**) can soften the suppression — verify per device.
2. **Events without the framework's free push.** Backend A is handed events for its whole life; Backend B gets them via `setOnAccessibilityEventListener` **only while the process lives**. So the daemon's dirty-flag tree cache works only if B is kept warm; if B is torn down, the cache must fall back to the cheap `gen` poll. Same cache design, weaker guarantee.
3. **Reboot / session fragility.** No auto-revive: after a reboot or an OEM kill there is no service to rebind — the daemon re-pushes/re-launches. State (forward port, dump ids) must survive that; dump ids already start at a random per-process value so a pre-restart ref can't alias a new dump.
4. **Coexistence.** B and Appium/uiautomator2 cannot both hold UiAutomation; B and our own Backend A cannot both be active on a hardened app (A must be *off*). `doctor` must make the active backend and these conflicts obvious, and `setup`/a `--backend` flag must let the user choose one deliberately, never silently switch.

**As built (2026-09-28, agent 0.4.0/0.4.1; verified on the SM-N950F, API 28 only).**
- **Shape:** not a separate dex. The agent code sits behind a small `Host` interface (`Host.kt`: windows, root, service info, global actions, gestures, context, version); `ServiceHost` wraps the service, `ShellHost` a UiAutomation. The **same APK** is pushed (not installed) to `/data/local/tmp/droidctl-ua.apk` and started as `CLASSPATH=… setsid sh -c 'app_process /system/bin dev.droidctl.agent.ShellMain … &'` (`ShellMain.kt`, +8 KB). The system context and the UiAutomation constructor/`connect(flags)` are reached by reflection (idea from scrcpy's server; no code copied). Socket `@droidctl_ua`, so A and B never contend for a name.
- **Hard part 1 (lifecycle):** B exits after 10 min without a client (`--idle-ms`), on `shutdown` and on reboot; the host relaunches it on the next command when ping fails or its versionCode is older (`device._connect_ua`); `setup --backend uiautomation` / `teardown --backend …` / `DROIDCTL_BACKEND`; the daemon reopens a session when the phone's backend changes. The daemon's persistent connection keeps B warm while the daemon lives. **Suppression:** `UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES` is a public API 24 constant and works on API 28 (the note above saying 29+ was wrong): measured, backend A answered ping (15.6 ms median) while B was connected.
- **Hard part 2 (events):** `setOnAccessibilityEventListener` feeds the same `Events` ring as A (`Core.onEvent`), so waits, settle, toasts and the daemon's subscription work unchanged while B lives (e2e: toast and settle checks pass).
- **Hard part 3 (fragility):** measured first-launch cost ~0.9 s including a one-time `dex2oat`; launches afterwards ~0.2 s. Two launch bugs found on the device and fixed: `pgrep -f <name>` matched its own shell (a stopped agent looked alive, and `pkill -f` killed the adb shell), and a backgrounded `setsid` raced adbd killing the shell's process group (4/4 launches through adbutils died; foreground `setsid` 5/5 survived).
- **Hard part 4 (coexistence):** another UiAutomation (uiautomator/Appium) makes `connect` fail with "already registered" → B exits 3 → `suppressed`. `doctor` shows the backend, B's pid, and warns when droidctl's own service is also enabled. **`setup --backend uiautomation` now switches Backend A's service OFF by default** (keeping other services; `--keep-a11y` to opt out), because a hardened app hides from B too while our own service is listed — the commonest footgun when moving to B. Windows drawn while a service was on stay latched-blocked until recreated, so the setup output tells the user to relaunch the target app.
- **`diagnose` (per-app, vs `doctor`'s host/device checks):** `droidctl diagnose` reads the foreground window plus the accessibility state and classifies why a screen is blank — `hardened-a11y` (app hides from our enabled service, use B), `hardened-ua-service-on` (B selected but our service still on — the footgun), `hardened-other-service` (a non-droidctl service we must not touch), `suppressed-ua`, `latched-or-slow`, `degraded`, `opaque`, `transition`, `ok`. It prints the exact fix; `--fix` applies the switch to B (disables our service) and reminds to relaunch. Verified end-to-end on the SM-N950F against a hardened app (2026-10-07): diagnose → --fix → B reads the full tree.
- **Differences as built:** gestures are injected `MotionEvent`s (10 ms steps along each stroke; multi-stroke = multi-pointer); `screenshot` always defers to the host's `screencap` path (which detects FLAG_SECURE); clipboard as `com.android.shell`.
- **Measured (cold in-process CLI, test app):** ping 16.8 vs 15.6 ms (A), snapshot 200 vs 147 ms, tap+settle 532 vs 493 ms, gesture tap 992 vs 857 ms; 10/10 clicks landed exactly once on both. e2e: `tests/e2e/test_backend_b.py` 12/12 twice (setup changes no setting, node tap, injected tap on a touch-only view, swipe, drag path, long-press, Unicode type, toast events, screencap fallback, relaunch after `pkill`, works with A disabled, teardown leaves nothing), and the full A suite still passes on the refactored agent.
- **Android 12+ startup fix (agent 0.4.3, 2026-10-08).** Reported on a Galaxy S25 (API 35): B never started, `E failed: no system context: NullPointerException … ConfigurationController.getConfiguration() on a null object reference`. Cause: since API 31 `ActivityThread.getConfiguration()` goes through `mConfigurationController`, which only `attach()` creates, and our thread is never attached. Fix: on API 31+ construct a `ConfigurationController(ActivityThreadInternal)` for the thread and set that field (the scrcpy approach), nothing else. Rejected: `ActivityThread.systemMain()` (the report's proposal), which runs `attach(true)` and sets the shell process up as system_server (renderer, the "android" Application); its note that `systemMain()` prepares the main looper was wrong. **Verified 2026-10-08 on the Galaxy S25 (SM-S931B, API 35, stock):** `setup --backend uiautomation` → `I ready sdk=35`; ping median 3.6 ms (doctor rtt median 2.0 ms, all checks ok); snapshot reads the hardened app in full with our service off; `current`, `wait --idle`, `scroll` down/up (performed, changed); relaunch after `pkill` works (connect 540 ms). Found there, open: on a live-updating screen (a ticker, so the fast path never applies), id-less and label-less nested lists can't be re-resolved even from the latest snapshot (`ambiguous` between three RecyclerViews, `ctx` empty; `class+path` is off inside adapter lists by design).
  - **Full tour, same day (Backend B, API 35):** bottom tabs, Markets radios and tab strip, Restricted Stocks list, a search field (`type` via set_text, Turkish text, `--clear`, all verified by read-back), News pager swipe (injected gesture), list scrolls, Profile, Settings, `back`/`home`/`launch`, `where`, `shot --marks` (boxes match the 1080x2340 screen), `wait --idle`, `mark`/`logs --marks`, a 4-step `run` through the daemon (2.0 s). Not exercised: long-press, the paste/`adb input` fallbacks, anything behind the app's password prompt. Bugs found and fixed: (1) **action results showed ref numbers that differed from the saved ones** (`finish`, `scroll-to` and ref resolution built snapshots without `carry_refs`; after a scroll "Item 16" read [30] in the result and [34] in the state) — now every action-side snapshot is numbered before rendering (`Session.build`); (2) default `scroll down` picked the largest scrollable even when it was a sideways pager, and paged tabs instead — now axis-aware, and `scroll up/down` on a pager is refused; (3) an id-less input was renumbered and its ref went stale once its text changed — inputs now also match by class + hint (carry and resolver tier 3), live refs before retired ones; (4) `overlap` warnings named pre-carry numbers; (5) `logs --tag/--marks` returned nothing on a busy phone (`logcat -t` counts before filtering) and marks shared the agent's own tag — marks now use `droidctl-mark`; (6) an endless carousel rendered `1/2147483647 (50%)`. Open: the id-less nested-list ambiguity above; a diff after `snapshot --system` lists the system bar as removed.
- **Unverified:** everything on API 29+ (notably the API 34+ `UiAutomation(Context, …)` constructor fallback and clipboard rules), and on a stock phone.

**Other open questions:** licensing of any uiautomator-derived helpers (none used so far); licensing of any uiautomator-derived helpers (MIT `android-uiautomator-server` is a reference, Apache Appium u2 ideas only); how `--backend auto` (if we add it) decides, without ever probing an app to "detect hiding" as a trigger. Decision gate below.

## Host (Python) layout
```
droidctl/
  pyproject.toml   # deps: adbutils, rich; APK bundled as package data
  AGENTS.md  README.md  NOTICE  PLAN.md  TESTAPP.md  DAEMON.md  research/
  android/         # Gradle project (+ gradlew); `make apk`
  android/agent/   # the accessibility-service APK; PROTOCOL.md (device JSON-RPC contract)
  android/testapp/ # edge-case lab app (~70 scenarios, Views + Compose); spec in TESTAPP.md
  bench/           # latency, token, tap-accuracy and spatial benchmarks; results/*.json
  droidctl/
    cli.py  core.py      # core ported from chromectl (UserError/ERROR_KINDS/emit/die, _surface/cheat/skill, run)
    device.py            # adb server protocol (stdlib + adbutils; never an `adb` binary except
                         # start-server when none answers): select, forward, shell_v2, install, JSON-RPC client
    snapshot.py          # PURE: raw tree -> prune -> refs/lines; signature; diff
    resolve.py           # PURE: fingerprint -> candidate handle (tiers, scoring, failure reasons)
    act.py               # action policy, verify/settle, text ladder
    daemon.py            # resident broker: unix socket, per-device sessions, subscription, tree cache
    client.py            # thin CLI entrypoint (stdlib only): argv -> daemon, auto-start, --no-daemon fallback
    mcp.py               # MCP server (official SDK, optional extra), a client of the daemon
    spatial.py           # PURE: regions, row grouping, grids, label inference, --geo/--map rendering
    assets/droidctl-agent.apk
  tests/
    fixtures/trees/*.json   # REAL raw trees captured via `droidctl dump-fixture`
    test_snapshot.py  test_spatial.py  test_resolve.py  test_unit.py  test_daemon.py  test_mcp.py
    e2e/                    # per TESTAPP.md group, only with DROIDCTL_SERIAL
```

## Performance architecture (latency is a feature)
Appium and mobile-mcp are slow because of *layers and setup per call*, not because of the host language:
- HTTP → WebDriver → driver → device server stacks;
- session creation;
- `waitForIdle`;
- a process spawned per operation (mobilecli);
- a device probe and screenshot on every call (mobile-use);
- a fresh HTTP client each time (droidrun).

Measured on this machine (2026-09-27):

| | per call |
|---|---|
| native binary | 3–5 ms |
| `python3` bare | ~18 ms |
| Python + json/socket/argparse | ~30 ms |
| chromectl cold command | ~45 ms |
| chromectl resident `Client` | ~1.2 ms |

On the phone, an a11y tree read is an estimated 20–150 ms and settle ~150–300 ms (measured in M1). **The device and the settle policy dominate; the host language is second-order.**

**1. A resident broker: `droidctl daemon` holds everything warm.**
```
 agent (bash)  ── droidctl tap … ──┐   thin client: argv → socket → print
 agent (MCP)   ── droidctl mcp ────┤
 raw stdio     ── serve --stdio ───┤
 agent/SDK     ── Client() ────────┼──►  ~/.droidctl/d.sock (0600, NDJSON JSON-RPC)
 watch --max N ── subscribe ───────┘              │
                                                  ▼
                             droidctl daemon (Python, one per user)
                              per device: warm device socket + subscription,
                              event ring, tree cache + dirty flag, refs/fingerprints
                              in memory, per-device lock, parser built once
                                                  │  adb forward (persistent)
                                                  ▼
                              droidctl-agent.apk (device state: handles, events, idle)
```
**Why it beats one-shot calls.** It is more than skipping Python boot:
- **Snapshot cache that is always valid.** The daemon keeps a permanent `subscribe` to content/window events. If nothing changed since the last dump, `snapshot` is served from memory: 0 device round trips, ~1 ms. Every settled `act` response already carries the new tree, so the *next* snapshot is usually a cache hit. A safety TTL (e.g. 5 s) plus a cheap device `gen` check guard against missed events.
- **Event history between calls.** Toasts, crash dialogs and window changes that happened *while the agent was thinking* are buffered and reported ("toast while idle: …"). A one-shot CLI misses them.
- **Nothing re-read or re-built per call.** Refs and fingerprints stay in memory (the state file is written through for crash recovery), the argparse tree is built once (~11 ms in chromectl), and the device socket stays warm.
- **Concurrency.** Several agents or terminals share a phone safely, with one lock per device. Reads served from the cache don't block, and phone A never blocks phone B (fixing chromectl's single-threaded accept loop).

**Clients**, all speaking the same JSON-RPC on the unix socket:
- **CLI (`droidctl <cmd>`):** a *thin* entrypoint that imports only `sys/os/socket/json`. If the daemon is running, it sends `{"argv": [...]}` (or structured params) and prints the result. If not, it **auto-starts** the daemon (`spawn_background`, from chromectl) and retries, or with `--no-daemon` runs in-process using the same code. It is still correct without the daemon, just slower.
- **Resident agents and the SDK:** connect once and call many times (chromectl's `Client` pattern). They can also `subscribe` and get pushed events.
- **Raw stdio:** `droidctl serve --stdio` bridges our JSON-RPC over stdio to the daemon. This is **not MCP**; MCP is `droidctl mcp` (see the MCP section).

**Reused from chromectl `daemon.py`:**
- NDJSON framing over a buffered file (`_send`/`_recv`);
- persistent connections;
- ping/status/shutdown ops;
- the 0600 socket with stale-socket cleanup;
- the pidfile;
- detached spawn;
- `NON_ROUTABLE`-style rules.

**Changed from chromectl:**
- **Commands return payload dicts,** and `emit` happens only at the edge. The daemon returns structured results, not captured stdout.
- **A thread per connection with per-device locks,** instead of a serial accept loop.
- **Version handshake:** the client sends its version, and a stale daemon from before an upgrade restarts itself.
- **Idle exit** after 30 min (configurable). Logs go to `~/.droidctl/daemon.log`.

**Daemon lifecycle (exact):**
- **Auto-start.**
  1. Any device command (`launch`, `snapshot`, `tap`, …) runs the thin client, which connects to `~/.droidctl/d.sock`.
  2. If the socket file is missing, the connect is refused (a stale socket from a crash), or the ping fails, the client takes `flock(~/.droidctl/daemon.lock)` so two simultaneous first calls can't spawn two daemons. chromectl's check-then-bind is racy.
  3. It spawns `python -m droidctl daemon start --foreground` **detached**: `start_new_session=True` (its own session, so it survives the calling shell or agent tool call ending and ignores the terminal's Ctrl-C), stdin=/dev/null, stdout/stderr → `~/.droidctl/daemon.log`.
  4. It polls ping every 50 ms, up to 5 s, then sends the original command.
  - Only this first call pays the daemon boot (Python imports plus the device connect, estimated ~200–400 ms). Every later call reuses it.
- **Lazy per device.** The daemon connects to a phone on the first request for that serial: it reuses the cached forward port, subscribes to events and starts the cache. If a phone is unplugged, it marks that device offline; the next request re-forwards and reconnects, or returns E `no-device`.
- **The daemon exits when:**
  - `droidctl daemon stop` is run;
  - it has been idle for 30 min with no requests and no subscribers (`DROIDCTL_IDLE=…`);
  - a client of a different version connects (it replies "restart", exits, and the client respawns the right version);
  - the laptop reboots.
  - After a crash, the next call finds a dead socket and respawns it (the log is kept).
- **Opting out:**
  - `--no-daemon` / `DROIDCTL_NO_DAEMON=1` runs everything in-process and never starts a background process (slower, no cache or event history);
  - `DROIDCTL_AUTOSTART=0` returns E `no-daemon` with a hint instead of spawning, for users who want to start it explicitly.
- **Sandboxes:** if spawning or binding the socket fails (a sandboxed agent that kills detached children or forbids unix sockets), the client **falls back to in-process mode automatically** and says so in the result (`"mode":"inprocess"`).
- **Control:** `droidctl daemon start|stop|restart|status|logs`. `status` shows pid, uptime, version, connected devices, cache hit rate and subscriber count.

**Making the daemon visible (required, not optional).** A background process that starts itself must never be a surprise:
- **First-start notice.** When a call spawns the daemon, it prints one line on stderr: `droidctl: started background daemon (pid 4242, idle-exit 30m) — 'droidctl daemon stop' to stop, DROIDCTL_NO_DAEMON=1 to never start it`. In `--json` mode the result carries `"daemon":{"started":true,"pid":4242}` instead, and stdout stays clean.
- **Every `--json` result** includes `"mode":"daemon"|"inprocess"`.
- **`droidctl doctor` and `droidctl daemon status`** show it: pid, uptime, version, socket path, log path, devices, cache hit rate.
- **Docs:**
  - README: a "Background daemon" section near the top (what it is, when it starts and stops, how to opt out, where the logs are).
  - AGENTS.md / SKILL.md: a short "Daemon" block. It explains that the first call is slower, that the next response reports events that happened between calls, and how to use `--no-daemon`.
  - `droidctl --help` epilog: one line.
  - `DAEMON.md`: the full socket API and lifecycle.
- **Tests:**
  - a drift test asserts that the README/AGENTS.md daemon sections exist and mention the opt-out env vars;
  - an e2e test asserts the first-start notice appears exactly once, and that `DROIDCTL_NO_DAEMON=1` leaves no process behind (`pgrep`).

**2. Device link = one persistent socket per device, owned by the daemon.**
- `setup` creates `adb forward tcp:N localabstract:droidctl` once and caches `N` and the APK version.
- The daemon keeps one socket open per device, carrying both requests and the event subscription.
- adb is invoked only on setup or reconnect (device replugged, forward lost); the daemon reconnects automatically and retries once.
- In `--no-daemon` mode, the CLI connects to the cached port directly.

**3. Thin, lean client:**
- The CLI entrypoint is stdlib only (sys/os/socket/json; ~20–30 ms floor). Anything else (argparse surface, rich, PIL for `--marks`, adbutils for setup) loads only inside the daemon or in `--no-daemon` mode.
- No urllib (it drags in ssl+email).
- A `-X importtime` budget test in CI.

**4. Fewer round trips:**
- The tap fast path (ref fresh + signature unchanged) is one `act` with `settle` folded in: the device performs the action, waits for idle and returns the new tree **in the same response**.
- So a tap-and-see is **one round trip**, and it primes the daemon's cache for the next snapshot.

**5. Settle policy is the real latency knob:**
- event-driven quiet window (default 150 ms, cap 2 s, `--settle MS|0`);
- return immediately when the clicked event plus a window-state change arrive and then go quiet;
- no fixed sleeps anywhere (droidrun and Artemis both sleep).

**6. Resident mode** is item 1: `serve --stdio`, `Client` and subscriptions all go through the daemon. Target: ~1 ms daemon overhead per command, and ~0 device cost for cache-hit snapshots.

**Streaming (push, not polling).** The device link and the daemon socket are both persistent full-duplex NDJSON streams. WebSocket and SSE would only wrap them in HTTP framing and a handshake, so they add overhead and no speed. They're reserved for a future browser viewer. Expected cost split (estimates, to be measured in M1): the round trip is a few ms, a tree dump is 20–150 ms, settle is 150–300 ms. So we cut round trips and polling, not protocol bytes.
- **v1: device-side blocking waits.** `wait_idle` and `wait_for {text|id|gone|activity|toast|window, timeout}` are one request, and the device replies from its event stream the instant the condition holds.
- **v1: JSON-RPC notifications (no `id`).** `subscribe {events:[toast, window, content, ime, crash]}` on the device socket (held by the daemon) and on the daemon socket (for clients and `watch --max N`).
- **v1: dirty-flag tree cache in the daemon** (item 1). The cheap 80% of a live mirror.
- **v1.x, gated by measurement: incremental tree mirror.** The device pushes debounced changed subtrees, so even *after* changes a snapshot needs no full dump. Costs are device CPU and battery, event storms and consistency (a periodic full-dump checksum). Built only if M1/M8 show full dumps after changes dominate.
- **Later: frame stream** (scrcpy-style H.264) for an instant `shot` and a live viewer.
- Not planned: msgpack/CBOR. Optional gzip for wireless adb if measured useful.

**7. Budgets enforced by tests** (recorded in `bench.json` by the e2e run):

| path | budget |
|---|---|
| CLI → daemon overhead (Python thin client) | <35 ms |
| daemon overhead (resident client / `serve`) | <3 ms |
| `snapshot`, cache hit | <5 ms + client boot |
| `snapshot`, cache miss (typical screen) | <250 ms |
| `tap` + settle (static target screen) | <500 ms |
| cold CLI, `--no-daemon` | <60 ms host overhead |

**Go/Rust: port only the thin client, if anything.** The daemon keeps all the logic (snapshot, resolver, policy, cache), so the per-call client is ~150 lines: argv → unix socket → print. That is the one place a native binary pays off. It cuts the ~20–30 ms Python boot to ~3 ms per bash call, turning a cache-hit snapshot into ~5 ms end to end. A Go client (Go is installed here) is a small, low-risk job.

**Triggers to port:**
- M1/M8 measurements show the client boot is a meaningful share of per-step time;
- or we want **single-binary distribution.** A Go binary that embeds the APK and can also run the daemon logic would need a full port, so that decision is deferred to v1.0 packaging.

The contracts are kept language-neutral so either port stays verifiable:
- `android/agent/PROTOCOL.md` (device JSON-RPC);
- `DAEMON.md` (host socket API);
- golden fixtures (raw tree → `.snap.txt`) and resolver cases as JSON.

## MCP server (`droidctl mcp`)
`serve --stdio` is our own JSON-RPC, **not** MCP. MCP layers its own protocol on JSON-RPC 2.0:
- an `initialize` handshake with protocol-version and capability negotiation, then `notifications/initialized`;
- `tools/list` with a JSON-Schema `inputSchema` per tool;
- `tools/call` returning `content` blocks (text/image) plus `isError`;
- `ping`;
- optionally `resources/*`, `logging`, progress and cancellation.

So we ship a real MCP server:
- **`droidctl mcp`**: the stdio transport, which is what Claude Code, Codex, Cursor and Antigravity launch. It is built on the **official `mcp` Python SDK** (a regular dependency since 2026-09-28, so a pipx install has it) for spec compliance and version negotiation. It is a resident process, so the SDK's import cost is paid once per session, not per call. Optional `--http` (streamable HTTP) for remote setups.
- **A client of the daemon:** it auto-starts the daemon and connects to it. The MCP session, bash CLI calls and other agents therefore share the same warm connection, tree cache, refs and per-device locks.
- **Tools generated from the command registry,** the same source as `cheat` and the AGENTS.md table, so the MCP schema can never drift from the CLI.
  - The set stays **small and token-lean** (every tool definition costs context on every turn): `snapshot`, `tap`, `type`, `scroll`, `swipe`, `action`, `key` (back/home/enter/…), `wait`, `launch`, `shot`, `logs`, `devices`.
  - Each tool takes an optional `device`.
  - Descriptions are one or two lines. Details live in a single `droidctl://guide` resource / prompt instead of in every tool.
- **Results in the same compact text as the CLI:** the snapshot lines, the diff after actions, typed errors. `isError:true` carries `error.kind` in the text, for example `stale-ref (gone): re-run snapshot`.
  - `shot` returns an MCP `image` block (a downscaled JPEG).
  - `structuredContent` plus an `outputSchema` provide the `--json` shape for clients that use it.
- **Streaming:** the progress notifications carry settle/wait progress, and cancellation aborts a `wait`. Optionally the `droidctl://screen` resource with `resources/subscribe` produces a push update when the screen changes, for the clients that support it.
- **Install helper:** `droidctl mcp --install claude|codex|cursor|all` writes the client config (the Artemis convenience). `droidctl skill install` remains the bash-first alternative.
- **Validation:**
  - run the MCP Inspector (`npx @modelcontextprotocol/inspector droidctl mcp`) in CI or as a manual check;
  - an e2e test drives `droidctl mcp` over stdio (initialize → tools/list → tools/call snapshot/tap on the test app);
  - a test asserts the tool list matches the command registry.

## CLI vs MCP: which to recommend
With the daemon, both are equally fast on the device side. Transport differences are milliseconds, while a model turn takes seconds. So the choice depends on the client:

| | CLI + skill | MCP |
|---|---|---|
| context cost | skill loads on demand (~1–2k tokens when used) | tool definitions every turn (~1.5–2.5k tokens; less where the client defers tool schemas) |
| batching and scripting | `run`, pipes, `jq`, loops, shell scripts the agent writes | one tool per call |
| text with quotes, Unicode, `$` | shell-quoting risk → `type --stdin` / `--file` | schema-validated args, no quoting issues |
| screenshots | `shot --out f.jpg`, then the agent reads the file (an extra step) | image returned inline |
| clients without a shell (Claude Desktop, chat UIs) | ✗ | ✓ |
| permissions | allowlist `Bash(droidctl:*)` | per-tool approval in the client |
| sandboxed agents | the daemon may be blocked → in-process fallback | the server is launched by the client |

**Recommendation in the docs:**
- **Shell-capable coding agents** (Claude Code, Codex): the **CLI + skill** is the default. It is lean on context, and batching and scripting are its big advantages.
- **MCP** for clients without a shell, when inline screenshots matter, or when a team wants a standard tool integration.
- Both are first-class. Same daemon, same output text, same error kinds.
- Add `type --stdin` to remove the CLI's main weakness.

## Setup and teardown (never break the user's phone)
- `droidctl setup`:
  1. `install -r -g`;
  2. **append** our service to `enabled_accessibility_services`, keeping the existing entries (droidrun overwrites them and kills TalkBack and password managers);
  3. set `accessibility_enabled 1`, re-checking up to 5 times;
  4. `ping`;
  5. optionally `dumpsys deviceidle whitelist +pkg` against OEM battery killers.
  - Android 13+ "restricted settings" only blocks the settings UI; the adb path is expected to work. **Verify in M1.**
- `droidctl teardown`: remove only our entry, then uninstall. Never touches other tools, the IME or other settings.
- `droidctl doctor`: adb, device, APK version, service bound, socket and peer-UID check, round-trip latency. It also warns if Appium/uiautomator2 is attached, since their UiAutomation suppresses a11y services; that case surfaces as error kind `suppressed` with a hint.
- Commands auto-run setup if the service is missing (`--no-auto-setup` to disable).

## Snapshot (host `snapshot.py`, pure)
Raw tree in, compact list out. Pruning works on the **tree**: Artemis's dedupe/merge never ran because its data was flattened first. Every test goes through real captured trees.

1. **Windows:** keep the app windows plus dialogs and popups. Mark the IME window and use its bounds for occlusion (`keyboard=shown`). Drop systemui unless `--system`.
2. **Clip** to the screen, the window and scrollable ancestors. Detect fixed bars (≥95% of width, at the edge, not scrollable), clamp nodes out of them and drop slivers ≤20 px.
3. **Visibility:**
   - drop nodes with `visible=false` or zero area;
   - drop nodes less than 10% visible unless they have a visible child;
   - hit-test with `drawingOrder` to flag `covered`.
4. **Keep:**
   - nodes with click, long-click, check, edit or scroll;
   - nodes with custom actions;
   - nodes with text, desc, hint or state.
   - Everything else collapses.
5. **Row merge:** an actionable node absorbs passive descendant text and descs (` · `, ~80 chars) but stops at actionable descendants. Covers Compose desc-on-child.
6. **Dedupe:** drop a child whose text equals its parent's, and same text within 8 px. Warn when actionable elements overlap by ≥50% outside normal nesting.
7. **Rich but terse annotations:**
   - `hint=`, `error=`;
   - `empty` (text == hint or showingHint);
   - `password`, `checked`, `off`, `disabled`, `focused`, `selected`, `heading`;
   - `range=3/10`;
   - `actions=[Delete, Archive]` for custom actions;
   - scroll containers: `list 4/37 more↓` from collection + scroll actions.
8. Cap at `--max 150`.

Format: one line per element, non-default states only:
```
screen com.foo/.InboxActivity  sig=3f9a  keyboard=hidden  dialog=no  toast="Message archived"
[1] button   "Back"
[2] input    "Search" hint="Search mail"  #search  empty
[3] list     4/37 more↓
  [4] row    "Ada Lovelace · Lunch tomorrow? · 10:42"  actions=[Archive, Delete]
[9] switch   "Dark mode"  off
```
- Options: `--diff`, `--find` (matches text, hint, desc, error), `--in REF`, `--raw` (raw JSON tree), `--bounds`, `--json`.
- A repeated identical signature prints `unchanged`, but only if the agent was shown that screen in full: a screen seen only in part (`snapshot --find/--in`, a `scroll-to` result, `shot --marks`) prints in full next time (state `shown`; 2026-10-07 RCA).
- **Signature:** hash of the package, activity and pruned app-window skeleton (roles + ids). Excludes systemui and window order.
- **Fingerprint per ref** (saved in `~/.droidctl/snaps/<serial>.json` with the signature and the dump's handle map):
  - `uid` (API 33+);
  - id, class, text, desc, hint;
  - the path to the nearest ancestor with an id;
  - the merged label;
  - bounds.

### Spatial layer (layout without screenshots)
A flat list loses layout: which bar a control is in, what sits next to what, grids, and unlabeled icons next to their context. The layers below go from cheap and always on to heavier opt-ins. Every layer uses the **same refs**, so the agent can look at the layout and then act with `tap 7`.

**Status: provisional.** Nothing in this layer becomes a default until the spatial benchmark (TESTAPP.md group 8) shows it helps. To make that A/B-testable, every layer is independently switchable: `--layout flat|spatial` plus `--no-regions`, `--no-rows`, `--no-grids`, `--no-infer`, or in config and `DROIDCTL_LAYOUT`. The flat list stays available permanently as the baseline.

**Evaluation protocol:**
- **Agents:** at least 2 models (e.g. Claude Sonnet and Opus via Claude Code; optionally one non-Claude).
- **Runs:** each task × each variant × 3 runs.
- **Metrics:** task success (checked by the test app's logcat events, not by the agent's claim), steps taken, tokens in and out, wall time, and wrong-target taps.
- **Variants:** flat, spatial default, spatial minus each layer (ablation), `+--geo`, `+--map`, `+shot --marks`.
- **Decision rule:** a layer is on by default only if it raises success or cuts steps without adding more than ~15% tokens. Otherwise it stays opt-in or is dropped.
- **Where it runs:** a scripted harness (`bench/spatial.py`), re-run on every change to `snapshot.py`, with results in `bench/results/*.json`.

**Candidate defaults (budget: at most +15% tokens over the flat list):**
1. **Regions.** Elements are grouped under region headers: `top bar`, `content`, `bottom bar`/`nav`, `fab`, `dialog`, `sheet`, `drawer`, `keyboard`. Detected from window types, pane titles, known classes (Toolbar, BottomNavigationView, NavigationBarView, Compose semantics roles), the fixed-bar detection above, and position.
2. **Row grouping in reading order.** Elements whose vertical spans overlap by at least 50% render **on one line**, left to right and separated by spaces. This conveys horizontal layout almost for free, and is often shorter than one element per line.
3. **Grids as tables.** A collection with `collection.cols > 1`, or children aligned on both axes (calendar, keypad, photo grid, keyboard-like layouts), is rendered as a compact table with refs in the cells.
4. **Context for unlabeled controls.** An unlabeled icon gets a label from its resource-id name (`#ic_share` → `share?`, marked as inferred) and/or its nearest text on the same row or directly above: `button (unlabeled, right of "Wireless Mouse")`. An input with no hint gets its label from the text to its left or above it (a label-for heuristic).
5. **Scroll position:** `list 6/50 more↓ (12%)`.

Example (default output):
```
screen com.shop/.CartActivity  sig=c09e  1080x2400
-- top bar
[1] button "Back"   [2] heading "Cart (3)"   [3] button share? #ic_share
-- content  list 3/3
[4] row "Wireless Mouse · $24.99"   [5] button "−"   [6] text "1"   [7] button "+"
[8] row "USB-C Cable · $9.99"       [9] button "−"   [10] text "2"  [11] button "+"
-- bottom bar
[12] text "Total $44.97"            [13] button "Checkout"
```
```
[20] grid 7x5 "October 2026"
      S     M     T     W     T     F     S
      .     .     .     [21]1 [22]2 [23]3 [24]4
      [25]5 [26]6 [27]7 ...
```

**Opt-in:**
- **`--geo`:** a compact box per element as screen percentages, `@x,y wxh` (e.g. `@82,4 8x3`). About 5 tokens per element; answers "bottom-right" and "how big" questions precisely.
- **`--map`:** a coarse ASCII wireframe (about 48×24 characters) with ref numbers drawn in their boxes, as a whole-screen overview. Costs ~300 tokens. **Measure** whether agents benefit (LLMs read ASCII layouts unevenly); keep it opt-in.
- **`shot --marks`:** a screenshot with ref-numbered boxes (set-of-marks). This is the only layer that shows pixels: colours, images, icons, visual bugs. The default is a downscaled JPEG. `--crop REF` returns just one element's region, which is cheap.
- **`where REF`:** that element's box, region and neighbours (left, right, above, below).

**Spatial locators:** `tap --text "+" --right-of "Wireless Mouse"`, and likewise `--below`, `--above`, `--left-of` and `--near` (Maestro-style relative selectors). They compose with role/text filters, and ambiguity is still an error rather than a guess.

**Layout checks (QA, later):** `layout-check` reports overlapping controls, clipped or ellipsized text (a11y text longer than what fits), elements offscreen, and touch targets under 48dp. Pure analysis of the tree plus `--geo` data.

## Resolution (host `resolve.py`, pure)
1. **Fast path:** the ref's snapshot is still the device's latest dump *and* the signature is unchanged. Use the handle directly: no extra dump, one round trip.
2. **Otherwise:** fetch a fresh tree and match in tiers, requiring a **unique** hit at each tier:
   1. `uid` when available;
   2. exact attributes (not bounds or volatile flags; Maestro);
   3. ordered locators: id+text, id+path, text+class, desc (appium-mcp);
   4. Artemis scoring:

      | Signal | Weight |
      |---|---|
      | id | +0.5 (mismatch −0.5) |
      | normalized text | +0.4 (strip "(3)" badges) |
      | overlap | +0.3 |
      | tap-point containment | +0.3 |

      - Reject a >2.5× size mismatch.
      - Decay by distance: `max(0.5, 1−d/800)`, scaled by the screen diagonal.
      - Accept at ≥0.75, or ≥0.55 if unique.
      - Heal moves ≤200 px.
3. **Signature changed** (a different screen): only tiers 1–2 are allowed, so a stale "OK" can't hit a look-alike.
4. **Never guess by position.** Typed failures:
   - `stale-ref` with reason `gone`, `shifted` or `occupied` (plus what is there now);
   - `ambiguous` (candidates plus the locators tried);
   - `occluded` (covered or under the keyboard);
   - `offscreen` (with a `scroll-to` hint).
5. **Stable numbers on one screen (2026-09-28).** Measured need: in the spatial A/B, agents that took a snapshot, scrolled, then tapped a number from before the scroll deleted a *different* row (3 of 270 runs), because every result renumbered the refs. Now `carry_refs` keeps an element's number across snapshots and results on one screen (same signature, or same package, activity and title): identity first, then the exact fingerprint with the row context to tell repeated labels apart, then a unique id only on a screen already proven the same (never position). New elements get numbers never used on that screen; numbers of elements that went away are retired, never reused, and resolve by fingerprint (back in view → act; else `offscreen`/`stale-ref`). A different screen starts at 1. Costs 0.4–2 ms per result on real fixtures. The layout orders rows by reading order, not by number.

## Actions (host `act.py`)
- **Locators** (shared by every action): a positional ref (`tap 4`, equivalent to `--ref 4`); `--id`, `--text`, `--desc`, `--class`, `--role` (+ `--index`); spatial `--right-of`, `--left-of`, `--above`, `--below`, `--near`; `--point X,Y` in device px only as an explicit escape hatch. Non-unique matches → `ambiguous`, never a guess.
- **tap:**
  1. Resolve the ref. If the node isn't clickable, walk up to its clickable ancestor.
  2. `act ACTION_CLICK`.
  3. **Fallback policy (decided in M5 by measurement):** only if the device reports `performed:false` do **one** `gesture tap` at the center of the largest uncovered area (droidrun geometry) and report `method:"gesture-fallback"`. If `performed:true` arrives with no clicked event and no change, return `method:"action"` with a warning and **do not tap again**.
  - Why: a view that handles the click silently (TESTAPP `click_no_event`) ran its handler **twice** under the originally planned event-gated fallback, and `performed:true` is also reported for touch-only views (`touch_only`), so the two cases can't be told apart from outside. A missed tap is recoverable (`changed:false` + warning → `--method gesture`); a double trigger (a "Pay" whose spinner appears after the settle window) is not.
  - `--method auto|action|gesture` overrides the policy.
  - **A handled click with no visible effect says so (2026-09-28).** When the click event arrives but nothing on screen changes, the result carries `handled:true` and its text reads "unchanged, but the app received the click … do not tap again". Measured need: in the first full spatial A/B, 12 of the 13 failures were a correct tap that returned a bare `unchanged`, followed by a second tap (often `--method gesture`) "to be sure".
  - **Screen off or locked (agent 0.4.1).** Accessibility actions are not user activity, so a long session of node taps lets the screen time out (it did mid-benchmark on the SM-N950F, and every locator then failed as `not-found`). The agent reports `screen.on`/`locked`; the header shows `screen=off|locked`, and actions fail with `screen-off` and a wake hint.
- **Other node actions:**
  - `long-press`, `tap --double`;
  - `scroll --ref N up|down` (ACTION_SCROLL_*), `scroll-to --text X` (repeat scroll + find, with a cap);
  - `action --ref N "Archive"` (custom actions such as swipe-to-delete without a gesture);
  - `set --ref N 7` (range/slider);
  - `focus`, `expand`/`collapse`, `dismiss`.
- **Field RCA fixes (2026-10-07).** A hands-on session on a hardened finance app (Backend B, every resource id null) reported friction; what changed:
  - `scroll-to` scrolls the target's **own** scrollable ancestor when the tree holds the target out of view, towards the side it lies on; with no target in the tree, the main list along its axis (a pager/tab strip scrolls right, not down). Before, it always scrolled the largest list down, and a tab in a horizontal strip was "not found after 0 scrolls". *No captured fixture has a horizontal strip whose hidden tab stays in the tree: verify on a device.*
  - `scroll` with nothing scrollable fails (`not-found`, `data.reason: no-scrollable`, hint `swipe`) instead of swiping the whole screen, which had pushed a tab strip out of the tree and staled every ref on it.
  - `tap/long-press --scroll` (locators only): scroll-to, then resolve uniquely and act.
  - Locator `not-found` names the screen (`on .SomeActivity`, `data.activity/pkg`) and, if a list is on screen, suggests `--scroll`.
  - `ambiguous` candidates show region and centre (`[23] button "" (content @540,1200)`); `data.candidates[].region`.
  - `wait --idle` (`--stable`, `--quiet MS`, default 500): until no screen-change event for the quiet window; never-quiet screens end as `timeout`.
  - Every `--json` result and error carries `t_start`/`t_end` (host UTC ISO-8601, ms) and `elapsed_ms`; `mark LABEL` writes a logcat line (tag `droidctl-mark`).
  - `shot PATH` (positional `--out`); the `no tree for app window` warning points at `droidctl diagnose`.
  - **Declined:** a default tie-break for `ambiguous` (visible/topmost first) and content-addressed keys that fall back to position — both guess by position (non-negotiable). Refs already re-resolve by fingerprint and keep their numbers on one screen (`carry_refs`); the refs that went stale in that session were unlabeled, id-less buttons that nothing but position identifies, or targets the blind swipe had removed. "Settle off by default" was a misreading: every action settles (150 ms quiet) unless `--settle 0`. `setup --backend auto`: `diagnose --fix` already does the probing and the switch.
- **Bug RCA (2026-10-07, same session; root causes checked in the source).**
  - *`type REF` filled the wrong field* — real. When the app refuses `ACTION_SET_TEXT` (and a password never goes through the clipboard), the last step, `adb input text`, types into whatever holds input focus; the `ACTION_FOCUS` before it was fire-and-forget. Now the field must verifiably hold focus (ACTION_FOCUS, then ACTION_CLICK, re-read, matched by id/box only); otherwise the keys are not sent and the result is `no-change` with a "tap it, then type" hint. The report's "no post-write verify" was wrong: the read-back and `no-change` already existed.
  - *Ambiguous selector silently no-ops* — not reproduced in the source: ambiguity and no-match are typed errors with exit 1 (the session suppressed stderr). Two real traps now explain themselves: in `type`, `--text` is a locator, not the content; and a lone number is a ref (`type 514524` → "no ref; to type digits, name the field").
  - *`current` names the One UI edge panel* — the quoted string is the daemon's between-calls event line (`window_state "FrameLayout" (…cocktailbarservice)`), printed under `current`'s answer, not the answer. The human line now reads "events since your last call (not this screen)". `current` itself picks the active application window; unverified with the edge panel on.
  - *`logs` can't read `mark` lines* — real: `logs --tag TAG` (repeatable) and `--marks`.
- **type** (`type N "text" [--append] [--clear] [--enter]`, or `--stdin` / `--file F` to avoid shell quoting):
  1. `ACTION_SET_TEXT`: Unicode, no tap first.
  2. If that fails: focus, then clipboard paste (the service sets the clipboard, then ACTION_PASTE, then restores it).
  3. Last resort: `adb input text` for ASCII.
  - `--enter` uses `ACTION_IME_ENTER` (API 30+), else `input keyevent 66`.
  - Read the value back until it is stable twice (150 ms) and return `value`. **Never switch the IME.**
- **Global and gestures:** `back`, `home`, `recents`, `notifications`, `quick-settings`; `swipe up|down|left|right` (default x=0.6W, y 0.7→0.3H, 800 ms); `gesture --path` as the escape hatch; `press KEY` through `adb input keyevent` for keys with no a11y equivalent.
- **Settle and verify (every action, on by default):**
  - device-side settle folded into `act` (quiet window 150 ms by default, cap 2 s, `--settle MS|0`; the default is tuned by M1/M8 measurements), **event-driven** rather than polling hashes;
  - then a fresh pruned snapshot, diffed against the old one.
  - Result: `{changed, method, diff (≤80 lines), refs, toast, events, warning?}`.
  - Settling never fails the action. `--expect-change` makes no change an error (`no-change`). No automatic retry beyond the event-gated fallback above.
- **wait:** `--text/--id/--gone/--activity/--toast [--timeout]`, driven by events with a snapshot check.
- **Error kinds:** chromectl's generic set plus `no-device`, `not-installed`, `suppressed`, `stale-ref`, `ambiguous`, `occluded`, `offscreen`, `disabled`, `no-change`, `secure-window`, `screen-off`, `adb`, `no-daemon`. Kept in one `ERROR_KINDS` registry, drift-tested as in chromectl.

## Command inventory (v1)
Every command takes `--json`, `-d SERIAL|NAME` (falls back to `ANDROID_SERIAL`, then the single attached device), and `--no-daemon`.
- **Setup / device:** `devices`, `setup`, `teardown`, `doctor`, `diagnose [--fix]`, `ping`.
- **Daemon:** `daemon start|stop|restart|status|logs`.
- **Look:**
  - `snapshot [--diff] [--find T] [--in REF] [--raw] [--bounds] [--layout flat|spatial] [--geo] [--map] [--system] [--max N]`;
  - `where REF`;
  - `shot [--scale 0.5] [--full] [--marks] [--crop REF] [--out F]`;
  - `current`.
- **Act:**
  - `tap`, `long-press`, `type`, `scroll`, `scroll-to`, `swipe`, `action`, `set`, `focus`, `expand`, `collapse`, `dismiss`, `gesture --path`;
  - `back`, `home`, `recents`, `notifications`, `quick-settings`, `press KEY`.
  - Options: `--method auto|action|gesture`, `--settle MS|0`, `--expect-change`.
- **Wait / observe:** `wait --text/--id/--gone/--activity/--toast [--timeout]`, `wait --idle`, `mark LABEL`, `watch --max N` (pushed events), `logs --max N [--pkg] [--level]`.
- **Apps:** `launch <pkg> [--clear] [--stop]` (via `adb shell`, then device `wait_for window` + settle), `stop-app`, `apps`, `install`, `open-url`.
- **Integration:** `run` (steps, one connection), `serve --stdio`, `mcp [--install claude|codex|cursor|all] [--http]`, `cheat`, `skill print|install`, `version`.
- **Dev:** `dump-fixture NAME`, `layout-check` (post-v1).

Any coordinates we print are always in device pixels.

## Milestones
0. **Toolchain: done 2026-09-27.** Dev phone: Galaxy Note 8 SM-N950F, Android 9 (API 28), stock plus Magisk (details in CLAUDE.md). The API 35 emulator as a second target for API 30+ paths is **deferred (user decision 2026-09-27, re-confirmed 2026-12-13), not dropped**: everything so far is verified on the SM-N950F only. JDK 21, Go, Android SDK at `~/Android/Sdk` (platform 35, build-tools 35.0.0, platform-tools/adb 37; `ANDROID_HOME` in `~/.zshrc`). Still to do at the start of M1: create the `.venv` with `adbutils`, and connect and authorize the phone (`adb devices`).
1. **Walking skeleton, measured: done 2026-09-27.** Results (SM-N950F, API 28, USB passthrough into a KVM VM; `bench/results/m1-rtt.json`): socket `echo` median 8.3 ms / p95 11.0 (equal to a raw adb-forward echo through toybox `nc`, so this is the transport floor here; it jitters 4–8 ms between runs); `ping` 15.4 / 18.8 ms; a fresh connection plus echo 13.5 ms; a 64 KB echo 48 ms; service bind (settings put → first answer) ~194 ms. Cold `droidctl ping --json` 76 ms end to end (≈48 ms host overhead, an estimate); `python -c pass` 27 ms; `import droidctl.cli` 7 ms cumulative (no adbutils/rich). **Found and fixed:** `LocalSocket` `flush()` polls the send queue with ~10 ms sleeps, adding 10.6 ms to every reply; the agent no longer flushes. APK: 12.7 KB, no `<uses-permission>` at all. Peer UID over `adb forward` = 2000; setup preserves other services; teardown restores the secure settings byte-for-byte. Not measured: wireless adb (needs `adb tcpip` on the user's network). Not yet verified: that a non-shell app uid is rejected (M2, via the debuggable test app's `run-as`).
   Original scope:
   - Gradle project;
   - a service with a socket, `ping` and the peer-UID check;
   - Python: chromectl core port, `device.py`, `setup`/`teardown`/`doctor`/`ping`.
   - **Measure the round trip**: raw socket RTT over USB and over wireless adb, a cold `droidctl ping` end-to-end, and `-X importtime`. These numbers decide the Go/Rust gate and the settle defaults.
   - Write `android/agent/PROTOCOL.md` (the language-neutral device contract).
   - Verify on the phone: adb enabling on Android 13+, peer UID = 2000, TalkBack/other services preserved.
2. **Raw tree: done 2026-09-27.** Device `tree` (all windows, compact schema, per-dump handles, 2 s budget with a `degraded` fallback, `gen` counter); `dump-fixture`; 11 real-app fixtures and 90 test-app fixtures. Steady-state dumps 40–70 ms on the device. The test app (83 scenarios, DTA ground truth, window title `s:<name>`) is built. The hardened apps tried crash at start on this rooted phone with or without our service, so no fixtures of them. Known agent limits: `huge_tree` always exceeds the budget and `degraded` then returns the *previous* screen's tree; `slow_a11y` returns a rootless window without `degraded`.
   Original scope:
   - device `tree` plus handles;
   - `dump-fixture` to capture real trees from your apps and from the test app;
   - build the test app skeleton, scenario registry and DTA logging, plus scenario groups 3–5 from TESTAPP.md;
   - `make fixtures` for golden trees and snapshots.
3. **Snapshot: done 2026-09-27.** 41–463 tokens per real app screen, test-app screens ≤254 (estimates at 3.5 chars/token); 12–40× smaller than raw JSON; spatial adds 3–8% over flat. 202 goldens, each reviewed. Defaults stay provisional until the spatial A/B.
   Original scope: **Snapshot, test first**, against fixtures: tokens <2k per screen, expected lines (row merge, hint/empty, bars clipped, collection counts, custom actions).
   - Spatial layer: regions, row grouping, grid tables, inferred labels. Golden `.snap.txt` files cover the TESTAPP group 8 scenarios.
4. **Resolver: done 2026-09-27.** 10 real before/after pairs from the test app; 242/242 refs resolve to themselves, 0/1250 cross-screen attempts on real apps resolve. Refs carry their visual-row context to separate repeated labels.
   Original scope: **Resolver, test first** on fixture pairs: scrolled, reordered, a different screen with a look-alike OK, a moved element.
5. **Actions: done 2026-09-27.** Device `act`/`gesture`/`global`/events/waits (protocol 2); host tap policy, type ladder, scroll, custom actions, settle/diff. Counter `act`+settle 321 ms on the device, `tap`+settle 302 ms in-process (budget <500), cold `droidctl tap` 414 ms; `clicked_event` 10/10; gesture taps at node centres 5/5 under the 1080x2220 override. The fallback policy was changed by measurement (see Actions → tap). e2e: 17/17 with DTA ground truth.
   Original scope:
   - device `act`, `gesture`, `global`, events, `wait_idle`;
   - host tap policy, type ladder, scroll, custom actions, settle/diff.
6. **Daemon and MCP: done 2026-09-27 (host side; real-phone numbers pending).** With a fake agent: CLI → daemon 34.3 ms total (≈7 ms over the 27 ms Python floor; budget <35), resident call 0.33 ms, resident cache-hit snapshot 3.5 ms (budget <5), cache hit rate 0.99. MCP: 12 tools generated from the registry, MCP Inspector CLI passes (14 since 2026-12-13: `doctor` and a read-only `diagnose`; every tool annotated; `DROIDCTL_MCP_TOOLS` trims the list; 15 since 2026-12-14: `crashes`). The Go thin-client gate stays open: Python boot (27 ms) is the largest host cost.
   Original scope: **Daemon:** `droidctl daemon` (ported from chromectl `daemon.py`, with structured results, per-device locks, version handshake and idle exit), a permanent subscription, the dirty-flag tree cache, the thin `client.py` with auto-start, `serve --stdio`, `Client`, `watch`, and `DAEMON.md`. Measure cache-hit vs miss, then decide on the Go thin client.
   - **MCP:** `droidctl mcp` (official SDK, tools generated from the registry, image `shot`, `--install` helper), validated with MCP Inspector plus a stdio e2e test.
7. **Extras: done 2026-09-27.** `shot` (screencap fallback on API 28, `--marks`, `--crop`; marks align at 1080x2220), `--geo`/`--map`/`where`, spatial locators, `wait`, `run`, `logs`, app commands, `type --stdin`; test-app groups 1, 2 and 6 exist. Toasts in the snapshot header landed with the e2e work (`bc28043`: in-process and via the daemon, `tests/test_toast.py`).
   Original scope: **Extras:** `screenshot` (+ `--marks`, `--crop`), spatial opt-ins (`--geo`, `--map`, `where`, spatial locators), toasts in the header, `wait`, `run`, `logs`, apps commands, `type --stdin`; test app groups 1, 2 and 6 (timing, security/occlusion, windows).
8. **Docs and release: done 2026-09-28** (the spatial A/B found no layout difference at ceiling; spatial stays provisional, see Open questions). README (daemon section, CLI vs MCP, security wording, measured benchmarks), AGENTS.md and SKILL.md with generated tables and drift tests, `skill print|install`, NOTICE, `make dist` (the wheel carries the APK). **Distribution (user decision 2026-09-28): like chromectl, `pipx install git+https://github.com/unh00k3d/droidctl.git`, then `droidctl setup`.** The prebuilt APK is committed so a git install needs no Android SDK; `make apk` records a hash of the agent sources next to it and `tests/test_packaging.py` fails on a stale APK. Pillow and the MCP SDK are regular dependencies; adb falls back to the binary adbutils ships, and droidctl starts an adb server when none runs. Test-app group 7 and the scenario coverage gate (`tests/test_coverage_gate.py`: every scenario has an e2e test or fixture) landed in `bc28043`; tap accuracy vs a mobile-mcp-style baseline in `3830da6` (see Verification). The full spatial A/B ran 2026-09-28 (see Open questions).
   Original scope: **Docs and release:** README (including the Background daemon section and CLI vs MCP guidance), AGENTS.md, SKILL.md, DAEMON.md, benchmarks (latency, tokens, tap accuracy vs mobile-mcp, the spatial A/B that decides layout defaults), packaging (APK bundled in the wheel); test app group 7 (device-level) and the scenario coverage gate.

9. **Agent guidance: done 2026-12-14** (spec and plan under `.superpowers/sdd/2026-12-14-agent-guidance`). Results name the next command (`CRASH_HINT` when an action lands on the home screen, via `Session.home_pkg`; logs after a handled click); `tap --scroll` fixed at a list end; `droidctl guide <topic>` (source `droidctl/guidance.py` + `droidctl/guides/*.md`); four Claude Code skills (droidctl, droidctl-debug, droidctl-proxy, droidctl-ios) installed by `setup` into `~/.claude/skills` (opt out `--no-skills` / `DROIDCTL_NO_SKILLS=1`, never over the user's edits); MCP instructions plus a `guide` tool and topic resources; AGENTS.md agent sections generated (`scripts/gen_docs.py`). Measured on the SM-N950F (API 28):
   - `setup --json` installed the four skills; the second run reported all four `current`. `cmd package resolve-activity --brief -a MAIN -c HOME` returned `com.sec.android.app.launcher/.activities.LauncherActivity`.
   - **The crash hint does not fire on this phone.** In the test app's `crash` scenario `tap Crash` returns `performed:false` with the "not tapping by position" warning, but the screen read right after the crash is `com.android.systemui` (no app tree), not the launcher, so `post.pkg == home_pkg` is false and the `droidctl crashes --pkg` hint is missing (2/2 clean runs; the launcher is resumed a moment later). `droidctl crashes --pkg dev.droidctl.testapp --since 2m` does list the crash (pid, "deliberate crash", stack). Open: also fire the hint when the post screen is systemui/no-tree and the pre app is gone.
   - `tap --text "no such row zzz" --scroll` on `long_list` ends `not-found` after 15 scrolls (not `internal`).
   - Tests: 1314 passed, 4 skipped (unit); the wheel carries `droidctl/guides/{core,debug,proxy,ios}.md` and no `droidctl/SKILL.md`. e2e: 5 failures and 1 error, none from this work: 2 failures and 1 error in `test_backend_b.py` fail identically at 21808a5 (before this work) and leave `enabled_accessibility_services` null until `droidctl setup`; `test_group0::test_an_app_uid_cannot_talk_to_the_agent` and `test_group1::test_splash_warns_tiny_tree_then_wait_finds_home` passed on a rerun; `test_real_apps::test_sahibinden_snapshot_scroll_back` (a third-party app) never reached its home screen. An earlier full e2e run had 14 failures, which passed when rerun alone, so treat the e2e suite as phone-state sensitive.
   - The agent benchmark for this work is deferred (spec section 9).

### iOS milestones (spec `IOS.md`, code plan `IOS-INTEGRATION.md`)
- **I1: runner + transport + snapshot on the iPhone: done 2026-10-21** (iPhone 12, iOS 18.7.8, Xcode 26.2, free team).
  - **Pieces:**
    - `droidctl/ios/transport.py` (usbmuxd client, no iproxy);
    - `devices.py` (devicectl);
    - the ObjC runner in `droidctl/ios/xcode/` (agent protocol: ping, tree, gen, current, events/subscribe, screen_state, gesture, launch, global home, quit; the lock guard on input);
    - `runner.py` (build per team, detached start, adopt, build-ID check, typed start errors);
    - `mapping.py` (R1–R8 plus alerts as dialogs, keyboard as the IME window, one web view, slider ranges, overflow-based scrolling);
    - `client.py` (`IosClient`, an `AgentClient` over usbmux);
    - the guided `setup` (`ios/setup.py`).
  - **Wiring:** `devices` lists iPhones by UDID (no adb needed for an iPhone alone), backend `ios` is chosen by the UDID, and the daemon opens its extra links through `device.open_client`.
  - **Measured:**
    - runner start → first ping 5–6 s;
    - adopt through the daemon 0.74 s cold;
    - auto-start of a stopped runner on the next command 8.9 s;
    - cached daemon snapshot < 300 ms (e2e). *Correction (I2): the I1 e2e helper ran `python -m droidctl`, which is always in-process, so this was not a daemon number. Fixed in I2; the e2e now uses the console script and passes through the daemon.*
  - **Snapshots** (dump ms / nodes → elements, tokens):

    | screen | dump | nodes | elements | tokens |
    |---|---|---|---|---|
    | Settings › General | 148 ms | 151 | 13 | 148 |
    | test app | 460 ms | 1060 | 25 | 219 |
    | in-app alert | 70 ms | 48 | 4 | 53 |
    | keyboard up | 477 ms | 1125 | 19 | 201 |
  - **Tests:** 46 unit tests (`tests/test_ios_*.py`) on real runner trees (`tests/fixtures/ios-runner`), real devicectl JSON and real xcodebuild logs; 5 e2e tests (`tests/e2e/ios`, `DROIDCTL_IOS_UDID`) pass on the iPhone.
  - **Found while building it** (details in `IOS.md`):
    - `IsVisible` in a whole-app snapshot hangs it (> 10 s); it was dropped.
    - The runner works without a host app (one app slot).
    - A free team can install only **3 apps per device** (now measured, with `setup` handling it).
    - A pending passcode prompt makes the start fail with "Timed out while enabling automation mode" while devicectl says unlocked.
    - The runner app runs in a 320×480 compatibility mode, so the screen size comes from the app element.
    - Each node's UIKit class arrives as attribute 5004.
- **I2: actions: done 2026-10-21** (same phone; the S1 test app's DTA log as ground truth).
  - **Pieces:**
    - **Runner `act`:** `IsValid` → lock guard → enabled → an allowlisted AX action. A refused press becomes one touch, at the element's `VisiblePoint`, only after the hit-test check (else `occluded`, -32011).
    - **Runner text and keys:** `set_text` by setAttribute, `focus` by a checked touch, `ime_enter`/`type` by `sendString` (only with focus, else `not-focused`, -32012), `hide_keyboard` (the Return key's AX press).
    - **Runner settle:** both idle callbacks, re-armed by 1018 / 1031-shown, the 200 ms floor after AX scrolls, 100 ms quiet, 3000 ms cap. It settles `act`, `gesture`, `global home`, `launch`, `type` and `wait_idle`; `wait_change` wakes the host's `wait_for`.
    - **Runner tree:** marks the focused field (ResponderElement).
    - **`IosClient`:** turns any settle spec into the iOS rule; `wait_for` runs on the mapped tree.
    - **act.py:** `delivered` counts as handled, `back` taps the navigation bar's back button (UIKit's private back-button trait), `press enter` only, a new `hide-keyboard` command for both platforms, and adb-only commands → `unsupported`.
  - **Measured** (`bench/results/ios-i2-daemon.json`; 5 rounds through the daemon, each judged by DTA): **55/55 correct, every handler fired exactly once.**

    | action | via | settle ms (median) | command ms (median) |
    |---|---|---|---|
    | tap custom view / SwiftUI Button / web button | ax | 107–112 | 1085–1089 |
    | tap UIButton / UISwitch | touch | 669 / 405 | 1664 / 1390 |
    | alert open / OK | touch | 691 / 657 | 1278 / 1256 |
    | scroll down / up (AX page) | ax | 305 / 307 | 1298 / 1302 |
    | type 5 characters (set value) | set_value | 699 | 2417 |
    | hide-keyboard | Return key | 244 | 1235 |

    - The command time is mostly two whole-app snapshots of this 1,060-node screen (~450 ms each: one to resolve the locator, one after the settle).
    - A daemon cache hit drops the first: a tap on the custom view takes ~610 ms.
    - Settings screens snapshot in ~90–150 ms.
  - **The 200 ms AX-scroll floor is validated:** the settled tree showed the app's "scroll end" status in 5/5 rounds plus the e2e.
  - **Tests:** 16 new unit tests (`tests/test_ios_act.py`), 13 new e2e tests (`tests/e2e/ios/test_i2.py`); all 18 iPhone e2e pass.
  - **Found while building it** (details in `IOS.md` §11, §13):
    - Web elements report WebKit's WebContent pid. Idle requests sent there never replied, and they emptied the web view's tree (2/2). Settle and `front` now use the host app.
    - AX notifications arrive off the main thread (a settle crashed on a mutated log); the event state is locked.
    - The Return key is a `Button` with identifier `Return` inside the keyboard, not a `Key`.
    - A label change (`custom ax_activate` in the status label) posts no notification at all, so `gen` stays put; the settled snapshot still shows it.
    - Keyboard view controllers and keyboard-sound announcements flooded the event stream; they are dropped from reports (they still count for settle).
  - **Not done in I2:**
    - **The dedicated iOS test app** (number pad with and without Done, secure and masked fields) is blocked by the 3-app limit until the S1 apps go after the expiry test (2026-10-27).
    - **`set` on a slider:** there is no set-value; increment/decrement steps 10%. Unsupported for now.
    - **Landscape:** the point conversion is implemented but unverified.
    - **Secure fields:** unmeasured.
- **I3: teardown / doctor / renewal: done 2026-10-21** (same phone).
  - **`teardown -d UDID`** (`droidctl/ios/manage.py`):
    - stops the runner;
    - uninstalls droidctl's product runners, `dev.droidctl.r<8 hex>.runner.xctrunner` of any team, **and nothing else**;
    - forgets the phone's state;
    - lists what it does not undo: Developer Mode, the mounted disk image, the free team's Trust when the last app of the team goes, the certificate and profile;
    - `--keep-apk` keeps the runner installed. Measured: 26.6 s, mostly devicectl's uninstall.
  - **`doctor -d UDID`** is read-only:
    - checks Xcode (version and path), USB and pairing, Developer Mode and iOS version, the team, the lock, the runner build against the sources, the profile's expiry, the runner (answering, build, round trip), the Xcode/iOS pair, and the Mac's sleep and thermal state;
    - then lists teardown's disclosures;
    - takes 1.3 s with the runner down.
  - **Renewal:** `setup` re-signs the runner when its profile has expired or expires within 24 h. It drops the built products and lets automatic signing fetch a fresh profile. *Unverified until a real expiry (2026-10-27); unit-tested.*
  - **Safety fix:** the "earlier droidctl runner" rule that `setup` uses to free an app slot matched any `dev.droidctl.*.runner.xctrunner`, including the S1 research runner. It now matches only the product scheme.
  - **Found:** `pmset -g` shows xcodebuild, the runner's session holder, holding a sleep assertion, so the Mac stays awake while the runner runs. `doctor` reports it.
  - **Tests:** 12 unit tests (`tests/test_ios_manage.py`, real `pmset` output) and 2 e2e (`tests/e2e/ios/test_i3.py`: doctor green → teardown removes only the runner → `not-installed` → setup back in ~9 s). All 20 iPhone e2e tests pass (3 min 48 s).
- **I4: the rest of the command surface: done 2026-10-21** (same phone).
  - **Runner:**
    - `screenshot`: XCUIScreen, JPEG and scaling on the phone, turned to the interface orientation, crop in tree points.
    - `open_url`: XCUISystem `openURL:`.
    - `mark`: an NSLog line.
    - `launch` and `open_url` now wait until the hit-test shows the app in front, then settle. Launching from Safari otherwise settled on SpringBoard's transition (202 ms) or hit the cap.
  - **Host:**
    - `launch` (`--stop` = devicectl terminate, then launch; `--clear`/`--activity` refused);
    - `stop-app`, `apps` (`--all` adds system apps; `--filter` matches the name too), `install` (`.app`/`.ipa` via devicectl; refuses droidctl's own runner, whose replacement ended the running session);
    - `open-url`, `shot` (`--marks`, `--crop`), `mark`;
    - `logs` (`--pkg`, `--level`, `--tag`, `--marks`).
  - **`logs` design:**
    - The phone's syslog through `com.apple.syslog_relay`: lockdown StartSession with the Mac's pair record, then TLS. Our own usbmux transport, no libimobiledevice (`droidctl/ios/syslog.py`).
    - The stream is live only. The daemon keeps a 50,000-line ring, read only while droidctl is in use (60 s after the last command); without the daemon `logs` listens for 2 s.
    - **An open log stream keeps Xcode off the iPhone:** xcodebuild waited 60 s on "Device is busy (Connecting to iPhone)", 2/2. After repeated failures like that, CoreDeviceService sat at 95% CPU and every start was slow (42–62 s) until it was restarted (with the user's OK).
    - So the ring lets go whenever droidctl builds or starts the runner: an `xcode-busy` flag file any process sees. With it, a start during the ring took 5.3 s and CoreDeviceService stayed idle. A single 2 s read left no trace (start 5.1 s after it).
    - Crash reports are not collected yet.
  - **Home screen:** SpringBoard's status-bar window over the Home screen was classified as a dialog; it is `system` now.
  - **Measured through the daemon** (3 runs each):

    | command | ms |
    |---|---|
    | `shot` (585×1266, 78 KB) / with `--marks` | 111–148 / 127–180 |
    | `apps` | 362–377 |
    | `logs --pkg` (two devicectl lookups) | 938–998 |
    | `mark` | 2–3 |
    | `stop-app` | 765–1044 |
    | `launch`, app in the background / cold `--stop` | 1006–1468 / ~1670 |
    | `open-url` (Safari) | ~1100–1300 (once 3000 with `idle:false` while the page loaded) |

    The marks land on the elements (checked by eye on the test app).
  - **Tests:** 15 unit tests (`tests/test_ios_apps.py`, on real devicectl JSON and real syslog lines from the test app and runner) and 7 e2e tests (`tests/e2e/ios/test_i4.py`). **All 27 iPhone e2e tests pass in 1 min 39 s.**
- **Real apps, MCP and an easier setup: 2026-10-22.**
  - **Safari, driven like an agent** (e2e `tests/e2e/ios/test_real_apps.py`, 3/3 runs): address bar → type a URL `--enter` → wait for the article → tap a link → `back` → scroll.
  - **Mapping fixes it needed** (tests on real captures `safari_example`, `safari_wikipedia`):
    - The page's root, labelled with the page title and as big as the page, merged the whole page into one row: it is layout now.
    - Web landmarks ("banner", "navigation", "Contents, navigation") are containers, not text.
    - "Toolbar" and other bar labels are not text.
    - Safari's `BackButton` is the back button.
    - A full-screen web view proves it scrolls through its scroll bar ("Vertical scroll bar, 7 pages", now kept as `scrolls`).
  - **Runner change:** **AX page scrolls never move a WKWebView** (0/8: refused, or "ok" with nothing moved), so the runner declines them and the host drags instead. The drag rests 150 ms before lifting (no fling).
  - **Scroll settle in Safari:** the run-loop idle reply comes 2.5–2.7 s after a drag in Safari. The page really does keep changing for up to 2.4 s (lazy content, polled), so it stays.
  - **The real app**, read-only up to the welcome screen (nothing tapped but "continue"/"OK"; nothing saved): its launcher screen, info sheet and welcome screen read cleanly. One gap: the action after "continue" settled during the splash (the welcome screen came ~1 s later); `wait --text` covers it.
  - **MCP against the iPhone** (e2e): launch, snapshot, tap, type, `key hide-keyboard`, scroll, wait, shot (image block) and logs all work through `droidctl mcp`. The MCP guide and `key` now cover iPhones.
  - **Easier setup:**
    - The team comes from Xcode's own record of signed-in accounts (no certificate needed first; free vs paid known); with several, an interactive pick.
    - No Apple ID → setup opens Xcode.
    - Not paired → `devicectl manage pair` raises "Trust This Computer?".
    - Developer Mode off → AMFI "reveal" shows the switch.
    - Untrusted profile → setup opens Settings > VPN & Device Management on the phone (`prefs:root=General&path=ManagedConfigurationList`, verified on iOS 18.7.8).
    - The steps are numbered, and a README quick start lists the four moments the user is needed.
    - Any command re-signs a runner whose profile ends within a day, so the weekly free-team renewal needs nobody.
    - *Unverified on this phone (already set up): the pair prompt, the Developer Mode reveal, opening Xcode, the certificate created by `-allowProvisioningUpdates`, and the interactive team pick.*
  - **Lifecycle unit tests** (`tests/test_ios_lifecycle.py`, 37): the setup checklist (non-interactive stop with step/instructions/rerun, interactive "told once, carries on", the step timeout) and every step's branches (Xcode license/first launch, one or several iPhones, the pair prompt and Developer Mode reveal sent once, team, lock, signing, the app limit freeing only droidctl's older runners, the Settings page opened once); the runner's start against FakeRunner (our build, a stale build refused, trust and lock failures typed from xcodebuild's output, logs off the iPhone during the start), connect, build errors; teardown's Trust wording; doctor; and the syslog relay through a fake lockdown (StartSession → StartService → StopSession), the ring letting go for `xcode_busy`, staying off while idle, and stale flags. iOS unit coverage 56% → 81%; the rest are the devicectl/keychain subprocess wrappers, covered on the phone. Totals: 126 iOS unit tests, 1036 unit tests overall pass; iPhone e2e 29/29.
  - **Renewal was a no-op, fixed:** a forced re-sign 6 days before expiry embedded the same cached profile (Xcode keeps a valid one). Now: one re-sign per profile in its last day, "renewed" only when the profile UUID changed, and after expiry a re-sign on each start or `profile-expired`. Whether Xcode issues a new profile after expiry is checked 2026-10-28 (IOS-HANDOFF.md §7.1).
  - **Error kinds:** `signing`, `not-trusted`, `profile-expired` were raised but not registered (so missing from AGENTS.md); registered, and `test_docs` now fails on any unregistered kind.
  - **On the phone** (`tests/e2e/ios/test_setup_fresh.py`, 4): the AMFI reveal, an honest re-sign, setup from an empty home (30 s), interactive setup under a pty.
  - **The dedicated test app** (`ios/testapp`, `scripts/ios_testapp.py`): built, runs on the simulator; its Forms e2e (`test_testapp_forms.py`, 5) waits for a free slot.
  - Totals: 1039 unit tests pass; iPhone e2e 33 pass, 5 skipped (Forms).
- **A second real app (a third-party test build): 2026-10-26.** Driven read-only through every tab, detail pages and their tabs, search, a login screen and an overlay; no login, no transactions. CLI, daemon and MCP. Eight bugs found and fixed (rules in `IOS.md` §9.4c):
  - **A system prompt broke the session:** the location prompt's view service (270x180) was cached as the screen size for the runner's life: no prompt buttons, `dialog=no`, a squashed screenshot, every later hit-test at the wrong centre. Now only a frame filling the screen is the screen, SpringBoard is read with a view service in front (title and buttons, a dialog), and `launch` accepts a system alert (it timed out).
  - **Wrong tap by position:** `tap --text "A"` opened "B" (a cell labelled "A, B, C", touched at its centre); a list row's centre was one of its price boxes. R9 makes each text its own target, touched where it is: all three cards then opened their own screens, the detail tabs and the sector rows too.
  - **False `occluded`:** the app's AX hit-test answered "Empty list" (a table under the button) for "Next", and the neighbouring tab for a tab button (deterministic, 6/6). The assertion now passes for an empty scroll container, an ancestor of the target, or an answer whose own frame isn't at the point (`hit_test` says which); a real cover still fails (a hidden tab button stayed `occluded`).
  - **`back` found no back button** (custom `arrowBack`, `nav back`): back-like leading navigation-bar buttons count.
  - **Presented sheets were not dialogs** (`dialog=no` over the app's verification sheet): a `UIDimmingView` presentation is a modal window.
  - **Noise:** blank `button … component?` wrappers (R10) and a hidden "Button" in every action row (R11) are gone.
  - **Setup after `teardown`** asked for a sign-in while Xcode's command-line builds see no Apple ID: teardown forgets the phone's team. A signed-out team whose profile is valid and not due now signs, from droidctl's build or Xcode's own profile cache (`setup.cached_profile`); a rebuild after a runner change signed that way (the runner was rebuilt 5 times that day).
  - Totals: 1061 unit tests pass; iPhone e2e 33 pass, 5 skipped (Forms).
- **Moving quickly through three real apps: 2026-10-26.** Test and dev builds of third-party apps (pre-login: settings, splash, pop-ups, welcome, a calculator with a full form, the login form read-only, a story view; two languages) and the second app again, every step timed through the daemon. Rules in `IOS.md` §9.4c and §11:
  - **Typing was silently lost on formatted fields:** set_value changed an amount field's shown value, not the app's model; it emptied when editing ended. `type` now uses keys first (focus, delete, type, read back), set_value as the fallback.
  - **`hide-keyboard` destroyed input on a number pad** (a typed newline cleared the field) and reported success with the keyboard up (`hidden: 0` read as success). Now `unsupported` with a hint, and judged on the screen.
  - **Waiting by hand after taps:** a spinner the action brought up, a splash, and a push read mid-way are now waited out in the same command (bounded): 1.0 s, a login 1.3 s, a detail page 2.7 s.
  - **A story view read as SpringBoard** (nothing accessible at the centre): more probe points for the front app.
  - **Not dialogs:** an app-drawn pop-up card (backdrop + floating card) is now one; `back` under a dialog names its buttons.
  - **A dev build:** custom switches exposed as buttons (R12), a read-only text view shown as an input (R13).
  - **`type --text Label`** matching a form row and its input picks the input; a stale handle (a table reloaded per price tick) is re-resolved once.
  - **Speed:** an action resolves on the last tree while the runner's `gen`/`dump` are unchanged (skips a 250–460 ms read), state saved in one write. Per step on static screens ~0.8–0.95 s, of which droidctl ~150 ms and the settle (iOS's push animation, the touch) the rest; on the second app 1.0–2.2 s, mostly its own network loads.
  - Totals: 1069 unit tests pass; iPhone e2e 33 pass, 5 skipped (Forms).
- **Logged in to the second real app: 2026-10-26.** With a test user the user provided, droidctl logged in and went through every tab and their sub-screens, read-only. Per step, in one command: tabs 1.3–1.6 s, sub-screens 1.0–2.1 s (one 3.2 s), back 0.8–1.1 s, a detail page 5.0 s of which 3.7 s its server; login 5.5 s of which 4.3 s the server. Fixes:
  - **A self-submitting field** (6 digits) left the screen as the last key went in: `type` said `not-found` and its fallback could have typed again. Now `ok` with a warning, never retyped.
  - **A late push:** a list's rows idled >100 ms between the touch and the push and answered "unchanged"; a delivered tap that changed nothing now reads again for ≤1.2 s (one command, 1.9 s).
  - **A spinner inside a table cell** (row "In progress") counts as a loading spinner (seen once, not caught live again).
  - Agent docs: a full iPhone section in AGENTS.md and SKILL.md; iOS behaviour in the command help.
  - Not droidctl: the app's test backend failed for a while ("Check your internet connection"); after a USB drop CoreDeviceService sat at ~100% CPU and every devicectl call (so `launch`/`apps`) timed out, while taps and snapshots kept working.
- **I5:** not started (`IOS-INTEGRATION.md` §6).

**Verification status (2026-09-27).** Everything above was verified on one device: the SM-N950F (Android 9 / API 28, rooted, USB passthrough into a VM). The API 30+ paths are **implemented but unverified**: device `takeScreenshot` (API 28 uses the host `screencap` fallback), `ime_enter` (API 28 uses `input keyevent 66`), `stateDescription`, `getUniqueId` (resolver tier 1), Android 13+ restricted settings, and API 34 `accessibilityDataSensitive`. Don't claim they work until they run on an API 30+ device or the (deferred) API 35 emulator.

**On-device checks of the 2026-12-13/14 batch (SM-N950F, API 28; ground truth from DTA, not droidctl):**
- Verified live 2026-12-14:
  - `run --secret`: the password field's DTA `text` event got the exact value (len 13, one event) while
    `run --json` and `daemon.log` held 0 copies of the sentinel.
  - `teardown` with `proxy on`: proxy-app's `status` and profile list were identical before `proxy on` and
    after a full teardown; droidctl-pt gone. It found a real bug first (fixed, see below).
  - `snapshot --system`, then `back` / `scroll down`: no system-bar element listed as removed.
  - `unconfirmed`: a tap into `ui_hang` timed out; the next tap failed `unconfirmed`; DTA shows exactly one click
    per sent tap (2 for 2); a `snapshot` cleared the record (state.json), and in the 12:08 run the tap after a
    `snapshot` was sent (DTA click, the deliberate crash).
  - `expect`: on `toggle`, `--checked`/`--unchecked` agreed with DTA's `state` before and after one tap (n==1);
    `--disabled` held on `disabled_then_enabled`, `--enabled --timeout 6` passed at 2.4 s, matching DTA `enabled`;
    `--gone` on an absent and a present label.
  - `crashes`: the pid of the test app's DTA click line equals the record's after `logcat -c` (e2e
    `test_crash_is_reported_…`); all 35 crash/ANR/native entries on the phone parse (dumpsys counts 35),
    0.5 s per call; MCP call verified.
- Found and fixed while verifying (2026-12-14):
  - **Stale proxy record:** `proxy on` preferred a stored record (droidctl-pt's tag / state.json) over the
    user's current selection even when droidctl-pt was no longer selected, so teardown put `prep` back over the
    user's `test`. A stored record now counts only while droidctl-pt is selected or running; `off` keeps a
    newer selection of the user's; with no droidctl-pt on the phone a state.json record is stale and dropped.
    (The user's selection was put back by hand.)
  - **Moved adb forward:** waits and the cache's gen check open new connections to the session's port; after
    the forward was re-made (an e2e run) they were refused while the old main connection still answered, so the
    next `launch` failed `connection`. A refused new connection now reconnects the session and retries once.
- Still open:
  - `run --secret` on a field that refuses set_text skips the paste (unit-tested only).
  - `crashes`: an ANR of the test app's own (`ui_hang` plus key events produced none: Samsung waited out the
    10 s hang; the parser is tested on real `system_app_anr` entries, same writer); API 30+ formats.
  - e2e 2026-12-14 (Android, no Backend B; e2e runs the CLI in-process, so the daemon paths are covered by the
    manual checks above): first run 96 passed, 1 xfail, 1 skip, 11 failed. `test_actions.py`'s first 10 tests
    timed out waiting for the test app's window; they ran right after two quick manual crashes of the test app.
    A clean full rerun: 107 passed, 1 xfail, 1 skip; only `test_sahibinden_snapshot_scroll_back` failed (the app
    opened on its "rate this app" dialog; environmental).

## TODO
- [ ] **Id-less, label-less nested lists can't be re-resolved by ref** (found 2026-10-08 on a Galaxy S25, API 35, Backend B, in a hardened app's home screen). Three RecyclerViews, the main list and two nested inside it, have no resource id, no label and an empty `ctx`; the screen has a live ticker, so `gen` changes every second and the tier-0 fast path never applies. A ref from a snapshot one second old (`scroll down 10`) fails as `ambiguous` between all three, and each snapshot renumbers them. Their tree paths do differ (`[0]`, `[0,7]`, `[0,8]` under the pager's id), but `class+path` is off inside adapter lists by design (recycled rows, android_world's "never by index"). Options to weigh: identity by contents for containers (the labels of their first items: content, not position, but a scrolled list's contents change); allow `class+path` for containers (not rows) whose path stays the same between two snapshots on a proven-same screen; or take the fast path when only text changed (`gen` changes, but the handle and the skeleton don't). Must stay "unique or a typed error, never a guess". Workaround meanwhile: `scroll down` (main list) or a locator (`--role list --below "TEXT"`). Needs a test-app scenario that reproduces it (nested id-less RecyclerViews plus a ticker) before any fix, since its real-app fixture can't be committed.
- [x] **Fixed 2026-12-13: a diff after `snapshot --system` lists the system bars as removed** (the state now saves `system`; actions, refs and `wait` build like it until a plain `snapshot`; test on the real `real-settings-main` fixture) (found 2026-10-08 on the Galaxy S25). `snapshot --system` saves the state *with* the status/navigation bar elements; the next action builds its post-action snapshot without them (`S.build(tree)`, no `system`), so `S.diff` reports every system element as `-` (the first `back` after it printed `- text "10:52"`, `- image "…bildirimi:"`, …) and buries the real change. Fix direction: save whether the state was built with `system`, and build the post-action snapshot the same way (or leave system elements out of the saved `lines`). Test: a real fixture with a status bar, `--system` snapshot, then an action whose tree is unchanged → `unchanged`, not a list of removals.

## Open questions and decision gates
| question | decided by | when |
|---|---|---|
| ~~Does peer-UID auth work (adbd = uid 2000) on the user's phone?~~ **Yes** (peer_uid 2000 on the SM-N950F, 2026-09-27); rejection of an app uid still to be shown in M2 | on-device test | M1 |
| Can adb enable our service on Android 13+ despite restricted settings? | on-device test (**not possible on the Android 9 dev phone**; the API 35 emulator is deferred, so this stays open) | before v1.0 |
| Do a11y bounds, gesture coordinates, `screencap` and `--marks` agree under a display-resolution override (dev phone: 1080x2220 over 1440x2960)? | on-device test | M1/M7 |
| Do the M1 on-device checks hold on a **stock, unrooted** phone? (dev starts on a rooted phone, where custom ROMs and Magisk/LSPosed can change settings, SELinux and a11y behaviour) | re-run the M1 checks on a stock device | before v1.0 |
| Real socket RTT (USB and wireless), tree-dump time, settle time → settle defaults | `bench` | M1, M5 |
| ~~Port the thin client to Go?~~ **Not for v1 (decided 2026-09-28).** A warm CLI call costs 34 ms (27 ms of it is Python's own start, `bench/results/m6-daemon.json`), against ~300 ms for tap+settle on the device and 4–5 s per agent step in the spatial A/B (model turns): client boot is ~1% of a step. Distribution is a pip wheel carrying the APK, so single-binary is not needed yet. Reopen if a single binary becomes a requirement | client boot share of per-step time; distribution needs | M6 / v1.0 |
| Which spatial layers are on by default? `--map` useful at all? | spatial A/B | M8: **reduced run done 2026-09-27** (claude-sonnet-5, 10 tasks × flat/spatial/marks × 1): flat and spatial tie at 10/10 (after fixing the test app's `duplicates` Delete, which never removed its row, and re-running `delete_item7`); spatial 35 vs 37 calls and −8.7% input tokens, so it stays the **provisional** default on cost grounds, not proven benefit; `shot --marks` +42% tokens, no success gain → opt-in. Per-layer ablations, `--geo`, `--map` and a 2nd model still unmeasured (`bench/results/spatial-ab.json`). **Full Sonnet run 2026-09-28** (9 variants × 10 tasks × 3 runs; `spatial-ab-full.json`, then `spatial-ab-full-2.json` after fixing the two droidctl defects that first run exposed, see Resolution 5 and Actions → tap): **270/270 success, 0 wrong taps, no measurable difference between layouts** (flat 78 calls, spatial 80 at +2.6% tokens, ablations 81–85, `--geo` 81, `--map` 86, `--marks` 82 at +14.2%); the tasks are at a ceiling for this model. **Decision (user, 2026-09-28): spatial stays the provisional default**; `--geo`/`--map`/`--marks` opt-in. Open: harder tasks and a second (weaker) model |
| Incremental tree mirror worth it? | cache-miss cost after changes | after M8 |
| ~~`click_no_event` views: acceptable double-trigger risk of the fallback?~~ **No**: measured n=2 on the SM-N950F, so auto never falls back after `performed:true` (see Actions → tap) | TESTAPP `click_no_event` results | M5 |
| Accessibility-tool flag vs Play policy (only matters if we ever publish to Play) | policy check | before any Play release |
| ~~Build the UiAutomation/`app_process` fallback backend?~~ **Built 2026-09-28** (user decision): the same APK pushed, not installed, run by `app_process`; kept warm by the daemon's connection with a 10 min idle exit; events via `setOnAccessibilityEventListener` (see "Device backends → As built"). API 29+ unverified | demand + the design in "Device backends"; measured need on apps that hide from an enabled a11y service (a production banking app, 2026-09-27) | done |

## Future work (out of scope for v1)
- **iOS: shipped** on real iPhones (merged 2026-11-10) with droidctl's own XCTest runner, not idb/WebDriverAgent (see IOS.md, IOS-HANDOFF.md). Left: the simulator (I5).
- **WebView → chromectl handoff:** forward `webview_devtools_remote_<pid>` and drive debuggable WebViews with chromectl's CDP commands.
- **Incremental tree mirror** and a **frame stream** (scrcpy-style) for instant `shot` and a live browser viewer (the only place WebSocket makes sense).
- **`layout-check`** QA audits (overlap, clipping, offscreen, touch target < 48dp).
- **Fallback backend: built** (see "Device backends → As built"). Left: verification on API 29+ and on a stock phone.
- **Context management for long tasks** (discussed 2026-09-28; **deferred by user decision 2026-09-28** until they have tested droidctl in production and seen how much long sessions slow down or degrade): the daemon keeps a `trail` (screens visited, actions) and agent `note`s and prints one compact line per result, so harnesses can drop old screen dumps. opencode plugins can stub old tool outputs before every model call (`experimental.chat.messages.transform`, verified in its source); Claude Code hooks can rewrite each new result (`PostToolUse` `updatedToolOutput`) but not earlier ones, so a plugin there pairs the trail line with a driver subagent; custom harnesses can use the API's `clear_tool_uses_20250919` context editing. Decide by a long-task (30+ step) benchmark.
- **Single-binary distribution** (Go, APK embedded) if the gate says so.

## Licensing
- **Artemis (Apache-2.0):** port with attribution in NOTICE. This covers the scoring thresholds and the helper design; our APK is written fresh in Kotlin, with Artemis's Java as reference.
- **droidrun Portal APK (AGPL-3) and mobilecli (unclear license):** ideas only, no code.
- **Our license:** MIT.

## Verification
- **`pytest`:** snapshot and resolver tests offline on golden fixtures (test app + real apps), plus the drift tests. e2e against the test app's scenario matrix (TESTAPP.md) when `DROIDCTL_SERIAL` is set; ground truth comes from the app's `DTA` logcat events, not from droidctl output. A coverage gate fails if any scenario lacks an e2e test or fixture.
- **e2e on the phone:**
  - `setup` leaves existing accessibility services on;
  - `snapshot` on Settings is short;
  - `tap` on a row gives `changed:true`, `method:"action"`;
  - a toggle is tapped exactly once;
  - swipe-to-delete works via `action "Delete"`;
  - Unicode `type` reads back correctly;
  - a stale ref after navigating gives `stale-ref`;
  - `teardown` restores the original settings.
- **Daemon:** auto-start notice exactly once; `--no-daemon` leaves no process; version-mismatch restart; sandbox fallback to in-process; two devices don't block each other.
- **MCP:** MCP Inspector passes; stdio e2e (initialize → tools/list → tools/call) against the test app; tool list == command registry.
- **Budgets** (see Performance) are asserted from `bench.json`.
- **Benchmark** (in the README):
  - raw dump vs snapshot tokens;
  - per-call latency;
  - tap accuracy over ~50 taps across testapp and real apps (rows, icon-with-child-text, Compose, custom views), compared against mobile-mcp;
    **Re-measured 2026-09-28 on agent 0.4.2:** `tap REF` 52/52, locators 50/52 (2 genuinely ambiguous refusals), baseline 52/52, 0 wrong targets. Median time per tap: ~750 ms when the tap changes nothing (the 600 ms first-change wait), ~390 ms when it does; baseline ~2.6 s.
    **Measured 2026-09-27** (`bench/results/tap-accuracy.json` history, 52 targets): `tap REF` 50/52, locators 41/52 (11 typed refusals, 0 wrong), mobile-mcp-style dump + centre tap 52/52; no method hit a wrong target on these static targets. Two locator bugs found and fixed afterwards (not re-measured): `--desc` ignored descs merged from a child; spatial anchors had to equal the whole merged row label. One `tap REF` miss was a socket closed by an external UiAutomation client (`uiautomator dump`) unbinding the service; the host now retries read-only requests after such an unbind and reports actions as `connection` + `maybe_performed`, never resending them.
  - the spatial A/B (see Spatial layer), which decides the layout defaults.

## Prior art (details in research/)
- **Artemis:** clipping and bar detection, `precondition_xml` scoring, helper APK install/enable flow.
- **droidrun/mobilerun:** 10% visibility rule, tap-blocker geometry, text-input ladder, degraded snapshots. Also its pitfalls: overwriting a11y settings, leaking the IME, fixed sleeps.
- **mobile-mcp:** line format. Its failure modes are what we design against: dp vs px scaling, top-left coordinates, positional refs, no verification.
- **Maestro:** exact-match resolution, `isVisible` hit-test, settle.
- **agent-device:** ref expiry, settle timing, Compose desc-on-child.
- **appium-mcp:** ordered unique locators.
- **android_world:** never guess by index; a11y proto schema.
