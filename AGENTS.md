# droidctl — agent reference

A single CLI that drives a real Android phone or iPhone through its accessibility tree
(iPhone specifics: the "iPhone" section). **This file is
the complete interface — you do not need to run `--help` per command.** Re-fetch the
surface as data anytime: `droidctl cheat --json`. (Working *on* droidctl itself? Read
`CLAUDE.md` and `PLAN.md` instead.)

## The rules

1. **Add `--json` to every command.** One JSON value on stdout, always; failures are
   `{"ok": false, "error": {"kind", "message", "hint"?, "data"?}}` with exit code 1.
   Branch on `error.kind` (table at the end), never on the message.
2. **Look, then act on refs.** `snapshot` gives each element a `[ref]`; actions take the ref.
   Refs are locators, re-resolved against the live screen — never coordinates, never guessed
   by position. When a ref no longer resolves you get a typed error instead of a wrong tap.
   A `connection` error with `data.maybe_performed` means the action may already have run
   (Appium/`uiautomator` briefly unbinds the agent): `snapshot` before repeating it.
   Every action error carries `data.dispatched`: `no` (nothing reached the phone: fix the
   target and retry), `yes` (input was sent and answered) or `maybe` (unknown). After a
   `maybe`, further input fails with `unconfirmed` until a `snapshot` (it lifts the refusal).
3. **Copy labels verbatim** from the snapshot for `--text`/`--desc`. Don't invent them from a
   screenshot. Prefer refs.
4. **Batch with `run`**: a multi-step flow in one `run --json` is one process and one device
   session.

## Setup and devices

```bash
droidctl devices                 # attached phones and whether droidctl is set up
droidctl setup                   # install the agent APK, append its accessibility service
droidctl doctor                  # adb, APK, service, socket, peer UID, round-trip latency
droidctl teardown                # remove only our service, restore settings, uninstall
```

- Target a phone with `-d SERIAL` (else `ANDROID_SERIAL`, else the only attached one).
- Commands run `setup` automatically when the agent is missing; `--no-auto-setup` makes them
  fail with `not-installed` instead.
- `setup` **appends** to `enabled_accessibility_services` (TalkBack, password managers etc.
  stay on); `teardown` removes only our entry and puts the original values back. droidctl
  never switches the keyboard (IME) and never touches other apps' settings.
- If Appium/uiautomator2 is attached, Android suppresses accessibility services:
  `doctor` reports it and commands fail with `suppressed`.
- **Screen off or locked:** accessibility actions don't count as user activity, so a long
  session can let the screen time out. The snapshot header then says `screen=off` or
  `screen=locked`, and actions fail with `screen-off` (wake it: `droidctl press KEYCODE_WAKEUP`).

**Two backends.** By default droidctl runs as an accessibility service (`setup` installs
and enables it). `droidctl setup --backend uiautomation` runs the same agent over adb
instead: nothing is installed or enabled, the agent is pushed to `/data/local/tmp` and
started with `app_process`, holding a UiAutomation. Use it where an accessibility service
can't be enabled, or for apps that hide their UI while one is on. The choice is remembered
per phone (`DROIDCTL_BACKEND` overrides it per call) and never switched silently. It stops
after 10 min idle, on reboot or on `teardown`, and the next command starts it again. Only
one UiAutomation client can run at a time: with uiautomator/Appium attached it fails with
`suppressed`. Screenshots use `screencap`. `doctor` shows which backend answers.

## Look: `snapshot`

```
screen dev.droidctl.testapp/.Main  sig=9b86  keyboard=hidden  dialog=no  1080x2220
-- top bar
[1] button "Back"   [2] heading "Cart (4)"   [3] button share? (unlabeled, right of "Cart (4)") #ic_share
-- content
[4] text "Wireless Mouse"   [5] button "−"   [6] text "1"   [7] button "+"
-- bottom bar
[19] text "Total $84.96"   [20] button "Checkout"
```

- Only actionable or labelled elements are listed; a row's passive texts merge into it
  (`row "Connections · Wi-Fi, Bluetooth"`). Elements whose vertical spans overlap share a line,
  left to right; `--` lines are regions (top bar, content, bottom bar, dialog, sheet, keyboard…).
- Annotations show only non-default state: `hint=`, `error=`, `empty`, `password`, `checked`,
  `off`, `disabled`, `focused`, `selected`, `heading`, `range=3/10`, `actions=[Archive, Delete]`
  (custom actions), `list 8/25 more↓` (scrollable, with position), `covered` (behind the
  keyboard or another window), `#id`. `share?` marks a label *inferred* from a resource id.
- The header: package/activity, a screen signature `sig=` (changes when the screen's
  structure does), `keyboard=`, `dialog=`, the screen size, and `toast="…"` for a toast
  that fired since your last snapshot or action (also `toast` in `--json`). Action results
  carry their own `toast`, and the daemon reports events between calls (`between_calls`).
- Options: `--diff` (only what changed since the last snapshot; `unchanged` if nothing),
  `--find TEXT`, `--in REF` (one subtree), `--bounds`, `--geo` (`@x,y wxh` as screen %),
  `--map` (ASCII wireframe), `--layout flat` (one element per line), `--system` (include the
  status/navigation bars), `--max N`, `--raw` (the full raw tree as JSON).
- `where REF`: one element's box in device px, its region and its neighbours.
- `shot [PATH] [--marks] [--crop REF] [--scale 0.5] [--out F]`: a JPEG screenshot, with ref boxes drawn
  by `--marks`. Use it for pixels only (colours, images, visual bugs); prefer `snapshot`.
  `FLAG_SECURE` windows (banking apps, password screens) fail with `secure-window`.
- `current`: the foreground package/activity and whether the keyboard is shown.

## Act

Every element action takes a positional `REF` or a **locator**: `--ref N`, `--id ID`,
`--text TEXT` (text, hint or desc, case-insensitive), `--desc`, `--class`, `--role`
(+ `--index I`), or spatially `--right-of/--left-of/--above/--below/--near ANCHOR`
(`tap --text "+" --right-of "Wireless Mouse"`). A locator that matches more than one element
fails with `ambiguous` (the candidates, each with its region and position, are in the message
and in `error.data`); it never picks one for you. A locator that matches nothing fails with
`not-found` naming the screen it looked at; `tap/long-press --scroll` scrolls a locator's target
into view first. Across a screen change or a scroll, prefer a locator to an old ref number:
it is resolved against the live screen. `--point X,Y` (device pixels) is the explicit
coordinate escape hatch.

```bash
droidctl tap 7                                   # or tap --text "Checkout"
droidctl tap 7 --double | long-press 7
droidctl type 2 "Merhaba dünya 😀" --enter        # --append, --clear
droidctl type 2 --stdin < message.txt            # quotes/$/newlines: --stdin or --file F
droidctl scroll down                             # the main list; scroll up 4 for a specific one
droidctl scroll-to --text "Privacy"              # scroll its own list (or tab strip) until it is on screen
droidctl tap --text "Privacy" --scroll           # the same, then tap it
droidctl swipe left 4                            # finger direction; the screen if no element
droidctl action 4 "Delete"                       # a custom accessibility action
droidctl set 9 7                                 # a slider/range value
droidctl focus 2 | expand 5 | collapse 5 | dismiss 3
droidctl back | home | recents | notifications | quick-settings
droidctl press enter                             # adb keyevent: enter, tab, del, search, KEYCODE_*
droidctl gesture --path '540,1800 540,600' --ms 400   # raw finger path (escape hatch)
```

**Every action verifies itself.** The result has `changed`, `new_screen`, `diff` (the changed
snapshot lines, ≤80), `toast`, `events`, `method`, the new `screen` header, and `text` (the diff,
or the whole new screen when `new_screen`), so you can usually act again without another
`snapshot`. **Refs are stable on one screen:** an element keeps its number across snapshots
and results (a scroll, a deleted or inserted row, a changed counter); new elements get
numbers not used before on that screen, so numbers can be out of order after a scroll; a
number whose element went away is never reused and fails as `offscreen`/`stale-ref` (or acts
again if the element came back). A different screen starts again at 1. `--expect-change` turns "nothing
changed" into the `no-change` error; `--settle MS` sets the quiet window (default 150 ms,
`0` = don't wait). `scroll` on a screen where nothing scrolls fails (`not-found`, reason
`no-scrollable`) rather than swiping blindly; use `swipe` for content that moves by touch only.
`wait --idle` blocks until the screen stops changing, for slow work outside an action.
Every `--json` result and error has `t_start`/`t_end` (host UTC, ISO-8601) and `elapsed_ms`;
`mark LABEL` writes a line to the phone's logcat (tag `droidctl-mark`) to cut captures into steps;
`logs --marks` (or `--tag TAG`) reads them back.

**How `tap` decides** (`--method auto`, the default):
- `ACTION_CLICK` on the element (or its clickable ancestor) → `method:"action"`.
- If the element refuses the click, one gesture tap at the centre of its visible area →
  `method:"gesture-fallback"` with a `warning`.
- If the app received the click (a click event) but nothing on screen changed, the result
  says so (`handled:true`, text "unchanged, but the app received the click"). The tap
  **worked**; don't repeat it, not even with `--method gesture` (that clicks twice).
- If the click was performed but produced no click event and no visible change, droidctl
  does **not** tap again — the app may already have handled it, and a second tap could submit
  twice. You get `method:"action"` plus a `warning`; if nothing happened, retry with
  `--method gesture`.
- `--method action|gesture` forces one path.

**Typing** tries `ACTION_SET_TEXT` (Unicode, no tap), then a clipboard paste (the clipboard is
restored, or cleared if it was empty), then `adb input text` (ASCII only), and reads the value
back (`value` in the result). Password fields never go through the clipboard, and their value is
never printed: `verified` compares the length only. A field counts as a password when the app says
so *or* its input type is a password variation (some apps mask on their own and expose the clear
text); snapshots show such values as bullets. A formatter's punctuation is accepted
(`5551234567` shown as `(555) 123 45 67` is verified). `--enter` presses the keyboard's action key.
Digits after a locator are text: `type --id otp1 123456`.

**Swipes** drag 0.4 of the box up/down and 0.7 left/right: pages and swipe-to-dismiss rows need
more than half the width, because accessibility gestures don't register as flings.

## When the result looks wrong

<!-- BEGIN guide:playbook -->
| when you see | run |
|---|---|
| an action's result shows the home screen, or the app you drove is gone | Android: `crashes --pkg PKG --since 5m`; empty → `logs --pkg PKG --level E` |
| `launch` failed with `timeout` | Android: `crashes --pkg PKG --since 2m`, then `logs --pkg PKG --level E`; only after that retry with `launch PKG --stop` |
| an "isn't responding" dialog, or the app froze | Android: `crashes --pkg PKG --kind anr --full`, then `logs --pkg PKG --level W` |
| `handled:true` / "unchanged, but the app received the click", and you expected something | don't tap again; `logs --pkg PKG --level W` for what the app did |
| a warning says the click was performed but nothing happened | Android: check the screen, then `tap … --method gesture` once |
| not where you thought (`not-found` naming another screen) | `current`, then `back` or `launch PKG` |
| something loads after the action (a spinner, a "still loading" warning) | `wait --role progress --gone` or `wait --text X --timeout 20` (seconds) |
| you need pass/fail on a state | `expect --text X --checked` (or `expect --text X --value V`, `expect --text X --gone`) |
| several controls with one label (`ambiguous`) | a spatial locator (`tap --text X --right-of Y`), or `where REF` to see where it is |
| the target scrolled away (`offscreen`) | `tap --text X --scroll` or `scroll-to --text X` |
| a blank screen, or `no tree for app window` | Android: `diagnose` |
| `not-installed`, `connection` or `no-device` | `doctor` (give its `next_steps` to the user) |
| `dispatched: maybe` or `unconfirmed` | `snapshot`, then repeat only if it visibly didn't happen |
| you'll need logs per step later | `mark "step"` before each step; afterwards `logs --marks` |
| what happened while you weren't looking | the next result's `between_calls`; `watch --timeout 5` for what comes next |
| you need an app's traffic | Android: `proxy on --app PKG`, `mark "step"` per step, `proxy log --failed`, always `proxy off` |
| you need a package name | `apps --filter TEXT` (package names on Android, bundle ids and display names on iOS) |
<!-- END guide:playbook -->

## iPhone (iOS 17+)

<!-- BEGIN guide:ios -->
The same commands, with `-d UDID` (the hardware UDID `droidctl devices` shows). `droidctl setup
-d UDID` is a guided checklist (Trust, Developer Mode, an Apple sign-in) that signs, installs
and starts droidctl's runner; keep the phone unlocked.

### How iOS differs

- **Points, not pixels:** the header's size (`390x844`), `--point`, `gesture --path` and boxes are
  in points. A `shot` image is pixels: scale by header width / image width.
- Icon buttons are often labelled with their image name (`button "arrowBack"`): use it as shown.
  Pop-ups, including system permission prompts, are `-- dialog`: tap a button by its text.
  Permission choices are the user's: ask unless told.
- **Some app pop-ups are invisible to accessibility**: the result says `unchanged` although
  something appeared. When a result doesn't match what should have happened, `shot` and look;
  dismiss such a pop-up with `tap --point X,Y` (in points).
- Actions wait for what they started, in one command: a spinner they brought up (≤8 s), a splash,
  a push sliding in, a screen appearing ≤1.2 s after the tap (`loading_ms`). "still loading"
  warning: `wait --role progress --gone --timeout 20`. Expect ~1–2 s per screen change.
- `tap`: the element's accessibility action, else **one** checked touch (`via: "touch"`);
  `handled: true` means the app got it: don't tap again.
- `type` types real keystrokes (deleting the old value first). A field that submits itself (a
  6-digit code box) closes as the last key goes in: `ok`, `verified: false`, a warning "the field
  left the screen": the keys were taken, **don't type again**. `hide-keyboard` presses Return/Done;
  a number pad has neither (`unsupported`): tap a label or another field.
- `back` taps the screen's own back button; iOS has no system Back, so without one, or with a
  dialog open, it is `unsupported` (the hint lists the dialog's buttons). `home` shows the Home
  screen, where app icons are buttons (`tap --text "App Name"`).
- `launch BUNDLE_ID`, `apps` (`--filter` matches bundle ids and display names), `install .app/.ipa`,
  `open-url`, `shot`, `logs`, `mark` and `watch` work.
  Unsupported: `crashes`, `press` keys other than enter, `wait --toast`, `wait --activity`,
  `launch --clear`, `recents`, `notifications`, `quick-settings`, `expand`/`collapse`/`dismiss`.
- `logs` reads the phone's log stream: without the daemon, the 2 s after the call; with it, the
  lines since the daemon connected (`note` says which). `--pkg BUNDLE_ID` keeps the app's process;
  `crash` is always empty on iOS, so read the app's lines (`--level E`) instead.
- `no-device` after the cable moved: retry in a few seconds; the first command after a reconnect
  can take ~45 s. `launch`/`apps` timing out on "devicectl": the Mac's CoreDeviceService is stuck;
  open the app from its Home-screen icon and tell the user (restarting it is their call).
- Xcode can't reach the iPhone while droidctl reads its log (≤60 s after the last command):
  `droidctl daemon stop` releases it.

### More iOS details

- `droidctl devices` lists an iPhone by its hardware UDID (`00008101-…`, `backend ios`); pass it as
  `-d UDID`. `doctor -d UDID` checks Xcode (or go-ios), Developer Mode, the team, the runner and
  the profile's expiry.
- A button's title is its label (`button "Login"`); `--text` matches it. Pop-ups are `-- dialog`
  regions: UIKit alerts, an app's own floating cards, and system prompts over the app.
- A free Apple team's profile lasts 7 days; droidctl renews it before it runs out (a few seconds,
  no prompt). `signing` / `not-trusted` / `profile-expired` errors carry the fix in `hint`. A free
  Apple ID works; 2FA only if Apple asks (on a Mac already signed in to it, usually none).
- `tap` that standard controls refuse is touched **once**, at a point checked to show that element
  (`occluded` when something else is there). A real screen change takes about 1–2 s per action on
  network-backed apps; `snapshot` takes 70–350 ms.
- `type` falls back to setting the value when keystrokes fail; the keyboard stays up. Passwords:
  the value is never printed, and `verified` compares the length only. `press enter` types a newline.
- `launch BUNDLE_ID` (e.g. `com.apple.Preferences`), `stop-app`, `apps`, `install` (`.app`/`.ipa`),
  `open-url`, `shot` (with `--marks`), `mark`, `logs`. Also `unsupported` on iOS: `install --grant`.
- The app shows its login again after a while: the app's own session expired, not droidctl.
- A command you didn't expect to change the screen did, or the screen is not what you left: the
  user may be using the phone. `snapshot` before acting.
- **Without Xcode**, setup also: starts droidctl's own go-ios tunnel agent (userspace, no root);
  mounts the developer disk image (the first time Apple personalizes it: internet needed;
  `DROIDCTL_IOS_DDI` = a copy of a Mac's `iOS_DDI` folder); downloads a pinned go-ios (MIT,
  checksum-verified, into `~/.droidctl/bin`; `DROIDCTL_GO_IOS` points at your own); the only root
  step is installing `usbmuxd` on Linux, with the user's own sudo, showing the commands first.
  Sign-in on Linux needs an anisette server: `--anisette URL` / `DROIDCTL_ANISETTE`; it never
  sees the Apple ID or password. On `-80045` setup tries the other public server. droidctl creates
  its own development certificate when no usable one exists and never revokes one by itself.

### Setup and signing

- **Without Xcode** (Linux, or `DROIDCTL_IOS_BACKEND=goios`): one command, `droidctl setup --ios`,
  run by the user in their terminal. It offers to install usbmuxd (with the user's sudo), offers to
  download a pinned go-ios, and on Linux asks which anisette server Apple's sign-in uses (Enter =
  SideStore's public one; or `--anisette URL`). iOS 17.4.1 or later. On `not-trusted` setup opens Settings
  at its main screen (not the Trust page itself): tell the user the path from the hint.
- `signing` with `data.reason`:
  - `anisette-rejected` (Apple's -80045, before the password is checked): Apple refuses that
    anisette server's data; setup already tried the other public one. Suggest another server
    (`--anisette URL`); don't let the user retry the same one over and over.
  - `cert-limit`: the Apple team has as many development certificates as Apple allows (each
    Mac, Linux host and sideloading tool takes one). droidctl never revokes one by itself: show
    the user `data.certificates` and let them choose. A free team's Xcode has no Revoke button;
    revoking breaks apps signed with that certificate (AltStore's, Xcode's).
- **Signing is automatic after one sign-in, which only the user can do:** the first `setup` asks
  for their Apple ID and password in a terminal (droidctl keeps Apple's token, never the
  password) and then renews the 7-day profile by itself. If a command fails with `signing` and
  the hint says `droidctl login` (or `data.reason` is `no-login`), ask the user to run
  `droidctl setup --ios` or `droidctl login` in their terminal; you can't type the password.
<!-- END guide:ios -->

## Wait and observe

<!-- BEGIN guide:debug -->
Read the result first: its `warning`, `toast`, `between_calls` and an error's `hint` often
name the next command. Commands are `droidctl` subcommands (add `--json`); `PKG` is the app's
package (iOS: its bundle id).

| when you see | run |
|---|---|
| an action's result shows the home screen, or the app you drove is gone | Android: `crashes --pkg PKG --since 5m`; empty → `logs --pkg PKG --level E` |
| `launch` failed with `timeout` | Android: `crashes --pkg PKG --since 2m`, then `logs --pkg PKG --level E`; only after that retry with `launch PKG --stop` |
| an "isn't responding" dialog, or the app froze | Android: `crashes --pkg PKG --kind anr --full`, then `logs --pkg PKG --level W` |
| `handled:true` / "unchanged, but the app received the click", and you expected something | don't tap again; `logs --pkg PKG --level W` for what the app did |
| you need pass/fail on a state | `expect --text X --checked` (or `expect --text X --value V`, `expect --text X --gone`) |
| you'll need logs per step later | `mark "step"` before each step; afterwards `logs --marks` |
| what happened while you weren't looking | the next result's `between_calls`; `watch --timeout 5` for what comes next |

### `wait`: block until the screen is ready

```bash
droidctl wait --text "Saved" --timeout 5          # --id, --desc, --gone, --activity, --toast, --window
droidctl wait --role progress --gone --timeout 20 # a bare loading spinner (no text/id) is over
droidctl watch --max 20 --timeout 10              # pushed events: clicks, toasts, windows, IME
```

Waits block on the phone and return the moment the condition holds (no polling).

### `crashes` (Android): crash and ANR reports

- Reads the phone's dropbox: app crashes, ANRs and native crashes. Entries outlive logcat (a
  cleared or rotated log) and the crashed process, and each names its app.
- `--pkg PKG` (the package, or its process with any `:suffix`); `--since 5m` (a duration: `90s`,
  `10m`, `2h`, `1d`, or a phone-local time `"YYYY-MM-DD HH:MM[:SS]"`); `--kind crash|anr|native`
  (repeatable); `--max N` (the newest 20).
- Each entry has `time`, `kind`, `package` and `summary`. Crashes and native crashes add the
  first 12 lines of their `stack`; a crash also its `Caused by:` lines (`causes`), a native
  crash its signal (`summary`) and `abort` message.
- An ANR gives only its subject line (`summary`): its body needs `--full`, which adds every
  header and the whole body (and the whole stack of a crash).
- Each record also has `process`, `pid` (null for ANRs), `foreground` (was the app in front) and
  `time` phone-local with its offset; `stack` is capped. `--since` counts on the phone's clock.
  An app that vanished after a tap: `crashes --pkg <app> --since 2m` says whether it crashed and
  why. The format is verified on Android 9.
- Not on iOS (`unsupported`): read `logs --pkg BUNDLE_ID --level E` there.

### `logs`: the app's logcat

- `logs` alone: the last 100 lines (`--max N`). `--level E` (or `W`): that level and above.
  `--tag TAG` (repeatable): only those tags. `--marks`: only `droidctl mark` lines.
- `--pkg PKG`: only that app's process (by its pid), plus its crashes from the crash buffer
  (`FATAL EXCEPTION` and the stack) in `crash`; those survive the process. If the app is not
  running (it may have crashed), you get the lines that mention the package, plus `crash`.
- `--pkg` keeps the app's own lines, so `mark` lines (droidctl writes them, not the app) don't
  show there: read `logs --marks` separately and line the two up by time.
- iOS: the phone's log stream, without the daemon only the 2 s after the call (with it, the
  lines since it connected; `note` says which). `--pkg` keeps the app's process; `crash` is
  always empty there.

### `mark`: cut a run into steps

- `mark "step 3: login"` writes one line with tag `droidctl-mark` to logcat (iOS: the phone's
  log); like every `--json` result, it carries `t_start`/`t_end` on the host clock. Mark before
  each step you may need to look at later, then read `logs --marks` (and `logs --pkg PKG`, or
  a proxy history) by time.

### `watch` and `wait --toast`: pushed events

- `watch --timeout 5` collects pushed events (clicks, toasts, windows, the keyboard) for up to
  5 s (`--max N` events, default 20; `--events TYPES` to choose; `--all` adds content and
  scroll churn). `wait --toast [TEXT]` blocks until a toast (containing TEXT) appears.
- Both see only events after they start. A toast from the action you just ran is in that
  result's `toast`, or in the next result's `between_calls` (daemon mode only: with `DROIDCTL_NO_DAEMON=1` or
  `python -m droidctl` there is none); a later `wait --toast` misses it.
- iOS: `watch` works; `wait --toast` and `wait --activity` are `unsupported` (no toasts, no
  activities: use `wait --text` or `--window`).

### `expect`: pass/fail on element state

- `expect` takes a ref or a locator and a state: `--checked`/`--unchecked`, `--enabled`/
  `--disabled`, `--focused`, `--selected`, `--empty`/`--filled`, `--value TEXT` (exactly: an
  input's text, a slider's value or a state description), or `--gone`. It fails with
  `assertion-failed` after `--timeout` (2 s; 0 = check once). The element must resolve
  uniquely, as for a tap (`ambiguous` lists the candidates; add `--role`). It never acts and
  doesn't save the screen. On failure `data.expected`/`data.actual` say what differed and
  `data.reason` is `missing`, `present`, `offscreen`, `state` or `no-such-state`. A password
  field's value can't be read: check `--filled`. Use it in `run` flows to stop on the first
  unexpected state; several matches of a `--gone` check mean it is still there.

```bash
droidctl expect --role switch --text "Wi-Fi" --checked --json
droidctl expect --text "Quantity" --value "3" --json
droidctl expect --text "Loading" --gone --timeout 10 --json
droidctl expect 7 --disabled --json                              # also --enabled, --unchecked
droidctl expect --id email --value "a@b.c" --json                # an input's text; --empty / --filled
droidctl expect --role seekbar --value 50 --json                 # a slider's current value
```

### `current`, `where`, `shot`: where you are, and evidence

- `current`: the foreground app and activity, whether the keyboard is shown, and the windows.
  Use it when a result names a screen you didn't expect.
- `where REF`: an element's box, region and neighbours from the last snapshot (which of two
  same-labelled buttons is which).
- `shot` saves a screenshot (`--marks` draws ref-numbered boxes; `--crop REF` one element) as
  evidence for a bug report, or to see a pop-up the accessibility tree doesn't show.
<!-- END guide:debug -->

## Check: `expect`

`expect` asserts that an element is there (or `--gone`) and in a given state, read from the same
facts its snapshot line shows. It never acts and doesn't save the screen. It keeps checking for
up to `--timeout` seconds (2; `0` = once), then fails with `assertion-failed`, where
`data.expected`/`data.actual` say what differed and `data.reason` is `missing`, `present`,
`offscreen`, `state` or `no-such-state`.

```bash
droidctl expect --role switch --text "Wi-Fi" --checked --json   # also --unchecked
droidctl expect 7 --disabled --json                           # --enabled
droidctl expect --id email --value "a@b.c" --json             # an input's text; --empty / --filled
droidctl expect --role seekbar --value 50 --json              # a slider's current value
droidctl expect --text "Saved" --timeout 5 --json             # present (within 5 s)
droidctl expect --role progress --gone --json                 # absent; several matches = still there
```

The element is a ref or a locator, resolved like an action's: unique, or a typed error
(`ambiguous` lists the candidates; add `--role`). A password field's value can't be read:
check `--filled` instead. Use it in `run` flows to stop on the first unexpected state.

## Apps

```bash
droidctl launch com.android.settings             # starts it, waits for its window, prints the screen
droidctl launch com.example --stop               # force-stop first; --clear wipes its data (destructive)
droidctl stop-app com.example | apps --filter bank | install app.apk | open-url https://example.com
```

## Proxy one app's traffic: `proxy`

<!-- BEGIN guide:proxy -->
- `droidctl proxy on --app PKG [--to URL] [--dns auto|proxy|direct] --json` routes only that app
  through the bundled per-app VPN proxy-app to the proxy (default `$DROIDCTL_PROXY_URL`, else
  `http://phone:pt@127.0.0.1:8080`; user and password letters and digits only; the password
  shows as `***`). It installs proxy-app when needed, accepts the system's VPN consent dialog
  itself, and returns once `state` is `connected`. `--dns direct` (default) keeps DNS off the proxy.
- `droidctl proxy off --json` disconnects and **puts the phone owner's own proxy-app profile and
  state back** (reconnecting it if it was on). Always run it when done; their profiles are never
  edited. `proxy status` / `proxy log [--limit N] [--failed]` pass proxy-app's JSON through.
- Errors: `proxy` (`data.reason`: `no-receiver` = not installed, `rejected`, `consent`,
  `connect-failed`), `timeout` while connecting (`data.status`).

### Details

- `proxy setup` installs the bundled proxy-app (`com.proxyapp.mobile`) by itself; `on` does it
  when needed, but only when it is missing or older (never the same version again: reinstalling
  kills a running VPN; an upgrade that stops the owner's running profile connects it again).
  `--no-auto-setup` makes `on` fail with `not-installed` instead.
- `on` uses mode `only` (just `--app` is routed) and blocks QUIC so apps fall back to TCP, through
  droidctl's own profile `droidctl-pt`. `--to socks5://127.0.0.1:1080` takes a SOCKS proxy;
  `--dns direct` (default) keeps DNS off the proxy, `auto`/`proxy` send it through.
- The owner's own selection and state are recorded once (a second `on` keeps the first record) and
  `off` puts exactly that back. The record lives on the phone, in `droidctl-pt`'s tag
  (`droidctl-restore:v1:<id>:<connected|off>`, a chip on that card), so it survives a new host or
  a recreated container; `~/.droidctl/state.json` keeps a copy. If the owner switched to their own
  profile meanwhile, `off` leaves it. A profile of theirs that was selected but off is
  re-selected by connecting and disconnecting it (`off` says so in a `warning`).
- No VPN permission yet: `on` taps OK on the system's "Connection request" dialog itself (only that).
- `status.state` is `off`, `connecting`, `connected` or `error`; `log` entries are
  `{time, proto, app, target, dst, status, up, down, error?}` (`app` is "Unknown app" before
  Android 10).

### A capture, step by step

```bash
droidctl proxy on --app com.example.app --json   # only this app goes through the proxy
droidctl mark "step 1: login" --json             # before each step: logcat gets a marker, the result t_start/t_end
droidctl tap --text "Log in" --json              # each result's t_start/t_end line up with the proxy history
droidctl proxy log --failed --json               # the connections that failed
droidctl proxy off --json                        # always, also after an error: restores the owner's setup
```

Nothing in `proxy log`? Check `proxy status` (`state` should be `connected`) and that `--app`
names the app's package (`apps --filter TEXT`).
<!-- END guide:proxy -->

## Prefer `run` for multi-step tasks

```bash
droidctl run --json \
  --step 'launch com.android.settings' \
  --step 'tap --text Display' \
  --step 'snapshot'
droidctl run --json flow.txt                     # one step per line (# comments); or stdin
```

Steps stop at the first failure unless `--keep-going`. With `--json` you get
`{"ok", "steps", "ran", "failed", "results": [{"step", "cmd", "ok", "result"|"error"}]}`.

**Variables and secrets.** `${NAME}` in a step is replaced after quoting is parsed, so a value
never splits into words. Define names with `--var NAME=VALUE` / `--var-file F`, and secrets with
`--secret-file F` (one `NAME=VALUE` per line; or `--secret NAME=VALUE`, but argv is visible to
other local users). An unknown `${NAME}` fails the step with `bad-args`; write `$${NAME}` to type a literal `${NAME}`. A secret's value shows as
`***` in every result, error and echoed `cmd`; the daemon log keeps no arguments for `type`/`run`.
A secret is never typed through the clipboard. Text typed into a password field is hidden from
`run`'s echo even without `--secret`.

```bash
droidctl run --json --secret-file ~/.config/app.secrets \
  --step 'type --id username ${USER}' --step 'type --id password ${PW} --enter'
```

## Daemon (warm connection, cached screen)

- The first droidctl call starts a **background daemon** (you'll see one line on stderr; in
  `--json` mode the result carries `"daemon": {"started": true, "pid": N}` instead). Later
  calls reuse its warm phone connection and screen cache, so a repeated `snapshot` with no
  change on screen costs ~40 ms from the shell instead of a new tree dump.
- Every `--json` result says where it ran: `"mode": "daemon"` or `"inprocess"`.
- Events that happened **between** your calls (toasts, new windows, crash dialogs) come back
  once, on the next result, under `between_calls`.
- It exits after 30 min idle (`DROIDCTL_IDLE`), on `droidctl daemon stop`, or when a different
  droidctl version connects. `droidctl daemon status|logs` shows it.
- Opt out: `--no-daemon` or `DROIDCTL_NO_DAEMON=1` runs in-process (slower, no cache or event
  history); `DROIDCTL_AUTOSTART=0` fails with `no-daemon` instead of starting one. In a sandbox
  that forbids it, droidctl falls back to in-process automatically.

## MCP

`droidctl mcp` is a real MCP server (stdio) over the same daemon, with a small tool set
(`snapshot`, `tap`, `type`, `scroll`, `swipe`, `action`, `key`, `wait`, `launch`, `shot`, `logs`,
`crashes`, `devices`, `doctor`, `diagnose`, `guide`; read-only ones are annotated so; `DROIDCTL_MCP_TOOLS=a,b,...`
trims the list). `droidctl mcp --install claude|codex|cursor|all` adds it to a client's config.
For shell-capable agents the CLI plus the Claude Code skills (`droidctl setup` installs them) is the leaner default.

## Teaching another agent this CLI

`droidctl setup` installs four Claude Code skills into `~/.claude/skills/` (`droidctl`, `droidctl-debug`,
`droidctl-proxy`, `droidctl-ios`) when `~/.claude` exists, and refreshes the ones it wrote on later
setups (auto-setup too). Each carries a `droidctl-skill` marker; a skill you edited, or one that isn't
droidctl's, is kept and reported. Skip with `droidctl setup --no-skills` or `DROIDCTL_NO_SKILLS=1`.
`droidctl skill install [--dir DIR] [--force]` does it on demand, `droidctl skill uninstall` removes
the ones that are ours, `droidctl skill print` prints the core skill.

## Error kinds

<!-- generated from droidctl.core.ERROR_KINDS; a test checks it -->
| kind | meaning |
|---|---|
| `error` | unclassified failure (the default) |
| `bad-args` | the arguments contradict each other or are missing |
| `not-found` | the thing named does not exist (a file, a binary, an element) |
| `timeout` | gave up waiting |
| `assertion-failed` | expect: the element is missing, still there (--gone), or not in the expected state; data.expected and data.actual say which |
| `missing-dep` | an external tool this command needs is not installed |
| `connection` | the device agent's socket is unreachable or was closed (forward lost, service not running, or unbound by Appium/uiautomator); with data.maybe_performed the action may already have run: snapshot before repeating it |
| `unconfirmed` | the previous input may or may not have reached the app (a dropped link or a timeout mid-action), so droidctl refuses more input until a snapshot shows the screen; data.unconfirmed says which call; run snapshot, then repeat only if it did not happen |
| `no-device` | no device attached, or none matches -d / ANDROID_SERIAL |
| `adb` | an adb command failed (its own message is passed through) |
| `not-installed` | the droidctl agent is not installed or its service is not enabled (run: droidctl setup) |
| `device` | the device agent rejected the request (its own message is passed through) |
| `suppressed` | another UiAutomation client (Appium/uiautomator2) is suppressing accessibility services, or (uiautomation backend) holds the one UiAutomation |
| `screen-off` | the screen is off or locked |
| `secure-window` | the window is FLAG_SECURE, so it cannot be captured |
| `signing` | the iPhone runner can't be signed or provisioned (no Apple sign-in, an expired one, no team, a free team's 3-app or certificate limit) |
| `not-trusted` | the iPhone doesn't trust the developer certificate yet (Settings > General > VPN & Device Management) |
| `proxy` | proxy-app (the per-app VPN behind `droidctl proxy`) refused or did not answer; data.reason: no-receiver, rejected, consent, connect-failed, bad-reply |
| `profile-expired` | the iPhone runner's provisioning profile has expired and no new one could be issued (run: droidctl login) |
| `stale-ref` | the ref no longer resolves (gone, shifted or occupied); re-run snapshot |
| `ambiguous` | the locator matched more than one element |
| `occluded` | the element is covered (by another window or the keyboard) |
| `offscreen` | the element is outside the visible area; scroll to it first |
| `disabled` | the element is disabled |
| `not-focused` | no input field has the keyboard focus, so typed keys would go nowhere (tap the field first) |
| `no-change` | the action had no visible effect (with --expect-change) |
| `unsupported` | this device (API level) or element does not support the operation |
| `no-daemon` | the daemon is not running and auto-start is disabled |

## All commands

Every device command also takes `--json`, `-d SERIAL` and `--no-auto-setup`. `LOCATOR` is
`--ref N | --id ID | --text TEXT | --desc DESC | --class CLASS | --role ROLE [--index I]`,
spatial `--right-of/--left-of/--above/--below/--near ANCHOR`, or `--point X,Y`.
Regenerate with: `python -c 'from droidctl.cli import _command_table; print(_command_table())'`

| command | usage | what |
|---|---|---|
| `version` | – | print the droidctl version |
| `cheat` | – | every command and its options, on one screen |
| `guide` | `[{core,debug,proxy,ios,commands}]` | what to run when: the playbook and topic guides (debug: crashes, logs, assertions; proxy; ios; commands: every option) |
| `skill` | `<{print,install,uninstall}> --dir DIR --force` | print the core agent skill, or install/uninstall droidctl's four Claude Code skills |
| `devices` | – | list attached devices and whether droidctl is set up |
| `setup` | `--ios --team ID --anisette URL --no-skills --reinstall --backend {a11y,uiautomation} --keep-a11y` | install the agent APK and append its accessibility service (keeps the others); on an iPhone: a guided setup (Trust, Developer Mode, an Apple sign-in) that signs, installs and starts the runner |
| `login` | `--apple-id EMAIL --team ID --anisette URL --fresh` | (iPhone) sign in to Apple again (setup asks the first time), so droidctl signs and renews the runner itself; asks for the password, and a 2FA code if Apple wants one, in the terminal |
| `logout` | – | (iPhone) forget droidctl's Apple sign-in (the keychain entry) |
| `teardown` | `--keep-apk --backend {a11y,uiautomation,all}` | turn droidctl's proxy off (the user's proxy-app selection back), remove only our service, restore the a11y settings, uninstall the agent (iPhone: stop and uninstall the runner, and list what it does not undo) |
| `doctor` | – | check adb, APK, service, socket, peer UID and round-trip latency (iPhone: Xcode, Developer Mode, team, runner, profile expiry, the Mac's sleep) |
| `diagnose` | `--fix` | explain why the current screen has no readable UI, and what to do (e.g. apps that hide from accessibility services) |
| `ping` | `--count N` | round trip to the on-device agent |
| `dump-fixture` | `<name> --pkg PKG --not-important --dir DIR --timeout S --allow-degraded` | save the current screen's raw tree as a test fixture (dev) |
| `snapshot (snap)` | `--diff --find TEXT --in REF --raw --bounds --layout {spatial,flat} --no-regions --no-rows --no-grids --no-infer --geo --map --system --max N --full --fixture PATH` | the screen as a compact list of elements with refs |
| `where` | `<ref>` | an element's box, region and neighbours (from the last snapshot) |
| `tap` | `[REF] LOCATOR --scroll --double --method {auto,action,gesture} --settle MS --expect-change` | tap an element: ACTION_CLICK (iOS: its AX action, else one checked touch), verified by a diff |
| `long-press` | `[REF] LOCATOR --scroll --method {auto,action,gesture} --settle MS --expect-change` | long-press an element (ACTION_LONG_CLICK, else a long gesture) |
| `type` | `[REF] [TEXT] LOCATOR --append --clear --enter --stdin --file F --settle MS --expect-change` | set an input's text (Android: set_text, then paste, then adb input; iOS: keystrokes, then set_value) |
| `scroll` | `<{up,down,left,right}> [REF] LOCATOR --settle MS --expect-change` | scroll an element (default: the main list) up/down/left/right |
| `scroll-to` | `LOCATOR --direction {up,down,left,right} --one-way --max-scrolls N --settle MS --expect-change` | scroll until an element matching --text/--id/--desc is on screen |
| `swipe` | `<{up,down,left,right}> [REF] LOCATOR --distance F --ms MS --settle MS --expect-change` | swipe the screen or an element; DIR is the finger's direction |
| `action` | `[REF] <label> LOCATOR --settle MS --expect-change` | run an element's accessibility action by label (custom actions like Delete) |
| `set` | `[REF] <value> LOCATOR --settle MS --expect-change` | set a slider/range value (or an input's text) |
| `focus` | `[REF] LOCATOR --settle MS --expect-change` | give an element input focus |
| `expand` | `[REF] LOCATOR --settle MS --expect-change` | expand an element (ACTION_EXPAND) |
| `collapse` | `[REF] LOCATOR --settle MS --expect-change` | collapse an element (ACTION_COLLAPSE) |
| `dismiss` | `[REF] LOCATOR --settle MS --expect-change` | dismiss an element (ACTION_DISMISS) |
| `gesture` | `--path 'X,Y X,Y …' --ms MS --settle MS --expect-change` | a raw finger path in device px (escape hatch) |
| `back` | `--settle MS --expect-change` | the system Back (iOS: the screen's own back button) |
| `home` | `--settle MS --expect-change` | go to the home screen |
| `recents` | `--settle MS --expect-change` | open the recent apps |
| `notifications` | `--settle MS --expect-change` | open the notification shade |
| `quick-settings` | `--settle MS --expect-change` | open quick settings |
| `hide-keyboard` | `--settle MS --expect-change` | hide the on-screen keyboard (iOS: its Return/Done key; Android: Back) |
| `press` | `<key> --settle MS --expect-change` | press a key via adb (enter, tab, del, search, KEYCODE_*, or a number; iOS: enter only) |
| `wait` | `--stable --quiet MS --text TEXT --id ID --desc DESC --role ROLE --gone --exact --activity CLASS --toast TEXT --window TITLE\|PKG --pkg PKG --timeout S` | block on the device until a condition holds, or --idle (event-driven) |
| `expect` | `[REF] LOCATOR --checked --unchecked --enabled --disabled --focused --selected --empty --filled --value TEXT --gone --timeout S` | assert an element's presence and state (checked, enabled, value...); fails with assertion-failed |
| `mark` | `<label>` | write a marker line to the device's logcat (tag droidctl-mark), to cut captures into steps |
| `current` | – | the foreground app/activity and whether the keyboard is shown |
| `watch` | `--max N --timeout S --events TYPES --all` | pushed device events (clicks, toasts, windows, IME), bounded |
| `logs` | `--max N --pkg PKG --level {V,D,I,W,E,F} --tag TAG --marks` | recent logcat lines, bounded (iOS: the phone's log stream) |
| `crashes` | `--pkg PKG --since WHEN --kind {crash,anr,native} --max N --full` | app crashes, ANRs and native crashes from the phone's dropbox (they outlive logcat) |
| `shot` | `[PATH] --scale F --full --quality Q --marks --crop REF --out F --base64` | a screenshot (downscaled JPEG), optionally with ref marks |
| `launch` | `<pkg> --activity CLASS --stop --clear --timeout S --settle MS --expect-change` | start an app, wait for its window and settle; prints the new screen |
| `stop-app` | `<pkg>` | force-stop an app |
| `apps` | `--all --filter TEXT` | list installed apps (third-party by default) |
| `install` | `<apk> --grant` | install an APK (adb install -r; iOS: a .app or .ipa) |
| `open-url` | `<url> --settle MS --expect-change` | open a URL or deep link (ACTION_VIEW) and settle |
| `run` | `[file] --step CMD --keep-going --var NAME=VALUE --var-file F --secret NAME=VALUE --secret-file F` | run many steps in one process and one device session |
| `proxy` | `<{setup,on,off,status,log}> --app PKG --to URL --dns {auto,proxy,direct} --timeout S --limit N --failed` | route one app's traffic to a proxy with the bundled proxy-app (a per-app VPN): setup installs it, on/off switch it and restore the user's own profile, status/log pass its JSON through |
| `daemon` | `<{start,stop,restart,status,logs}> --foreground --lines N` | the background daemon: start, stop, restart, status, logs |
| `serve` | `--stdio` | bridge the daemon's JSON-RPC over stdin/stdout (not MCP: see `mcp`) |
| `mcp` | `--install {claude,codex,cursor,all} --dry-run --force` | run the MCP server on stdio, or --install it into an agent's config |
