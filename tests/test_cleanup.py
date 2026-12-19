"""cleanup.py — the retention job, ported from cleanup.sh in 0.9.0.

Pinned here: the crontab's empty variables mean the defaults, the day boundary is find's
``-mtime +N``, and nothing but a regular file is ever deleted.
"""

import os
import re
import time

import pytest

import cleanup

DAY = 86400


@pytest.fixture
def logs(tmp_path, monkeypatch):
    logs = tmp_path / "logs"
    logs.mkdir()
    monkeypatch.setattr(cleanup, "COMMS_DIR", tmp_path)
    monkeypatch.setattr(cleanup, "LOGS_DIR", logs)
    for var in ("AGENT_BUS_CROSS_AGENT_RETENTION_DAYS", "AGENT_BUS_SESSION_RETENTION_DAYS"):
        monkeypatch.delenv(var, raising=False)
    return logs


def _aged(path, days, extra=0.0):
    path.write_text("{}\n")
    t = time.time() - days * DAY - extra
    os.utime(path, (t, t))
    return path


def test_empty_values_mean_the_defaults(logs, monkeypatch, capsys):
    # The crontab sets every variable to ''. cleanup.sh's ${VAR:-90} read that as unset.
    monkeypatch.setenv("AGENT_BUS_CROSS_AGENT_RETENTION_DAYS", "")
    monkeypatch.setenv("AGENT_BUS_SESSION_RETENTION_DAYS", "")
    old_cross = _aged(logs / "2026-01-01-cross-agent.jsonl", 91, 60)
    kept_cross = _aged(logs / "2026-03-01-cross-agent.jsonl", 89)
    old_session = _aged(logs / "2026-01-01-session.jsonl", 31, 60)
    kept_session = _aged(logs / "2026-03-01-session.jsonl", 29)

    assert cleanup.main() == 0

    assert not old_cross.exists() and not old_session.exists()
    assert kept_cross.exists() and kept_session.exists()
    assert re.fullmatch(
        r"agent-bus-cleanup: done \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\n", capsys.readouterr().out
    )


def test_retention_boundary_is_find_mtime_plus_n(logs, monkeypatch):
    # -mtime +2 truncates the age to whole days: 2.99 days is day 2, kept; 3 days is deleted.
    monkeypatch.setenv("AGENT_BUS_SESSION_RETENTION_DAYS", "2")
    just_under = _aged(logs / "a-session.jsonl", 3, -60)
    at_three = _aged(logs / "b-session.jsonl", 3, 60)

    assert cleanup.main() == 0

    assert just_under.exists()
    assert not at_three.exists()


def test_expired_matches_find_arithmetic():
    now = 1_000_000_000.0
    assert cleanup.expired(now - 2 * DAY, now, 1) is True  # day 2 > 1
    assert cleanup.expired(now - 1.99 * DAY, now, 1) is False  # day 1, not > 1
    assert cleanup.expired(now - 1 * DAY, now, 1) is False
    assert cleanup.expired(now - 0.5 * DAY, now, 0) is False  # day 0, not > 0
    assert cleanup.expired(now + DAY, now, 0) is False  # a future mtime is never expired


def test_other_files_are_left_alone(logs, monkeypatch):
    monkeypatch.setenv("AGENT_BUS_CROSS_AGENT_RETENTION_DAYS", "0")
    monkeypatch.setenv("AGENT_BUS_SESSION_RETENTION_DAYS", "0")
    others = [
        _aged(logs / "2026-01-01-research-pre-fix.jsonl", 400),
        _aged(logs / "2026-01-01-cross-agent.jsonl.bak", 400),
        _aged(logs / "notes.txt", 400),
    ]

    assert cleanup.main() == 0

    assert all(p.exists() for p in others)


def test_symlinks_are_never_followed_or_deleted(logs, tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_BUS_CROSS_AGENT_RETENTION_DAYS", "0")
    outside = tmp_path / "outside"
    outside.mkdir()
    target = _aged(outside / "2026-01-01-cross-agent.jsonl", 400)
    # A matching name that is a symlink to an old file: neither the link nor its target goes.
    link = logs / "2026-01-02-cross-agent.jsonl"
    link.symlink_to(target)
    os.utime(link, (0, 0), follow_symlinks=False)
    # A symlinked directory is not entered.
    (logs / "linked-dir").symlink_to(outside, target_is_directory=True)

    assert cleanup.main() == 0

    assert link.is_symlink()
    assert target.exists()


def test_a_directory_swapped_for_a_symlink_is_not_followed(logs, tmp_path, monkeypatch):
    # The logs root passes the lstat check, then is replaced by a symlink before the walk:
    # fwalk(follow_symlinks=False) refuses it, so nothing outside is touched.
    monkeypatch.setenv("AGENT_BUS_CROSS_AGENT_RETENTION_DAYS", "0")
    outside = tmp_path / "outside"
    outside.mkdir()
    target = _aged(outside / "2026-01-01-cross-agent.jsonl", 400)
    real_prune = cleanup.prune

    def swap_then_prune(logs_dir, retention, now):
        os.rename(logs_dir, tmp_path / "logs-moved")
        os.symlink(outside, logs_dir)
        return real_prune(logs_dir, retention, now)

    monkeypatch.setattr(cleanup, "prune", swap_then_prune)

    assert cleanup.main() == 1

    assert target.exists()


def test_subdirectories_are_walked_as_find_did(logs, monkeypatch):
    monkeypatch.setenv("AGENT_BUS_SESSION_RETENTION_DAYS", "1")
    sub = logs / "archive"
    sub.mkdir()
    old = _aged(sub / "2026-01-01-session.jsonl", 5)

    assert cleanup.main() == 0

    assert not old.exists()
    assert sub.is_dir()


def test_missing_logs_directory_is_an_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cleanup, "LOGS_DIR", tmp_path / "nope")

    assert cleanup.main() == 1

    out = capsys.readouterr()
    assert "done" not in out.out
    assert "is not a directory" in out.err


def test_symlinked_logs_directory_is_an_error(tmp_path, monkeypatch, capsys):
    real = tmp_path / "real"
    real.mkdir()
    old = _aged(real / "2026-01-01-cross-agent.jsonl", 400)
    link = tmp_path / "logs"
    link.symlink_to(real, target_is_directory=True)
    monkeypatch.setattr(cleanup, "LOGS_DIR", link)

    assert cleanup.main() == 1

    assert old.exists()
    assert "done" not in capsys.readouterr().out


@pytest.mark.parametrize("value", ["-1", "ten", "1.5", " 7", "٣"])
def test_a_bad_retention_value_exits_2_and_deletes_nothing(logs, monkeypatch, capsys, value):
    monkeypatch.setenv("AGENT_BUS_SESSION_RETENTION_DAYS", value)
    old = _aged(logs / "2026-01-01-session.jsonl", 400)

    assert cleanup.main() == 2

    assert old.exists()
    assert "AGENT_BUS_SESSION_RETENTION_DAYS" in capsys.readouterr().err


def test_a_file_that_cannot_be_deleted_fails_the_run(logs, monkeypatch, capsys):
    monkeypatch.setenv("AGENT_BUS_CROSS_AGENT_RETENTION_DAYS", "0")
    stuck = _aged(logs / "2026-01-01-cross-agent.jsonl", 400)
    other = _aged(logs / "2026-01-02-cross-agent.jsonl", 400)
    real_unlink = os.unlink

    def unlink(path, *a, **kw):
        if os.path.basename(str(path)) == stuck.name:
            raise PermissionError(13, "Permission denied", str(path))
        return real_unlink(path, *a, **kw)

    monkeypatch.setattr(cleanup.os, "unlink", unlink)

    assert cleanup.main() == 1

    out = capsys.readouterr()
    assert "done" not in out.out
    assert f"cannot delete {stuck}" in out.err
    assert stuck.exists()
    assert not other.exists()  # the rest were still tried
