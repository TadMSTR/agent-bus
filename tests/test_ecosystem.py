"""ecosystem.config.js: what PM2 runs, and where the NATS password comes from.

These lines decide which code the drain runs (the installed release, isolated) and which
file supplies its credentials (outside the checkout). Nothing else loads the file before PM2
does, so a reverted path or a dropped -I would otherwise load without error. The file is
evaluated by node, as PM2 evaluates it, with HOME pointed at a temporary directory.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent
ECOSYSTEM = REPO_ROOT / "ecosystem.config.js"
ROOT = "/opt/venvs/agent-bus"


def _load(home: Path) -> list[dict]:
    node = shutil.which("node")
    if node is None:
        pytest.fail("node is not on PATH: ecosystem.config.js can't be evaluated")
    out = subprocess.run(
        [
            node,
            "-e",
            "process.stdout.write(JSON.stringify(require(process.argv[1]).apps))",
            str(ECOSYSTEM),
        ],
        env={"PATH": "/usr/bin:/bin", "HOME": str(home)},
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return json.loads(out.stdout)


def test_runs_the_release_isolated(tmp_path):
    apps = _load(tmp_path)
    assert [a["name"] for a in apps] == ["agent-bus"]
    app = apps[0]
    assert app["script"] == f"{ROOT}/current/bin/python3"
    assert app["args"] == ["-I", "-u", "-m", "server"]
    assert app["interpreter"] == "none"
    assert app["cwd"] == ROOT
    assert "agent-bus/venv" not in json.dumps(app)


def test_env_comes_from_the_secrets_file(tmp_path):
    secrets = tmp_path / ".secrets"
    secrets.mkdir()
    (secrets / "agent-bus.env").write_text("NATS_AGENT_BUS_PASSWORD=canary-from-secrets\n")
    env = _load(tmp_path)[0]["env"]
    assert env["NATS_AGENT_BUS_PASSWORD"] == "canary-from-secrets"


def test_missing_env_file_disables_nats(tmp_path):
    env = _load(tmp_path)[0]["env"]
    assert env["NATS_AGENT_BUS_PASSWORD"] == ""
    assert env["NATS_URL"] == "nats://localhost:4222"
