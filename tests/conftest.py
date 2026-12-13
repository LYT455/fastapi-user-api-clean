"""pytest 公共夹具：SQLite 内存库 + fakeredis，隔离真实 MySQL 与真实 Redis。"""

import sys
from pathlib import Path

import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import main as main_module  # noqa: E402
from app.database import Base, get_db  # noqa: E402


@pytest.fixture(autouse=True)
def isolate_deepseek_key(monkeypatch):
    """默认把所有用例的 DeepSeek Key 置空，避免真实载体里的 Key 被打到外部接口。"""
    monkeypatch.setattr(main_module.settings, "deepseek_api_key", "")


@pytest.fixture()
def client(monkeypatch):
    """每个用例独立的内存数据库 + 假 Redis，不触碰真实环境。"""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    main_module.app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(main_module, "redis_client", fakeredis.FakeRedis(decode_responses=True))

    with TestClient(main_module.app) as test_client:
        yield test_client

    main_module.app.dependency_overrides.clear()
