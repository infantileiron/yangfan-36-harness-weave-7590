import logging

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import select

from src.business.profile import PROFILE
from src.config.settings import Session, redis
from src.constants.workflow import Stage
from src.models.dataset import Dataset
from src.models.run import Run
from src.schemas.resources import run_view
from src.services import datasets
from src.services.audit import record

WAKE_KEY = "workbench:wake"
logger = logging.getLogger(__name__)


def require(db, run_id):
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "计算单不存在。")
    return run


def list_runs():
    with Session() as db:
        return [run_view(run) for run in db.scalars(select(Run).order_by(Run.created_at.desc(), Run.id.desc()))]


def submit(body, actor):
    control = PROFILE["parameter"]
    if not control["min"] <= body.parameter <= control["max"]:
        raise HTTPException(422, f"「{control['label']}」超出允许范围。")
    with Session.begin() as db:
        datasets.require(db, body.dataset_id)
        # 锁住同一份交班表：两班同时提交时在此排队，避免串单串尺。
        db.execute(select(Dataset.id).where(Dataset.id == body.dataset_id).with_for_update())
        # 同一批、同一参数与标签的重试直接复用已有计算单，不重复出单。
        existing = db.scalar(
            select(Run).where(
                Run.dataset_id == body.dataset_id,
                Run.parameter == body.parameter,
                Run.label == body.label,
                Run.actor == actor,
                Run.status != Stage.FAILED.value,
            ).order_by(Run.created_at.desc(), Run.id.desc()).limit(1)
        )
        if existing is not None:
            return run_view(existing)
        run = Run(dataset_id=body.dataset_id, label=body.label, parameter=body.parameter, actor=actor)
        db.add(run)
        db.flush()
        record(db, actor, "run_queued", run.id)
        response = run_view(run)
        run_id = run.id
    try:
        with redis.pipeline() as commands:
            commands.lpush(WAKE_KEY, run_id)
            commands.ltrim(WAKE_KEY, 0, 99)
            commands.execute()
    except RedisError:
        logger.warning("Redis wake signal failed for %s. Worker will poll the database.", run_id)
    return response
