"""接口层测试：注册、登录、鉴权、AI 接口未配置拦截、RAG 检索。"""

EMAIL = "qa_test@example.com"
PASSWORD = "Test-Passw0rd"


def register(client, email=EMAIL, name="测试用户"):
    return client.post("/register", json={"email": email, "name": name, "password": PASSWORD})


def login(client, email=EMAIL):
    return client.post("/login", data={"username": email, "password": PASSWORD})


def auth_header(client):
    token = login(client).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_register_and_duplicate(client):
    resp = register(client)
    assert resp.status_code == 200
    assert resp.json()["email"] == EMAIL
    assert resp.json()["id"] >= 1

    dup = register(client)
    assert dup.status_code == 400


def test_login_success_and_failure(client):
    register(client)
    ok = login(client)
    assert ok.status_code == 200
    assert ok.json()["token_type"] == "bearer"
    assert ok.json()["access_token"]

    bad = client.post("/login", data={"username": EMAIL, "password": "wrong"})
    assert bad.status_code == 400


def test_users_me_requires_valid_token(client):
    register(client)
    resp = client.get("/users/me", headers=auth_header(client))
    assert resp.status_code == 200
    assert resp.json()["email"] == EMAIL

    unauthorized = client.get("/users/me", headers={"Authorization": "Bearer not-a-token"})
    assert unauthorized.status_code == 401

    missing = client.get("/users/me")
    assert missing.status_code == 401


def test_chat_is_blocked_when_deepseek_not_configured(client):
    register(client)
    resp = client.post("/chat", headers=auth_header(client), json={"prompt": "你好"})
    assert resp.status_code == 503
    assert "DeepSeek" in resp.json()["detail"]


def test_rag_chat_retrieves_sources_without_api_key(client):
    register(client)
    resp = client.post(
        "/rag_chat",
        headers=auth_header(client),
        json={"question": "李同学的后端技术栈包括哪些技术？", "top_k": 1},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["sources"], "RAG 检索应命中知识库片段"
    assert "FastAPI" in body["sources"][0]


def test_rag_chat_requires_auth(client):
    resp = client.post("/rag_chat", json={"question": "李同学是谁？"})
    assert resp.status_code == 401
