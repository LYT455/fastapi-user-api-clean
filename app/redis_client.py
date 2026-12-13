import logging

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from app.config import settings

logger = logging.getLogger(__name__)

# 超时之外必须关掉默认重试，否则 redis-py 8.x 会重试 3 次 + 指数退避，
# 2 秒的超时会被放大成 25 秒以上，接口照样卡死
redis_client = redis.Redis(
    host=settings.redis_host,
    port=settings.redis_port,
    db=settings.redis_db,
    decode_responses=True,
    socket_timeout=settings.redis_socket_timeout,
    socket_connect_timeout=settings.redis_connect_timeout,
    retry=Retry(NoBackoff(), 0),
    health_check_interval=30,
)


def get_redis():
    return redis_client
