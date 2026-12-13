"""The device link: adb selection, the agent socket, setup state and a11y settings.

Import cost matters here: the ping/act hot path (select the device, find the
forward, talk to the agent) is stdlib only. It speaks adb's tiny host protocol
directly for `host:devices` and `host:list-forward`, so `adbutils` (and the
requests/PIL it drags in, ~150 ms) loads only for setup-type work: shell,
install, creating or removing a forward.
"""
import collections
import contextlib
import json
import os
import re
import socket
import threading
import time

from droidctl.core import UserError

PKG = "dev.droidctl.agent"
SERVICE_CLASS = "dev.droidctl.agent.AgentService"
COMPONENT = f"{PKG}/.AgentService"            # the short form we write to settings
REMOTE = "localabstract:droidctl"
PROTOCOL = 3

# Device backends (PLAN.md "Device backends"). Both speak the same PROTOCOL.md:
#   a11y          our accessibility service, installed and enabled by `setup` (default)
#   uiautomation  the same agent code run by `app_process` from a pushed (not
#                 installed) APK, holding a UiAutomation; nothing is enabled
# The choice is explicit (`setup --backend`, or DROIDCTL_BACKEND per call) and
# never switched silently.
BACKENDS = ("a11y", "uiautomation")          # Android; an iPhone (by UDID) is always "ios"
REMOTES = {"a11y": REMOTE, "uiautomation": "localabstract:droidctl_ua"}
UA_MAIN = "dev.droidctl.agent.ShellMain"
# for pgrep/pkill -f: the bracket keeps the pattern from matching the shell running it
UA_PATTERN = "'dev.droidctl.agent.[S]hellMain'"
UA_APK = "/data/local/tmp/droidctl-ua.apk"      # not DEVICE_TMP_APK: setup deletes that one
UA_LOG = "/data/local/tmp/droidctl-ua.log"
UA_IDLE_MS = 600_000                            # it exits after 10 min without a client
UA_EXIT = {3: "busy", 4: "socket", 5: "failed"}
# The versionCode of the APK bundled in droidctl/assets. It has to match the
# agent's build.gradle.kts (a unit test checks); setup compares it with what
# the phone reports so an unchanged agent is not reinstalled.
AGENT_VERSION_CODE = 11
APK_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "droidctl-agent.apk")
DEVICE_TMP_APK = "/data/local/tmp/droidctl-agent.apk"


# --------------------------------------------------------------------------
# host state (~/.droidctl/state.json): per serial {port, version_code}
# --------------------------------------------------------------------------
def home():
    return os.environ.get("DROIDCTL_HOME") or os.path.expanduser("~/.droidctl")


def state_path():
    return os.path.join(home(), "state.json")


def load_state():
    try:
        with open(state_path()) as f:
            data = json.load(f)
    except (FileNotFoundError, ValueError):
        return {"devices": {}}
    data.setdefault("devices", {})
    return data


def save_state(data):
    """Write atomically: a crash mid-write must never leave half a JSON file. The tmp name is
    per thread too: the daemon runs requests for several phones at once."""
    os.makedirs(home(), mode=0o700, exist_ok=True)
    tmp = state_path() + f".{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, state_path())


_STATE_LOCK = threading.RLock()
_STATE_DEPTH = threading.local()


@contextlib.contextmanager
def state_lock():
    """One read-modify-write of state.json at a time: across the daemon's threads (an RLock)
    and across processes (`python -m droidctl` next to the daemon: flock). Re-entrant."""
    with _STATE_LOCK:
        depth = getattr(_STATE_DEPTH, "n", 0)
        _STATE_DEPTH.n = depth + 1
        try:
            if depth:
                yield
                return
            import fcntl
            os.makedirs(home(), mode=0o700, exist_ok=True)
            with open(state_path() + ".lock", "a") as lk:
                fcntl.flock(lk, fcntl.LOCK_EX)
                yield
        finally:
            _STATE_DEPTH.n = depth


def device_state(serial):
    return load_state()["devices"].get(serial, {})


def update_device_state(serial, **fields):
    with state_lock():
        data = load_state()
        data["devices"].setdefault(serial, {}).update(fields)
        save_state(data)


def pop_device_field(serial, key):
    """Remove one field of a device's record (if it is there) -> its old value."""
    with state_lock():
        data = load_state()
        rec = data["devices"].get(serial)
        if not rec or key not in rec:
            return None
        old = rec.pop(key)
        save_state(data)
        return old


def clear_device_state(serial):
    with state_lock():
        data = load_state()
        if data["devices"].pop(serial, None) is not None:
            save_state(data)


# --------------------------------------------------------------------------
# enabled_accessibility_services (PURE): append ours, remove only ours
# --------------------------------------------------------------------------
def _canonical(entry):
    """`pkg/.Cls` and `pkg/pkg.Cls` name the same service; Android compares case-insensitively."""
    pkg, sep, cls = entry.strip().partition("/")
    if not sep:
        return entry.strip().lower()
    if cls.startswith("."):
        cls = pkg + cls
    return f"{pkg}/{cls}".lower()


def is_ours(entry):
    return _canonical(entry) == _canonical(COMPONENT)


def parse_services(value):
    """The colon-separated setting as a list. `settings get` prints "null" when unset."""
    if value is None or value.strip() in ("", "null"):
        return []
    return [e for e in value.strip().split(":") if e]


def join_services(entries):
    return ":".join(entries)


def add_service(entries):
    """Append ours if absent. Others keep their exact text and order. -> (entries, added)"""
    if any(is_ours(e) for e in entries):
        return list(entries), False
    return list(entries) + [COMPONENT], True


def remove_service(entries):
    """Drop only ours (either spelling). -> (entries, removed)"""
    kept = [e for e in entries if not is_ours(e)]
    return kept, len(kept) != len(entries)


# --------------------------------------------------------------------------
# adb host protocol (stdlib): devices and forwards without importing adbutils
# --------------------------------------------------------------------------
def _adb_host_query(service, timeout=3.0, _started=False):
    port = int(os.environ.get("ANDROID_ADB_SERVER_PORT", "5037"))
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
            s.sendall(f"{len(service):04x}{service}".encode())
            f = s.makefile("rb")
            status = f.read(4)
            size = f.read(4)
            body = f.read(int(size, 16)).decode() if len(size) == 4 else ""
    except OSError as e:
        # nothing listening: start a server once (the SDK's adb, the one on PATH, or
        # the one adbutils ships), as `adb devices` would, then ask again
        if not _started and start_adb_server():
            return _adb_host_query(service, timeout, _started=True)
        raise UserError(f"cannot reach the adb server on port {port}: {e}", "adb",
                        hint="start it with: adb start-server")
    if status != b"OKAY":
        raise UserError(f"adb {service}: {body or status!r}", "adb")
    return body


IOS_UDID = re.compile(r"^(?:[0-9A-Fa-f]{8}-[0-9A-Fa-f]{16}|[0-9a-f]{40})$")


def is_ios(serial):
    """An iPhone's hardware UDID (00008101-001E… or the older 40-hex form). PURE."""
    return bool(serial and IOS_UDID.match(serial))


def ios_devices():
    """UDIDs of iPhones attached over USB (usbmuxd); [] when there is no usbmuxd."""
    from droidctl.ios import transport
    try:
        return [d["udid"] for d in transport.list_devices(timeout=2.0) if d["udid"]]
    except UserError:
        return []


def list_devices():
    """[(serial, state)] for everything adb sees, including unauthorized/offline,
    plus attached iPhones (by UDID, state "device")."""
    out = []
    phones = [(u, "device") for u in ios_devices()]
    try:
        text = _adb_host_query("host:devices")
    except UserError:
        if phones:                      # an iPhone-only Mac needs no adb
            return phones
        raise
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) == 2:
            out.append((parts[0], parts[1]))
    return out + phones


def select_serial(requested, devices):
    """-d / ANDROID_SERIAL (passed in as `requested`), else the only ready device. PURE."""
    if requested:
        for serial, state in devices:
            if serial == requested:
                if state != "device":
                    raise UserError(f"device {serial} is {state}", "no-device",
                                    hint="accept the USB debugging prompt on the phone"
                                    if state == "unauthorized" else "")
                return serial
        raise UserError(f"device {requested} is not attached", "no-device",
                        hint="see: droidctl devices")
    ready = [s for s, st in devices if st == "device"]
    if len(ready) == 1:
        return ready[0]
    if not ready:
        others = ", ".join(f"{s} ({st})" for s, st in devices)
        raise UserError("no device attached" + (f"; not ready: {others}" if others else ""),
                        "no-device",
                        hint="accept the USB debugging prompt on the phone" if devices
                        else "connect a phone with USB debugging on")
    raise UserError(f"{len(ready)} devices attached: {', '.join(ready)}", "no-device",
                    hint="pick one with -d SERIAL or ANDROID_SERIAL")


def resolve_serial(requested):
    return select_serial(requested, list_devices())


def backend_for(serial):
    """DROIDCTL_BACKEND, else the backend `setup --backend` recorded for this phone, else a11y."""
    if is_ios(serial):
        return "ios"
    b = os.environ.get("DROIDCTL_BACKEND") or device_state(serial).get("backend") or "a11y"
    if b not in BACKENDS:
        raise UserError(f"backend {b!r}: use one of {', '.join(BACKENDS)}", "bad-args")
    return b


def find_forward(serial, forwards_text=None, remote=REMOTE):
    """The local tcp port of an existing `tcp:N <remote>` forward, or None."""
    text = _adb_host_query("host:list-forward") if forwards_text is None else forwards_text
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == serial and parts[2] == remote \
                and parts[1].startswith("tcp:"):
            return int(parts[1][4:])
    return None


# --------------------------------------------------------------------------
# adb via adbutils (lazy): shell, install, forward
# --------------------------------------------------------------------------
def adb_device(serial):
    """The adbutils device, on a client made now: `adbutils.adb` froze the server's
    host/port (ANDROID_ADB_SERVER_*) at import, and _adb_host_query reads them per call."""
    import adbutils
    return adbutils.AdbClient().device(serial)


def sh(d, cmd, timeout=30):
    """Run `adb shell` and return stripped stdout; adb failures become kind `adb`."""
    import adbutils
    try:
        return d.shell2(cmd, timeout=timeout).output.strip()
    except (adbutils.AdbError, adbutils.AdbTimeout, OSError) as e:
        raise UserError(f"adb shell {cmd!r}: {e}", "adb")


def shell_v2(d, line, timeout=30, label=None, encoding="utf-8"):
    """`adb shell LINE` over the adb server's shell_v2 protocol (no `adb` binary):
    -> adbutils ShellReturn (returncode, stdout, stderr). LINE goes to the device
    shell as is, as `adb shell` sends its space-joined words. adb failures become
    kind `adb`, named by `label` (default: the line's first two words);
    `encoding=None` keeps the output bytes."""
    import adbutils
    try:
        return d.shell2(line, timeout=timeout, encoding=encoding, v2=True)
    except (adbutils.AdbError, adbutils.AdbTimeout, OSError) as e:
        raise UserError(f"adb {label or 'shell ' + ' '.join(line.split()[:2])}: {e}", "adb")


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def ensure_forward(serial, remote=REMOTE):
    port = find_forward(serial, remote=remote)
    if port:
        return port
    import adbutils
    port = _free_port()
    try:
        adb_device(serial).forward(f"tcp:{port}", remote)
    except (adbutils.AdbError, OSError) as e:
        raise UserError(f"adb forward failed: {e}", "adb")
    return port


def remove_forward(serial, remote=REMOTE):
    port = find_forward(serial, remote=remote)
    if port:
        import adbutils
        try:
            adb_device(serial).forward_remove(f"tcp:{port}")
        except (adbutils.AdbError, OSError) as e:
            raise UserError(f"adb forward --remove failed: {e}", "adb")
    return port


def installed_version(d):
    """versionCode of the installed agent, or None if it is not installed."""
    if not sh(d, ["pm", "path", PKG]).startswith("package:"):
        return None
    m = re.search(r"versionCode=(\d+)", sh(d, ["dumpsys", "package", PKG]))
    return int(m.group(1)) if m else None


def get_services(d):
    return parse_services(sh(d, ["settings", "get", "secure", "enabled_accessibility_services"]))


def a11y_enabled(d):
    return sh(d, ["settings", "get", "secure", "accessibility_enabled"]) == "1"


# --------------------------------------------------------------------------
# the agent socket: NDJSON JSON-RPC 2.0 (stdlib only)
# --------------------------------------------------------------------------
# Device JSON-RPC error codes (PROTOCOL.md "Errors") -> (error.kind, message prefix)
DEVICE_ERRORS = {
    -32001: ("device", "the agent refused this connection"),
    -32002: ("stale-ref", "stale dump"),
    -32003: ("stale-ref", "gone"),
    -32004: ("disabled", "disabled"),
    -32005: ("offscreen", "not visible"),
    -32006: ("unsupported", "unsupported"),
    -32007: ("timeout", "timed out"),
    -32008: ("secure-window", "secure window"),
    -32009: ("device", "gesture cancelled"),
    -32010: ("screen-off", "the screen is locked or off (iOS runner's lock guard)"),
    -32011: ("occluded", "the touch point shows another element (iOS runner's hit-test)"),
    -32012: ("not-focused", "no input has the keyboard focus (iOS runner)"),
}


class AgentClient:
    """One persistent connection to the on-device agent, good for many calls.

    Pushed notifications (after `subscribe`) are queued while waiting for a reply
    and handed out by `notifications()`.
    """

    # Methods that only read device state, so repeating one is harmless. When the
    # service is unbound mid-request (an external UiAutomation client such as
    # `uiautomator dump` or Appium suppresses accessibility services; measured on
    # the SM-N950F: the socket closes ~0.7 s into a dump and the service is back
    # ~1.2 s later), these wait for the agent and are retried once. Actions never
    # are: they may already have been performed.
    IDEMPOTENT = frozenset({"ping", "echo", "gen", "tree", "events", "current",
                            "screenshot", "wait_idle", "wait_for"})
    REBIND_WAIT = 4.0

    def __init__(self, port, host="127.0.0.1", timeout=5.0):
        self.port, self.host = port, host
        self._id = 0
        self._notes = collections.deque(maxlen=5000)
        self._sock = None
        self._worked = False          # reconnect only after a working link was lost, so a
        self._open(timeout)           # phone without the agent still fails fast

    def _open(self, timeout):
        try:
            self._sock = socket.create_connection((self.host, self.port), timeout=timeout)
        except OSError as e:
            self._sock = None
            raise UserError(f"nothing listening on tcp:{self.port}: {e}", "connection")
        self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        # our own line buffer, not makefile(): a buffered file is unusable after
        # one read timeout ("cannot read from timed out object"), and bounded
        # waits for pushed events time out by design
        self._buf = bytearray()

    def _drop(self):
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        self._sock = None

    def _reconnect(self):
        """Wait for the agent to answer again on a fresh connection (adb accepts
        the connect even while nothing listens, so only a ping reply counts)."""
        self._drop()
        deadline = time.monotonic() + self.REBIND_WAIT
        last = None
        while time.monotonic() < deadline:
            try:
                self._open(1.0)
                self._request("ping", None, 1.0)
                return
            except UserError as e:
                last = e
                self._drop()
                time.sleep(0.1)
        raise UserError("the agent's service did not come back within "
                        f"{self.REBIND_WAIT:g}s ({last})", "connection",
                        hint="run: droidctl doctor (is Appium/uiautomator attached?)")

    def _readline(self):
        while True:
            i = self._buf.find(b"\n")
            if i >= 0:
                line = bytes(self._buf[:i + 1])
                del self._buf[:i + 1]
                return line
            chunk = self._sock.recv(65536)      # socket.timeout leaves _buf intact
            if not chunk:
                line = bytes(self._buf)
                self._buf.clear()
                return line
            self._buf += chunk

    def _read(self, method, timeout):
        self._sock.settimeout(timeout)
        line = self._readline()
        if not line:
            # adb accepts the forwarded connect even when nothing listens
            # on the device, then closes it: EOF here means no agent
            raise UserError("the agent closed the connection before replying "
                            "(service not running?)", "connection")
        try:
            return json.loads(line)
        except ValueError:
            raise UserError(f"the agent sent invalid JSON: {line[:200]!r}", "device")

    def call(self, method, params=None, timeout=10.0):
        if self._sock is None:                    # dropped by an earlier unbind
            self._reconnect()
        try:
            return self._request(method, params, timeout)
        except UserError as e:
            if e.kind != "connection":
                raise
            if not self._worked:
                raise
            if method not in self.IDEMPOTENT:
                self._drop()                      # the next call reconnects
                raise UserError(
                    f"{method}: the agent's service went away mid-request (an external UiAutomation "
                    "client such as uiautomator/Appium, or the service being disabled); "
                    "the action may or may not have been performed", "connection",
                    hint="run: droidctl snapshot to see the current state before repeating it",
                    data={"maybe_performed": True, "method": method})
        self._reconnect()
        return self._request(method, params, timeout)

    def _request(self, method, params, timeout):
        self._id += 1
        req = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            req["params"] = params
        try:
            self._sock.settimeout(timeout)
            self._sock.sendall(json.dumps(req, separators=(",", ":")).encode() + b"\n")
            while True:
                msg = self._read(method, timeout)
                if "id" not in msg:
                    self._notes.append(msg)       # a pushed event; keep it for notifications()
                    continue
                if msg["id"] is not None and msg["id"] != self._id:
                    continue                      # a late reply to an older request
                self._worked = True
                if "error" in msg:
                    raise error_from(method, msg["error"] or {})
                return msg.get("result")
        except socket.timeout:
            raise UserError(f"{method}: no reply within {timeout:g}s", "timeout")
        except (ConnectionError, OSError) as e:
            raise UserError(f"{method}: connection lost: {e}", "connection")

    def notifications(self, timeout=1.0):
        """Yield pushed notification params until `timeout` passes with none."""
        if self._sock is None:
            raise UserError("connection lost (the agent's service was unbound)", "connection")
        while True:
            while self._notes:
                yield self._notes.popleft().get("params")
            try:
                msg = self._read("notification", timeout)
            except socket.timeout:
                return
            except (ConnectionError, OSError) as e:
                raise UserError(f"connection lost: {e}", "connection")
            if "id" not in msg:
                yield msg.get("params")

    # -- typed wrappers (PROTOCOL.md). Timeouts cover the device-side wait plus slack.
    def ping(self):
        return self.call("ping")

    def tree(self, not_important=False, timeout=None, budget_ms=None, max_nodes=None):
        params = {"not_important": not_important}
        if budget_ms:
            params["budget_ms"] = int(budget_ms)
        if max_nodes:
            params["max_nodes"] = int(max_nodes)
        if timeout is None:
            timeout = max(10.0, (budget_ms or 2000) / 1000 + 8)
        return self.call("tree", params, timeout=timeout)

    def act(self, dump, handle, action=None, custom=None, args=None, settle=None,
            force=False, event_ms=None):
        p = {"dump": dump, "handle": handle}
        if custom is not None:
            p["custom"] = custom
        else:
            p["action"] = action
        if args:
            p["args"] = args
        if settle is not None:
            p["settle"] = settle
        if force:
            p["force"] = True
        if event_ms is not None:
            p["event_ms"] = event_ms
        return self.call("act", p, timeout=_settle_budget(settle))

    def gesture(self, type, points, ms=None, settle=None):
        p = {"type": type, "points": [list(map(int, pt)) for pt in points]}
        if ms is not None:
            p["ms"] = ms
        if settle is not None:
            p["settle"] = settle
        return self.call("gesture", p, timeout=_settle_budget(settle) + (ms or 0) / 1000)

    def global_action(self, name, settle=None):
        p = {"name": name}
        if settle is not None:
            p["settle"] = settle
        return self.call("global", p, timeout=_settle_budget(settle))

    def events(self, since=0, limit=None):
        p = {"since": since}
        if limit:
            p["limit"] = limit
        return self.call("events", p)

    def wait_idle(self, quiet_ms=150, timeout_ms=2000):
        return self.call("wait_idle", {"quiet_ms": quiet_ms, "timeout_ms": timeout_ms},
                         timeout=timeout_ms / 1000 + 5)

    def wait_for(self, timeout_ms=5000, **cond):
        cond = {k: v for k, v in cond.items() if v is not None}
        return self.call("wait_for", dict(cond, timeout_ms=timeout_ms), timeout=timeout_ms / 1000 + 5)

    def current(self):
        return self.call("current")

    def clipboard(self, set=None):
        return self.call("clipboard", {} if set is None else {"set": set})

    def subscribe(self, events=None):
        return self.call("subscribe", {"events": list(events)} if events else {})

    def unsubscribe(self):
        return self.call("unsubscribe")

    def clone(self, timeout=5.0):
        """Another connection to the same agent (the daemon's event and side links)."""
        return AgentClient(self.port, self.host, timeout=timeout)

    def close(self):
        self._drop()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def error_from(method, err):
    """A device JSON-RPC error object -> UserError with the right error.kind."""
    code = err.get("code")
    text = err.get("message", "unknown error")
    kind, _ = DEVICE_ERRORS.get(code, ("device", ""))
    if code == -32001:
        return UserError(f"the agent refused this connection: {text}", kind)
    if code in DEVICE_ERRORS:
        return UserError(f"{method}: {text}", kind)
    return UserError(f"{method}: {text} (code {code})", kind)


def _settle_budget(settle):
    """Seconds to wait for a reply that may include a device-side settle and a tree dump."""
    t = 5.0
    if settle:
        t += settle.get("timeout_ms", 2000) / 1000 + 3.0   # + the tree dump's 2 s budget
    return t


def screenshot(client, serial, scale=0.5, quality=70, crop=None):
    """A downscaled JPEG: the agent's takeScreenshot (API 30+), else `adb exec-out screencap`.

    -> {format, w, h, scale, data (base64), source}. FLAG_SECURE raises secure-window
    from the agent; screencap of a secure window comes back black (not detectable here).
    """
    p = {"scale": scale, "quality": quality}
    if crop:
        p["crop"] = list(crop)
    try:
        r = client.call("screenshot", p, timeout=10.0)
        r["source"] = "runner" if is_ios(serial) else "agent"
        return r
    except UserError as e:
        if e.kind != "unsupported" or is_ios(serial):
            raise
    return screencap_jpeg(serial, scale, quality, crop)


def secure_windows(dumpsys_text):
    """Names of on-screen FLAG_SECURE windows in `dumpsys window windows` output.

    The API < 30 screenshot path is `screencap`, which renders a secure window
    black instead of failing; this is how we refuse to pass that off as a real
    screenshot. Pure (tested on real captures)."""
    import re
    out = []
    for block in re.split(r"\n(?=  Window #\d+ )", dumpsys_text):
        m = re.match(r"\s*Window #\d+ Window\{\S+ \S+ ([^}]*)\}", block)
        if not m:
            continue
        flags = re.search(r"\bfl=([^\n]*)", block)
        if (flags and re.search(r"\bSECURE\b", flags.group(1))
                and "isVisible=true" in block and "mHasSurface=true" in block):
            out.append(m.group(1))
    return out


def screencap_jpeg(serial, scale=0.5, quality=70, crop=None):
    import base64
    import io
    d = adb_device(serial)
    try:
        dump = shell_v2(d, "dumpsys window windows", timeout=15).stdout
    except UserError:
        dump = ""
    secure = secure_windows(dump)
    if secure:
        raise UserError(f"a FLAG_SECURE window is on screen ({secure[0]}); screencap would return "
                        "a black image, not the screen", "secure-window",
                        hint="snapshot still works on secure windows")
    # `adb exec-out screencap -p`: shell_v2 keeps stdout binary-clean and apart from stderr
    r = shell_v2(d, "screencap -p", timeout=15, label="screencap", encoding=None)
    png = r.stdout
    if r.returncode != 0 or not png.startswith(b"\x89PNG\r\n\x1a\n"):
        why = (r.stderr.decode(errors="replace").strip() or f"exit {r.returncode}, {len(png)} bytes, not a PNG")
        raise UserError(f"screencap failed: {why[:300]}", "adb")
    try:
        from PIL import Image
    except ImportError:
        raise UserError("Pillow is needed for screenshots on API < 30", "missing-dep",
                        hint="pip install pillow")
    img = Image.open(io.BytesIO(png)).convert("RGB")
    if crop:
        img = img.crop(tuple(crop))
    if scale != 1:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return {"format": "jpeg", "w": img.width, "h": img.height, "scale": scale,
            "data": base64.b64encode(buf.getvalue()).decode(), "source": "screencap"}


def adb_path():
    """The SDK's adb when ANDROID_HOME points at one, else the one on PATH, else the
    binary adbutils ships (so a plain `pipx install droidctl` needs no platform-tools)."""
    import shutil
    home = os.environ.get("ANDROID_HOME") or os.path.expanduser("~/Android/Sdk")
    cand = os.path.join(home, "platform-tools", "adb")
    if os.path.exists(cand):
        return cand
    found = shutil.which("adb")
    if found:
        return found
    bundled = _bundled_adb()
    return bundled or "adb"


def _bundled_adb():
    """adbutils' own adb binary, located without importing adbutils (~150 ms)."""
    import importlib.util
    spec = importlib.util.find_spec("adbutils")
    for loc in (spec.submodule_search_locations or []) if spec else []:
        for name in ("adb", "adb.exe"):
            p = os.path.join(loc, "binaries", name)
            if os.path.isfile(p):
                return p
    return None


def start_adb_server():
    """`adb start-server` with adb_path(); True if it ran. Only when none answers,
    so an existing server (whatever its version) is never replaced. This is the one
    use of an `adb` executable: everything else speaks the server's protocol, so
    with a server (or a relay to one) on the port no binary is ever looked for,
    and without a binary this just returns False."""
    import subprocess
    try:
        return subprocess.run([adb_path(), "start-server"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def diagnose(serial):
    """Why is the agent unreachable? Raises the most precise UserError it can."""
    d = adb_device(serial)
    if installed_version(d) is None:
        raise UserError(f"the droidctl agent is not installed on {serial}", "not-installed",
                        hint="run: droidctl setup")
    if not any(is_ours(e) for e in get_services(d)):
        raise UserError(f"the agent is installed but its accessibility service is not enabled on {serial}",
                        "not-installed", hint="run: droidctl setup")
    if not a11y_enabled(d):
        raise UserError("the agent's service is listed but accessibility_enabled is 0",
                        "not-installed", hint="run: droidctl setup")
    raise UserError("the agent's service is enabled but its socket does not answer "
                    "(Android may not have bound it yet, stopped restarting it after crashes, "
                    "or Appium/uiautomator2 is suppressing it)",
                    "connection", hint="run: droidctl setup (rebinds it), or droidctl doctor",
                    data={"reason": "not-bound"})


# Set by the daemon: connect() then hands out the device's warm, shared session
# (same AgentClient API, a tree cache behind `tree`) instead of a new socket.
_connect_hook = None


def open_client(serial, port, timeout=5.0):
    """A new connection to the agent (or iOS runner) of a device that is already
    connected: the daemon's event and side links, `watch`."""
    if is_ios(serial):
        from droidctl.ios.client import IosClient
        return IosClient(serial, port, timeout=timeout)
    return AgentClient(port, timeout=timeout)


def connect(serial, timeout=5.0):
    """Open an AgentClient and ping it: -> (client, ping_result).

    Uses the existing forward; on failure re-creates the forward once, then
    diagnoses (not installed / not enabled / not bound) with a typed error.
    Inside the daemon the client is the device's pooled session; closing it is
    cheap either way, so callers always close.
    """
    if _connect_hook is not None:
        return _connect_hook(serial, timeout)
    return _connect(serial, timeout)


def _connect(serial, timeout=5.0):
    backend = backend_for(serial)
    if backend == "ios":
        from droidctl.ios import runner
        return runner.connect(serial, timeout)
    if backend == "uiautomation":
        return _connect_ua(serial, timeout)
    return _connect_remote(serial, REMOTE, timeout) or diagnose(serial)


def _connect_remote(serial, remote, timeout):
    """(client, ping) over the forward to `remote`, re-creating the forward once;
    None when nothing answers (and then no forward is left behind)."""
    for attempt in (0, 1):
        port = find_forward(serial, remote=remote) if attempt == 0 else None
        if port is None:
            if attempt == 0:
                continue
            remove_forward(serial, remote)
            port = ensure_forward(serial, remote)
        try:
            c = AgentClient(port, timeout=timeout)
            try:
                return c, c.call("ping", timeout=timeout)
            except UserError:
                c.close()
                raise
        except UserError as e:
            if e.kind != "connection":
                raise
    # the forward we just made leads nowhere; don't leave it behind
    remove_forward(serial, remote)
    return None


def _connect_ua(serial, timeout):
    """Backend B: connect, (re)launching the agent process if it isn't running (it
    dies on reboot, when killed, and after its idle timeout) or is older than ours."""
    remote = REMOTES["uiautomation"]
    got = _connect_remote(serial, remote, timeout)
    if got and (got[1].get("versionCode") or 0) >= AGENT_VERSION_CODE:
        return got
    if got:
        got[0].close()
        stop_ua(serial, remove=False)
    launch_ua(serial)
    got = _connect_remote(serial, remote, timeout)
    if not got:
        raise UserError("the uiautomation agent started but its socket does not answer", "connection",
                        hint=f"see: adb shell cat {UA_LOG}")
    return got


# --------------------------------------------------------------------------
# backend B's process: push, launch, stop, status
# --------------------------------------------------------------------------
def ua_command(idle_ms=UA_IDLE_MS):
    """The shell line that starts backend B, detached (its own session, so it
    outlives this adb shell) with its output in UA_LOG. PURE.

    `setsid` runs in the foreground: it is then not a process-group leader, so it
    calls setsid() itself before exec'ing the `sh -c` that backgrounds the agent,
    and the adb shell returns only once the new session exists. Backgrounding
    `setsid` instead raced adbd, which kills the shell's process group on exit:
    measured on the SM-N950F, the agent died before detaching in 4 of 4 launches
    through adbutils; foreground setsid survived 5 of 5 (~120 ms)."""
    return (f"CLASSPATH={UA_APK} setsid sh -c 'app_process /system/bin {UA_MAIN} --idle-ms {int(idle_ms)} "
            f"</dev/null >{UA_LOG} 2>&1 &'")


def parse_ua_log(text):
    """-> ("ready"|"busy"|"socket"|"failed"|None, message). The agent writes one
    status line: `I ready …` or `E <reason>: …`. PURE."""
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("I ready"):
            return "ready", line[2:]
        if line.startswith("E "):
            reason, _, msg = line[2:].partition(":")
            return reason.strip(), msg.strip() or line
    return None, ""


def _local_md5(path):
    import hashlib
    with open(path, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def launch_ua(serial, idle_ms=UA_IDLE_MS, wait_s=6.0):
    """Push the agent APK (not installed) and start backend B. Raises `suppressed`
    when another UiAutomation client (Appium, uiautomator2) holds the one slot."""
    if not os.path.exists(APK_PATH):
        raise UserError(f"the agent APK is not bundled ({APK_PATH})", "missing-dep", hint="run: make apk")
    d = adb_device(serial)
    if sh(d, f"md5sum {UA_APK} 2>/dev/null").split(" ")[0] != _local_md5(APK_PATH):
        d.sync.push(APK_PATH, UA_APK)
    sh(d, f"rm -f {UA_LOG}; " + ua_command(idle_ms))
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        state, msg = parse_ua_log(sh(d, f"cat {UA_LOG} 2>/dev/null"))
        if state == "ready":
            return msg
        if state == "busy":
            raise UserError(f"another UiAutomation client holds the device: {msg}", "suppressed",
                            hint="stop uiautomator/Appium first (only one UiAutomation at a time)")
        if state == "socket":
            return msg                        # another instance already serves the socket
        if state is not None:
            raise UserError(f"the uiautomation agent failed to start: {msg}", "device",
                            hint=f"see: adb shell cat {UA_LOG}")
        time.sleep(0.1)
    raise UserError(f"the uiautomation agent did not start within {wait_s:g}s", "timeout",
                    hint=f"see: adb shell cat {UA_LOG}")


def ua_pids(d):
    out = sh(d, f"pgrep -f {UA_PATTERN} 2>/dev/null")
    return [int(p) for p in out.split() if p.isdigit()]


def stop_ua(serial, remove=True):
    """Stop backend B (politely: `shutdown` releases the UiAutomation; then any
    leftover is killed) and, with `remove`, delete its files and forward.
    -> {"stopped": bool, "removed": bool}"""
    stopped = False
    port = find_forward(serial, remote=REMOTES["uiautomation"])
    if port:
        try:
            with AgentClient(port, timeout=1.0) as c:
                c.call("shutdown", timeout=2.0)
                stopped = True
        except UserError:
            pass
    d = adb_device(serial)
    for _ in range(20):
        if not ua_pids(d):
            break
        time.sleep(0.1)
    if ua_pids(d):
        sh(d, f"pkill -f {UA_PATTERN}")
        stopped = True
    removed = False
    if remove:
        removed = bool(sh(d, f"ls {UA_APK} 2>/dev/null"))
        sh(d, f"rm -f {UA_APK} {UA_LOG}")
        remove_forward(serial, REMOTES["uiautomation"])
    return {"stopped": stopped, "removed": removed}


def median(xs):
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def rtt_stats(samples_ms):
    s = sorted(samples_ms)
    p95 = s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]
    return {"n": len(s), "min": round(s[0], 3), "median": round(median(s), 3),
            "p95": round(p95, 3), "max": round(s[-1], 3)}


def time_pings(client, count):
    samples = []
    for _ in range(count):
        t0 = time.perf_counter()
        client.call("ping")
        samples.append((time.perf_counter() - t0) * 1000)
    return samples
