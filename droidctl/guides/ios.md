Assumes the `droidctl` skill's rules (`droidctl guide core` prints them).

# droidctl on an iPhone (iOS 17+; a Mac with Xcode, or Linux / a Mac without Xcode)

The same commands, with `-d UDID` (the hardware UDID `droidctl devices` shows, e.g. `00008101-…`,
`backend ios`).
`droidctl setup -d UDID` is a guided checklist (Trust, Developer Mode, an Apple sign-in) that signs, installs
and starts droidctl's runner; keep the phone unlocked.

## How iOS differs

- **Points, not pixels:** the header's size (`390x844`), `--point`, `gesture --path` and boxes are
  in points. A `shot` image is pixels: scale by header width / image width.
- Icon buttons are often labelled with their image name (`button "arrowBack"`): use it as shown.
  Pop-ups, including system permission prompts, are `-- dialog`: tap a button by its text.
  A button's title is its label (`button "Login"`; `--text` matches it). Pop-ups are UIKit alerts,
  an app's own floating cards, and system prompts over the app. Permission choices are the
  user's: ask unless told.
- **Some app pop-ups are invisible to accessibility**: the result says `unchanged` although
  something appeared. When a result doesn't match what should have happened, `shot` and look;
  dismiss such a pop-up with `tap --point X,Y` (in points).
- Actions wait for what they started, in one command: a spinner they brought up (≤8 s), a splash (3 s),
  a push sliding in, a screen appearing ≤1.2 s after the tap (`loading_ms`). "still loading"
  warning: `wait --role progress --gone --timeout 20`. Expect ~1–2 s per screen change on
  network-backed apps; `snapshot` takes 70–350 ms.
- `tap`: the element's accessibility action, else **one** touch at a point checked to show that
  element (`via: "touch"`; `occluded` when something else is there); `handled: true` means the
  app got it: don't tap again.
- `type` types real keystrokes (deleting the old value first; it falls back to setting the value,
  and the keyboard stays up). Passwords: the value is never printed, `verified` compares the
  length only. `press enter` types a newline. A field that submits itself (a
  6-digit code box) closes as the last key goes in: `ok`, `verified: false`, a warning "the field
  left the screen": the keys were taken, **don't type again**. `hide-keyboard` presses Return/Done;
  a number pad has neither (`unsupported`): tap a label or another field.
- `back` taps the screen's own back button; iOS has no system Back, so without one, or with a
  dialog open, it is `unsupported` (the hint lists the dialog's buttons). `home` shows the Home
  screen, where app icons are buttons (`tap --text "App Name"`).
- `launch BUNDLE_ID` (e.g. `com.apple.Preferences`), `stop-app`, `apps` (`--filter` matches bundle
  ids and display names), `install .app/.ipa`, `open-url`, `shot` (with `--marks`), `logs`, `mark`
  and `watch` work.
  Unsupported: `crashes`, `press` keys other than enter, `wait --toast`, `wait --activity`,
  `launch --clear`, `install --grant`, `recents`, `notifications`, `quick-settings`, `expand`/`collapse`/`dismiss`.
- `logs` reads the phone's log stream: without the daemon, the 2 s after the call; with it, the
  lines since the daemon connected (`note` says which). `--pkg BUNDLE_ID` keeps the app's process;
  `crash` is always empty on iOS, so read the app's lines (`--level E`) instead.
- `no-device` after the cable moved: retry in a few seconds; the first command after a reconnect
  can take ~45 s. `launch`/`apps`/`install` timing out on "devicectl": the Mac's CoreDeviceService
  is stuck (check: it sits near 100% CPU). Taps, typing and snapshots still work, so open the app
  from its Home-screen icon (`home`, then `tap --text "App Name"`) and tell the user (restarting
  it is their call).
- The app shows its login again after a while: the app's own session expired, not droidctl.
- A command you didn't expect to change the screen did, or the screen is not what you left: the
  user may be using the phone. `snapshot` before acting.
- Xcode can't reach the iPhone while droidctl reads its log (≤60 s after the last command):
  `droidctl daemon stop` releases it.

## Setup and signing

- **Without Xcode** (Linux, or `DROIDCTL_IOS_BACKEND=goios`): one command, `droidctl setup --ios`,
  run by the user in their terminal. It offers to install usbmuxd (with the user's sudo), offers to
  download a pinned go-ios, and on Linux asks which anisette server Apple's sign-in uses (Enter =
  SideStore's public one; or `--anisette URL`). iOS 17.4.1 or later. On `not-trusted` setup opens Settings
  at its main screen (not the Trust page itself): tell the user the path from the hint.
- A free Apple team's profile lasts 7 days; droidctl renews it before it runs out (a few seconds,
  no prompt). `signing` / `not-trusted` / `profile-expired` errors carry the fix in `hint`. A free
  Apple ID works; 2FA only if Apple asks (on a Mac already signed in to it, usually none).
  `doctor -d UDID` checks Xcode (or go-ios), Developer Mode, the team, the runner and the
  profile's expiry.
- Without Xcode, setup also starts droidctl's own go-ios tunnel agent (userspace, no root) and
  mounts the developer disk image (the first time Apple personalizes it: internet needed;
  `DROIDCTL_IOS_DDI` = a copy of a Mac's `iOS_DDI` folder). The go-ios it downloads is pinned (MIT,
  checksum-verified, in `~/.droidctl/bin`; `DROIDCTL_GO_IOS` points at your own); installing
  `usbmuxd` on Linux is the only root step, with the user's own sudo, commands shown first.
  `DROIDCTL_ANISETTE` = `--anisette URL`; setup never sees the Apple ID or password.
- `signing` with `data.reason`:
  - `anisette-rejected` (Apple's -80045, before the password is checked): Apple refuses that
    anisette server's data; setup already tries the other public one. Suggest another server
    (`--anisette URL`); don't let the user retry the same one over and over.
  - `cert-limit`: the Apple team has as many development certificates as Apple allows (each
    Mac, Linux host and sideloading tool takes one). droidctl never revokes one by itself (it creates its own development certificate when no usable one exists): show
    the user `data.certificates` and let them choose. A free team's Xcode has no Revoke button;
    revoking breaks apps signed with that certificate (AltStore's, Xcode's).
- **Signing is automatic after one sign-in, which only the user can do:** the first `setup` asks
  for their Apple ID and password in a terminal (droidctl keeps Apple's token, never the
  password) and then renews the 7-day profile by itself. If a command fails with `signing` and
  the hint says `droidctl login` (or `data.reason` is `no-login`), ask the user to run
  `droidctl setup --ios` or `droidctl login` in their terminal; you can't type the password.
