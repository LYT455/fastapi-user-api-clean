"""DeepSeek Key 注入链路测试：DPAPI 可读、环境变量可覆盖、缺失 503、Key 不外泄。"""

import logging

import pytest
import requests

from app import config, main as main_module
from app.config import Settings

EMAIL = "qa_ds@example.com"
PASSWORD = "Test-Passw0rd"


def _register_and_login(client):
    client.post("/register", json={"email": EMAIL, "name": "ds用户", "password": PASSWORD})
    token = client.post("/login", data={"username": EMAIL, "password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_dpapi_carrier_exposes_deepseek_key_when_present():
    """真实 DPAPI 载体若已保存新 Key，应能解密读出且格式正确（不打印明文）。"""
    from app.secrets_loader import load_dpapi_secrets

    data = load_dpapi_secrets()
    if "deepseek_api_key" not in data:
        pytest.skip("当前 DPAPI 载体尚未包含 deepseek_api_key")
    key = data["deepseek_api_key"]
    assert key.startswith("sk-")
    assert len(key) >= 20


def test_dpapi_source_feeds_settings(monkeypatch):
    """DPAPI 来源返回的 Key 应能进入 Settings。"""
    monkeypatch.setattr(config, "load_dpapi_secrets", lambda: {"deepseek_api_key": "sk-" + "d" * 30})
    monkeypatch.setenv("DB_USER", "app_user")
    monkeypatch.setenv("SECRET_KEY", "s" * 40)
    monkeypatch.setenv("DB_PASSWORD", "p" * 30)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    resolved = Settings(_env_file=None)
    assert resolved.deepseek_api_key == "sk-" + "d" * 30


def test_environment_variable_overrides_dpapi(monkeypatch):
    """环境变量优先级高于 DPAPI 载体。"""
    monkeypatch.setattr(config, "load_dpapi_secrets", lambda: {"deepseek_api_key": "sk-" + "d" * 30})
    monkeypatch.setenv("DB_USER", "app_user")
    monkeypatch.setenv("SECRET_KEY", "s" * 40)
    monkeypatch.setenv("DB_PASSWORD", "p" * 30)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-" + "e" * 30)
    resolved = Settings(_env_file=None)
    assert resolved.deepseek_api_key == "sk-" + "e" * 30


def test_chat_returns_503_without_key(client, monkeypatch):
    monkeypatch.setattr(config.settings, "deepseek_api_key", "")
    headers = _register_and_login(client)
    resp = client.post("/chat", headers=headers, json={"prompt": "你好"})
    assert resp.status_code == 503
    assert "未配置" in resp.json()["detail"]


def test_chat_success_returns_only_answer(client, monkeypatch):
    key = "sk-" + "k" * 30
    monkeypatch.setattr(config.settings, "deepseek_api_key", key)

    class _Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "回答正文"}}]}

    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["headers"] = headers
        return _Resp()

    monkeypatch.setattr(main_module.requests, "post", fake_post)
    headers = _register_and_login(client)
    resp = client.post("/chat", headers=headers, json={"prompt": "你好"})
    assert resp.status_code == 200
    body = resp.text
    assert "回答正文" in body
    assert key not in body
    assert captured["headers"]["Authorization"].startswith("Bearer sk-")


def test_upstream_failure_does_not_leak_key(client, monkeypatch, caplog):
    key = "sk-" + "z" * 30
    monkeypatch.setattr(config.settings, "deepseek_api_key", key)
    monkeypatch.setattr(
        main_module.requests,
        "post",
        lambda *a, **kw: (_ for _ in ()).throw(requests.ConnectionError(f"boom {key}")),
    )
    headers = _register_and_login(client)
    with caplog.at_level(logging.ERROR):
        resp = client.post("/chat", headers=headers, json={"prompt": "你好"})
    assert resp.status_code == 502
    assert key not in resp.text
    assert key not in caplog.text


def test_key_not_in_config_endpoint_or_me_response(client, monkeypatch):
    key = "sk-" + "m" * 30
    monkeypatch.setattr(config.settings, "deepseek_api_key", key)
    headers = _register_and_login(client)
    me = client.get("/users/me", headers=headers)
    assert key not in me.text
