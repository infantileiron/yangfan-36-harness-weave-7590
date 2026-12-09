import copy
import csv
import io

import pytest
from fastapi import HTTPException

from src.business.demo import demo_rows
from src.business.gauges import GAUGES, validate_rows
from src.constants.workflow import Decision, Stage
from src.models.review import Review
from src.models.run import Run
from src.schemas.requests import ReviewRequest, RunRequest
from src.services import datasets, executor, exports, reviews, runs


def _mixed_rows():
    rows = validate_rows(copy.deepcopy(demo_rows()))
    spec = GAUGES["新尺"]
    target = next(row for row in rows if row["split"] == "待处理" and row["tension"] >= 5)
    target["gauge"] = "新尺"
    target["tension"] = (target["tension"] - spec["offset"]) * spec["scale"]
    return validate_rows(rows)


def _seed_run(db_session):
    with db_session.begin() as db:
        item, _ = datasets.save_in(db, "mixed.csv", _mixed_rows(), "analyst@demo.local")
        dataset_id = item.id
    view = runs.submit(RunRequest(dataset_id=dataset_id, label="混尺班", parameter=0.7), "analyst@demo.local")
    return view["id"]


def test_executor_persists_mixed_gauge_result_and_artifact(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.executor.ARTIFACTS", tmp_path)
    run_id = _seed_run(db_session)
    job = executor.claim()
    assert job is not None
    executor.execute(job)
    with db_session() as db:
        run = db.get(Run, run_id)
        assert run.status == Stage.SUCCEEDED.value
        assert run.artifact is not None
        for row in run.result["rows"]:
            assert {"tension", "gauge", "tension_physical"}.issubset(row)
    artifact = tmp_path / run.artifact
    assert artifact.is_file()
    text = artifact.read_text(encoding="utf-8-sig")
    header = next(csv.reader(io.StringIO(text)))
    for key in ("tension", "gauge", "tension_physical"):
        assert key in header


def test_signed_handoff_export_compares_on_same_basis(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.executor.ARTIFACTS", tmp_path)
    monkeypatch.setattr("src.services.exports.ARTIFACTS", tmp_path)
    run_id = _seed_run(db_session)
    executor.execute(executor.claim())
    with db_session() as db:
        run = db.get(Run, run_id)
        approved = [row["sample_id"] for row in run.result["rows"] if row["decision"] == "当班复穿"]
    reviews.sign(
        run_id,
        ReviewRequest(decision=Decision.APPROVE, samples=approved, note="混尺批次核对无误，签发。"),
        "reviewer@demo.local",
    )
    response = exports.signed_download(run_id)
    body = response.body.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(body))
    assert {"tension", "gauge", "tension_physical", "reviewer", "review_note"}.issubset(reader.fieldnames)
    out = list(reader)
    assert {row["sample_id"] for row in out} == set(approved)
    # 原始读数与尺别随单留档，同口径值并列，导出按同一口径比较
    for row in out:
        assert row["gauge"] in ("旧尺", "新尺")
        assert float(row["tension_physical"]) >= 0


def test_review_is_unique_per_run(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.executor.ARTIFACTS", tmp_path)
    run_id = _seed_run(db_session)
    executor.execute(executor.claim())
    with db_session() as db:
        sample = db.get(Run, run_id).result["rows"][0]["sample_id"]
    req = ReviewRequest(decision=Decision.APPROVE, samples=[sample], note="首次签发。")
    reviews.sign(run_id, req, "reviewer@demo.local")
    with pytest.raises(HTTPException) as exc:
        reviews.sign(run_id, req, "reviewer@demo.local")
    assert exc.value.status_code == 409
    with db_session() as db:
        assert db.query(Review).filter(Review.run_id == run_id).count() == 1
