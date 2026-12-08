from functools import lru_cache
from pathlib import Path
import logging

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
logger = logging.getLogger(__name__)

_WEAK_SECRET_KEYS = frozenset(
    {
        "change-me",
        "changeme",
        "secret",
        "secret_key",
        "password",
        "django-insecure",
        "dev",
        "development",
        "test",
    }
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "SkySender"
    debug: bool = True
    secret_key: str
    database_url: str
    access_token_expire_minutes: int = 60 * 24  # 24h; refresh extends the session

    cors_origins: str = "http://localhost:5173"

    seed_admin_email: str = "admin@order-elite.local"
    seed_admin_password: str = "demo"
    seed_admin_name: str = "Admin"
    seed_max_bot_token: str = ""
    max_api_base: str = "https://platform-api2.max.ru"
    # Max API (platform-api2) подписан УЦ Минцифры — нужен CA в bundle (см. max_ssl / certs/)
    # Secure by default; set false explicitly for local debugging only.
    max_api_verify_ssl: bool = True
    # Optional override path to CA PEM; empty = auto (certs/ + certifi or system store)
    max_api_ca_bundle: str = ""
    max_personal_data_dir: str = str(BACKEND_DIR / "data" / "max_personal")
    telegram_api_id: int = 0
    telegram_api_hash: str = ""
    telegram_user_data_dir: str = str(BACKEND_DIR / "data" / "telegram_user")
    # Optional proxy for Bot API + MTProto, e.g. socks5://user:pass@host:1080
    # On RU hosts use EU SOCKS or local Cloudflare WARP proxy (see scripts/setup-*.sh)
    telegram_proxy: str = ""
    attachments_dir: str = str(BACKEND_DIR / "data" / "attachments")
    attachment_max_bytes: int = 50 * 1024 * 1024
    # Optional. Enables multi-worker WS fan-out + leader election for pollers/mailing/outbox.
    # Example: redis://127.0.0.1:6379/0
    redis_url: str = ""
    # Web Push (VAPID). Empty = auto-generate keys under data/vapid.json
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_mailto: str = "mailto:admin@skysender.local"
    # Yandex Fleet (Taxi Park) → CRM contacts pull sync
    fleet_client_id: str = ""
    fleet_api_key: str = ""
    fleet_park_id: str = ""
    fleet_sync_interval_sec: int = 3600
    # IANA timezone used for mailing quiet hours (operators set local hours).
    mailing_timezone: str = "Europe/Moscow"
    # Avito Business API
    avito_api_base: str = "https://api.avito.ru"
    avito_poll_interval_sec: int = 60
    # Public base URL used to build Avito webhook URLs (must be HTTPS).
    public_base_url: str = "https://skyscale.ru"
    # Comma-separated Fleet work_status filter (empty = all, including fired)
    fleet_work_statuses: str = "working,not_working"
    # Legacy unused: GigaChat/AI runtime settings live in ai_global_settings (UI module).

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def redis_enabled(self) -> bool:
        return bool((self.redis_url or "").strip())

    @property
    def secret_key_is_weak(self) -> bool:
        key = (self.secret_key or "").strip()
        if len(key) < 24:
            return True
        return key.lower() in _WEAK_SECRET_KEYS


def validate_runtime_settings(settings: Settings | None = None) -> None:
    """Fail fast in production; warn loudly in debug/local."""
    cfg = settings or get_settings()
    if cfg.debug:
        if cfg.secret_key_is_weak:
            logger.warning(
                "DEBUG=true with a weak SECRET_KEY — OK for local only, never deploy like this"
            )
        if not cfg.max_api_verify_ssl:
            logger.warning("MAX_API_VERIFY_SSL=false (local/dev). Set true in production.")
        return

    problems: list[str] = []
    if cfg.secret_key_is_weak:
        problems.append(
            "SECRET_KEY is weak or too short (min 24 chars, not a known placeholder)"
        )
    if cfg.seed_admin_password.strip().lower() in {"demo", "admin", "password", "123456"}:
        problems.append("SEED_ADMIN_PASSWORD looks like a default demo password")
    if problems:
        raise RuntimeError(
            "Refusing to start with DEBUG=false: " + "; ".join(problems)
        )
    if not cfg.max_api_verify_ssl:
        logger.warning(
            "MAX_API_VERIFY_SSL=false while DEBUG=false — TLS to MAX API is not verified"
        )
    if cfg.access_token_expire_minutes > 60 * 24:
        logger.warning(
            "ACCESS_TOKEN_EXPIRE_MINUTES=%s is longer than 24h; prefer ≤1440 with /auth/refresh",
            cfg.access_token_expire_minutes,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
