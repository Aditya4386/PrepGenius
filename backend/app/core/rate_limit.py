"""Use the same fixed-window storage for origin IP and authenticated AI quotas."""

from fastapi import HTTPException
from limits import RateLimitItemPerMinute
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import settings

limiter = Limiter(key_func=get_remote_address)


def allow_ip(ip):
    return limiter.limiter.hit(RateLimitItemPerMinute(settings.IP_PER_MINUTE), "ip", ip)


def check_ai_limit(student):
    if not limiter.limiter.hit(RateLimitItemPerMinute(settings.AI_PER_MINUTE), "ai", student):
        raise HTTPException(429, "AI request limit exceeded.", headers={"Retry-After": "60"})
