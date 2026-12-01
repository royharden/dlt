"""Interrupted and failed dlt loads against a local DuckDB file.

This lab is append-only. It does not merge rows or use a primary key.
An interrupted load is a normalized package that has not been loaded.
The next pipeline.run loads that package and does not extract new rows.
Destination restore is off: with an empty dataset, dlt's default sync
would delete that pending package before the resume load.

A failed load is a real DuckDB NOT NULL rejection. The failed job is
reported apart from completed packages, then retried through dlt's
failed-job API after the column is made nullable again.
"""
from __future__ import annotations

import os
from pathlib import Path


DATASET = "resume_lab"
PIPELINE = "failed_load_resume"


def assert_exact(actual, expected):
    """Fail when ids are missing, duplicated, or unexpected."""
    actual_ids = [row[0] for row in actual]
    expected_ids = [row["id"] for row in expected]
    missing = [item for item in expected_ids if item not in actual_ids]
    extra = [item for item in actual_ids if item not in expected_ids]
    duplicate = sorted({item for item in actual_ids if actual_ids.count(item) > 1})
    if missing or duplicate or extra:
        raise AssertionError(
            f"missing={missing} duplicate={duplicate} extra={extra} actual={actual_ids}"
        )


def prepare(root: Path) -> Path:
    """Point dlt at this run directory before the library is imported."""
    root = root.resolve()
    home = root / "home"
    pipelines = root / "pipelines"
    tmp = root / "tmp"
    for path in (home, pipelines, tmp):
        path.mkdir(parents=True, exist_ok=True)
    for key in list(os.environ):
        if key.startswith(("DLT_", "RUNTIME__", "DESTINATION__", "SOURCES__", "PIPELINES__")):
            del os.environ[key]
    os.environ.update({
        "HOME": str(home),
        "USERPROFILE": str(home),
        "APPDATA": str(home),
        "LOCALAPPDATA": str(home),
        "TMPDIR": str(tmp),
        "TMP": str(tmp),
        "TEMP": str(tmp),
        "RUNTIME__DLTHUB_TELEMETRY": "false",
        "LOAD__WORKERS": "1",
        "LOAD__AUTO_ABORT_ON_TERMINAL_ERROR": "false",
        "LOAD__RAISE_ON_FAILED_JOBS": "true",
        "PIPELINES__RESTORE_FROM_DESTINATION": "false",
        f"PIPELINES__{PIPELINE.upper()}__RESTORE_FROM_DESTINATION": "false",
    })
    config = home / ".dlt" / "config.toml"
    config.parent.mkdir(exist_ok=True)
    config.write_text(
        "[runtime]\n"
        "dlthub_telemetry = false\n"
        "\n"
        "[load]\n"
        "workers = 1\n"
        "raise_on_failed_jobs = true\n"
        "auto_abort_on_terminal_error = false\n"
        "\n"
        f"[pipelines.{PIPELINE}]\n"
        "restore_from_destination = false\n",
        encoding="utf-8",
    )
    return root


def _dlt():
    import dlt

    return dlt


def open_pipeline(root: Path, *, fresh: bool):
    root = prepare(root)
    dlt = _dlt()
    database = str(root / "destination.duckdb")
    kwargs = dict(
        pipeline_name=PIPELINE,
        pipelines_dir=str(root / "pipelines"),
        destination=dlt.destinations.duckdb(credentials=database),
        dataset_name=DATASET,
        enable_runtime_trace=False,
    )
    pipeline = dlt.pipeline(**kwargs) if fresh else dlt.attach(**kwargs)
    from dlt.common.runtime.run_context import active

    if active().runtime_config.dlthub_telemetry is not False:
        raise RuntimeError("telemetry opt-out was not effective")
    if pipeline.config.restore_from_destination:
        raise RuntimeError("restore_from_destination would wipe a pending package")
    return pipeline


def read_rows(root: Path, table: str):
    """Read with a separate DuckDB connection so the check is not a dlt wrapper."""
    import duckdb

    database = root / "destination.duckdb"
    if not database.exists():
        return []
    with duckdb.connect(str(database), read_only=True) as conn:
        found = conn.execute(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_schema = ? AND table_name = ?",
            [DATASET, table],
        ).fetchone()[0]
        if not found:
            return []
        return conn.execute(
            f'SELECT id, qty FROM "{DATASET}"."{table}" ORDER BY id'
        ).fetchall()


def stage(pipeline, rows, table: str):
    """Extract and normalize, then stop. That is the interrupted load."""
    pipeline.extract(rows, table_name=table, write_disposition="append")
    pipeline.normalize()
    if not pipeline.has_pending_data:
        raise RuntimeError("normalized package was not left pending")
    return pipeline.list_normalized_load_packages()[-1]


def add_qty_not_null(pipeline):
    """DuckDB 1.5 rejects ADD CONSTRAINT CHECK. NOT NULL is enforced."""
    with pipeline.sql_client() as client:
        client.execute_sql(
            f'ALTER TABLE "{DATASET}"."rejects" ALTER qty SET NOT NULL'
        )


def drop_qty_not_null(pipeline):
    with pipeline.sql_client() as client:
        client.execute_sql(
            f'ALTER TABLE "{DATASET}"."rejects" ALTER qty DROP NOT NULL'
        )


def failed_report(pipeline, load_id: str) -> dict:
    pending = [
        (os.path.basename(name), state)
        for name, state in pipeline.list_pending_retry_jobs_in_package(load_id)
    ]
    failed = []
    for job in pipeline.list_failed_jobs_in_package(load_id):
        failed.append({
            "table": job.job_file_info.table_name,
            "file": job.job_file_info.file_name(),
            "message": job.failed_message or "",
        })
    package = pipeline.get_load_package_info(load_id)
    return {
        "state": package.state,
        "pending_retry": pending,
        "failed_jobs": failed,
    }


def completed_failure_names(pipeline) -> dict:
    """Map each completed package to the tables that failed inside it."""
    report = {}
    for load_id in pipeline.list_completed_load_packages():
        names = sorted({
            job.job_file_info.table_name
            for job in pipeline.list_failed_jobs_in_package(load_id)
        })
        report[load_id] = names
    return report
