"""Child process contract; imports dlt only after isolation is installed by the lab."""
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
from pipeline import InventoryLab

root = Path(sys.argv[2]).resolve()
fixtures = Path(sys.argv[3])
batch1 = json.loads((fixtures / "batch1.json").read_text())
batch2 = json.loads((fixtures / "batch2.json").read_text())
lab = InventoryLab(root)
lab.load(batch1)
first = lab.snapshot()
assert first["ids"] == ["A", "B"]
assert first["rows"] == [
    {"id": "A", "name": "Anvil", "quantity": 5, "category": None},
    {"id": "B", "name": "Bolt", "quantity": 10, "category": None},
]
assert "category" not in first["columns"]
lab.load(batch2)
second = lab.snapshot()
assert second["row_count"] == 3
assert second["ids"] == ["A", "B", "C"]
assert second["rows"] == [
    {"id": "A", "name": "Anvil", "quantity": 5, "category": None},
    {"id": "B", "name": "Bolt revised", "quantity": 12, "category": "hardware"},
    {"id": "C", "name": "Clamp", "quantity": 3, "category": "tools"},
]
assert second["columns"]["category"] == "YES"
assert set(second["columns"]) - set(first["columns"]) == {"category"}
lab.load(batch2)
assert lab.snapshot() == second


def digest_tree():
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


invalid = [
    [{"id": "B", "quantity": 900}, {"id": "B", "quantity": 999}],
    [{"name": "No ID", "quantity": 1}],
    [{"id": None}], [{"id": ""}], [{"id": "  "}], [{"id": 1}],
    [{"id": "D", "quantity": 2}, {"name": "missing"}],
    [], {"id": "D"}, [None],
]
for records in invalid:
    before = digest_tree()
    try:
        lab.load(records)
    except ValueError:
        pass
    else:
        raise AssertionError("validation did not reject invalid batch")
    assert digest_tree() == before, "invalid batch mutated database or pipeline state"
    assert lab.snapshot() == second

evidence = lab.evidence()
for path in evidence["paths"].values():
    assert Path(path).resolve().is_relative_to(root.resolve()), path
assert evidence["telemetry_enabled"] is False
assert evidence["runtime_trace_enabled"] is False
assert evidence["network_probe"] == ["socket.getaddrinfo"]
assert evidence["network_attempts"] == []
assert lab.config.read_text() == "[runtime]\ndlthub_telemetry=false\n"
assert not list(root.rglob("*telemetry*"))
assert not list(root.rglob("*trace.pickle"))
assert not list(root.rglob("secrets.toml"))
report = {"first": first, "final": second, "evidence": evidence,
          "invalid_batches_rejected": len(invalid)}
lab.output.write_text(json.dumps(report, indent=2))
print(json.dumps(report))
