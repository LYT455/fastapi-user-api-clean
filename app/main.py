from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from app import crud, schemas, models
from app.config import settings, is_deepseek_configured
from app.database import engine, get_db
from app.security import verify_password, create_access_token
from app.redis_client import redis_client
import json
import logging
import requests

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

# 1. 导入刚才抽离出来的鉴权依赖
from app.dependencies import get_current_user, oauth2_scheme

# 2. 导入 RAG 模块
from app import rag


app = FastAPI()

# 3. 挂载 RAG 路由 (必须在 app = FastAPI() 之后)
app.include_router(rag.router)

# ==================== 以下为原有接口 ====================

# 注册接口
@app.post("/register", response_model=schemas.UserResponse, tags=["认证"])
def register(user: schemas.UserCreate, db: Session = Depends(get_db)):
    db_user = crud.get_user_by_email(db, email=user.email)
    if db_user:
        raise HTTPException(status_code=400, detail="该邮箱已被注册")
    return crud.create_user(db=db, user=user)

# 登录接口
@app.post("/login", tags=["认证"])
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = crud.get_user_by_email(db, email=form_data.username)
    if not user or not verify_password(form_data.password, user.password):
        raise HTTPException(status_code=400, detail="邮箱或密码错误")

    access_token = create_access_token(data={"sub": user.email})
    return {"access_token": access_token, "token_type": "bearer"}

# 受保护的用户信息接口
@app.get("/users/me", response_model=schemas.UserResponse, tags=["用户管理"])
def read_users_me(current_user: models.User = Depends(get_current_user)):
    cache_key = f"user_info:{current_user.email}"

    # 1. 查缓存
    try:
        cached_data = redis_client.get(cache_key)
        if cached_data:
            logger.info(">>> 命中 Redis 缓存！")
            # 直接返回 JSON，FastAPI 会通过 response_model 进行校验和过滤
            return json.loads(cached_data)
    except Exception as e:
        # 不再 pass，记录日志，实现优雅降级
        logger.error(f"Redis 读取异常，已降级查库: {e}")

    # 2. 查数据库（未命中）
    logger.info(">>> 未命中缓存，从 MySQL 查询并回填 Redis")

    # 直接返回 current_user（它本身就是一个 ORM 对象，FastAPI 会自动处理）
    # 这样命中缓存和未命中缓存，最终返回给前端的结构完全一致

    # 3. 写入缓存（异步逻辑或同步均可，这里用同步）
    try:
        # 构造与 UserResponse 完全一致的数据结构
        user_data = {
            "id": current_user.id,
            "email": current_user.email,
            "name": current_user.name
        }
        redis_client.setex(name=cache_key, time=60, value=json.dumps(user_data))
    except Exception as e:
        logger.error(f"Redis 写入异常，忽略: {e}")

    return current_user

# 受保护的 AI 对话接口
@app.post("/chat", tags=["AI 对话"])
def chat_with_ai(request: schemas.ChatRequest, current_user: models.User = Depends(get_current_user)):
    # DeepSeek Key 从配置读取；阶段 1 仍为占位，未配置时直接明确报错，不拿假 Key 打外部接口
    if not is_deepseek_configured():
        raise HTTPException(status_code=503, detail="DeepSeek API Key 未配置，AI 对话接口暂不可用")
    url = f"{settings.deepseek_base_url}/chat/completions"
    headers = {"Authorization": f"Bearer {settings.deepseek_api_key}", "Content-Type": "application/json"}
    data = {"model": "deepseek-chat", "messages": [{"role": "user", "content": request.prompt}]}

    try:
        response = requests.post(url, headers=headers, json=data, timeout=30)
        response.raise_for_status()
        return {"answer": response.json()["choices"][0]["message"]["content"]}
    except Exception as exc:  # 不把底层异常细节（可能含请求信息）回传给客户端
        logger.error("DeepSeek 调用失败: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="DeepSeek 服务调用失败，请稍后重试")