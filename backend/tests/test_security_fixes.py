"""Regression tests for security / scheduling fixes."""

from __future__ import annotations

from datetime import datetime, timezone

from app.config import get_settings
from app.integrations.webchat.api import _visitor_secret, _visitor_secret_valid
from app.mailing.throttle import in_quiet_hours
from app.models import AccessRole, User
from app.rbac import user_is_admin


def _settings_with_timezone(monkeypatch, tz: str) -> None:
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-for-tests-1234567890")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/db")
    monkeypatch.setenv("MAILING_TIMEZONE", tz)
    get_settings.cache_clear()


def test_user_is_admin_requires_system_admin_role() -> None:
    admin_role = AccessRole(id=1, name="Админ", slug="admin", is_system=True)
    custom_role = AccessRole(id=2, name="Кастом", slug="custom", is_system=False)
    admin_user = User(id=1, email="a@x", name="A", password_hash="x", role="admin")
    admin_user.access_role = admin_role
    manager = User(id=2, email="m@x", name="M", password_hash="x", role="operator")
    manager.access_role = custom_role

    assert user_is_admin(admin_user) is True
    assert user_is_admin(manager) is False


def test_quiet_hours_use_local_timezone(monkeypatch) -> None:
    _settings_with_timezone(monkeypatch, "Europe/Moscow")
    # 21:00 UTC == 00:00 MSK → inside 22:00–07:00 quiet window.
    utc_night = datetime(2026, 1, 1, 21, 0, tzinfo=timezone.utc)
    assert in_quiet_hours(utc_night, 22, 7) is True
    # 09:00 UTC == 12:00 MSK → outside.
    utc_day = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
    assert in_quiet_hours(utc_day, 22, 7) is False
    get_settings.cache_clear()


def test_visitor_secret_rejects_foreign_visitor_id(monkeypatch) -> None:
    _settings_with_timezone(monkeypatch, "Europe/Moscow")
    secret = _visitor_secret(10, "v_abcdefgh1234")
    assert _visitor_secret_valid(10, "v_abcdefgh1234", secret) is True
    assert _visitor_secret_valid(10, "v_othervisitor1", secret) is False
    assert _visitor_secret_valid(11, "v_abcdefgh1234", secret) is False
    assert _visitor_secret_valid(10, "v_abcdefgh1234", None) is False
    get_settings.cache_clear()
