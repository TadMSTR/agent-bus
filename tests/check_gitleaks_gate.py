#!/usr/bin/env python3
"""Prove the secret-scanning gate can actually fail before believing it passes.

B14 asks for a secret scanner in CI. It does not ask whether the scanner is wired up
correctly, and "no leaks found" is what a working gate reports on a clean tree and what
a misconfigured one reports on any tree at all. Those two are indistinguishable from the
green tick alone, which is how gates ship inert.

So this runs the gate TWO-SIDED, after checking the two things it reads:

  inputs   secret-scan.yml's --log-opts must be exactly the full-history set,
           .gitleaks.toml must load the default rules and exempt nothing a default rule
           finds outside the exact listed fixtures, and the scanned tree must choose no
           suppression of its own: no inline allow marker in history, no .gitleaksignore
           (workflow_log_opts, check_config, check_suppressions).
  planted  a synthetic credential is committed into a throwaway copy — gitleaks must
           exit with LEAK_EXIT specifically, NOT merely non-zero: gitleaks uses 1 for
           an operational error, so "non-zero" would accept a scan that broke before
           reading anything. This is the side that can actually fail. It runs once per
           place a config or option change could stop the scan looking (PLANTS below).
  clean    the real working tree — gitleaks must exit zero, so a gate that simply
           fails on everything is not mistaken for a working one.

THE COPY IS NOT INCIDENTAL. The planted secret is committed to git history, and history
is not undone by deleting the file — measured: after `git rm` + commit, gitleaks still
exits 1, which is the whole reason the scheduled scan uses fetch-depth: 0. Planting into
the real repo would therefore poison its history permanently. `tempfile.TemporaryDirectory`
also survives a `finally`-skipping SIGTERM better than an in-place mutate-and-restore,
which leaves the repo dirty if the runner is cancelled mid-step.

Ported from githost-mcp (d6f1221) for gh-repo-security-baseline-2026-12 part 3, with two
gaps closed: --log-opts is compared exactly rather than checked for -m (vikunja#1729), and
the listed fixtures are checked against .gitleaks.toml before anything is planted
(vikunja#1728).

Run locally with:  python tests/check_gitleaks_gate.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

import tomllib

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "secret-scan.yml"
CONFIG = REPO / ".gitleaks.toml"

# A synthetic GitHub PAT, assembled at runtime so that THIS FILE never contains a
# PAT-shaped string. The body below is not a credential and the `ghp_` prefix is only
# ever joined to it in memory, which is what keeps the clean-side scan honest: if the
# literal lived here, the real tree would scan dirty and the probe would be testing
# itself.
#
# THE BODY MUST HAVE REAL ENTROPY. gitleaks 8.28.0 and later apply an entropy floor to
# the github-pat rule: measured 2026-09-20 (loki-mcp), 'ghp_' + 'A'*36 scores 0.67 and is
# NOT reported, while the string below scores 5.22 and is. The forge host's own
# /usr/bin/gitleaks (`version is set by build process`) has no such floor, so a low-entropy
# value passed locally and the gate shipped inert there. Do not "simplify" this to a
# repeated character, and do not substitute a vendor's published example key: gitleaks
# allowlists several of those by default and the probe would pass for the wrong reason.
PLANTED = "ghp_" + "x9Kq2mVb7TzR4nJ8pLw3sYd6HgF5cQa1BeN0"

# --- Repo-specific -----------------------------------------------------------------------

# Values .gitleaks.toml exempts under tests/, each assembled at runtime like PLANTED.
# None here: the full history scans clean on the default rules with no fixture allowlist
# (2026-12-16). Adding a fixture allowlist means adding its values here; check_config
# fails until you do, and each one is then planted where it must NOT be exempt.
LISTED_FIXTURES: tuple[str, ...] = ()

# The three homelab rules .gitleaks.toml adds. Synthetic hosts on the real names, which
# are what the rules match; assembled at runtime so this file does not trip them itself.
_NAME = "tad" + "mstr"
_PEM_HEAD = "-----BEGIN RSA " + "PRIVATE KEY-----"
_PEM_TAIL = "-----END RSA " + "PRIVATE KEY-----"
EXTRA_PLANTS: list[tuple[str, str]] = [
    ("rule ntfy-real-channel", f'NTFY_URL = "https://ntfy.{_NAME}.me/probe-topic"'),
    ("rule internal-domain", f'HOST = "probe.{_NAME}.me"'),
    ("rule real-internal-ip", 'NATS_HOST = "10.10' + '.1.77"'),
    # Excused by the global '''\$\{.*\}''' allowlist entry this config had until
    # 2026-12-16 (measured, gitleaks 8.30.1). A default rule must report it now.
    (
        "a private key whose body holds ${",
        f'KEY = """{_PEM_HEAD}\nMIIEowIBAAKCAQEAx9Kq2mVb7TzR4nJ8pLw3sYd6HgF5cQa1BeN0${{X}}'
        f'x9Kq2mVb7TzR4nJ8pLw3sYd6HgF5cQa1BeN0x9Kq2mVb7TzR4nJ8pLw3sYd6\n{_PEM_TAIL}"""',
    ),
]

# -----------------------------------------------------------------------------------------

# Directories that are large, regenerable, and not part of what the gate protects.
SKIP = shutil.ignore_patterns(
    ".git",
    ".venv",
    ".venv-*",
    "venv",
    "venv-*",
    "__pycache__",
    "*.egg-info",
    ".pytest_cache",
    ".ruff_cache",
    "htmlcov",
    "dist",
    "build",
    "mutants",
)


# A DISTINCT EXIT CODE FOR "FOUND SOMETHING", so it cannot be confused with "the
# scanner broke". gitleaks exits 1 for an operational error and, by default, ALSO 1
# for a finding — so an "any non-zero means it fired" check passes when the scan
# errored before reading anything, which is the exact false-green this probe exists
# to prevent. --exit-code moves findings off 1 and leaves 1 meaning error alone.
#
# MEASURED against 8.28.0 on 2026-09-20 (loki-mcp) and 8.30.1 since:
#   planted secret        -> 42
#   clean tree            -> 0
#   --source nonexistent  -> 1
#   malformed --config    -> 1
LEAK_EXIT = 42

# EXACTLY gitleaks' default history walk plus -m. Anything else narrows the scan:
# --since, --max-count or --first-parent each leave history unread and still exit 0 on
# it, and without -m git log prints no diff for a merge commit, so a line that exists
# only in a hand-resolved conflict is never scanned. Compared as a token list, not a
# substring or "contains -m" (vikunja#1729: the narrowing options above passed that).
EXPECTED_LOG_OPTS = ["--all", "--full-history", "-m"]

# --log-opts is READ FROM secret-scan.yml's "Scan full history" step, not copied here. A
# copy proves the probe's own options: with -m dropped from the workflow alone, a copied
# value stayed green while CI went back to skipping merge resolutions.
_LOG_OPTS_RE = re.compile(r'--log-opts="([^"]*)"')


def workflow_log_opts() -> str:
    """The --log-opts value the workflow's scan step passes. Raises unless the flag
    appears once, quoted, and its value is exactly EXPECTED_LOG_OPTS."""
    lines = [ln for ln in WORKFLOW.read_text().splitlines() if not ln.lstrip().startswith("#")]
    flags = sum(ln.count("--log-opts") for ln in lines)
    found = [m.group(1) for ln in lines for m in _LOG_OPTS_RE.finditer(ln)]
    if flags != 1 or len(found) != 1:
        raise RuntimeError(
            f'expected one --log-opts="..." in {WORKFLOW.name}, found {flags} flag(s), '
            f"{len(found)} quoted"
        )
    if found[0].split() != EXPECTED_LOG_OPTS:
        raise RuntimeError(
            f"{WORKFLOW.name} --log-opts is {found[0]!r}, not "
            f"{' '.join(EXPECTED_LOG_OPTS)!r}: anything else narrows the history scanned"
        )
    return found[0]


def check_config() -> list[str]:
    """Problems with .gitleaks.toml that would let a default-rule finding through.

    A planted case only proves what it plants. These are the shapes that exempt something
    nobody planted: a config that drops the default rules, an allowlist that covers every
    rule, and a fixture allowlist whose values the probe does not exercise.
    """
    if not CONFIG.exists():
        return [f"{CONFIG.name} is missing"]
    cfg = tomllib.loads(CONFIG.read_text())
    problems = []
    # Zero rules: an allowlist-only config replaces the defaults instead of adding to them.
    if cfg.get("extend", {}).get("useDefault") is not True:
        problems.append("[extend] useDefault = true is missing: the default rules are not loaded")
    # The legacy single [allowlist] table applies to every rule, default ones included.
    if "allowlist" in cfg:
        problems.append("a global [allowlist] table exempts findings from every rule")
    custom = {r.get("id") for r in cfg.get("rules", [])}
    fixtures = []
    for i, al in enumerate(cfg.get("allowlists", [])):
        where = f"[[allowlists]] #{i + 1}"
        targets = al.get("targetRules")
        if targets is not None:
            # Scoped to this repo's own rules, it cannot excuse a default-rule credential.
            stray = sorted(set(targets) - custom)
            if not targets or stray:
                problems.append(f"{where} targetRules names non-custom rules: {stray or targets}")
            continue
        # Unscoped, it covers the default rules: only the exact-fixture form is allowed.
        regexes = al.get("regexes", [])
        if (
            al.get("condition") != "AND"
            or al.get("regexTarget") != "secret"
            or al.get("paths") != ["^tests/"]
            or set(al) - {"description", "condition", "regexTarget", "paths", "regexes"}
            or not regexes
            or not all(r.startswith("^") and r.endswith("$") for r in regexes)
        ):
            problems.append(
                f"{where} covers the default rules and is not the exact-fixture form "
                "(condition AND, regexTarget secret, paths ['^tests/'], anchored regexes)"
            )
        fixtures.extend(regexes)
    # vikunja#1728: a LISTED_FIXTURES value the config no longer lists is planted, found,
    # and reported as "not exempt outside tests/", which proves nothing about the scoping.
    for value in LISTED_FIXTURES:
        if not any(re.fullmatch(r, value) for r in fixtures):
            problems.append(f"listed fixture {value[:8]}... matches no fixture regex in the config")
    for regex in fixtures:
        if not any(re.fullmatch(regex, v) for v in LISTED_FIXTURES):
            problems.append(f"fixture regex {regex[:12]}... has no LISTED_FIXTURES value")
    return [f"{CONFIG.name}: {p}" for p in problems]


# gitleaks' inline allow marker, assembled so that this file never holds it: a line that
# does is exempt from the scan, and would be counted by check_suppressions below.
ALLOW_MARKER = "gitleaks" + ":allow"


def check_suppressions() -> list[str]:
    """Suppressions the scanned tree chooses for itself, which no config check sees.

    gitleaks skips a finding on a line that carries its inline allow marker, and one whose
    fingerprint is in a root .gitleaksignore, read with no flag (both measured with 8.30.1).
    Either is written into the content the gate scans, so a PR could silence its own
    finding. Neither is used here today, so any is a failure: one added later is seen and
    reviewed, instead of suppressing quietly (KB SC-68; githost-mcp F-01, #1728).
    """
    problems = []
    if (REPO / ".gitleaksignore").exists():
        problems.append("a root .gitleaksignore exists: its fingerprints suppress findings")
    # The marker anywhere in the history the scan reads, with the scan's own options: a
    # line that held it once still suppresses the finding in that commit.
    log = subprocess.run(
        ["git", "-C", str(REPO), "log", *EXPECTED_LOG_OPTS, "--format=%H", "-G", ALLOW_MARKER],
        capture_output=True,
        text=True,
    )
    if log.returncode != 0:
        problems.append(f"git log for the inline allow marker failed: {log.stderr.strip()}")
    elif commits := sorted(set(log.stdout.split())):
        problems.append(
            f"{len(commits)} commit(s) add or remove a line holding gitleaks' inline allow "
            f"marker, first {commits[0][:12]}: that line is exempt from the scan"
        )
    return problems


def run_gitleaks(source: Path, log_opts: str) -> int:
    """Exit code: 0 clean, LEAK_EXIT findings, anything else a scanner error."""
    return subprocess.run(
        [
            "gitleaks",
            "detect",
            "--source",
            str(source),
            "--redact",
            "--no-banner",
            "--exit-code",
            str(LEAK_EXIT),
            f"--log-opts={log_opts}",
        ],
        capture_output=True,
        text=True,
    ).returncode


def _git(work: Path) -> list[str]:
    return ["git", "-C", str(work), "-c", "user.email=gate@test", "-c", "user.name=gate"]


def _commit_then_remove(work: Path, rel: str, line: str) -> None:
    """Commit the planted file, then delete it, so the secret exists only in history."""
    git = _git(work)
    target = work / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(line + "\n")
    subprocess.run([*git, "add", "-A"], check=True, capture_output=True)
    subprocess.run([*git, "commit", "-qm", "planted"], check=True, capture_output=True)
    # A detection then proves the scan reads history, which is what the scheduled
    # full-history job relies on. Left in the tree, a working-tree-only scan would pass too.
    subprocess.run([*git, "rm", "-q", rel], check=True, capture_output=True)
    subprocess.run([*git, "commit", "-qm", "removed"], check=True, capture_output=True)


def _token(value: str) -> str:
    return f'GITHUB_TOKEN = "{value}"'


def _plant_in_merge_resolution(work: Path) -> None:
    """Put the secret only in a hand-resolved merge conflict, then remove it.

    Neither parent ever holds the planted line, so only a merge diff (-m) shows it.
    """
    git = _git(work)
    rel = "merge_target.py"

    def commit(text: str, msg: str) -> None:
        (work / rel).write_text(text)
        subprocess.run([*git, "add", rel], check=True, capture_output=True)
        subprocess.run([*git, "commit", "-qm", msg], check=True, capture_output=True)

    commit('TOKEN = "base"\n', "base")
    subprocess.run([*git, "checkout", "-qb", "side"], check=True, capture_output=True)
    commit('TOKEN = "side"\n', "side")
    subprocess.run([*git, "checkout", "-q", "main"], check=True, capture_output=True)
    commit('TOKEN = "main"\n', "main")
    # Exits non-zero on the conflict, which is the point.
    merge = subprocess.run([*git, "merge", "-q", "side"], capture_output=True, text=True)
    if merge.returncode == 0:
        raise RuntimeError("the merge did not conflict; the case is invalid")
    commit(_token(PLANTED) + "\n", "resolve")
    commit('TOKEN = "resolved"\n', "removed")


def _plant(rel: str, line: str) -> Callable[[Path], None]:
    return lambda w: _commit_then_remove(w, rel, line)


# Each case must go red. They cover what a config or option change could quietly stop
# the scan reading, not only "is the scanner on". Each is (label, plant, planted line).
# The whole line, not the value, is what must be gone from the working tree afterwards:
# a listed fixture value also appears in .gitleaks.toml's own regex.
PLANTS: list[tuple[str, Callable[[Path], None], str]] = [
    ("repo root, in history only", _plant("planted_secret.py", _token(PLANTED)), _token(PLANTED)),
    # A fixture allowlist, if one is added, exempts exact values under tests/, not the
    # directory, and is anchored to the repo root.
    (
        "tests/, a value that is not a listed fixture",
        _plant("tests/planted_secret.py", _token(PLANTED)),
        _token(PLANTED),
    ),
    ("a nested x/tests/", _plant("x/tests/planted_secret.py", _token(PLANTED)), _token(PLANTED)),
    # Without -m in --log-opts, git log prints no diff for a merge commit.
    ("only in a merge conflict resolution", _plant_in_merge_resolution, _token(PLANTED)),
]
# A listed fixture value is exempt only under tests/: not at the root, not in a sibling.
for _value in LISTED_FIXTURES:
    PLANTS += [
        (
            "a listed fixture value at the repo root",
            _plant("planted_fixture.py", _token(_value)),
            _token(_value),
        ),
        (
            "a listed fixture value under tests2/",
            _plant("tests2/planted_fixture.py", _token(_value)),
            _token(_value),
        ),
    ]
for _label, _line in EXTRA_PLANTS:
    PLANTS.append((_label, _plant("planted_extra.py", _line), _line))


def check_planted_fails(log_opts: str) -> bool:
    for label, plant, text in PLANTS:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "repo"
            shutil.copytree(REPO, work, ignore=SKIP)
            # The copy carries the real .gitleaks.toml, so each case is judged by the
            # config CI uses.
            git = _git(work)
            subprocess.run(
                ["git", "init", "-q", "-b", "main", str(work)], check=True, capture_output=True
            )
            subprocess.run([*git, "add", "-A"], check=True, capture_output=True)
            subprocess.run([*git, "commit", "-qm", "copy"], check=True, capture_output=True)
            plant(work)
            if text in "".join(
                f.read_text(errors="replace")
                for f in work.rglob("*")
                if f.is_file() and ".git" not in f.parts
            ):
                print(
                    f"FAIL  [{label}] the planted value is still in the working tree; "
                    "the probe is invalid"
                )
                return False

            code = run_gitleaks(work, log_opts)
            if code == 0:
                print(
                    f"FAIL  [{label}] planted secret was NOT detected — the gate cannot "
                    "fail there, so its green result on the real tree means nothing."
                )
                return False
            if code != LEAK_EXIT:
                print(
                    f"FAIL  [{label}] gitleaks exited {code}, not {LEAK_EXIT}. That is a "
                    "scanner ERROR, not a detection — the planted secret may never have "
                    "been read. Accepting any non-zero here would report a broken scan "
                    "as a working gate."
                )
                return False
            print(f"ok    [{label}] planted secret detected (gitleaks exit {code})")
    return True


def check_clean_passes(log_opts: str) -> bool:
    code = run_gitleaks(REPO, log_opts)
    if code == LEAK_EXIT:
        print(
            f"FAIL  the real tree scans dirty (gitleaks exit {code}) — there is a "
            "genuine finding to fix."
        )
        return False
    if code != 0:
        print(
            f"FAIL  gitleaks exited {code} on the real tree. That is a scanner error, "
            "not a clean result — do not read it as one."
        )
        return False
    print("ok    real tree scans clean")
    return True


def main() -> int:
    if shutil.which("gitleaks") is None:
        print(
            "FAIL  gitleaks is not on PATH. This probe must not be skipped: a skip "
            "here is indistinguishable from a pass, and the gate it guards is the "
            "one that keeps credentials out of a PUBLIC repo."
        )
        return 1

    # Print the version. The failure this probe was written against was a VERSION SKEW
    # between the host binary and the pinned one, and a result with no version beside it
    # cannot be compared to CI's.
    version = subprocess.run(["gitleaks", "version"], capture_output=True, text=True).stdout.strip()
    print(f"gitleaks version: {version or 'unknown'}")

    try:
        log_opts = workflow_log_opts()
    except RuntimeError as exc:
        print(f"FAIL  {exc}")
        return 1
    problems = check_config() + check_suppressions()
    for problem in problems:
        print(f"FAIL  {problem}")
    if problems:
        return 1
    print(
        f"ok    --log-opts is {log_opts!r}; {CONFIG.name} loads the default rules; "
        "no inline allow marker in history and no .gitleaksignore"
    )

    # Planted first, and RETURN before the clean check rather than collecting both
    # results. The list form evaluated BOTH, so a run where the planted secret went
    # undetected still printed `ok  real tree scans clean` underneath the failure —
    # reassurance from a gate that had just reported it cannot fail.
    if not check_planted_fails(log_opts):
        return 1
    if not check_clean_passes(log_opts):
        return 1
    print(
        "gitleaks gate verified two-sided: it fails on a planted secret and passes "
        "on the real tree."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
