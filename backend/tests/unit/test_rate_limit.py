from app.core.rate_limit import SlidingWindowRateLimiter


def test_blocks_after_limit_and_releases_after_window() -> None:
    now = [0.0]
    limiter = SlidingWindowRateLimiter(5, 60, clock=lambda: now[0])
    assert all(limiter.hit("1.2.3.4") is None for _ in range(5))
    retry_after = limiter.hit("1.2.3.4")
    assert retry_after == 60
    assert limiter.hit("5.6.7.8") is None  # outro IP não é afetado

    now[0] = 59.9
    assert limiter.hit("1.2.3.4") is not None
    now[0] = 60.0
    assert limiter.hit("1.2.3.4") is None
