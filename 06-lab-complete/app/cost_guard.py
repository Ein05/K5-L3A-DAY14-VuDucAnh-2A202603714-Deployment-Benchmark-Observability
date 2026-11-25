"""
Cost guard (tiêu chí 8).

Yêu cầu:
  • Cộng dồn chi phí LLM (tính theo token) vào Redis
  • Tổng chi phí vượt DAILY_BUDGET_USD (hoặc MONTHLY_BUDGET_USD) → HTTP 402
"""
from datetime import datetime, timezone

import redis
from fastapi import HTTPException, status

from app.config import settings
from app.redis_client import r

# Giá USD / 1K tokens (tham khảo gpt-4o-mini)
PRICE_INPUT_PER_1K = 0.00015
PRICE_OUTPUT_PER_1K = 0.0006


def _budget_key() -> str:
    today = datetime.now(timezone.utc).date().isoformat()
    return f"llm_cost:{settings.environment}:{today}"


def _store_unavailable(exc: redis.RedisError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Cost store unavailable",
    )


def check_budget() -> None:
    """Gọi TRƯỚC khi gọi LLM. Hết budget → raise HTTPException(status_code=402)."""
    try:
        spent = float(r.get(_budget_key()) or 0.0)
    except redis.RedisError as exc:
        raise _store_unavailable(exc) from exc
    if spent >= settings.daily_budget_usd:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Daily LLM budget exhausted",
        )


def record_cost(input_tokens: int, output_tokens: int) -> float:
    """Gọi SAU khi gọi LLM. Cộng chi phí của request vào tổng, trả về chi phí request."""
    request_cost = (
        input_tokens * PRICE_INPUT_PER_1K + output_tokens * PRICE_OUTPUT_PER_1K
    ) / 1000.0
    try:
        pipe = r.pipeline(transaction=True)
        pipe.incrbyfloat(_budget_key(), request_cost)
        pipe.expire(_budget_key(), 2 * 24 * 60 * 60)
        pipe.execute()
    except redis.RedisError as exc:
        raise _store_unavailable(exc) from exc
    return request_cost
