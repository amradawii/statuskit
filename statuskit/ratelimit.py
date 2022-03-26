import time
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse


def get_client_ip(request) -> str:
    if getattr(settings, "TRUST_X_FORWARDED_FOR", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            first = forwarded.split(",")[0].strip()
            if first:
                return first
    return request.META.get("REMOTE_ADDR", "unknown")


def is_rate_limited(scope: str, identifier: str, *, limit: int, window_seconds: int):
    now = int(time.time())
    bucket = now // window_seconds
    retry_after = max(1, (bucket + 1) * window_seconds - now)
    cache_key = f"rl:{scope}:{identifier}:{bucket}"
    cache.add(cache_key, 0, timeout=window_seconds + 5)
    try:
        count = cache.incr(cache_key)
    except ValueError:
        cache.set(cache_key, 1, timeout=window_seconds + 5)
        count = 1
    return count > limit, retry_after


def rate_limit(scope: str, *, limit: int, window_seconds: int, methods=("POST",)):
    """Small cache/Redis-backed fixed-window rate limit decorator."""

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if request.method in methods:
                client_ip = get_client_ip(request)
                limited, retry_after = is_rate_limited(
                    scope,
                    client_ip,
                    limit=limit,
                    window_seconds=window_seconds,
                )
                if limited:
                    response = HttpResponse(
                        "Too many requests. Please wait a moment and try again.",
                        status=429,
                        content_type="text/plain; charset=utf-8",
                    )
                    response["Retry-After"] = str(retry_after)
                    return response
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator
