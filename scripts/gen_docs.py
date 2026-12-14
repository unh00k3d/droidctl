#!/usr/bin/env python
"""Rewrite AGENTS.md in place: the guide blocks (guidance.render_agents_md) and the two generated
tables (commands under "## All commands", error kinds under "## Error kinds")."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from droidctl import cli, guidance  # noqa: E402

PATH = pathlib.Path(__file__).resolve().parent.parent / "AGENTS.md"


def _replace_table(text, heading, table, to_end):
    head, sep, rest = text.partition(heading)
    assert sep, f"AGENTS.md lost its {heading.strip()!r} heading"
    section, nxt, tail = (rest, "", "") if to_end else rest.partition("\n## ")
    lines = section.split("\n")
    idx = [i for i, l in enumerate(lines) if l.startswith("|")]
    assert idx, f"no table under {heading.strip()!r}"
    lines[idx[0]:idx[-1] + 1] = table.split("\n")
    return head + sep + "\n".join(lines) + nxt + tail


def main():
    text = PATH.read_text(encoding="utf-8")
    text = guidance.render_agents_md(text)
    text = _replace_table(text, "## Error kinds\n", cli._error_kind_table(), False)
    text = _replace_table(text, "## All commands\n", cli._command_table(), True)
    PATH.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
