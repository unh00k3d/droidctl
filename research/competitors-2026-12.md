# Competitor comparison and improvement plan (December 2026)

Collected 2026-12-07 by a research workflow:
1. A self-profile of droidctl, built from AGENTS.md, README.md and PLAN.md.
2. A web sweep for tools not in the September reports.
3. Delta reads of the September tools (`repos-a.md`, `repos-b.md`, `artemis.md`, `ios-*.md`).
4. A synthesis.
5. A check of every proposal against this repo's code.

Competitor numbers are **the tools' own claims** unless marked measured. droidctl's numbers are measured, on one phone (SM-N950F) and one iPhone 12.

Per-tool detail (versions, what changed since September, ideas, primary sources): [competitors-2026-12-profiles.md](competitors-2026-12-profiles.md).

## Tools covered

**Updated since the September reports:**
- droidrun/mobilerun (with Portal, mobilerun-core and mobilerun-ios)
- minitap mobile-use
- mobile-mcp / mobilecli / mobilewright
- Google Artemis
- uiautomator2
- android_world
- Maestro (with Maestro MCP)
- callstack agent-device
- idb / WebDriverAgent / Appium (with appium-mcp)

**New:**
- Google Android CLI (`android layout|input|screen`)
- Block Trailblaze
- CursorTouch Android-MCP
- Sentry MobileBuildMCP (formerly XcodeBuildMCP)
- AXe
- ios-simulator-mcp
- InditexTech mcp-server-simulator-ios-idb
- Midscene.js
- Open-AutoGLM
- Mobile-Agent v3.5 / GUI-Owl
- Arbigent
- BrowserStack MCP

**Found but not profiled** (over the cap): Revyl CLI, TestMu AI KaneAI.

## Comparison matrix

| Tool | Snapshot / tokens | Refs vs coords vs vision | Action verification | Waits / settle | Text input / IME | iOS | Setup friction | Latency | CLI / MCP / batching | Logs / proxy | Licence |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **droidctl** | Spatial text, refs, non-default annotations only; 41-463 tok/real screen (median 166), 12-40x below raw JSON (measured) | Element-first; refs are re-resolved locators, stable on one screen; typed refusal, no position guessing; coords only via --point/gesture or event-gated fallback | Diff in every result (changed/new_screen/diff/toast/events/method), handled/maybe_performed, type read-back, --expect-change | Event-driven settle (150 ms quiet, 600 ms first-change), device-side waits, watch, between_calls | SET_TEXT > clipboard (restored) > adb input; read-back; never switches IME; passwords never via clipboard | Real iPhone iOS 17+, free teams, Mac or Linux w/o Xcode; no simulator yet | pipx + `setup`; 52 KB APK in wheel (no `<uses-permission>`), no SDK; teardown restores byte-for-byte | tap+settle 302 ms in-proc, 390-750 ms warm CLI, cached snapshot 3.5 ms resident (measured, 1 device) | CLI --json everywhere, skill, MCP (12 tools), daemon, `run` batching | logcat/syslog, marks, watch; per-app VPN proxy w/ owner restore | MIT |
| droidrun/mobilerun | Indexed every-node list with bounds; no token figures (est. much larger) | Index into last list -> stale centre -> coord tap; vision mode w/ model coords | None (dispatch=success); Portal IME read-back only | Fixed 1 s sleep | Own IME (switch, not auto-restored in core) + SET_TEXT | Yes (closed-source mobilerun-ios, simulator, cloud) | pip + setup; core-local still overwrites a11y list | Not published | CLI/TUI/Python; no local MCP server; skill plugin | None local; cloud SMS etc. | MIT/Apache Python; Portal AGPL; iOS closed |
| minitap mobile-use | Full u2 XML as JSON + screenshot (~15-20k tok est.) | Bounds-centre first, then id/text | None | wait tool (sleep) | u2 FastInputIME toggled per call | Simulator only (idb) | pip + adb + LLM key; uninstalls Maestro | Not published | SDK/CLI; minitap-mcp 2 high-level NL tools | None | Apache-2.0 |
| mobile-mcp / mobilecli / mobilewright | Indented tree `@eN [role] "label"`, non-default states, values; no token figures | Positional refs, no staleness tracking; coords or ref | None; mobilewright `expect` | No settle; `delay` batch step; mobilewright auto-wait | `io fill` SET_TEXT; clipboard paste for non-ASCII; no read-back | Sim + real (own XCUITest runner, Mac + profile) | npx; auto-install into MCP clients; telemetry on | Not published | ~36 MCP tools, batch, Go CLI daemon, skill, codegen | Device logs, crash reports, recording; no proxy | Apache (mcp, mobilewright); mobilecli FSL (ideas only) |
| Google Artemis | Flat labelled list, 0-1000 bounds + screenshot (~600-1300 tok est.) | Index -> cached centre -> input tap; safety net in Pro | Pro pre-action safety net + checker; no post-action effect | Fixed sleeps | Clipboard paste / ADBKeyboard / input text | No | start.sh installs much; helper APK w/ INTERNET | Agent 3-5 s (Flash) /step claimed | CLI + 5 high-level MCP tools; mobile_diagnose | Logcat for IDE, video | Apache-2.0 |
| uiautomator2 | Compressed XML / u2cli indented tree; no refs | Selectors/XPath -> live centre coords | None beyond selector waits | Server-side waits; no settle | set_text; send_keys switches IME, never restores | No | pip; pushes jar/apk; holds UiAutomation | Not published | Python + u2cli + skill; no MCP | Toast only | MIT |
| android_world | Pruned pseudo-JSON dicts (~35-50 tok/element est.) | Positional index re-applied to new list (retarget bug) | Task-level evaluators only | 3 equal polls x 0.5 s | input text ASCII + always Enter | No | Emulator + gRPC + forwarder | >=1 s/observation | Python harness | None | Apache-2.0 |
| Maestro (+MCP) | Abbreviated JSON w/ schema, bounds kept (est. several x) | Selectors re-resolved, then centre coord tap | retryIfNoChange (taps twice); flow asserts | Hierarchy-equality polling, 17 s lookup retry | Keycodes 75 ms/char; Unicode since 2.7 | Simulator only (physical blocked) | Curl install, JVM | Not published | CLI + 10 MCP tools; `run` inline YAML | Artifacts, crash/ANR, record; no proxy | Apache-2.0 |
| agent-device (callstack) | Indented tree with refs, interactive-only, keyboard collapsed; no token figures | Positional refs per frame, pinned refs; all taps coords; covered/ambiguous/moving refusals | --settle diff + replacement refs; fill verify; no repeat of maybe-applied | Poll <=300 ms until 500 ms quiet, 10 s cap | fill + verify; optional test IME restored | Sim + device + tv/watch/macOS (Mac + Xcode) | npm; helper APK; big surface | iOS snapshot ~440 ms claimed | CLI + daemon + MCP + Node client; batch, .ad replay, Maestro export | logs/marks, network dump from logs, perf | MIT |
| idb / WDA / Appium (+appium-mcp) | Full XML/JSON source (very large) | WebDriver element IDs -> synthesized touches; opt-in VLM finder | None; idb HID inputMayHaveApplied + quarantine | WDA quiescence, implicit waits | XCTest keystrokes / setValue | iOS-first, real + sim (macOS) | High (Node, Xcode, WDA, signing) | Not published; WDA 2 s gesture wait | W3C server; appium-mcp ~25 tools, evidence resource, OTel | syslog/logcat; no proxy | MIT / BSD-3 / Apache |
| Google Android CLI | JSON tree/flat with bounds+center; no compaction | Selectors (regex, state filters) live; skill still teaches coord taps; CV annotate escape | None (status per result) | Pre-action element-idle gate, --wait, scroll --until | `input text` clear+type; mechanism undocumented | No | Native binary; metrics on | Up to 1 s idle gate default | CLI + skills/plugins; no MCP; no batching | Profiler, Crashlytics; no proxy | Proprietary binary; skills Apache |
| Trailblaze (Block) | Indented tree `[ref] Class "label"`, layout classes suppressed | Content-hash refs (position-sensitive), centre taps, coord fallback recorded | None per action; LLM verify, asserts, waypoints | A11y event debounce + main-thread idle; early-stop appear-waits | Maestro inputText | Simulator only | brew; JVM daemon | iOS snapshot ~2 s claimed | CLI + MCP + skills; tool --yaml; trails record/replay | logcat/iOS logs, trace viewer; mitmproxy (emulator root only) | Apache-2.0 |
| CursorTouch Android-MCP | Aligned table w/ class/id/coords/tappable | Coordinate-first; selector picks index 0 silently | None | sleep / dump polling | input text; transient ADBKeyboard switch + restore | No | uvx + adb, no device install | uiautomator dump "couple of seconds" | MCP only | None | MIT |
| MobileBuildMCP (Sentry) | rs/1 JSON with refs, ranked action hints, since-hash "unchanged" | Refs (60 s TTL) -> selector or activation point | Post-action fresh snapshot (no diff) | Poll 100 ms stable within 2.5 s; wait_for_ui polling | ASCII only via AXe | iOS simulator UI only | brew/npm; macOS; telemetry on | Claims -70% time, -68% tokens (unpublished) | MCP + CLI ~80 tools; batch taps | Launch log capture, video | MIT |
| AXe | `--agent` pipe rows w/ refs, snapshotID, unchanged polling | Refs bound to snapshot (60 s), admission checks; selectors or coords | Settled capture returned; quarantine; no retry after uncertain input | Selector wait, scroll-until w/ no-movement stop | Layout-aware HID typing, early refusal | Sim + device (device 5-7 s/action claimed) | brew, macOS only | ~176 ms describe+tap sim claimed | CLI, batch, JSON-lines serve; no MCP | None | GPL-3.0 (ideas only) |
| ios-simulator-mcp | Raw idb JSON | Coordinates only | Paste read-back only | None | HID ASCII or paste (restores pasteboard) | Simulator only | Node + idb | type ~230 ms claimed | MCP only | None | MIT |
| InditexTech mcp-…-ios-idb | idb JSON list | Mostly coords; label/id tap | Minimal | None | HID US-ANSI | Sim + tvOS; device lifecycle only | Heavy (Apple Silicon, Node 24) | Not published | One NL-parsed MCP tool | Logs, crash logs | Apache-2.0 |
| Midscene.js | Screenshots only | Pure vision grounding -> coords | Model-based aiAssert | Fixed 300 ms + NL aiWaitFor | yadb / ADBKeyboard suggestion | Yes via WDA | Node + VLM key + WDA | 52-86 s/task claimed | JS SDK, YAML, CLI skills (MCP retired) | Reports; no proxy | MIT |
| Open-AutoGLM | Screenshot + app name | Pure vision, 0-1000 coords | None | Fixed 1 s | ADB Keyboard IME switch, ~4 s/Type | Partial via WDA | High (GPU or API, ADBKeyboard) | Several s/step est. | CLI/Python loop | None | Apache-2.0 |
| Mobile-Agent v3.5 / GUI-Owl | Screenshot + history | Pure vision coords | None (verifier role) | Fixed 2 s | ADB Keyboard default IME | No | Medium-high (vLLM) | >=3 s/step est. | Python scripts | None | MIT |
| Arbigent | Maestro-derived indexed list + tree; aihint | Index (positional) / text / id / coords | Goal-level, stuck detection | Maestro settle | Maestro inputText | Sim + real (Xcode) | Desktop app/CLI + LLM key | Speed 1/5 self-rated | Desktop UI + CLI; MCP client | None | Apache-2.0 |
| BrowserStack MCP | No live snapshot | N/A (runs user test suites) | N/A | N/A | N/A | Real cloud devices | Paid account; hosted OAuth | Tens of s est. | MCP, 5 core + catalog | HAR, profiling, log bundles | AGPL-3.0 (ideas only) |

## Where droidctl leads

1. **Ref semantics.** droidctl is the only tool surveyed whose refs are re-resolved against the live tree, stay stable across scrolls and inserted rows, and fail with a typed error (`stale-ref`, `ambiguous`, `occluded`, `offscreen`) instead of falling back to a position.
   - The others: mobilecli has "no staleness tracking". android_world re-applies old indexes to new lists. Arbigent, mobilerun and Artemis tap stale centres. CursorTouch silently picks index 0.
   - Measured: 242/242 refs resolve to themselves, 0/1250 false matches across screens, 52/52 taps with 0 wrong.
2. **Element actions.** droidctl uses ACTION_CLICK, with at most one gesture fallback, and only when the click event confirms it is needed. agent-device, Maestro, WDA, mobilecli and Android CLI all end in coordinate taps.
3. **Every action verifies itself.** Each result carries the diff, toast, events and the method used. Only agent-device (`--settle` diff) comes close. MobileBuildMCP returns a new snapshot but no diff. Most tools return "Clicked".
4. **Published token and latency numbers.** droidctl: 41–463 tokens per real screen, 12–40x smaller than raw JSON; tap + settle in about 300 ms. No competitor publishes per-screen token counts or Android driver latency.
5. **Settle and waits are event-driven on the device.** Others use fixed sleeps (mobilerun 1 s, Mobile-Agent 2 s, Open-AutoGLM) or polling (Maestro, agent-device, MobileBuildMCP).
6. **Phone safety.** The APK is about 52 KB and has no `<uses-permission>` at all (so no INTERNET). Accessibility is enabled by appending, and teardown restores everything byte for byte. The IME is never switched, and the clipboard is restored. By contrast:
   - mobilerun-core-local still overwrites the enabled services list (its new mobilerun-core facade fixed that).
   - uiautomator2 never restores the IME.
   - Artemis's helper APK needs INTERNET.
   - minitap uninstalls Maestro.
7. **Real iPhones from Linux without Xcode, with free-team profile renewal.** Every other iOS tool needs macOS. Maestro, Trailblaze, minitap, the MobileBuildMCP UI tools and the idb MCPs work on the simulator only.
8. **Per-app traffic proxying that restores the owner's own profile.** No competitor has this. Trailblaze needs a rooted emulator with mitmproxy.
9. **Benchmarks graded by ground truth** (DTA logcat), not by the tool's own output.
10. **No telemetry.** mobile-mcp, Android CLI and MobileBuildMCP all turn telemetry on by default.

## Ranked improvements (checked against the repo)

Each item was checked against the code; the verdict and the evidence are given. Effort figures are **estimates**.

### P1

**1. Secret variables and redaction in `run` (real gap; must come before item 5).**
- **Gap:** `type` arguments come back verbatim in `run`'s per-step echo (`act.py:2246-2310`: `results[].cmd` and "── step i: …"). The daemon's crash log also prints the full argv (`daemon.py:690`). Password-field *values* are already protected (`act.py:1328-1461`).
- **Proposal:** `--var/--var-file` substitution with secrets marked, plus a redaction pass in the step echo, error messages and daemon logs.
- **Sources:** the idea comes from Arbigent (`{{password}}` placeholders) and agent-device (argv redaction).
- **Measure:** run a password flow, then grep every JSON output, log and recording for the secret. Expect 0 hits.
- **Effort:** about 1 day.

**2. MCP: a batch `run` tool, tool annotations, tool filtering (partial).**
- **Gap:** `mcp.py:22-37` exposes 12 tools: no run/batch tool, no `readOnlyHint`/`destructiveHint` annotations, and no way to trim the tool list. The guide is served only as a resource (`droidctl://guide`).
- **Requirements:** the run tool must reject nested `run`, as `act.py:2279` does. The new tools should be generated from the same registry and drift-tested.
- **Sources:** Maestro MCP (`run` taking inline YAML), ios-simulator-mcp and BrowserStack (annotations and filtered tools).
- **Measure:** MCP A/B on the 10 tasks: tool calls, input tokens, wall time.
- **Effort:** about 1 day.

**3. Structured recovery on errors (partial).**
- **Already there:** free-text hints that name the next command (`resolve.py:287-303,495,541`), `stale-ref` `data.now`, `ambiguous` candidates, and `maybe_performed` on connection errors.
- **New:**
  - a uniform `data.recovery` field;
  - `data.dispatched: no|maybe` on every error;
  - for refusals raised before any input was sent, the compact current screen, so the agent doesn't need another snapshot call.
- **Sources:** AXe refusals (ideas only, GPL), MobileBuildMCP `recoveryHint`, Artemis next_steps.
- **Measure:** A/B with injected stale refs and occlusions: count snapshot calls and tokens per recovery, with 0 wrong taps.
- **Effort:** about 1 day.

**4. Assertions with state predicates (partial).**
- **Already there:** `wait … --timeout 0` works as an immediate presence or absence check, failing with `timeout`.
- **New:**
  - `--checked/--enabled/--focused/--value` predicates, on `wait` and in an `expect` alias;
  - a dedicated `assertion-failed` kind, which means updating ERROR_KINDS and regenerating the AGENTS.md tables.
- **Sources:** mobilewright `expect`, Maestro `assertVisible`, MobileBuildMCP `wait_for_ui` predicates.
- **Measure:** false passes against DTA ground truth. Target 0.
- **Effort:** 1–2 days.

**5. A session recorder that writes replayable locator flows (real gap; needs item 1 first).**
- **Gap:** there is no recorder. `where REF` returns the box and region but no locators (`cli.py:1073-1096`). The replay side exists already: `run` with `--id/--text/--role`, which fails typed instead of guessing.
- **Proposal:**
  - rank stable locators from the resolver tiers;
  - add `where REF --locators` and a `locator` field in action results;
  - have the daemon record sessions to a `run` file;
  - never record `--index`, positional fallbacks or `--point` as stable steps.
- **Sources:** mobilewright codegen, Trailblaze trails, agent-device `--save-script`, Arbigent replay.
- **Measure:** record the 10 A/B tasks, replay each 10x. Report the DTA-graded success rate, wall time and wrong taps.
- **Effort:** 3–5 days.

### P2

**6. A quarantine after uncertain input (real gap).**
- **Gap:** `maybe_performed` (`device.py:449`) is advice only.
- **Proposal:** a sticky flag in the daemon session that refuses the next action until a snapshot clears it. Needs a new error kind.
- **Sources:** idb `inputMayHaveApplied`, AXe (ideas only).
- **Measure:** drop the socket mid-tap and count repeated submits.
- **Effort:** 0.5–1 day.

**7. `doctor`: a verdict, `--fix`, and an MCP tool (partial).**
- **Already there:** `doctor` returns checks with embedded next steps. The client already replaces a daemon from another build (`client.py:57-69,183-197`), so drop the "version drift" idea.
- **New:**
  - a `ready|degraded|blocked` verdict;
  - a separate `next_steps` field;
  - `doctor --fix` limited to reversible self-heals (rebind our own service by appending, restore the forward, clear a stale socket);
  - doctor and diagnose as MCP tools;
  - a check for duplicate installs on PATH.
- **Sources:** Artemis `mobile_diagnose`, agent-device doctor.
- **Measure:** scripted fault injection: the share of faults resolved without a human.
- **Effort:** 1–2 days.

**8. A `crashes` command (partial).**
- **Already there:** `logs --pkg` already returns parsed FATAL EXCEPTION blocks from `logcat -b crash` (`act.py:2082-2125`).
- **New:** crashes and ANRs from dropbox (they survive logcat clears and are readable by shell), all packages, `--since`, and iOS crash reports (today `crash: []`, `act.py:1988`).
- **Sources:** mobile-mcp `list_crashes`, Maestro ANR/SIGSEGV detection.
- **Effort:** 1 day for Android, plus 1–2 days for iOS.

**9. Regex and state filters in locators (partial).**
- **Already there:** `--index N` already serves as an explicit "pick this one" escape hatch.
- **New:** `/regex/` text matching and `clickable=/checked=/enabled=` filters, on the host side only.
- **Sources:** Google Android CLI selectors, uiautomator2 `textMatches`.
- **Measure:** rerun `bench/tap_accuracy.py`. The 2 safe `ambiguous` refusals should resolve, still with 0 wrong taps.
- **Effort:** 1–2 days.

**10. A pre-action stability gate and `tap --wait` (partial).**
- **Already there:** a screen-level check (`_screen_moved`, `act.py:775`) refuses the gesture fallback when the screen signature changed.
- **New:**
  - wait until the target's own bounds stop changing; a sheet sliding with the same structure keeps the same signature;
  - `--wait S` on locator actions, saving the separate wait call.
- **Requirements:** this changes the APK, so run `make apk` and commit the APK and its sha256.
- **Sources:** Android CLI `--idle-interval/--wait`, agent-device's moving-target refusal.
- **Effort:** 2–3 days.

**11. Capability discovery (real gap).**
- **Gap:** iOS limits are listed only as prose in `SKILL.md:147`.
- **Proposal:** `capabilities --json` per device, backend and platform. Mark API 30+ entries "implemented, unverified".
- **Source:** mobilerun-core `capabilities()/supports()` (Apache-2.0).
- **Measure:** count `unsupported` errors in iOS agent runs.
- **Effort:** 0.5–1 day.

**12. An external task benchmark on AndroidWorld with an API 35 emulator (real gap; needs the owner's go-ahead).**
- **Why:** our own bench is at ceiling (270/270). The AndroidWorld leaderboard is archived as saturated (self-reported 100%), so the value is in reporting steps, tokens, time and wrong taps per task, plus a head-to-head against mobile-mcp. Not in the pass rate.
- **Also unblocks:** verifying the API 30+ paths.
- **Blocker:** the emulator was deferred by the owner's decision on 2026-09-27.
- **Effort:** 1–2 weeks.

### P3

**13. `run --trace DIR` (real gap).** A per-step bundle: JSON, a before/after `shot --crop` around the ref, and a logcat slice cut by `mark`. It falls back to snapshots only on `secure-window` and applies item 1's redaction. Sources: Maestro, Trailblaze trace viewer, Midscene reports. Effort: about 2 days.

**14. Device-state helpers that restore what they change (partial).**
- **Already there:** `launch --activity/--stop/--clear`, `install --grant`, `open-url`.
- **New:** runtime `pm grant`, launch extras, orientation, keep-awake. Locale and location come later.
- **Requirement:** each one records the original value and restores it on teardown, using the same pattern as `proxy off`.
- **Sources:** mobile-mcp, agent-device settings.
- **Effort:** 2–4 days.

### Already have (the proposal turned out to be covered)

- **"Unchanged" snapshot re-polls:** already short (`cli.py:1031-1058`). Missing only a caller-supplied `--since SIG`, which matters only when several clients share one device. Low value.
- **Naming the coverer in `occluded`:** already done (`resolve.py:424-434,486-491,533-543`). One small leftover: covered elements still appear among `ambiguous` candidates (`resolve.py:550-562`).
- **One-line keyboard:** already done on both platforms (`snapshot.py:394,1326`; `ios/mapping.py:437`). Leftover: measure with keyboard-up fixtures that no keys leak from an iOS inline accessory or input view.

## Rejected

- **Own IME / IME switching for Unicode typing (mobilerun Portal IME, u2 AdbKeyboard, Open-AutoGLM, Mobile-Agent, CursorTouch transient switch):** Violates 'never switch or leave behind an IME'. droidctl's SET_TEXT > restored-clipboard ladder already handles full Unicode with read-back.
- **Pure vision grounding as the default targeting path (Midscene, Open-AutoGLM, GUI-Owl, mobilerun vision mode):** Coordinates from a model are position guessing. At most a future `find --vision` that only returns a candidate box feeding explicit `tap --point`; not planned now because measured a11y-first accuracy is 52/52 and it needs a VLM dependency.
- **CV-detected #N boxes as tap targets (Android CLI screen capture --annotate):** Deferred, not adopted: only acceptable as an explicit escape hatch resolving to --point, and needs WebView/canvas test scenarios first. Not worth it before measuring how often a11y is missing on real apps (diagnose already covers hiding apps).
- **Reaching the agent over HTTP + token without adb (mobilerun 0.7.2):** Requires the INTERNET permission and replaces peer-UID auth; violates the tiny/permissionless APK rule. Wireless adb is the supported remote path (still to be measured).
- **mitmproxy decryption by installing a CA into the system store (Trailblaze):** Needs root/writable-system images; droidctl must never depend on root and must not alter the user's trust store.
- **Positional per-frame refs that expire on every action (agent-device ADR 0014, mobilecli, AXe 60 s TTL):** droidctl's re-resolved refs are stable across scrolls and fail typed when stale (242/242 self-resolution, 0/1250 false cross-screen); expiring all refs would add snapshot calls with no accuracy gain.
- **Retap-if-no-change (Maestro retryIfNoChange):** Risks double submits; droidctl deliberately reports handled/warning instead of retapping.
- **Natural-language single-tool MCP (InditexTech process-instruction, minitap execute_mobile_command):** Hides typed errors and determinism behind a parser or LLM; droidctl stays model-free with typed tools.
- **Humanized Bezier swipes / word-by-word typing (mobilerun humanize driver):** No measured benefit for automation; adds latency and nondeterminism.
- **Copying code from Portal (AGPL), mobilecli (FSL), AXe (GPL-3.0), BrowserStack MCP (AGPL):** Licence rule: ideas only. All adopted ideas above from these sources are re-implemented from descriptions.
- **Default-on telemetry (mobile-mcp, Android CLI, MobileBuildMCP):** Contrary to the phone-owner-first stance; droidctl has none and should say so in the README.
- **Hosted device cloud / SMS inbox features (mobilerun cloud, BrowserStack, mobile-mcp cloud):** Out of scope for a local MIT CLI; would require accounts and network services.

## Caveats

- Competitor features and numbers come from their docs, repos and changelogs as of 2026-12-07. None were run here.
- Licence notes: Portal (AGPL-3), mobilecli (FSL), AXe (GPL-3.0) and BrowserStack MCP (AGPL-3) are **ideas only**.
- **How the droidctl side was checked:**
  - The improvement verdicts cite code that verifier agents found in this repo at commit `0eb1216`.
  - Only a few of those references were spot-checked by hand: `daemon.py:690`, `act.py:2308`, the missing MCP annotations, and the APK size and manifest.
  - droidctl's own numbers in the matrix and in "Where droidctl leads" come from README.md and PLAN.md, not from new measurements.
