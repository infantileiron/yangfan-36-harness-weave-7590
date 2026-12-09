import os

# 必须在导入应用模块前配置，settings 在导入时读取环境变量。
os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("JWT_ISSUER", "test-issuer")
os.environ.setdefault("ARTIFACTS_DIR", "/tmp/weave-artifacts")

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.config import settings
from src.models.base import Base


class FakeRedis:
    def __init__(self):
        self.queue = []

    def ping(self):
        return True

    def pipeline(self):
        return self

    def lpush(self, *args):
        self.queue.append(args)
        return self

    def ltrim(self, *args):
        return self

    def execute(self):
        return []

    def brpop(self, *args, **kwargs):
        return None


@pytest.fixture
def db_session(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(settings, "engine", engine)
    # 业务模块在导入时已把 Session 绑定为本地名，需要逐一替换为测试会话工厂。
    import src.controllers.workspace
    import src.services.audit
    import src.services.auth
    import src.services.datasets
    import src.services.executor
    import src.services.exports
    import src.services.reviews
    import src.services.runs
    for module in (
        src.controllers.workspace,
        src.services.audit,
        src.services.auth,
        src.services.datasets,
        src.services.executor,
        src.services.exports,
        src.services.reviews,
        src.services.runs,
        settings,
    ):
        monkeypatch.setattr(module, "Session", testing_session)
    monkeypatch.setattr(settings, "redis", FakeRedis())
    yield testing_session
    engine.dispose()
