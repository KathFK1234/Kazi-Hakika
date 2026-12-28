"""Settings read from environment variables only (see .env.example)."""

from email.utils import parseaddr
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Each provider's free daily allowance, and the default share of it we use.
EMAIL_FREE_LIMITS = {"resend": 100, "brevo": 300}
EMAIL_DEFAULT_LIMITS = {"resend": 90, "brevo": 270}

WEAK_SECRETS = frozenset({"", "dev-only-not-secret", "change-me", "changeme", "secret"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Kazi Hakika"
    app_tagline: str = "verified roles, tracked your way."
    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    # Public URL used in emails (verification and reset links).
    base_url: str = "http://localhost:8000"

    # The app connects as a non-superuser role so RLS always applies.
    database_url: str = "postgresql+psycopg://kazi_app:kazi_app@localhost:5432/kazi_hakika"
    # Migrations run as the table owner (not the app role). Falls back to DATABASE_URL.
    migrations_database_url: str | None = None
    db_pool_size: int = Field(default=5, ge=1, le=20)
    db_statement_timeout_ms: int = Field(default=5000, ge=100)
    # A transaction left open while the code waits on something else (another
    # site, the email provider) holds locks and a connection; Postgres ends it
    # after this long. Nothing here needs a transaction open while it waits.
    db_idle_in_transaction_timeout_ms: int = Field(default=15000, ge=1000)
    # A database asleep on Railway (Serverless) takes a few seconds to wake:
    # a new connection keeps trying this long before the request fails.
    db_wake_seconds: float = Field(default=30, ge=0, le=120)

    # Signs nothing on its own today; kept for future token signing. Must be set in production.
    secret_key: SecretStr = SecretStr("dev-only-not-secret")

    # Email: Resend or Brevo, whichever key is set (both set stops the start).
    # With neither, emails are logged as "skipped" and never sent.
    resend_api_key: SecretStr | None = None
    brevo_api_key: SecretStr | None = None
    # Brevo sends only from a sender (or domain) verified in its dashboard.
    email_from: str = "Kazi Hakika <onboarding@resend.dev>"
    # Unset: 90% of the provider's free daily allowance (Resend 100, Brevo 300).
    email_daily_limit: int | None = Field(default=None, ge=0, le=300)
    # Held back for the daily digest: other emails stop at limit - reserve.
    email_digest_reserve: int = Field(default=30, ge=0, le=100)

    # Dira check-ins stay off until /support lists real contacts (see SPEC 3b.8).
    dira_enabled: bool = False

    # The connector (OAuth server and /mcp, SPEC Phase 3). Off: none of its
    # endpoints exist. Opening accounts to outside AI apps is the owner's call.
    connector_enabled: bool = False
    # The chat at /ask (SPEC Phase 5), answered by each visitor's own AI account.
    # Off: no page, no endpoint, and browsers may reach no other service.
    assistant_enabled: bool = False
    # A second chat, at /ask/tracker, that reads the person's own applications
    # and changes them after they approve. Counts only while the chat above is on.
    assistant_tracker_enabled: bool = False
    # Browser pages that may call /mcp, besides our own (comma-separated).
    # Claude and ChatGPT call from their servers, which send no Origin.
    mcp_allowed_origins: str = "https://claude.ai,https://chatgpt.com"

    # Phase 4, each the owner's call: all off until set.
    # Only people with an invite code can sign up.
    invite_only: bool = False
    # The terms at /terms are public (and the privacy notice is final).
    terms_published: bool = False
    # Links in the footer and on the tips page: https, or mailto for feedback.
    feedback_url: str | None = None
    tip_url_kenya: str | None = None
    tip_url_international: str | None = None
    # One number a day per kind of use, for /admin (SPEC 4.4).
    daily_counts_enabled: bool = False

    # Size caps.
    max_body_bytes: int = 64 * 1024

    # Sessions.
    session_days: int = Field(default=14, ge=1, le=90)

    # How many reverse proxies sit in front of the app and append to
    # X-Forwarded-For (Railway's edge: 1). 0 trusts no forwarded header.
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)

    @property
    def session_cookie_name(self) -> str:
        # __Host- pins the cookie to this exact host, https only, path /.
        return "__Host-kh_session" if self.is_production else "kh_session"

    @field_validator("database_url", "migrations_database_url")
    @classmethod
    def _use_psycopg_driver(cls, value: str | None) -> str | None:
        """Railway hands out postgresql:// URLs; SQLAlchemy needs the driver named."""
        if value is None:
            return None
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value.removeprefix(prefix)
        return value

    @field_validator("resend_api_key", "brevo_api_key", "email_daily_limit", mode="before")
    @classmethod
    def _blank_key_means_none(cls, value: object) -> object:
        """A Railway reference to an unset variable arrives as "": unset."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("feedback_url", "tip_url_kenya", "tip_url_international", mode="before")
    @classmethod
    def _blank_link_means_none(cls, value: object) -> object:
        return (value.strip() or None) if isinstance(value, str) else value

    @field_validator("feedback_url", "tip_url_kenya", "tip_url_international")
    @classmethod
    def _link_is_safe(cls, value: str | None, info: ValidationInfo) -> str | None:
        """They are shown to everyone: nothing but a web page, or an address
        to write to."""
        if value is None:
            return None
        parts = urlsplit(value)
        plain = value.isascii() and value.isprintable() and " " not in value
        web = parts.scheme == "https" and bool(parts.hostname)
        mail = info.field_name == "feedback_url" and value.startswith("mailto:") and "@" in value
        if not plain or not (web or mail):
            raise ValueError("Use an https:// link (or mailto: for feedback).")
        return value

    @field_validator(
        "dira_enabled",
        "connector_enabled",
        "assistant_enabled",
        "assistant_tracker_enabled",
        "invite_only",
        "terms_published",
        "daily_counts_enabled",
        mode="before",
    )
    @classmethod
    def _blank_flag_means_off(cls, value: object) -> object:
        """A variable cleared in the dashboard arrives as "": off, not a crash."""
        if isinstance(value, str) and not value.strip():
            return False
        return value

    @field_validator("base_url")
    @classmethod
    def _base_url_is_an_origin(cls, value: str) -> str:
        """Links, the Origin check and the OAuth issuer are all built from it."""
        parts = urlsplit(value)
        if not parts.netloc or parts.path not in ("", "/") or parts.query or parts.fragment:
            raise ValueError("BASE_URL is a scheme and host only, like https://example.com")
        return value

    @property
    def tracker_chat(self) -> bool:
        return self.assistant_enabled and self.assistant_tracker_enabled

    @property
    def issuer(self) -> str:
        """The OAuth issuer: compared as an exact string by clients."""
        return self.base_url.rstrip("/")

    @property
    def mcp_resource(self) -> str:
        """The audience every connector token is bound to."""
        return f"{self.issuer}/mcp"

    @property
    def mcp_origins(self) -> frozenset[str]:
        # A browser never sends the trailing slash people tend to paste.
        extra = (o.strip().rstrip("/") for o in self.mcp_allowed_origins.split(","))
        return frozenset({self.issuer, *(o for o in extra if o)})

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def email_provider(self) -> Literal["resend", "brevo"] | None:
        if self.brevo_api_key is not None:
            return "brevo"
        return "resend" if self.resend_api_key is not None else None

    @property
    def email_budget(self) -> int:
        """Emails a day: EMAIL_DAILY_LIMIT, or 90% of the provider's free tier."""
        if self.email_daily_limit is not None:
            return self.email_daily_limit
        return EMAIL_DEFAULT_LIMITS[self.email_provider or "resend"]

    @model_validator(mode="after")
    def _one_email_provider(self) -> Settings:
        if self.resend_api_key is not None and self.brevo_api_key is not None:
            raise ValueError("Set RESEND_API_KEY or BREVO_API_KEY, not both")
        cap = EMAIL_FREE_LIMITS[self.email_provider or "resend"]
        if self.email_daily_limit is not None and self.email_daily_limit > cap:
            raise ValueError(f"EMAIL_DAILY_LIMIT is at most {cap} with this email provider")
        if 0 < self.email_budget <= self.email_digest_reserve:
            # Everything but the reminders would stop at 0: nobody could
            # confirm an account or reset a password. 0 sends nothing at all.
            raise ValueError(
                "EMAIL_DIGEST_RESERVE must be below the daily email limit "
                f"({self.email_budget}), or sign-up and reset emails never go out"
            )
        if self.email_provider == "brevo":
            address = parseaddr(self.email_from)[1].lower()
            if "@" not in address:
                raise ValueError("EMAIL_FROM must hold an address, like Name <hello@example.com>")
            if address.endswith("@resend.dev"):
                # Resend's test sender can never be verified in Brevo.
                raise ValueError("With Brevo, set EMAIL_FROM to a sender verified in Brevo")
        return self

    @model_validator(mode="after")
    def _production_needs_real_secrets(self) -> Settings:
        if self.is_production:
            secret = self.secret_key.get_secret_value()
            if len(secret) < 32 or secret.lower() in WEAK_SECRETS:
                raise ValueError(
                    "SECRET_KEY must be a random string of 32+ characters in production"
                )
            if not self.base_url.startswith("https://"):
                raise ValueError("BASE_URL must be https in production")
            if "trusted_proxy_hops" not in self.model_fields_set:
                # Left at 0 behind Railway's proxy, every visitor would share
                # one rate-limit bucket and 5 logins a minute would block all.
                raise ValueError("Set TRUSTED_PROXY_HOPS in production (1 on Railway)")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
