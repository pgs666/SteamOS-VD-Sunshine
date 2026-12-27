#!/usr/bin/env python3
"""Merge one global_prep_cmd entry into a Sunshine sunshine.conf, idempotently.

Sunshine's conf is line-based `key = value`; global_prep_cmd's value is a JSON
array of {do, undo, elevated} objects. We key idempotency on the `do` string.
Extra `key=value` arguments are set as plain keys (e.g. system_tray=disabled).
`--remove <conf> <do>` takes our entry out again (used by `svd disable`).
"""
import json
import os
from pathlib import Path
import re
import sys
import tempfile

KEY = "global_prep_cmd"
PREP_LINE = re.compile(rf"^[ \t]*{KEY}[ \t]*=[ \t]*", re.MULTILINE)


def split_prep_cmd(text: str):
    """Sunshine allows the JSON array to span multiple lines."""
    out, existing = [], []
    cursor = 0
    for match in PREP_LINE.finditer(text):
        out.extend(text[cursor:match.start()].splitlines())
        cursor = match.end()
        if cursor < len(text) and text[cursor] not in "\r\n#":
            commands, cursor = json.JSONDecoder().raw_decode(text, cursor)
            if not isinstance(commands, list) or not all(isinstance(cmd, dict) for cmd in commands):
                raise ValueError("Expected global_prep_cmd to be a JSON array of commands")
            existing.extend(commands)
        end = text.find("\n", cursor)
        end = len(text) if end == -1 else end + 1
        comment = text[cursor:end].strip()
        if comment:
            if not comment.startswith("#"):
                raise ValueError("Unexpected content after global_prep_cmd")
            out.append(comment)
        cursor = end
    out.extend(text[cursor:].splitlines())
    return out, existing


def merge_prep_cmd(text: str, do: str, undo: str) -> str:
    out, existing = split_prep_cmd(text)
    entry = {"do": do, "undo": undo, "elevated": "false"}
    merged = [e for e in existing if e.get("do") != do]
    merged.append(entry)
    out.append(f"{KEY} = {json.dumps(merged)}")
    return "\n".join(out) + "\n"


def remove_prep_cmd(text: str, do: str) -> str:
    """Drop the entry whose `do` matches; drop the key if nothing is left."""
    out, entries = split_prep_cmd(text)
    kept = [e for e in entries if e.get("do") != do]
    if len(kept) == len(entries):
        return text
    if kept:
        out.append(f"{KEY} = {json.dumps(kept)}")
    return "\n".join(out) + "\n" if out else ""


def set_key(text: str, key: str, value: str) -> str:
    """Set a plain `key = value` line, replacing any existing value for key."""
    out = [
        line for line in text.splitlines()
        if not (line.split("=", 1)[0].strip() == key and "=" in line)
    ]
    out.append(f"{key} = {value}")
    return "\n".join(out) + "\n"


def write_config(filename, text):
    path = Path(filename).resolve()
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as pending:
        try:
            pending.write(text)
            pending.flush()
            if path.exists():
                info = path.stat()
                os.fchown(pending.fileno(), info.st_uid, info.st_gid)
                os.fchmod(pending.fileno(), info.st_mode)
            os.replace(pending.name, path)
        finally:
            Path(pending.name).unlink(missing_ok=True)


def main(argv):
    remove = argv[1:2] == ["--remove"]
    if len(argv) < 4 or (remove and len(argv) != 4) or any("=" not in a for a in argv[4:]):
        print("usage: config_merge.py <conf_path> <do> <undo> [key=value ...]\n"
              "       config_merge.py --remove <conf_path> <do>", file=sys.stderr)
        return 2
    path, do = argv[2:4] if remove else argv[1:3]
    try:
        original = Path(path).read_text()
    except FileNotFoundError:
        original = ""
    try:
        text = remove_prep_cmd(original, do) if remove else merge_prep_cmd(original, do, argv[3])
    except ValueError as exc:
        print(f"Unable to parse global_prep_cmd in {path}: {exc}", file=sys.stderr)
        return 1
    for pair in argv[4:]:
        key, value = pair.split("=", 1)
        text = set_key(text, key.strip(), value.strip())
    if text != original:
        write_config(path, text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
