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
