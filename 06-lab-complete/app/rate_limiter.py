"""
Rate limiting (tiêu chí 7).

Yêu cầu:
  • Mỗi API key tối đa RATE_LIMIT_PER_MINUTE request trong 60 giây (sliding window)
  • Vượt giới hạn → HTTP 429, nên kèm header Retry-After
  • State lưu trong Redis để mọi worker / instance dùng chung và vẫn còn sau khi
    restart agent (script chấm sẽ restart agent để kiểm tra)
"""
import hashlib
import time
import uuid

import redis
from fastapi import HTTPException, status

from app.config import settings
from app.redis_client import r


_WINDOW_SECONDS = 60
_SLIDING_WINDOW_SCRIPT = r.register_script(
    """
    local key = KEYS[1]
    local now_ms = tonumber(ARGV[1])
    local window_ms = tonumber(ARGV[2])
    local limit = tonumber(ARGV[3])
    local member = ARGV[4]

    redis.call('ZREMRANGEBYSCORE', key, '-inf', now_ms - window_ms)
    local count = redis.call('ZCARD', key)
    if count >= limit then
        local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
        local retry_ms = window_ms
        if oldest[2] then
            retry_ms = math.max(1, window_ms - (now_ms - tonumber(oldest[2])))
        end
        redis.call('EXPIRE', key, math.ceil(window_ms / 1000) + 1)
        return {0, retry_ms}
    end

    redis.call('ZADD', key, now_ms, member)
    redis.call('EXPIRE', key, math.ceil(window_ms / 1000) + 1)
    return {1, 0}
    """
)


def check_rate_limit(key: str) -> None:
    key_hash = hashlib.sha256(key.encode("utf-8")).hexdigest()
    redis_key = f"rate_limit:{settings.environment}:{key_hash}"
    now_ms = int(time.time() * 1000)
    member = f"{now_ms}:{uuid.uuid4().hex}"

    try:
        allowed, retry_ms = _SLIDING_WINDOW_SCRIPT(
            keys=[redis_key],
            args=[now_ms, _WINDOW_SECONDS * 1000, settings.rate_limit_per_minute, member],
        )
    except redis.RedisError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Rate-limit store unavailable",
        ) from exc

    if not int(allowed):
        retry_after = max(1, (int(retry_ms) + 999) // 1000)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )
