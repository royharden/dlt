"""Synthetic dlt/DuckDB lab. Run in a dedicated process, one temporary root per run."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import sys


def validate_batch(records):
    """Reject ambiguous keys before handing any part of a batch to dlt."""
    if not isinstance(records, list) or not records:
        raise ValueError("batch must be a non-empty JSON array")
    seen = set()
    for row in records:
        if not isinstance(row, dict):
            raise ValueError("each row must be an object")
        key = row.get("id")
        if not isinstance(key, str) or not key.strip():
            raise ValueError("id must be a non-empty string")
        if key in seen:
            raise ValueError(f"duplicate id: {key}")
        seen.add(key)
    return records


def prepare(root: Path):
    """Configure isolation before the first dlt import; never change a parent process."""
    if "dlt" in sys.modules:
        raise RuntimeError("start a fresh process before preparing the lab")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    paths = {name: root / name for name in ("home", "project", "data", "local", "tmp", "pipelines")}
    for path in paths.values():
        path.mkdir(exist_ok=True)
    # Ignore inherited dlt settings/credentials; this lab only uses local synthetic data.
    for key in list(os.environ):
        if key.startswith(("DLT_", "RUNTIME__", "DESTINATION__", "SOURCES__", "PIPELINES__")):
            del os.environ[key]
    os.environ.update({
        "HOME": str(paths["home"]), "USERPROFILE": str(paths["home"]),
        "XDG_DATA_HOME": str(paths["home"]), "XDG_CONFIG_HOME": str(paths["home"]),
        "APPDATA": str(paths["home"]), "LOCALAPPDATA": str(paths["home"]),
        "DLT_PROJECT_DIR": str(paths["project"]), "DLT_DATA_DIR": str(paths["data"]),
        "DLT_LOCAL_DIR": str(paths["local"]), "DLT_CONFIG_FOLDER": ".dlt",
        "TEMP": str(paths["tmp"]), "TMP": str(paths["tmp"]), "TMPDIR": str(paths["tmp"]),
        "RUNTIME__DLTHUB_TELEMETRY": "false", "ENABLE_RUNTIME_TRACE": "false",
    })
    import tempfile
    tempfile.tempdir = str(paths["tmp"])
    sys.dont_write_bytecode = True
    os.chdir(paths["project"])
    config = paths["project"] / ".dlt" / "config.toml"
    config.parent.mkdir(exist_ok=True)
    config.write_text("[runtime]\ndlthub_telemetry=false\n", encoding="utf-8")

    attempts = []

    def audit(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.bind"}:
            # urllib3 probes IPv6 by binding ::1 during import. Refuse it too,
            # but distinguish that local capability probe from outbound attempts.
            if event == "socket.bind":
                raise PermissionError("listeners disabled in local lab")
            attempts.append(event)
            raise PermissionError("network disabled in local lab")
        # Python-level writes must stay inside this run, including library state.
        targets = []
        if event == "open":
            path, mode, flags = args
            if (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
                isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)
            ):
                targets = [path]
        elif event in {"os.mkdir", "os.remove", "os.rmdir", "os.chmod"}:
            targets = [args[0]]
        elif event in {"os.rename", "os.link", "os.symlink"}:
            targets = list(args[:2])
        for target in targets:
            if isinstance(target, (str, bytes, os.PathLike)):
                if not Path(os.fsdecode(target)).resolve().is_relative_to(root):
                    raise PermissionError(f"write outside run root: {target}")

    sys.addaudithook(audit)
    # Prove the guard is live without opening a connection.
    try:
        socket.getaddrinfo("offline-probe.invalid", 443)
    except PermissionError:
        pass
    else:
        raise RuntimeError("network guard is inactive")
    probe = attempts[:]
    attempts.clear()
    return paths, config, attempts, probe


class InventoryLab:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.paths, self.config, self.network_attempts, self.network_probe = prepare(self.root)
        import dlt
        from dlt.common.runtime import run_context

        context = run_context.active()
        if context.runtime_config.dlthub_telemetry is not False:
            raise RuntimeError("telemetry opt-out was not effective")
        self.context = context
        self.database = self.root / "stock.duckdb"
        self.output = self.root / "result.json"
        self.pipe = dlt.pipeline(
            pipeline_name="synthetic_inventory", pipelines_dir=str(self.paths["pipelines"]),
            destination=dlt.destinations.duckdb(credentials=str(self.database)),
            dataset_name="inventory", enable_runtime_trace=False,
        )
        self.dlt_version = dlt.__version__

    def load(self, records):
        validated = validate_batch(records)
        self.pipe.run(validated, table_name="items", primary_key="id", write_disposition="merge")

    def snapshot(self):
        """Independent SQL connection: no dlt dataset/query wrapper."""
        import duckdb
        with duckdb.connect(str(self.database), read_only=True) as conn:
            columns = conn.execute(
                "SELECT column_name, is_nullable FROM information_schema.columns "
                "WHERE table_schema='inventory' AND table_name='items' ORDER BY ordinal_position"
            ).fetchall()
            category = "category" if any(c[0] == "category" for c in columns) else "NULL AS category"
            rows = conn.execute(
                f"SELECT id, name, quantity, {category} FROM inventory.items ORDER BY id"
            ).fetchall()
        return {
            "row_count": len(rows), "ids": [r[0] for r in rows],
            "rows": [dict(zip(("id", "name", "quantity", "category"), r)) for r in rows],
            "columns": dict(columns),
        }

    def evidence(self):
        paths = {k: str(v.resolve()) for k, v in self.paths.items()}
        paths.update({
            "config": str(self.config), "database": str(self.database), "output": str(self.output),
            "effective_global": str(Path(self.context.global_dir).resolve()),
            "effective_data": str(Path(self.context.data_dir).resolve()),
            "effective_settings": str(Path(self.context.settings_dir).resolve()),
            "effective_local": str(Path(self.context.local_dir).resolve()),
            "effective_pipeline": self.pipe.working_dir,
        })
        return {
            "paths": paths, "telemetry_enabled": self.context.runtime_config.dlthub_telemetry,
            "runtime_trace_enabled": self.pipe.config.enable_runtime_trace,
            "network_probe": self.network_probe, "network_attempts": self.network_attempts,
            "dlt_version": self.dlt_version,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="fresh temporary run directory")
    parser.add_argument("batches", type=Path, nargs="+")
    args = parser.parse_args()
    # Parse and validate all files before creating pipeline state or importing dlt.
    batches = [validate_batch(json.loads(p.read_text(encoding="utf-8"))) for p in args.batches]
    lab = InventoryLab(args.root)
    before = set()
    snapshots = []
    for batch in batches:
        lab.load(batch)
        snapshot = lab.snapshot()
        snapshot["new_columns"] = sorted(set(snapshot["columns"]) - before)
        before = set(snapshot["columns"])
        snapshots.append(snapshot)
    report = {"loads": snapshots, "evidence": lab.evidence()}
    if lab.network_attempts:
        raise RuntimeError(f"unexpected network attempts: {lab.network_attempts}")
    lab.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
