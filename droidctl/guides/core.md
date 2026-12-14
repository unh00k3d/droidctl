# droidctl

One CLI over an Android phone's or an iPhone's accessibility tree. This skill holds the rules and
the everyday commands; `droidctl guide commands` prints every command with each option's help
(`droidctl cheat --json` has the same as data).

Needs the `droidctl` CLI and a phone over adb, or an iPhone over USB (on Linux: usbmuxd + go-ios,
which `droidctl setup` offers to get).

## The rules

1. **Add `--json` to every command.** Output becomes one JSON value on stdout.
   Failures become `{"ok": false, "error": {"kind": "...", "message": "...", "hint": "..."}}`
   on stdout too, with a non-zero exit. Branch on `error.kind`: <!-- ERROR-KINDS -->.
2. **Look, then act on refs.** `droidctl snapshot` prints one line per element:
   `[4] row "Ada Lovelace · Lunch?"  actions=[Archive, Delete]`. Act with the ref
   (`droidctl tap 4`). Refs are re-resolved against the live screen, never guessed by
   position: if the screen changed they fail with `stale-ref` (re-run `snapshot`),
   `ambiguous` (use a more specific locator), `occluded` or `offscreen` (`scroll-to` it).
   `connection` with `data.maybe_performed`: the action may already have run, so
   `snapshot` before repeating it. Action errors carry `data.dispatched` (`no` = safe to retry,
   `yes`, `maybe`); after a `maybe`, input fails `unconfirmed` until you `snapshot`. **On one screen a ref keeps its number** across
   snapshots and action results (after a scroll, a deleted row, a changed counter);
   new elements get new numbers, and a number whose element went away is never
   reused. On a new screen numbering starts again at 1.
3. **Refs for the screen you just saw, locators across changes.** A ref from the latest
   `snapshot` or action result is the precise choice on that screen. After a screen
   change, a scroll, or in a script written ahead of time, use a **locator** instead
   (`--text`/`--desc`/`--role`, spatial `--right-of "Total"`): it is resolved against the
   live screen every time. Don't grep ref numbers out of old output. **Copy labels
   verbatim** from the snapshot; never invent them from a screenshot. Many hardened apps
   strip resource ids (`id` is null), so `--id` may not exist there. If the target may be
   scrolled out of view, `tap --text X --scroll` scrolls it in, then taps. A locator that
   matches several elements is `ambiguous`, never a pick: the error lists each candidate
   with its region and position, so add a spatial locator or `--index N`.
4. **Every action waits for the screen to settle, then reports what changed** (`changed`,
   `diff`, `new_screen`, `toast`), so you rarely need another snapshot after it, and never
   a `sleep`. Settling is on by default (`--settle MS` to lengthen it, `--settle 0` to skip).
   Something slow outside an action (a load after login)? `wait --text X`, `wait --role
   progress --gone`, or `wait --idle` (until the screen stops changing).
5. **Batch with `run`**: steps in one `run --json` share one process and one device session.
6. **Timing for captures**: every `--json` result and error carries `t_start`/`t_end`
   (host clock, UTC ISO-8601) and `elapsed_ms`, to line actions up with a proxy history.
   `droidctl mark "LABEL"` writes a marker line to the phone's logcat (tag `droidctl-mark`);
   `droidctl logs --marks` reads them back (`--tag TAG` for any other tag).
7. **Read every result.** Never send output to `/dev/null` or skip a result: its `warning`,
   `toast`, `between_calls` and an error's `hint` say what went wrong and which command finds
   out why. Units: `--timeout` is seconds; `--settle` and `--quiet` are milliseconds.

```bash
droidctl snapshot --json                    # the screen, with refs
droidctl tap 7 --json                        # or: tap --text "Checkout"
droidctl type 2 "Merhaba dünya" --enter --json
printf 'it'"'"'s $5\n' | droidctl type 2 --stdin --json   # anything shell-hostile: --stdin / --file
droidctl scroll-to --text "Privacy" --json
droidctl action 4 "Delete" --json            # custom accessibility actions (swipe-to-delete)
droidctl wait --text "Saved" --timeout 5 --json
droidctl wait --role progress --gone --json      # after a submit: until the spinner is gone
droidctl expect --role switch --text "Wi-Fi" --checked --json   # assert a state: assertion-failed if not
droidctl tap --text "Privacy" --scroll --json   # scroll it into view (its own list/tab strip), then tap
droidctl mark "step 3: login" --json              # a logcat marker between capture steps
droidctl crashes --pkg com.example --since 5m --json   # the app vanished? its crash/ANR + stack (Android)
droidctl launch com.android.settings --json
droidctl run --json --step 'launch com.android.settings' --step 'tap --text Display' --step 'snapshot'
droidctl run --json --secret-file F --step 'type --id password ${PW}'   # secrets show as *** everywhere
```

## Tapping: what the result means

- `method:"action"` — the element's `ACTION_CLICK` ran (the normal case).
- `handled:true` / "unchanged, but the app received the click" — the tap **worked**; the
  app just shows nothing for it on this screen. **Don't tap again** (not even with
  `--method gesture`): that clicks twice.
- A `warning` saying the click was performed but nothing happened: droidctl does **not**
  tap a second time, because the app may already have handled it (a second tap could
  submit twice). Check the screen; if nothing happened, retry with `--method gesture`.
- `method:"gesture-fallback"` — the element refused `ACTION_CLICK`, so it was tapped
  once at the centre of its visible area.
- `--point X,Y` taps device pixels: an explicit escape hatch, not the default.

## Setup, daemon, devices

- `droidctl setup` installs a tiny agent APK and **appends** its accessibility service
  (other services are kept); `droidctl teardown` removes only ours and restores the
  settings. Commands run setup automatically if needed (`--no-auto-setup` to refuse).
- The first call starts a background **daemon** (idle-exit 30 min) that keeps the phone
  connection warm and caches the screen; `--json` results say `"mode":"daemon"`. Events
  that happened between your calls (toasts, new windows) arrive on the next result under
  `between_calls`. `DROIDCTL_NO_DAEMON=1` (or `--no-daemon`) runs in-process instead.
- Several phones: `-d SERIAL` (or `ANDROID_SERIAL`). An iPhone is `-d UDID`; its setup and
  how it differs are in `droidctl guide ios`.
- `screen-off` (header `screen=off|locked`): the phone slept; node taps don't keep it
  awake. `droidctl press KEYCODE_WAKEUP`, then carry on.
- A phone set up with `setup --backend uiautomation` (Backend B) runs the agent over adb
  with nothing installed or enabled; everything else works the same (`doctor` shows the
  backend). Switching to B turns our own accessibility service **off** by default (so the
  apps below can be read); `--keep-a11y` keeps it on.
- **Blank or partial screen?** When `snapshot` shows a header but no elements, warns
  `no tree for app window ...`, or is `degraded=no-root`, run **`droidctl diagnose`**: it
  names the cause and the fix. The commonest is a **hardened app** (banking/finance) that
  hides its whole UI whenever an accessibility service is enabled — Backend A can't read
  it. Fix: **`droidctl diagnose --fix`** (switches to Backend B and disables our service),
  **then relaunch the app** (`stop-app` + `launch`): a window drawn while a service was on
  stays blocked until it is recreated. `diagnose` statuses: `hardened-a11y`,
  `hardened-ua-service-on` (B selected but our service still on), `hardened-other-service`,
  `suppressed-ua`, `latched-or-slow`, `degraded`, `opaque`, `transition`, `ok`.
- Banking and other secure apps: screenshots of `FLAG_SECURE` windows fail with
  `secure-window` (the snapshot still works); some apps refuse to run on rooted phones.

## When the result looks wrong

Commands are `droidctl` subcommands (add `--json`); `PKG` is the app's package.

<!-- PLAYBOOK:core -->

More: `droidctl guide debug` (crashes, logs, assertions), `droidctl guide proxy` (traffic),
`droidctl guide ios` (iPhone), `droidctl guide commands` (every option).

## Commands

Every device command also takes `--json`, `-d SERIAL` and `--no-auto-setup`. `LOCATOR` is
`--ref N | --id ID | --text TEXT | --desc DESC | --class CLASS | --role ROLE [--index I]`,
spatial `--right-of/--left-of/--above/--below/--near ANCHOR`, or `--point X,Y`. Housekeeping
commands (version, cheat, skill, guide, daemon, mcp, …) are in `droidctl guide commands`.

<!-- COMMANDS:core -->
