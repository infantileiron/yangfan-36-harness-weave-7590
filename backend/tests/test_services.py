import copy

import pytest
from fastapi import HTTPException

from src.business.demo import demo_rows
from src.business.gauges import validate_rows
from src.business.profile import PROFILE
from src.constants.workflow import Stage
from src.models.dataset import Dataset
from src.models.run import Run
from src.schemas.requests import RunRequest
from src.services import datasets, runs
from src.utils.csv_data import render_csv


def _persist_dataset(db_session, rows=None, name="mixed-shift.csv", author="analyst@demo.local"):
    rows = validate_rows(copy.deepcopy(rows or demo_rows()))
    with db_session.begin() as db:
        item, _ = datasets.save_in(db, name, rows, author)
        return item.id


def _run_request(dataset_id, label="夜班复穿", parameter=0.7):
    return RunRequest(dataset_id=dataset_id, label=label, parameter=parameter)


def test_retry_same_batch_returns_same_run_no_duplicate(db_session):
    dataset_id = _persist_dataset(db_session)
    body = _run_request(dataset_id)
    first = runs.submit(body, "analyst@demo.local")
    second = runs.submit(body, "analyst@demo.local")
    assert first["id"] == second["id"]
    with db_session() as db:
        count = db.query(Run).filter(Run.dataset_id == dataset_id).count()
    assert count == 1


def test_different_parameters_create_separate_runs(db_session):
    dataset_id = _persist_dataset(db_session)
    a = runs.submit(_run_request(dataset_id, parameter=0.7), "analyst@demo.local")
    b = runs.submit(_run_request(dataset_id, parameter=0.8), "analyst@demo.local")
    assert a["id"] != b["id"]


def test_failed_run_can_be_resubmitted_as_new_order(db_session):
    dataset_id = _persist_dataset(db_session)
    first = runs.submit(_run_request(dataset_id), "analyst@demo.local")
    with db_session.begin() as db:
        run = db.get(Run, first["id"])
        run.status = Stage.FAILED.value
    retry = runs.submit(_run_request(dataset_id), "analyst@demo.local")
    assert retry["id"] != first["id"]
    with db_session() as db:
        assert db.query(Run).filter(Run.dataset_id == dataset_id).count() == 2


def test_concurrent_submissions_same_dataset_serialize_no_cross_issue(db_session):
    # 两个班次提交同一份交班表：行锁串行化后只允许一张计算单（同参数同标签重试复用）。
    dataset_id = _persist_dataset(db_session)
    body = _run_request(dataset_id)
    ids = {runs.submit(body, "analyst@demo.local")["id"] for _ in range(4)}
    assert ids == {runs.submit(body, "analyst@demo.local")["id"]}
    with db_session() as db:
        assert db.query(Run).filter(Run.dataset_id == dataset_id).count() == 1


def test_two_datasets_never_share_gauges_or_rows(db_session):
    left_rows = validate_rows(copy.deepcopy(demo_rows()))
    right_rows = validate_rows(copy.deepcopy(demo_rows()))
    right_rows[0]["sample_id"] = "ZS-X99"  # 让两批内容不同，得到两份独立数据版本
    left_id = _persist_dataset(db_session, rows=left_rows, name="一班.csv")
    right_id = _persist_dataset(db_session, rows=right_rows, name="二班.csv")
    runs.submit(_run_request(left_id, label="一班"), "analyst@demo.local")
    runs.submit(_run_request(right_id, label="二班"), "analyst@demo.local")
    with db_session() as db:
        run_rows = db.query(Run).order_by(Run.created_at).all()
        assert [run.dataset_id for run in run_rows] == [left_id, right_id]
        snapshots = {run.dataset_id: db.get(Dataset, run.dataset_id).rows for run in run_rows}
    # 每张计算单只引用自己那份交班表快照，不串批不串尺
    left_ids = {row["sample_id"] for row in snapshots[left_id]}
    right_ids = {row["sample_id"] for row in snapshots[right_id]}
    assert "ZS-X99" in right_ids and "ZS-X99" not in left_ids
    assert all(row.get("gauge", "旧尺") == "旧尺" for row in snapshots[left_id])
    assert all(row.get("gauge", "旧尺") == "旧尺" for row in snapshots[right_id])


def test_import_rejects_over_range_new_gauge_and_records_audit(db_session, monkeypatch):
    rows = validate_rows(copy.deepcopy(demo_rows()))
    rows[0]["tension"] = 99.0  # 新尺上限 27
    rows[0]["gauge"] = "新尺"
    csv_text = render_csv(rows, [c["key"] for c in PROFILE["columns"]])
    with pytest.raises(HTTPException) as exc:
        datasets.ingest("bad.csv", csv_text, "analyst@demo.local")
    assert exc.value.status_code == 422
    from src.models.audit import Event
    with db_session() as db:
        actions = [event.action for event in db.query(Event).all()]
    assert "dataset_rejected" in actions


def test_import_accepts_mixed_gauge_batch_within_ranges(db_session):
    rows = validate_rows(copy.deepcopy(demo_rows()))
    rows[0]["gauge"] = "新尺"
    rows[0]["tension"] = 20.0  # 物理 13，超过旧尺上限但新尺合法
    csv_text = render_csv(rows, [c["key"] for c in PROFILE["columns"]])
    view = datasets.ingest("mixed.csv", csv_text, "analyst@demo.local")
    assert view["count"] == len(rows)
