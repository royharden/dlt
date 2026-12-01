"""Contracts for interrupted resume and failed-job retry on local DuckDB."""
from pathlib import Path

import pytest

import load_resume


KEEPERS = [{"id": 1, "qty": 4}, {"id": 2, "qty": 5}]
FOLLOW_UP = [{"id": 3, "qty": 6}]


def test_interrupted_resume_keeps_each_row_once(tmp_path: Path):
    """What bug this catches: a resume that drops the pending package or loads it twice."""
    root = tmp_path / "resume"
    pipeline = load_resume.open_pipeline(root, fresh=True)
    load_id = load_resume.stage(pipeline, KEEPERS, "keepers")
    assert load_resume.read_rows(root, "keepers") == []
    assert pipeline.list_normalized_load_packages() == [load_id]

    info = pipeline.run(FOLLOW_UP, table_name="keepers", write_disposition="append")
    assert info is not None and info.has_failed_jobs is False
    assert pipeline.has_pending_data is False
    load_resume.assert_exact(load_resume.read_rows(root, "keepers"), KEEPERS)
    assert load_id in pipeline.list_completed_load_packages()

    pipeline.run(FOLLOW_UP, table_name="keepers", write_disposition="append")
    load_resume.assert_exact(
        load_resume.read_rows(root, "keepers"), KEEPERS + FOLLOW_UP,
    )


def test_failed_job_is_reported_then_retried_once(tmp_path: Path):
    """What bug this catches: a failed rejects job counted as success, or a retry duplicating keepers."""
    from dlt.pipeline.exceptions import PipelineStepFailed

    root = tmp_path / "failed"
    pipeline = load_resume.open_pipeline(root, fresh=True)
    first = pipeline.run(KEEPERS, table_name="keepers", write_disposition="append")
    assert first.has_failed_jobs is False
    pipeline.run([{"id": 10, "qty": 1}], table_name="rejects", write_disposition="append")
    load_resume.add_qty_not_null(pipeline)
    import dlt

    @dlt.resource(name="keepers", write_disposition="append")
    def more_keepers():
        yield {"id": 3, "qty": 9}

    @dlt.resource(name="rejects", write_disposition="append")
    def bad_rejects():
        yield {"id": 11}

    with pytest.raises(PipelineStepFailed) as caught:
        pipeline.run([more_keepers(), bad_rejects()])
    assert caught.value.step == "load"
    load_id = caught.value.load_id
    report = load_resume.failed_report(pipeline, load_id)
    reject_jobs = [name for name, _state in report["pending_retry"] if name.startswith("rejects")]
    assert reject_jobs, report
    pipeline.fail_pending_job(load_id, reject_jobs[0])
    report = load_resume.failed_report(pipeline, load_id)
    assert report["failed_jobs"], report
    assert "reject" in report["failed_jobs"][0]["table"]
    assert "NOT NULL" in report["failed_jobs"][0]["message"]
    assert load_resume.completed_failure_names(pipeline)[first.loads_ids[0]] == []
    assert (11, None) not in load_resume.read_rows(root, "rejects")
    assert load_resume.read_rows(root, "rejects") == [(10, 1)]

    load_resume.drop_qty_not_null(pipeline)
    pipeline.retry_failed_job(load_id, report["failed_jobs"][0]["file"])
    retried = pipeline.load(workers=1, raise_on_failed_jobs=True)
    assert retried.has_failed_jobs is False
    load_resume.assert_exact(
        load_resume.read_rows(root, "keepers"),
        KEEPERS + [{"id": 3, "qty": 9}],
    )
    load_resume.assert_exact(
        load_resume.read_rows(root, "rejects"),
        [{"id": 10, "qty": 1}, {"id": 11, "qty": None}],
    )


def test_negative_control_lost_pending_rows_fail_the_contract(tmp_path: Path):
    """What bug this catches: the exact-row check ignoring rows the resume never loaded."""
    root = tmp_path / "lost"
    pipeline = load_resume.open_pipeline(root, fresh=True)
    load_resume.stage(pipeline, KEEPERS, "keepers")
    pipeline.abort_packages()
    with pytest.raises(AssertionError, match="missing"):
        load_resume.assert_exact(load_resume.read_rows(root, "keepers"), KEEPERS)


def test_negative_control_second_append_is_a_duplicate(tmp_path: Path):
    """What bug this catches: the exact-row check ignoring a duplicated append."""
    root = tmp_path / "dup"
    pipeline = load_resume.open_pipeline(root, fresh=True)
    pipeline.run(KEEPERS, table_name="keepers", write_disposition="append")
    pipeline.run(KEEPERS, table_name="keepers", write_disposition="append")
    actual = load_resume.read_rows(root, "keepers")
    assert len(actual) == 4
    with pytest.raises(AssertionError, match="duplicate"):
        load_resume.assert_exact(actual, KEEPERS)
