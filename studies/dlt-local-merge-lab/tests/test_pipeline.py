import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

BUILD = Path(__file__).resolve().parents[1]
SCENARIO = BUILD / "tests" / "scenario.py"


def child(root, source=BUILD, script=SCENARIO, extra=()):
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    return subprocess.run(
        [sys.executable, "-B", str(script), str(source), str(root), str(BUILD / "fixtures"), *extra],
        env=env, capture_output=True, text=True, timeout=120, cwd=BUILD,
    )


def checked(result):
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)


def test_merge_replay_validation_and_isolation(tmp_path):
    """Catches append-only loading, key drift, partial validation and shared pipeline state."""
    reports = [checked(child(tmp_path / name)) for name in ("one", "two")]
    assert reports[0]["final"] == reports[1]["final"]
    assert reports[0]["invalid_batches_rejected"] == 10
    for index, report in enumerate(reports):
        root = tmp_path / ("one" if index == 0 else "two")
        assert json.loads((root / "result.json").read_text()) == report
        assert all(Path(p).is_relative_to(root) for p in report["evidence"]["paths"].values())
    assert reports[0]["evidence"]["paths"]["effective_pipeline"] != reports[1]["evidence"]["paths"]["effective_pipeline"]


@pytest.mark.parametrize("mutation", ["wrong_key", "disabled_validation"])
def test_contract_rejects_mutations(tmp_path, mutation):
    """The same real database contract must fail with each deliberately broken implementation."""
    source = tmp_path / "mutant"
    source.mkdir()
    text = (BUILD / "pipeline.py").read_text()
    if mutation == "wrong_key":
        assert 'primary_key="id"' in text
        text = text.replace('primary_key="id"', 'primary_key="name"')
        expected = 'second["row_count"] == 3'
    else:
        assert "validated = validate_batch(records)" in text
        text = text.replace("validated = validate_batch(records)", "validated = records")
        expected = "validation did not reject invalid batch"
    (source / "pipeline.py").write_text(text)
    result = child(tmp_path / "run", source=source)
    assert result.returncode != 0
    assert expected in result.stderr, result.stdout + result.stderr


def test_network_and_write_guards(tmp_path):
    """Verify attempted TCP, UDP, DNS and out-of-root writes are refused."""
    script = tmp_path / "guard_check.py"
    script.write_text('''import sys, socket, json
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from pipeline import prepare
root = Path(sys.argv[2]).resolve()
paths, config, attempts, probe = prepare(root)
actions = [lambda: socket.getaddrinfo("example.invalid", 443),
           lambda: socket.socket().connect(("192.0.2.1", 443)),
           lambda: socket.socket(type=socket.SOCK_DGRAM).sendto(b"x", ("192.0.2.1", 53)),
           lambda: (root.parent / "escape.txt").write_text("forbidden")]
for action in actions:
    try:
        action()
    except PermissionError:
        pass
    else:
        raise AssertionError("guard failed")
assert not (root.parent / "escape.txt").exists()
assert attempts == ["socket.getaddrinfo", "socket.connect", "socket.sendto"]
print(json.dumps({"blocked": len(actions)}))
''')
    assert checked(child(tmp_path / "guard-run", script=script)) == {"blocked": 4}
