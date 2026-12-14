"""One source for the agent guidance: the playbook (what to run when a result looks wrong),
the topic list (each topic is a Claude Code skill and a `droidctl guide` topic), and the
renderers that turn droidctl/guides/*.md into skills, guides and docs.

Stdlib only at import time: cli.build_parser imports GUIDE_TOPICS, and this module
reaches back into cli lazily (the generated tables come from the parser).
"""
import json
import os
import re
from collections import namedtuple

# platforms: "both" | "android" | "ios"; core / mcp: shown in the core skill / the MCP instructions
Row = namedtuple("Row", "symptom run why platforms topic core mcp")

PLAYBOOK = [
    Row("an action's result shows the home screen, or the app you drove is gone",
        "`crashes --pkg PKG --since 5m`; empty → `logs --pkg PKG --level E`",
        "a crash or ANR is in the dropbox even after logcat moved on", "android", "debug", True, True),
    Row("`launch` failed with `timeout`",
        "`crashes --pkg PKG --since 5m`, then `logs --pkg PKG --level E`; "
        "only after that retry with `launch PKG --stop`",
        "an app that dies on start never shows a window", "android", "debug", True, False),
    Row("an \"isn't responding\" dialog, or the app froze",
        "`crashes --pkg PKG --kind anr --full`, then `logs --pkg PKG --level W`",
        "an ANR's reason and thread dump are only in its full body", "android", "debug", True, False),
    Row("`handled:true` / \"unchanged, but the app received the click\", and you expected something",
        "don't tap again; `logs --pkg PKG --level W` for what the app did",
        "the tap arrived; a second one clicks twice", "both", "debug", True, True),
    Row("a warning says the click was performed but nothing happened",
        "check the screen, then `tap … --method gesture` once",
        "some views ignore ACTION_CLICK but take a touch", "android", "core", True, False),
    Row("not where you thought (`not-found` naming another screen)",
        "`current`, then `back` or `launch PKG`",
        "the app or a dialog moved you", "both", "core", True, False),
    Row("something loads after the action (a spinner, a \"still loading\" warning)",
        "`wait --role progress --gone` or `wait --text X --timeout 20` (seconds)",
        "actions settle on the screen, not on the network", "both", "core", True, True),
    Row("you need pass/fail on a state",
        "`expect --text X --checked` (or `expect --text X --value V`, `expect --text X --gone`)",
        "a typed assertion-failed beats reading a snapshot", "both", "debug", True, False),
    Row("several controls with one label (`ambiguous`)",
        "a spatial locator (`tap --text X --right-of Y`), or `where REF` to see where it is",
        "refs and locators never pick by position", "both", "core", True, False),
    Row("the target scrolled away (`offscreen`)",
        "`tap --text X --scroll` or `scroll-to --text X`",
        "it scrolls the element's own list", "both", "core", True, False),
    Row("a blank screen, or `no tree for app window`",
        "`diagnose`; after an action, crash? `crashes --pkg PKG --since 5m` first",
        "hardened apps hide from accessibility services", "android", "core", True, True),
    Row("`not-installed`, `connection` or `no-device`",
        "`doctor` (give its `next_steps` to the user)",
        "it checks every link to the phone", "both", "core", True, True),
    Row("`dispatched: maybe` or `unconfirmed`",
        "`snapshot`, then repeat only if it visibly didn't happen",
        "the action may already have run", "both", "core", True, True),
    Row("you'll need logs per step later",
        "`mark \"step\"` before each step; afterwards `logs --marks`",
        "marks cut logcat (and a proxy capture) into steps", "both", "debug", False, False),
    Row("what happened while you weren't looking",
        "the next result's `between_calls` (daemon mode only); `watch --timeout 5` for what comes next",
        "watch only sees events after it starts", "both", "debug", False, False),
    Row("you need an app's traffic",
        "`proxy on --app PKG`, `mark \"step\"` per step, `proxy log --failed`, always `proxy off`",
        "proxy off restores the phone owner's own VPN setup", "android", "proxy", True, False),
    Row("you need a package name",
        "`apps --filter TEXT` (package names on Android, bundle ids and display names on iOS)",
        "launch, logs and crashes take the package", "both", "core", True, False),
]

TOPICS = {
    "core": {"skill": "droidctl", "description": (
        "Drive a real Android phone, emulator or iPhone from the shell through its accessibility "
        "tree: read the screen as elements with refs, tap/type/scroll by element (not coordinates), "
        "wait for UI state, launch apps, take screenshots, batch steps. Use whenever a task needs a "
        "phone: automating a flow, testing an app, reproducing a UI bug, or checking what a screen "
        "shows. Requires the `droidctl` CLI.")},
    "debug": {"skill": "droidctl-debug", "description": (
        "Find out why an Android or iPhone app crashed, froze, closed, restarted or did nothing, with "
        "droidctl: crash and ANR reports, the app's logcat, markers between steps, pushed events, and "
        "assertions on element state. Use when testing or verifying an app, reproducing a bug, reading "
        "logs/logcat, or when a droidctl result shows the home screen, a missing app, or no change.")},
    "proxy": {"skill": "droidctl-proxy", "description": (
        "Capture or inspect one Android app's HTTP/API traffic with droidctl: route only that app "
        "through a per-app VPN to your proxy, mark steps, read failed requests, and restore the phone "
        "owner's own VPN setup afterwards. Use for API inspection, interception, pentesting, or network "
        "errors in an app under test.")},
    "ios": {"skill": "droidctl-ios", "description": (
        "Drive an iPhone with droidctl: guided setup (Trust, Developer Mode, Apple sign-in), signing "
        "errors, and how iOS differs (points not pixels, no system Back, pop-ups, typing, logs). Use "
        "when droidctl devices shows an iPhone, the task names one, or an error kind is signing, "
        "not-trusted or profile-expired.")},
}

GUIDE_TOPICS = ("core", "debug", "proxy", "ios", "commands")

# commands the core skill's table leaves out (`droidctl guide commands` has them all)
CORE_TABLE_HIDE = {"version", "cheat", "skill", "guide", "dump-fixture", "login", "logout", "daemon",
                   "serve", "mcp", "ping"}

GUIDES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guides")
_PLATFORM_LABEL = {"android": "Android: ", "ios": "iOS: ", "both": ""}


def playbook_table(rows):
    """Rows as a Markdown `| when you see | run |` table; platform-only rows say so."""
    lines = ["| when you see | run |", "|---|---|"]
    for r in rows:
        run = (_PLATFORM_LABEL[r.platforms] + r.run).replace("|", "\\|")
        lines.append(f"| {r.symptom.replace('|', chr(92) + '|')} | {run} |")
    return "\n".join(lines)


def _command_names():
    from droidctl import cli
    import argparse
    parser = cli.build_parser()
    subact = next(x for x in parser._actions if isinstance(x, argparse._SubParsersAction))
    return set(subact.choices)


def commands_in(run):
    """Each backticked span of a playbook `run` that starts with a command name (or alias)."""
    names = _command_names()
    return [s for s in re.findall(r"`([^`]+)`", run) if s.split() and s.split()[0] in names]


def command_reference():
    """Every command: its usage line, then each of its options with the argparse help."""
    from droidctl import cli
    import argparse
    parser = cli.build_parser()
    subact = next(x for x in parser._actions if isinstance(x, argparse._SubParsersAction))
    out, locator_help = [], None
    for r in cli._surface():
        sp = subact.choices[r["command"]]
        # the locator group is folded into LOCATOR (explained once, above) only where all of it is
        folded = set(cli._UNIVERSAL_OPTS) | (set(cli._LOCATOR_OPTS)
                                             if all(o in r["options"] for o in cli._LOCATOR_OPTS) else set())
        alias = f" (alias {', '.join(r['aliases'])})" if r["aliases"] else ""
        usage = cli._doc_usage(r)
        out.append(f"### {r['command']}{alias}\n`{r['command']}{' ' + usage if usage else ''}`"
                   + (f": {r['help']}" if r["help"] else ""))
        opts = []
        for act in sp._actions:
            if act.dest == "help" or not act.help:
                continue
            if act.option_strings:
                tok = next((o for o in r["options"] if o.split()[0] == act.option_strings[-1]), None)
                if tok in folded:
                    if tok == cli._LOCATOR_OPTS[0] and locator_help is None:
                        locator_help = sp
                    continue
                names = ", ".join(act.option_strings[:-1] + [tok or act.option_strings[-1]])
            else:
                names = act.metavar or act.dest
            opts.append(f"- `{names}`: {act.help}")
        out.append("\n".join(opts))
    head = ["Every device command also takes `--json` (one JSON value on stdout), `-d SERIAL` "
            "(`--device`; else `ANDROID_SERIAL`, else the single attached device) and `--no-auto-setup`. "
            "Timeouts (`--timeout`) are seconds; `--settle`, `--quiet` and `--ms` are milliseconds."]
    if locator_help is not None:
        loc = [f"- `{a.option_strings[-1]}{' ' + a.metavar if a.metavar else ''}`: {a.help}"
               for a in locator_help._actions
               if a.option_strings and any(o.split()[0] == a.option_strings[-1] for o in cli._LOCATOR_OPTS)]
        head.append("`LOCATOR` in a usage line is one of:\n" + "\n".join(loc))
    return "\n\n".join(head + [x for x in out if x])


def _read_guide(name):
    from droidctl.core import UserError
    path = os.path.join(GUIDES_DIR, f"{name}.md")
    if not os.path.exists(path):
        raise UserError(f"guides/{name}.md is missing from the installed package", "missing-dep")
    with open(path, encoding="utf-8") as f:
        return f.read()


def topic_text(name):
    """A topic's body (no frontmatter) with the generated parts filled in; `commands` is all generated."""
    from droidctl import cli
    if name == "commands":
        return ("# droidctl: every command\n\n" + cli._command_table() + "\n\n## Options\n\n"
                + command_reference() + "\n")
    body = _read_guide(name)
    subs = {"<!-- ERROR-KINDS -->": cli._error_kind_list,
            "<!-- COMMANDS:core -->": lambda: cli._command_table(exclude=CORE_TABLE_HIDE),
            "<!-- PLAYBOOK:core -->": lambda: playbook_table([r for r in PLAYBOOK if r.core]),
            "<!-- PLAYBOOK:debug -->": lambda: playbook_table([r for r in PLAYBOOK if r.topic == "debug"])}
    for k, fn in subs.items():
        if k in body:
            body = body.replace(k, fn())
    return body


def skill_text(name):
    """The Claude Code skill for a topic: frontmatter (name, description) + topic_text."""
    t = TOPICS[name]
    # a JSON string is a valid YAML double-quoted scalar: the descriptions contain ": "
    return (f"---\nname: {t['skill']}\ndescription: {json.dumps(t['description'], ensure_ascii=False)}\n"
            f"---\n\n{topic_text(name)}")


_BLOCK = re.compile(r"(<!-- BEGIN guide:(\w+) -->\n).*?(<!-- END guide:\2 -->)", re.S)


def _agents_block(name):
    """A block's generated text. Guide bodies lose their `Assumes the droidctl skill's rules` line and
    their H1 (AGENTS.md has its own headings); the headings below are pushed one level down."""
    if name == "playbook":
        return playbook_table(PLAYBOOK)
    out, fenced = [], False
    body = topic_text(name)
    if name == "debug":    # the playbook block above already has every row
        body = body.replace(playbook_table([r for r in PLAYBOOK if r.topic == "debug"]), "")
    for line in body.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced:
            if line.startswith("Assumes the `droidctl` skill's rules") or line.startswith("# "):
                continue
            if line.startswith("##"):
                line = "#" + line
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip("\n")


def render_agents_md(text):
    """AGENTS.md with each `<!-- BEGIN guide:NAME -->` .. `<!-- END guide:NAME -->` block regenerated
    from the guides (names: playbook, debug, proxy, ios)."""
    return _BLOCK.sub(lambda m: m.group(1) + _agents_block(m.group(2)) + "\n" + m.group(3), text)
