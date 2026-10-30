"""Janela de envio: calculada no fuso APP_TIMEZONE (regra 7), dias SEND_WINDOW_DAYS."""

from datetime import datetime, time

from app.core.config import WEEKDAYS, Settings


def window_bounds(settings: Settings, start: time | None, end: time | None) -> tuple[time, time]:
    """Janela da campanha quando definida; senão a do .env."""
    if start is not None and end is not None:
        return start, end
    return settings.send_window_start, settings.send_window_end


def is_open(now: datetime, settings: Settings, start: time | None = None, end: time | None = None) -> bool:
    """`now` com fuso (UTC no banco). Início inclusivo, fim exclusivo."""
    local = now.astimezone(settings.tz)
    if WEEKDAYS[local.weekday()] not in settings.send_window_days:
        return False
    opens, closes = window_bounds(settings, start, end)
    return opens <= local.time().replace(tzinfo=None) < closes
