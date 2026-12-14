"""Install, refresh and remove droidctl's Claude Code skills (one SKILL.md per guidance topic).

Every file we write carries a marker line right after the frontmatter, with the droidctl version
and a hash of the body below it. That lets us refresh our own unedited files, and keep a file
the user edited (or one that isn't ours) untouched.
"""
import hashlib
import os
import re

DEFAULT_ROOT = "~/.claude/skills"
_MARKER_RE = re.compile(r"^<!-- droidctl-skill v=(\S+) sha=([0-9a-f]{16}) -->\n", re.M)


def _sha(body):
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def _split(text):
    """(head, body): head is the frontmatter through its closing '---' line."""
    m = re.match(r"---\n.*?\n---\n", text, re.S)
    return (text[:m.end()], text[m.end():]) if m else ("", text)


def marked(text):
    from droidctl import __version__
    head, body = _split(text)
    return f"{head}<!-- droidctl-skill v={__version__} sha={_sha(body)} -->\n{body}"


def _parse(text):
    """(sha in the marker, body below it), or None without a marker right after the frontmatter."""
    head, rest = _split(text)
    m = _MARKER_RE.match(rest)
    return (m.group(2), rest[m.end():]) if m else None


def names():
    from droidctl import guidance
    return [t["skill"] for t in guidance.TOPICS.values()]


def _want(name):
    from droidctl import guidance
    topic = next(k for k, t in guidance.TOPICS.items() if t["skill"] == name)
    return marked(guidance.skill_text(topic))


def status(path, name=None):
    if not os.path.exists(path):
        return "missing"
    try:
        with open(path) as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return "foreign"
    parsed = _parse(text)
    if parsed is None:
        return "foreign"
    sha, body = parsed
    if _sha(body) != sha:
        return "edited"
    name = name or os.path.basename(os.path.dirname(path))
    try:
        return "current" if text == _want(name) else "stale"
    except StopIteration:
        return "stale"


def install(root, force=False):
    root = os.path.expanduser(root)
    out = {"root": root, "installed": [], "updated": [], "current": [], "kept": []}
    for name in names():
        path = os.path.join(root, name, "SKILL.md")
        st = status(path, name)
        if st == "current":
            out["current"].append(name)
            continue
        if st in ("edited", "foreign") and not force:
            out["kept"].append({"name": name, "reason": st})
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(_want(name))
        out["installed" if st == "missing" else "updated"].append(name)
    return out


def uninstall(root):
    root = os.path.expanduser(root)
    out = {"removed": [], "kept": []}
    for name in names():
        d = os.path.join(root, name)
        path = os.path.join(d, "SKILL.md")
        if not os.path.isdir(d):
            continue
        ours = os.path.exists(path) and status(path, name) in ("current", "stale", "edited")
        if ours and os.listdir(d) == ["SKILL.md"]:
            os.remove(path)
            os.rmdir(d)
            out["removed"].append(name)
        else:
            out["kept"].append(name)
    return out


def install_default():
    if os.environ.get("DROIDCTL_NO_SKILLS"):
        return None
    if not os.path.isdir(os.path.expanduser("~/.claude")):
        return None
    try:
        return install(DEFAULT_ROOT)
    except OSError as e:
        return {"warning": f"could not write skills: {e}"}
