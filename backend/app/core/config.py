from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    PROJECT_NAME: str = "SIGNAL"
    CORS_ORIGINS: str = "http://127.0.0.1:5500,http://localhost:5500"
    DATABASE_URL: str = "postgresql+asyncpg://signal_user:signal_password@localhost:5432/signal_db"
    SIGNAL_GITHUB_PAT: str | None = None

    # Optional free-tier AI providers. No network calls are made when keys are absent.
    GEMINI_API_KEY: str | None = None
    GROQ_API_KEY: str | None = None
    GEMINI_ENTITY_MODEL: str = "gemini-3.8-flash"
    GROQ_ENTITY_MODEL: str = "openai/gpt-oss-120b"
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"
    SIGNAL_ADMIN_TOKEN: str | None = None
    JWT_SECRET_KEY: str | None = None
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    RECOMMENDATION_STALE_AFTER_DAYS: int = 7
    API_RATE_LIMIT_PER_MINUTE: int = 120
    AUTH_RATE_LIMIT_PER_MINUTE: int = 10
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM_EMAIL: str | None = None
    SMTP_STARTTLS: bool = True
    SMTP_USE_SSL: bool = False
    AUTH_OTP_TTL_MINUTES: int = 10
    AUTH_OTP_RESEND_SECONDS: int = 60
    AUTH_OTP_MAX_ATTEMPTS: int = 5

    GEMINI_EMBEDDING_DIMENSIONS: int = 768

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
