#!/usr/bin/env python3
"""
cleanup.py — prune agent-bus JSONL logs past their retention window. Runs daily from cron
as ``python3 -I -m cleanup``.

This replaces ``cleanup.sh`` (0.9.0). A shell script is not a py-module, so the wheel could
not carry it, and a deploy that installs agent-bus as a package (forge's
``releases/<sha>`` + ``current``) had to ``cd`` into a checkout to run it. It does what the
script did:

- ``AGENT_BUS_COMMS_DIR`` (default ``~/.claude/comms``), ``AGENT_BUS_CROSS_AGENT_RETENTION_DAYS``
  (default 90) and ``AGENT_BUS_SESSION_RETENTION_DAYS`` (default 30). **An empty value is
  unset**, as the script's ``${VAR:-default}`` read it: forge's crontab sets all three to
  ``''``.
- Under ``<comms>/logs``, at any depth, ``*-cross-agent.jsonl`` and ``*-session.jsonl`` whose
  age in whole days is greater than the retention are deleted: ``find -mtime +N``, which
  truncates the age to days, so +90 means at least 91 days old.
- The last line printed is ``agent-bus-cleanup: done <UTC ISO>Z``, unchanged.

It is stricter than ``find -delete`` in two ways. It deletes regular files only, and it
follows no symlink: a symlinked directory is not entered, and a symlink that matches a
pattern is left alone (the script's ``find`` would have unlinked it). Every agent can write
the logs tree, so the walk holds directory fds (``os.fwalk``) and each test and unlink is
relative to the fd it was listed from: a directory swapped for a symlink mid-run is not
followed, as ``find`` (fts) does not follow one. A missing logs
directory, or one that is a symlink, is an error (exit 1, no ``done`` line), as the
script's ``find`` failed under ``set -e``; so is a retention that is not a non-negative
integer (exit 2), and any file that could not be deleted (exit 1, after trying the rest).
"""

import os
import stat
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

COMMS_DIR = Path(os.environ.get("AGENT_BUS_COMMS_DIR") or str(Path.home() / ".claude" / "comms"))
LOGS_DIR = COMMS_DIR / "logs"

DAY = 86400
# (filename suffix, retention variable, default days)
RULES = (
    ("-cross-agent.jsonl", "AGENT_BUS_CROSS_AGENT_RETENTION_DAYS", 90),
    ("-session.jsonl", "AGENT_BUS_SESSION_RETENTION_DAYS", 30),
)


def retention_days(name: str, default: int) -> int:
    """The variable's value in days, with an empty or unset value meaning the default."""
    raw = os.environ.get(name) or ""
    if not raw:
        return default
    if not raw.isascii() or not raw.isdigit():
        raise ValueError(f"{name} must be a non-negative integer, not {raw!r}")
    return int(raw)


def expired(mtime: float, now: float, days: int) -> bool:
    """find's ``-mtime +days``: the age, truncated to whole days, is greater than days."""
    return (now - mtime) // DAY > days


def prune(logs_dir: Path, retention: dict[str, int], now: float) -> tuple[int, list[str]]:
    """Delete expired log files under logs_dir. Returns (deleted, errors).

    fd-relative throughout: fwalk with follow_symlinks=False refuses a top or a subdirectory
    that is (or became) a symlink, and lstat/unlink name the entry within its directory fd.
    """
    deleted = 0
    errors: list[str] = []
    walked = False

    def walk_error(err: OSError) -> None:
        errors.append(f"cannot read {err.filename}: {err.strerror}")

    for dirpath, _dirnames, filenames, dirfd in os.fwalk(
        logs_dir, onerror=walk_error, follow_symlinks=False
    ):
        walked = True
        for name in filenames:
            days = next((d for suffix, d in retention.items() if name.endswith(suffix)), None)
            if days is None:
                continue
            try:
                st = os.lstat(name, dir_fd=dirfd)
                if not stat.S_ISREG(st.st_mode) or not expired(st.st_mtime, now, days):
                    continue
                os.unlink(name, dir_fd=dirfd)
                deleted += 1
            except FileNotFoundError:
                continue
            except OSError as e:
                errors.append(f"cannot delete {os.path.join(dirpath, name)}: {e.strerror}")
    if not walked and not errors:
        errors.append(f"{logs_dir} is not a directory")
    return deleted, errors


def main() -> int:
    try:
        retention = {suffix: retention_days(var, default) for suffix, var, default in RULES}
    except ValueError as e:
        print(f"agent-bus-cleanup: {e}", file=sys.stderr)
        return 2
    try:
        root_is_dir = stat.S_ISDIR(os.lstat(LOGS_DIR).st_mode)
    except FileNotFoundError:
        root_is_dir = False
    if not root_is_dir:
        print(f"agent-bus-cleanup: {LOGS_DIR} is not a directory", file=sys.stderr)
        return 1

    _deleted, errors = prune(LOGS_DIR, retention, time.time())
    if errors:
        for line in errors:
            print(f"agent-bus-cleanup: {line}", file=sys.stderr)
        return 1
    print(f"agent-bus-cleanup: done {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
