# FastAPI 用户服务 · AI 应用后端底座

一个以**最小权限账号运行、凭据全部外置、可容器化交付**的 FastAPI 后端：包含 JWT 用户认证、Redis 缓存降级、基于 TF-IDF 检索的 RAG 问答，以及 DeepSeek 对话接口。

> 这套代码重点解决的不是“怎么把接口跑起来”，而是“怎么让一个接口服务可以被交付”：明文凭据不写入源码、`.env` 和 Docker 镜像；本地通过 DPAPI 加密载体管理凭据，数据库只授予必要权限，缓存故障不拖垮主链路，外部 AI 不可用时明确报错而不是假装成功。

---

## 项目简介

这是一个**单表用户模型 + 外部 AI 调用**的后端服务，覆盖“注册登录 → 鉴权与用户读取 → Redis 缓存读写 → 检索增强问答”的最小闭环。

它保留了真实的工程约束：

- 数据库使用专用低权限账号（仅 `SELECT` / `INSERT` 于业务表），不使用 root；
- JWT 密钥、数据库口令、模型 API Key 不写在源码和 `.env` 里，本地由 Windows DPAPI 密文载体提供，容器由运行时环境变量注入；
- 必需的敏感项缺失时**启动即失败**，不会用默认值兜底跑起来；
- Redis 只承担可选加速：读写异常都会记录日志并继续返回已有用户对象，**但每次请求仍有一次鉴权查库，缓存不减少数据库读取**；
- 检索问答在知识库无命中或模型不可用时给出明确状态，不编造答案。

能力边界（同样重要）：

- 数据层是单表 `users`，没有多表关联，也没有迁移工具；
- RAG 的知识库是随仓库发布的静态文本文件，**没有文档上传、更新、删除接口**；
- 模型回答完全依赖外部 DeepSeek API，本地不做推理。

---

## 核心功能

- **用户注册**：邮箱 + 姓名 + 密码，密码经 bcrypt 哈希后入库，邮箱唯一，重复注册返回 400。
- **登录签发 JWT**：OAuth2 Password 表单登录，签发 `HS256` Bearer Token，默认 30 分钟过期。
- **身份认证与数据隔离**：受保护接口通过 `get_current_user` 依赖解析 Token 并回查数据库，Token 无效/过期/用户不存在统一返回 401；接口只返回“当前用户自己”的数据，不是 RBAC。
- **用户信息读取 + 缓存**：`/users/me` 的鉴权依赖 `get_current_user` 先按邮箱查一次 MySQL 换取用户对象；路由体内再读 Redis，命中则返回缓存 JSON，未命中则复用已取到的用户对象并回填（60 秒 TTL）。**缓存不减少数据库查询，每次请求仍有 1 次鉴权查库；Redis 读写异常只记日志，随后返回已有用户对象。**
- **通用 AI 对话**：`/chat` 把用户 prompt 直接转给 DeepSeek；未配置 Key 返回 503，上游失败返回 502。
- **检索增强问答**：`/rag_chat` 对知识库做 TF-IDF 检索，命中片段拼入 Prompt，返回答案与原文片段用于溯源；相似度低于阈值时直接回复“未找到相关资料”。

---

## 技术栈与组件职责

- **Python 3.12** —— 运行环境。
- **FastAPI + Uvicorn** —— 路由、依赖注入、请求校验、ASGI 服务。
- **Pydantic v2 + pydantic-settings** —— 请求/响应模型、配置模型与多来源配置合并。
- **SQLAlchemy 2.x + PyMySQL** —— ORM、Session 生命周期、MySQL 驱动。
- **MySQL 8.0** —— 业务数据持久化（单表 `users`）。
- **python-jose + passlib[bcrypt]** —— JWT 编解码、密码哈希与校验。
- **Redis（redis-py）** —— `/users/me` 的可选读缓存，带超时与显式禁用重试；它不减少鉴权阶段的数据库查询。
- **jieba + scikit-learn（TfidfVectorizer / cosine_similarity）** —— 中文分词、稀疏向量化与相似度计算。
- **requests** —— 调用 DeepSeek Chat Completions。
- **pytest + fakeredis** —— 测试隔离（内存 SQLite + 假 Redis，不触碰真实数据库与 Redis）。
- **Docker** —— 镜像构建与运行时环境变量注入。

---

## 系统架构

```mermaid
flowchart LR
    C[客户端] -->|HTTP + Bearer Token| API[FastAPI app.main]

    API -->|先鉴权查库，再进路由体| DEP[app.dependencies<br/>JWT 解析与当前用户]
    API --> CRUD[app.crud<br/>用户读写]
    API --> RAG[app.rag<br/>RagEngine 检索]
    API --> REDIS[app.redis_client]

    DEP --> SEC[app.security<br/>bcrypt + JWT]
    CRUD --> ORM[SQLAlchemy Session]
    ORM --> DB[(MySQL fastapi_demo.users)]

    RAG --> KB[knowledge.txt<br/>启动时切块建索引]
    RAG -->|命中片段拼 Prompt| LLM[DeepSeek API]
    API -->|chat 接口透传| LLM

    REDIS --> RC[(Redis)]
    CFG[app.config<br/>环境变量 高于 .env 高于 DPAPI 载体] --> API
    CFG --> ORM
    CFG --> SEC
    CFG --> RAG
```

要点：

- `app.config` 是唯一配置入口，数据库连接串由 `URL.create()` 构造，口令不参与字符串拼接。
- 受保护接口的执行顺序是：`get_current_user` 按邮箱查 MySQL 换取用户对象（`dependencies.py`）→ 进入路由体（`main.py`）→ 读 Redis / 调模型。Redis 位于这条链路的**后半段**，命中与否都不影响前面那次查库。
- `app.rag` 的 `RagEngine` 在**模块导入时**读取 `knowledge.txt` 并建 TF-IDF 矩阵，因此知识库更新需要重启服务。
- `app.llm` 是早期遗留的重复实现，未被 `app.main` 挂载，实际生效的对话接口只有 `app.main` 的 `/chat` 与 `app.rag` 的 `/rag_chat`。

---

## 核心业务流程

### 1. 注册、登录与身份认证

```mermaid
sequenceDiagram
    participant C as 客户端
    participant A as FastAPI
    participant D as MySQL
    C->>A: POST /register
    A->>D: 按 email 查询是否已存在
    A->>D: bcrypt 哈希后写入 users
    A-->>C: 200 id/email/name；重复邮箱 400
    C->>A: POST /login 表单 username/password
    A->>D: 取用户并校验密码
    A-->>C: 200 access_token + token_type
    C->>A: GET /users/me 带 Bearer
    A->>A: jwt.decode 取 sub 即 email
    A->>D: 回查用户是否存在
    A-->>C: 200 id/email/name；无效 Token 401
```

- Token 载荷只有 `sub`（用户邮箱）与 `exp`，没有角色与权限位。
- 登录失败统一返回 400 “邮箱或密码错误”，不区分“用户不存在”与“密码错误”。

### 2. 用户信息读取：先鉴权查库，再读写缓存

```mermaid
flowchart TD
    REQ[GET /users/me] --> AUTH[get_current_user 按 email 查 MySQL 一次]
    AUTH --> HIT{Redis 命中?}
    HIT -->|是| RET[返回缓存 JSON]
    HIT -->|否| USE[复用鉴权已取到的用户对象]
    HIT -->|异常| LOG[记录 error 日志] --> USE
    USE --> W[写回 Redis TTL 60s]
    W --> RET2[返回当前用户]
```

- 真实顺序：鉴权查库发生在**路由体之前**，Redis 读写发生在**路由体之内**；因此命中缓存只是少了一次序列化与回填，不是少了一次查询。
- 未命中分支不会再查库：代码里直接 `return current_user`，复用的是 `get_current_user` 已经取到的 ORM 对象。
- 缓存键为 `user_info:{email}`，值是字段与 `UserResponse` 对齐的 JSON，命中缓存与未命中返回的结构一致。
- Redis 客户端设置读写/连接超时各 2 秒，并显式 `Retry(NoBackoff(), 0)`：redis-py 8.x 默认的“重试 + 指数退避”会把 2 秒超时放大到 25 秒以上，接口会被拖成假死。

### 3. 检索增强问答（RAG）

```mermaid
sequenceDiagram
    participant C as 客户端
    participant R as app.rag
    participant K as TF-IDF 索引
    participant L as DeepSeek
    C->>R: POST /rag_chat question + top_k
    R->>K: jieba 分词后向量化问题
    R->>K: 余弦相似度排序取 Top-K
    alt 最高分低于 0.1
        R-->>C: 200 未找到相关资料 sources 为空
    else 未配置模型 Key
        R-->>C: 200 提示无法生成 仍返回命中片段
    else 正常
        R->>L: 参考资料 + 强约束 Prompt
        L-->>R: 回答文本
        R-->>C: 200 answer + sources
    end
```

- 切块策略：按行切分、过滤空行，每行一个 chunk；当前知识库共 5 个文本块。
- 检索是**稀疏检索**（TF-IDF + 余弦相似度），不是向量数据库：数据量只有几行时，稀疏检索无需 embedding 服务、冷启动快、结果可解释，属刻意取舍。
- Prompt 明确要求“仅根据参考资料回答，资料中没有就回答未找到”，配合 0.1 的相似度阈值抑制无关问题的幻觉；`sources` 返回命中的原始文本块，可用于引用溯源。

### 4. 静态知识库维护与一致性边界

当前**没有**文档上传、更新、删除接口，也没有文档表，因此不存在“文档 CRUD + 索引一致性”的分布式问题。实际维护方式是：

1. 修改仓库内 `knowledge.txt`（一行一个知识块）；
2. 重启服务，`RagEngine` 重新读取并重建 TF-IDF 矩阵；
3. 文件缺失时只打印告警，`/rag_chat` 在 `chunks` 为空时返回 500 `知识库未加载`。

这是单机静态知识库的合理做法，代价是多副本部署时各实例的知识库版本需自行保持一致。

---

## 工程化设计与技术难点

### 配置与敏感凭据管理

- 统一入口 `app/config.py`，`Settings` 由 pydantic-settings 驱动，`settings_customise_sources` 定义优先级：**显式传参 > 环境变量 > `.env` > DPAPI 载体**。
- 自定义 `DpapiSecretsSource` 把 Windows DPAPI（CurrentUser）密文载体接入配置来源；载体只接受 `secret_key`、`db_password`、`deepseek_api_key` 三个键，其他字段忽略。
- 载体在仓库之外，可用 `DPAPI_SECRETS_PATH` 指向别处；文件 ACL 阻断继承，仅保留 SYSTEM、Administrators、当前用户三组权限。
- `SECRET_KEY` 与 `DB_PASSWORD` 没有默认值，缺失时 pydantic 抛 `ValidationError`，进程起不来，这是刻意的“失败即拒绝启动”；`DEEPSEEK_API_KEY` 允许为空，缺失时只是 AI 接口返回 503。
- `.env` 只放非敏感项，`.gitignore` 与 `.dockerignore` 同时排除 `.env`、`.env.*`、缓存与本地数据库文件，镜像内不含任何密钥。

### 数据库最小权限

- 应用连接使用专用账号（仅 `SELECT` / `INSERT` 于业务表），DDL 与管理操作不经过应用连接。
- 连接串通过 `URL.create(drivername, username, password, host, port, database, query)` 构造，避免口令中的特殊字符破坏连接串。
- 代价：应用账号没有 `DELETE` 权限，因此代码里也没有“删除用户”能力，清理测试数据需要管理身份。

### Redis 缓存与超时治理

- 缓存只服务 `/users/me`，写操作不回填、不做双写一致性处理。
- 需要明确的能力边界：**这个缓存不减少数据库读取**。JWT 只携带 `sub`（邮箱），必须由 `get_current_user` 回查数据库才能拿到用户对象，所以命中缓存时那次查询早已发生；缓存省的是一次 JSON 序列化与一次回填写入，不是一次 `SELECT`。
- 关键难点是**故障放大**：redis-py 8.x 的默认重试让 2 秒超时变成 25 秒级阻塞，最终表现为接口假死；解决方式是在客户端层关闭重试并显式设置连接/读写超时，再用 `try/except` 降级，直接返回鉴权阶段已取到的用户对象（不额外查库）。

### 异常处理与恢复策略

- `/chat`：未配置 Key → 503；上游异常 → 502，日志只记录异常类型，不把异常细节回传客户端。
- `/rag_chat`：知识库为空 → 500；未配置 Key → 降级返回命中片段并说明无法生成；上游异常 → **HTTP 200 + `error` 字段**（当前实现直接回传异常字符串，尚未统一映射为 502）。
- `/users/me`：Redis 读/写异常均记录日志，随后用鉴权阶段已查到的用户对象返回，不额外访问数据库。
- 启动阶段：必需配置缺失直接失败；知识库文件缺失只告警，不影响其他接口。

### 测试隔离与回归验证

- `tests/conftest.py` 用内存 SQLite（`StaticPool`）+ `app.dependency_overrides[get_db]` 替换数据库、fakeredis 替换 Redis，测试全程不触碰真实 MySQL 与 Redis。
- 一个 autouse 夹具把所有用例的 DeepSeek Key 置空，避免测试打到真实外部接口并产生费用。
- 覆盖范围：注册与重复注册、登录成功/失败、Token 有效/无效/缺失、`/chat` 未配置拦截与成功路径、上游失败不泄露 Key、`/rag_chat` 检索命中与鉴权、配置优先级与缺失报错、DPAPI 注入与环境变量覆盖。
- 当前结果：`18 passed, 1 skipped`（跳过项是“本地 `.env` 不存在”的检查，新克隆环境属正常）。

---

## 项目目录结构

```
app/
  config.py          # 统一配置：多来源合并、URL.create 构造连接串、Key 配置判定
  secrets_loader.py  # Windows DPAPI 密文载体读取（字段白名单）
  database.py        # Engine / SessionLocal / get_db
  models.py          # User 模型（users 表）
  schemas.py         # 请求/响应模型
  crud.py            # 用户查询与创建
  security.py        # bcrypt 哈希、JWT 签发
  dependencies.py    # get_current_user 依赖
  redis_client.py    # Redis 客户端（超时 + 禁用重试）
  rag.py             # RagEngine（切块/TF-IDF/检索）+ /rag_chat
  main.py            # 路由装配：/register /login /users/me /chat
  llm.py             # 历史遗留实现，当前未被挂载（死代码）
tests/
  conftest.py        # 内存 SQLite + fakeredis + 隔离夹具
  test_api.py        # 接口层用例
  test_config.py     # 配置来源与缺失报错
  test_deepseek_key.py # Key 注入链路与外泄防护
knowledge.txt        # 静态知识库（一行一块）
Dockerfile
.dockerignore
.env.example
pytest.ini
requirements.txt
```

---

## 环境要求与安装部署

- Python 3.12
- MySQL 8.0（库名默认 `fastapi_demo`，业务表 `users`，表结构需预先建好）
- Redis 6+（可选；不可用时 `/users/me` 仍能返回，鉴权阶段的查库照常执行）
- Docker（可选，用于容器化运行）

本地运行（Windows 11 + Python 3.12 环境已验证）：

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt

# 非敏感项可复制模板；敏感项由 DPAPI 载体或环境变量提供
copy .env.example .env
uvicorn app.main:app --reload
```

> 启动前提：新克隆环境或非 Windows 环境通常没有可用的 DPAPI 凭据载体，必须先通过环境变量提供 `SECRET_KEY` 与 `DB_PASSWORD`（例如 `set SECRET_KEY=...` / `export SECRET_KEY=...`），否则配置初始化阶段就会抛 `ValidationError` 并拒绝启动。`.env` 只是非敏感项的模板，不能替代这两个变量。

容器运行（敏感项在运行时注入，镜像内不含任何密钥）：

```bash
docker build -t fastapi-user-api .
docker run -p 8000:8000 -e SECRET_KEY=... -e DB_PASSWORD=... -e DEEPSEEK_API_KEY=... fastapi-user-api
```

容器内访问宿主机 MySQL 时 `DB_HOST` 默认即为 `host.docker.internal`（本地运行时默认 `127.0.0.1`，可用环境变量覆盖）。该端到端链路已在 Docker Desktop 环境实测通过：容器内应用以专用低权限账号连入 `fastapi_demo`，注册、登录、`/users/me`、`/rag_chat` 均返回 200，测试数据按 id + email 精确清理。

> 说明：`requirements.txt` 未锁定版本，`pip install` 拉取当前最新兼容版本；如需可复现构建需自行冻结。这一点本轮不修改。

---

## 配置说明

优先级：**显式传参 > 环境变量 > `.env` > Windows DPAPI 载体**。

敏感项（只列名称，示例值为占位）：

- `SECRET_KEY` —— JWT 签名密钥（HS256），无默认值
- `DB_PASSWORD` —— 数据库账号口令，无默认值
- `DEEPSEEK_API_KEY` —— 模型 API Key，默认空；空值与 `sk-your-key-here` 这类占位值都会被判定为“未配置”

非敏感项：

- `DB_HOST` / `DB_PORT` / `DB_USER` / `DB_NAME` —— 默认 `127.0.0.1`（容器内 `host.docker.internal`）/ `3306` / 专用低权限账号 / `fastapi_demo`
- `JWT_ALGORITHM` / `ACCESS_TOKEN_EXPIRE_MINUTES` —— 默认 `HS256` / `30`
- `DEEPSEEK_BASE_URL` —— 默认 `https://api.deepseek.com`
- `REDIS_HOST` / `REDIS_PORT` / `REDIS_DB` / `REDIS_SOCKET_TIMEOUT` / `REDIS_CONNECT_TIMEOUT` —— 默认 `127.0.0.1` / `6379` / `0` / `2` / `2`

本地凭据存放：Windows DPAPI（CurrentUser 作用域）加密的单一密文文件，位于仓库之外，路径可用 `DPAPI_SECRETS_PATH` 覆盖。仓库内不含任何真实凭据，`.env.example` 只有占位符。

---

## API 接口说明

除 `/register`、`/login` 外，其余接口都需要 `Authorization: Bearer <token>`。

**POST /register**

- 请求体：`{"email": "user@example.com", "name": "张三", "password": "明文密码"}`
- 成功：`200`，返回 `{"id": int, "email": str, "name": str}`（响应模型过滤掉密码字段）
- 失败：`400` 邮箱已注册；`422` 请求体校验失败（例如邮箱格式非法）

**POST /login**

- 请求体：OAuth2 表单 `username`（邮箱）/ `password`
- 成功：`200`，返回 `{"access_token": str, "token_type": "bearer"}`
- 失败：`400` 邮箱或密码错误

**GET /users/me**

- 成功：`200`，返回 `{"id", "email", "name"}`
- 失败：`401` Token 缺失/无效/过期，或 Token 中的用户已不存在

**POST /chat**

- 请求体：`{"prompt": "你好"}`
- 成功：`200`，返回 `{"answer": str}`
- 失败：`503` Key 未配置；`502` 上游调用失败（不回传上游异常细节）；`401` 未带 Token

**POST /rag_chat**

- 请求体：`{"question": "问题文本", "top_k": 1}`
- 成功：`200`，返回 `{"answer": str, "sources": [str]}`
- 检索无命中（最高相似度 < 0.1）：`200`，`answer` 为“未找到相关资料”，`sources` 为空
- 未配置 Key：`200`，`answer` 为无法生成的提示，`sources` 仍返回命中片段
- 知识库为空：`500`（`detail: 知识库未加载`）
- 上游异常：**HTTP `200`**，返回 `{"error": "..."}`（当前实现回传异常字符串，尚未统一映射为 502）
- 未带 Token：`401`

> `app/llm.py` 中有同名 `/chat` 定义，但该 router 未被挂载，不构成第二个接口。

---

## 测试

```bash
pytest
```

- 测试使用内存 SQLite 与 fakeredis，不需要启动 MySQL/Redis，也不产生外部 API 费用。
- 涉及真实 DPAPI 的用例：`test_dpapi_carrier_exposes_deepseek_key_when_present` 调用真实解密，载体不含 `deepseek_api_key` 时跳过（`test_deepseek_key.py:26`）。`test_dpapi_source_feeds_settings` 与 `test_environment_variable_overrides_dpapi` 用 monkeypatch 替换 `load_dpapi_secrets`，不触碰真实载体。
- `test_config.py` 的“`.env` 内无明文敏感行”有独立 skip 条件（`.env` 不存在即跳过，`test_config.py:24`），当前 `1 skipped` 来自这一条。
- 当前基线：`18 passed, 1 skipped`。

---

## 项目当前状态与后续规划

已具备：

- 可运行的注册/登录/鉴权/用户信息/对话/检索问答接口；
- 凭据外置、启动即校验、容器运行时注入的配置体系；
- 缓存故障隔离（异常只记日志并返回已有对象）、上游失败明确返回、检索无命中不编造；
- 覆盖主要链路的自动化测试与仓库敏感信息扫描。

已知限制（按优先级）：

1. 无分页、无用户删除、无 Refresh Token，JWT 过期需重新登录；
2. RAG 为静态文本 + TF-IDF，无文档上传/更新/删除接口，知识库变更需重启；
3. 无数据库迁移工具，建表与结构变更依赖人工执行；
4. `app/rag.py` 上游异常返回 `error` 字段，尚未与 `/chat` 的 502 统一；`app/llm.py` 为死代码；
5. 依赖未锁定版本，构建不可完全复现；存在 `datetime.utcnow()` 等弃用警告；
6. AI 接口依赖外部账户余额与网络可用性，余额不足时上游直接失败。

后续优先顺序：先统一异常语义、清理死代码，再补分页与 Token 刷新，最后才考虑把静态知识库升级为可管理的文档库（届时才需要引入 embedding 与向量存储）。若要让缓存真正减少数据库读取，需要调整鉴权载荷（把用户信息放进 Token）或引入会话级缓存——这属于设计变更，不在当前范围。
