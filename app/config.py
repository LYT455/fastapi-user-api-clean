"""集中配置模块。

原则：
1. 代码中不保留任何凭据；
2. 凭据来源优先级：环境变量 > .env > Windows DPAPI 载体；
   —— Docker/服务器用运行时注入（环境变量），本地开发用 DPAPI 密文，.env 只放非敏感项；
3. .env 允许缺失，但敏感项必须能从某一来源取到，否则启动直接报错；
4. 数据库连接串用 URL.create() 构造，避免口令特殊字符被字符串拼接破坏。
"""

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field
from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict
from sqlalchemy.engine import URL

from app.secrets_loader import load_dpapi_secrets

BASE_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = BASE_DIR / ".env"

SENSITIVE_FIELDS = ("secret_key", "db_password", "deepseek_api_key")


def _default_db_host() -> str:
    """容器内默认走 host.docker.internal，本地默认 127.0.0.1；可用 DB_HOST 覆盖。"""
    return "host.docker.internal" if os.path.exists("/.dockerenv") else "127.0.0.1"


class DpapiSecretsSource(PydanticBaseSettingsSource):
    """从 DPAPI 载体读取敏感项；优先级低于环境变量与 .env。"""

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        # 该来源整体由 __call__ 提供，逐字段接口不使用
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        return load_dpapi_secrets()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- 数据库 ---
    db_host: str = Field(default_factory=_default_db_host)
    db_port: int = 3306
    db_user: str = "app_user"  # 非敏感项，可被环境变量 / .env 覆盖
    db_password: str
    db_name: str = "fastapi_demo"

    # --- JWT ---
    secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    # --- 外部 AI 服务（阶段 1 仍为占位，不创建真实 Key）---
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"

    # --- Redis 缓存 ---
    redis_host: str = "127.0.0.1"
    redis_port: int = 6379
    redis_db: int = 0
    redis_socket_timeout: int = 2
    redis_connect_timeout: int = 2

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # 先出现的优先级更高：显式传参 > 环境变量 > .env > DPAPI 载体
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            DpapiSecretsSource(settings_cls),
            file_secret_settings,
        )

    def database_url(self) -> URL:
        """用 URL.create 构造连接串，口令原样传入，不做字符串拼接。"""
        return URL.create(
            drivername="mysql+pymysql",
            username=self.db_user,
            password=self.db_password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
            query={"charset": "utf8mb4"},
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()


def is_deepseek_configured() -> bool:
    """占位 Key 视为未配置，避免用假 Key 打外部接口。"""
    key = (settings.deepseek_api_key or "").strip()
    if not key:
        return False
    lowered = key.lower()
    if "你真实的" in key or "your-key" in lowered or "your_key" in lowered:
        return False
    return True
