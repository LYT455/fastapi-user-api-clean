# FastAPI 用户服务（安全加固版）

基于 FastAPI 的用户 CRUD + JWT 认证 + Redis 缓存 + 轻量 RAG 问答 + DeepSeek 对话的后端服务。
本仓库为**全新独立历史**的干净版本：不含任何历史提交、真实密钥或本地环境文件。

## 技术栈

- 语言：Python 3.12
- Web：FastAPI、Uvicorn
- 数据：SQLAlchemy + PyMySQL + MySQL 8.0
- 缓存：Redis（`/users/me` 缓存，异常自动降级查库）
- 认证：OAuth2 Password + JWT（bcrypt 密码哈希）
- AI：DeepSeek Chat API；RAG 使用 jieba + TF-IDF 检索后拼装 Prompt
- 测试：pytest（SQLite 内存库 + fakeredis，完全隔离真实 MySQL/Redis）
- 交付：Docker（运行时注入环境变量，镜像内不含密钥）

## 目录结构

```
app/
  config.py          # 统一配置：pydantic-settings + DPAPI 来源，URL.create 构造连接串
  secrets_loader.py  # Windows DPAPI（CurrentUser）载体读取
  database.py        # Engine / Session / get_db
  models.py          # ORM 模型
  schemas.py         # Pydantic 模型
  crud.py            # 数据访问
  security.py        # bcrypt 校验 + JWT 签发
  dependencies.py    # get_current_user 依赖
  redis_client.py    # Redis 客户端（带超时与禁用重试）
  rag.py             # 知识库检索 + /rag_chat
  main.py            # 路由装配：/register /login /users/me /chat
tests/               # 配置、接口、DeepSeek 注入链路测试
```

## 配置与密钥

配置项优先级（高 → 低）：**显式传参 > 环境变量 > `.env` > Windows DPAPI 载体**

- 敏感项：`SECRET_KEY`、`DB_PASSWORD`、`DEEPSEEK_API_KEY`
- 本地开发：敏感项保存在仓库外的 DPAPI 加密载体（`%LOCALAPPDATA%\fastapi-user-api\stage0-secrets.dat`），
  可用 `DPAPI_SECRETS_PATH` 指向其他载体；载体缺失或缺失敏感项时**启动即失败**，不会用默认值兜底。
- 容器/服务器：用运行时环境变量注入（`docker run -e SECRET_KEY=... -e DB_PASSWORD=...`），
  镜像内不写入任何密钥，也不复制 `.env`。
- 非敏感项参考 `.env.example`（其中只有占位值）。

## 快速开始

```bash
python -m venv venv
venv\Scripts\activate          # Windows
pip install -r requirements.txt

# 本地敏感项由 DPAPI 载体提供，非敏感项可复制 .env.example 为 .env
uvicorn app.main:app --reload
```

数据库账号使用最小权限专用账号（`SELECT/INSERT` on `fastapi_demo.users`），不使用 root。

## 测试

```bash
pytest
```

测试默认把 DeepSeek Key 置空，不会触发真实外部调用；单独验证注入链路时使用显式 monkeypatch。

## Docker

```bash
docker build -t fastapi-user-api .
docker run -p 8000:8000 \
  -e SECRET_KEY=... -e DB_PASSWORD=... -e DEEPSEEK_API_KEY=... \
  fastapi-user-api
```

`.dockerignore` 排除 `.git`、`.env*`、缓存与本地数据库文件，保证密钥不进入构建上下文。
