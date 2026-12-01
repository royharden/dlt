"""Install the offline guard, print its canaries, then run the lab tests."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import network_gate


ROOT = Path(__file__).resolve().parent
_KEEP = {"PATH", "LANG", "LC_ALL", "TERM"}
_MARKERS = (
    "TOKEN", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL",
    "AWS_", "NETRC", "API_KEY", "PRIVATE_KEY", "SSH_",
)


def _clean_env() -> dict[str, str]:
    # Use a native Linux filesystem for DuckDB and dlt state under WSL.
    parent = os.environ.get("W89_SCRATCH")
    run = Path(tempfile.mkdtemp(prefix="w89-dlt-", dir=parent))
    home = run / "home"
    tmp = run / "tmp"
    home.mkdir()
    tmp.mkdir()
    pytest_dir = run / "pytest"
    kept = {
        key: value
        for key, value in os.environ.items()
        if key in _KEEP and not any(marker in key.upper() for marker in _MARKERS)
    }
    venv_bin = str(Path(sys.executable).resolve().parent)
    kept.update({
        "HOME": str(home),
        "W89_PYTEST_DIR": str(pytest_dir),
        "TMPDIR": str(tmp),
        "TMP": str(tmp),
        "TEMP": str(tmp),
        "PATH": f"{venv_bin}:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        "RUNTIME__DLTHUB_TELEMETRY": "false",
        "DO_NOT_TRACK": "1",
    })
    return kept


def main() -> int:
    env = _clean_env()
    probe = subprocess.run(
        [sys.executable, "-IB", str(ROOT / "network_gate.py"), "--probe"],
        cwd=ROOT, env=env, text=True, capture_output=True, timeout=30, check=False,
    )
    if probe.stdout:
        print(probe.stdout, end="")
    if probe.returncode != 0:
        if probe.stderr:
            print(probe.stderr, file=sys.stderr, end="")
        return probe.returncode or 2
    os.environ.clear()
    os.environ.update(env)
    network_gate.deny_network()
    network_gate.canaries()
    print(json.dumps(
        {"bind": "denied", "connect": "denied", "runner": "policy-installed",
         "socketpair": "allowed"},
        sort_keys=True,
    ), flush=True)
    os.execv(sys.executable, [
        sys.executable, "-B", "-m", "pytest", str(ROOT / "test_load_resume.py"),
        "-q", "-p", "no:cacheprovider", "--tb=line",
        f"--basetemp={env['W89_PYTEST_DIR']}", *sys.argv[1:],
    ])
    return 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        print('{"error":"checker_error","status":"error"}', file=sys.stderr)
        raise SystemExit(2)
