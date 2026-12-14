Assumes the `droidctl` skill's rules (`droidctl guide core` prints them).

# droidctl: proxying an app's traffic (`proxy`, Android)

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

## Details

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

## A capture, step by step

```bash
droidctl proxy on --app com.example.app --json   # only this app goes through the proxy
droidctl mark "step 1: login" --json             # before each step: logcat gets a marker, the result t_start/t_end
droidctl tap --text "Log in" --json              # each result's t_start/t_end line up with the proxy history
droidctl proxy log --failed --json               # the connections that failed
droidctl proxy off --json                        # always, also after an error: restores the owner's setup
```

Nothing in `proxy log`? Check `proxy status` (`state` should be `connected`) and that `--app`
names the app's package (`apps --filter TEXT`).
