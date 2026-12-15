Assumes the `droidctl` skill's rules (`droidctl guide core` prints them).

# droidctl: why did the app crash, freeze or do nothing

Read the result first: its `warning`, `toast`, `between_calls` and an error's `hint` often
name the next command. Commands are `droidctl` subcommands (add `--json`); `PKG` is the app's
package (iOS: its bundle id).

<!-- PLAYBOOK:debug -->

## `wait`: block until the screen is ready

```bash
droidctl wait --text "Saved" --timeout 5          # --id, --desc, --gone, --activity, --toast, --window
droidctl wait --role progress --gone --timeout 20 # a bare loading spinner (no text/id) is over
droidctl watch --max 20 --timeout 10              # pushed events: clicks, toasts, windows, IME
```

Waits block on the phone and return the moment the condition holds (no polling).

## `crashes` (Android): crash and ANR reports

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
  An app that vanished after a tap: `crashes --pkg <app> --since 5m` says whether it crashed and
  why. The format is verified on Android 9.
- When an action crashes the app, its result already says so (`warning`) and shows the screen
  that follows: the home screen, or (a repeat crash within a minute, Android 9) the "keeps
  stopping" dialog with `Close app` / `App info`.
- Not on iOS (`unsupported`): read `logs --pkg BUNDLE_ID --level E` there.

## `logs`: the app's logcat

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

## `mark`: cut a run into steps

- `mark "step 3: login"` writes one line with tag `droidctl-mark` to logcat (iOS: the phone's
  log); like every `--json` result, it carries `t_start`/`t_end` on the host clock. Mark before
  each step you may need to look at later, then read `logs --marks` (and `logs --pkg PKG`, or
  a proxy history) by time.

## `watch` and `wait --toast`: pushed events

- `watch --timeout 5` collects pushed events (clicks, toasts, windows, the keyboard) for up to
  5 s (`--max N` events, default 20; `--events TYPES` to choose; `--all` adds content and
  scroll churn). `wait --toast [TEXT]` blocks until a toast (containing TEXT) appears.
- Both see only events after they start. A toast from the action you just ran is in that
  result's `toast`, or in the next result's `between_calls` (daemon mode only: with
  `DROIDCTL_NO_DAEMON=1` or `python -m droidctl` there is none); a later `wait --toast` misses it.
- iOS: `watch` works; `wait --toast` and `wait --activity` are `unsupported` (no toasts, no
  activities: use `wait --text` or `--window`).

## `expect`: pass/fail on element state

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
droidctl expect --text "Saved" --timeout 5 --json                 # present (within 5 s)
droidctl expect 7 --disabled --json                              # also --enabled, --unchecked
droidctl expect --id email --value "a@b.c" --json                # an input's text; --empty / --filled
droidctl expect --role seekbar --value 50 --json                 # a slider's current value
```

## `current`, `where`, `shot`: where you are, and evidence

- `current`: the foreground app and activity, whether the keyboard is shown, and the windows.
  Use it when a result names a screen you didn't expect.
- `where REF`: an element's box, region and neighbours from the last snapshot (which of two
  same-labelled buttons is which).
- `shot` saves a screenshot (`--marks` draws ref-numbered boxes; `--crop REF` one element) as
  evidence for a bug report, or to see a pop-up the accessibility tree doesn't show.
