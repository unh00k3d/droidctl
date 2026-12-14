Assumes the `droidctl` skill's rules (`droidctl guide core` prints them).

# droidctl on an iPhone (iOS 17+; a Mac with Xcode, or Linux / a Mac without Xcode)

The same commands, with `-d UDID` (the hardware UDID `droidctl devices` shows). `droidctl setup
-d UDID` is a guided checklist (Trust, Developer Mode, an Apple sign-in) that signs, installs
and starts droidctl's runner; keep the phone unlocked.

## How iOS differs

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

## More iOS details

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

## Setup and signing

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
