"""配置层测试：读取、来源优先级、缺失报错、DeepSeek 占位判定。"""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app import config
from app.config import Settings, settings

ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


def test_settings_read_from_environment_and_dpapi():
    assert settings.db_user == "app_user"
    assert settings.db_name == "fastapi_demo"
    assert settings.database_url().drivername == "mysql+pymysql"
    assert len(settings.secret_key) >= 32
    assert len(settings.db_password) >= 20


def test_env_file_holds_no_plaintext_secrets():
    if not ENV_PATH.exists():
        pytest.skip("本地 .env 不存在（新克隆环境属正常，模板见 .env.example）")
    text = ENV_PATH.read_text(encoding="utf-8")
    # 不得出现敏感行名
    assert "SECRET_KEY=" not in text
    assert "DB_PASSWORD=" not in text
    # 不得出现真实值
    assert settings.secret_key not in text
    assert settings.db_password not in text


def test_missing_sensitive_fields_raise(monkeypatch, tmp_path):
    for key in ("SECRET_KEY", "DB_PASSWORD", "DB_USER"):
        monkeypatch.delenv(key, raising=False)
    # 把 DPAPI 载体指到不存在的路径，模拟"既无 .env 又无注入"
    monkeypatch.setenv("DPAPI_SECRETS_PATH", str(tmp_path / "absent.dat"))

    with pytest.raises(ValidationError) as excinfo:
        Settings(_env_file=None)

    missing = {err["loc"][0] for err in excinfo.value.errors() if err["type"] == "missing"}
    # db_user 有非敏感默认值，只有真正的敏感项必须缺失报错
    assert {"db_password", "secret_key"} <= missing


def test_environment_overrides_dpapi(monkeypatch):
    monkeypatch.setenv("DB_USER", "app_user")
    monkeypatch.setenv("SECRET_KEY", "env-" + "x" * 40)
    # 关闭 .env，只留环境变量与 DPAPI：SECRET_KEY 应取环境变量，DB_PASSWORD 仍来自 DPAPI
    resolved = Settings(_env_file=None)
    assert resolved.secret_key == "env-" + "x" * 40
    assert len(resolved.db_password) >= 20


def test_placeholder_deepseek_key_is_treated_as_unconfigured(monkeypatch):
    monkeypatch.setattr(config.settings, "deepseek_api_key", "sk-你真实的key")
    assert config.is_deepseek_configured() is False


def test_real_looking_key_is_configured(monkeypatch):
    monkeypatch.setattr(config.settings, "deepseek_api_key", "sk-" + "a" * 32)
    assert config.is_deepseek_configured() is True
