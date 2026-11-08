from datetime import UTC, datetime, time, timedelta

import pytest

from app.workers.sender import mask_phone, retry_delay
from app.workers.window import is_open
from tests.helpers import build_settings

SETTINGS = build_settings(
    send_window_start="09:00",
    send_window_end="20:00",
    send_window_days="mon,tue,wed,thu,fri,sat",
    app_timezone="America/Sao_Paulo",
    retry_base_seconds=30,
)


# 28/10/2026 é quarta-feira; São Paulo = UTC−3.
@pytest.mark.parametrize(
    ("utc", "expected"),
    [
        (datetime(2026, 10, 28, 12, 0, tzinfo=UTC), True),  # 09:00 local: início inclusivo
        (datetime(2026, 10, 28, 11, 59, tzinfo=UTC), False),  # 08:59
        (datetime(2026, 10, 28, 22, 59, tzinfo=UTC), True),  # 19:59
        (datetime(2026, 10, 28, 23, 0, tzinfo=UTC), False),  # 20:00: fim exclusivo
        (datetime(2026, 11, 1, 15, 0, tzinfo=UTC), False),  # domingo 12:00
        (datetime(2026, 11, 1, 2, 0, tzinfo=UTC), False),  # sábado 31/10 23:00 local: dia ok, horário fora
    ],
)
def test_window_uses_local_time_and_days(utc: datetime, expected: bool) -> None:
    assert is_open(utc, SETTINGS) is expected


def test_campaign_window_overrides_env() -> None:
    quarta_15h = datetime(2026, 10, 28, 18, 0, tzinfo=UTC)
    assert is_open(quarta_15h, SETTINGS)
    assert not is_open(quarta_15h, SETTINGS, time(8, 0), time(10, 0))
    assert is_open(quarta_15h, SETTINGS, time(14, 0), time(16, 0))


@pytest.mark.parametrize(
    ("utc", "expected"),
    [
        (datetime(2026, 10, 28, 12, 59, 59, tzinfo=UTC), False),  # 09:59:59
        (datetime(2026, 10, 28, 13, 0, tzinfo=UTC), True),  # 10:00:00: início inclusivo
        (datetime(2026, 10, 28, 20, 59, 59, tzinfo=UTC), True),  # 17:59:59
        (datetime(2026, 10, 28, 21, 0, tzinfo=UTC), False),  # 18:00:00: fim exclusivo
    ],
)
def test_campaign_window_edges_to_the_second(utc: datetime, expected: bool) -> None:
    assert is_open(utc, SETTINGS, time(10, 0), time(18, 0)) is expected


def test_mask_phone() -> None:
    assert mask_phone("5521987654101") == "5521*****4101"
    assert mask_phone("16502530000") == "1650***0000"
    assert mask_phone("1234") == "****"
    assert mask_phone(None) == ""


def test_retry_delay_is_exponential_with_factor() -> None:
    assert retry_delay(SETTINGS, 1, 130429, 0) == timedelta(seconds=30)
    assert retry_delay(SETTINGS, 2, 130429, 0) == timedelta(seconds=60)
    assert retry_delay(SETTINGS, 3, None, 5) == timedelta(seconds=125)
    assert retry_delay(SETTINGS, 1, 131056, 0) == timedelta(seconds=120)  # intervalo maior
