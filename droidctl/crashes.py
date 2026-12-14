"""App crashes, ANRs and native crashes from Android's dropbox (`dumpsys dropbox`).

The dropbox outlives logcat clears and process deaths, and the shell user may read
it. `dumpsys dropbox --print WORD...` keeps the entries that match EVERY word (a
word matches an entry's tag, or part of its date), so each tag is its own call.
The record shape (time, kind, package, pid, summary, stack) is the one iOS crash
reports can share later. Format verified on API 28 (SM-N950F) only."""

import datetime
import re

from droidctl.core import UserError

TAGS = {
    "data_app_crash": "crash", "system_app_crash": "crash",
    "data_app_anr": "anr", "system_app_anr": "anr",
    "data_app_native_crash": "native", "system_app_native_crash": "native",
}
KINDS = ("crash", "anr", "native")
SEP = "=" * 40
STACK_LINES = 12
NO_ENTRIES = "(No entries found.)"
_HEAD = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (\S+) \((.*)\)\s*$")
_KV = re.compile(r"^([A-Za-z][A-Za-z0-9-]*): ?(.*)$")
_FRAME = re.compile(r"^\s+#\d+ pc ")
_DUR = re.compile(r"^(\d+(?:\.\d+)?)\s*([smhd])$")
TIME_FMT = "%Y-%m-%d %H:%M:%S"


def shell_command(tags):
    """One device shell line: the phone's clock first, then each tag's entries."""
    return "date '+%Y-%m-%d %H:%M:%S %z'; for t in " + " ".join(tags) + \
           "; do dumpsys dropbox --print $t; done"


def parse_entries(text):
    """[entry] of `dumpsys dropbox --print TAG` output (any number of calls joined).

    Raises `unsupported` if the text has entries but none of them parses, or neither
    entries nor the "no entries" line: an empty list must mean "no crashes", never
    "a format this code doesn't know" (an API level other than 28, say)."""
    chunks = text.split(SEP + "\n")
    out, unparsed = [], 0
    for chunk in chunks[1:]:
        e = _parse_entry(chunk)
        if e is None:
            unparsed += 1
        else:
            out.append(e)
    if not out and (unparsed or (NO_ENTRIES not in text and "Drop box contents" not in text)):
        raise UserError("could not read the phone's dropbox output (an unknown format)", "unsupported",
                        hint="the format is verified on Android 9 (API 28) only",
                        data={"head": text[:400]})
    return out


def _parse_entry(chunk):
    lines = chunk.rstrip("\n").split("\n")
    m = _HEAD.match(lines[0]) if lines else None
    if not m:
        return None
    when, tag, desc = m.groups()
    headers, packages, i = {}, [], 1
    while i < len(lines) and lines[i].strip():
        kv = _KV.match(lines[i])
        if not kv:
            break
        if kv.group(1) == "Package":
            packages.append(kv.group(2))
        else:
            headers.setdefault(kv.group(1), kv.group(2))
        i += 1
    body = lines[i:]
    while body and not body[0].strip():
        body = body[1:]
    while body and not body[-1].strip():
        body = body[:-1]
    return {"time": when, "tag": tag, "desc": desc, "headers": headers, "packages": packages, "body": body}


def _pkg_name(p):
    return p.split(" ", 1)[0]


def _version(packages):
    if not packages:
        return None
    parts = packages[0].split(" ", 1)
    return parts[1] if len(parts) > 1 else None


def record(e, phone_tz=None, full=False):
    """The shared record of one entry: small by default (a capped stack, no CPU tables)."""
    kind = TAGS.get(e["tag"], "other")
    h, body = e["headers"], e["body"]
    proc = h.get("Process")
    pid = h.get("PID")
    pid = int(pid) if pid and pid.isdigit() and int(pid) > 0 else None   # ANRs say PID: 0
    rec = {"time": iso_time(e["time"], phone_tz), "kind": kind, "tag": e["tag"],
           "system": e["tag"].startswith("system_"),
           "package": _pkg_name(e["packages"][0]) if e["packages"] else (proc or "").split(":")[0] or None,
           "process": proc, "pid": pid, "version": _version(e["packages"])}
    if len(e["packages"]) > 1:
        rec["packages"] = [_pkg_name(p) for p in e["packages"]]
    if h.get("Foreground") in ("Yes", "No"):
        rec["foreground"] = h["Foreground"] == "Yes"
    summary, stack, extra = None, [], {}
    if kind == "crash":
        summary = body[0].strip() if body else None
        stack = [x.strip() for x in body[1:]]
        causes = [x.strip() for x in body if x.startswith("Caused by:")]
        if causes:
            extra["causes"] = causes
    elif kind == "native":
        summary = next((x.strip() for x in body if x.startswith("signal ")), None)
        abort = next((x.split(":", 1)[1].strip() for x in body if x.startswith("Abort message:")), None)
        if abort:
            extra["abort"] = abort
        stack = [x.strip() for x in body if _FRAME.match(x)]
    elif kind == "anr":
        summary = h.get("Subject")
    rec["summary"] = summary
    rec.update(extra)
    if kind != "anr":
        rec["stack"] = stack if full else stack[:STACK_LINES]
    if full:
        rec["headers"] = h
        rec["body"] = "\n".join(body)
    return rec


def matches_pkg(rec, pkg):
    """The app's own entries: its Package line(s), or its process with any :suffix."""
    return pkg in (rec.get("packages") or [rec.get("package")]) or \
        (rec.get("process") or "").split(":")[0] == pkg


def parse_clock(line):
    """`date '+%Y-%m-%d %H:%M:%S %z'` -> (naive local datetime, tzinfo or None)."""
    line = (line or "").strip()
    try:
        aware = datetime.datetime.strptime(line, TIME_FMT + " %z")
        return aware.replace(tzinfo=None), aware.tzinfo
    except ValueError:
        pass
    try:
        return datetime.datetime.strptime(line[:19], TIME_FMT), None
    except ValueError:
        return None, None


def iso_time(when, tz=None):
    """Dropbox times are the phone's local time with no zone: add the phone's offset."""
    try:
        t = datetime.datetime.strptime(when, TIME_FMT)
    except ValueError:
        return when
    return (t.replace(tzinfo=tz) if tz else t).isoformat()


def since_cutoff(spec, phone_now):
    """--since 10m|2h|1d|90s, or a phone-local time 'YYYY-MM-DD HH:MM[:SS]' -> naive datetime."""
    spec = (spec or "").strip()
    m = _DUR.match(spec)
    if m:
        if phone_now is None:
            raise UserError("could not read the phone's clock for --since", "adb")
        n, unit = float(m.group(1)), m.group(2)
        return phone_now - datetime.timedelta(**{{"s": "seconds", "m": "minutes", "h": "hours",
                                                  "d": "days"}[unit]: n})
    for fmt in (TIME_FMT, "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(spec, fmt)
        except ValueError:
            continue
    raise UserError(f"--since {spec!r}: expected a duration (90s, 10m, 2h, 1d) or a phone-local "
                    "time (YYYY-MM-DD HH:MM[:SS])", "bad-args")


def collect(text, kinds=None, pkg=None, since=None, max_n=20, full=False):
    """Parse the device output of shell_command(): (records oldest first, phone time str)."""
    first, _, rest = text.partition("\n")
    now, tz = parse_clock(first)
    cutoff = since_cutoff(since, now) if since else None
    recs = []
    for e in parse_entries(rest):
        if e["tag"] not in TAGS or (kinds and TAGS[e["tag"]] not in kinds):
            continue
        if cutoff is not None:
            try:
                if datetime.datetime.strptime(e["time"], TIME_FMT) < cutoff:
                    continue
            except ValueError:
                pass
        r = record(e, tz, full=full)
        if pkg and not matches_pkg(r, pkg):
            continue
        recs.append(r)
    recs.sort(key=lambda r: r["time"])
    total = len(recs)
    if max_n and max_n > 0:
        recs = recs[-max_n:]
    return recs, total, (now.replace(tzinfo=tz).isoformat() if now else None)


def render(recs, total):
    """Compact text: one header line per entry, its summary and the top of its stack."""
    if not recs:
        return "(no crashes)"
    out = []
    if total > len(recs):
        out.append(f"(the newest {len(recs)} of {total}; --max to see more)")
    for r in recs:
        who = r.get("package") or r.get("process") or "?"
        bits = [f"pid {r['pid']}"] if r.get("pid") else []
        if r.get("foreground") is not None:
            bits.append("foreground" if r["foreground"] else "background")
        if r.get("system"):
            bits.append("system app")
        out.append(f"{r['time']}  {r['kind']:<6} {who}" + (f" ({', '.join(bits)})" if bits else ""))
        if r.get("summary"):
            out.append("  " + r["summary"])
        if r.get("abort"):
            out.append("  abort: " + r["abort"])
        for x in (r.get("stack") or [])[:4]:
            out.append("    " + x)
        for c in r.get("causes") or []:
            out.append("  " + c)
    return "\n".join(out)
