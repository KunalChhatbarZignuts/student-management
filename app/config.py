from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables / .env file."""

    PROJECT_NAME: str = "Student Management API"

    # Database
    DATABASE_URL: str = "postgresql+psycopg://postgres:password@localhost:5432/student_mgmt"
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_TIMEOUT: int = 10
    DB_POOL_RECYCLE: int = 300
    DB_STATEMENT_TIMEOUT_MS: int = 10000

    # Redis & Caching
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_ENABLED: bool = True
    CACHE_DEFAULT_TTL_SECONDS: int = 60

    # MongoDB (Audit Logs)
    MONGODB_URL: str = "mongodb://localhost:27017"
    MONGODB_DB: str = "student_mgmt"
    MONGODB_ENABLED: bool = False
    AUDIT_LOG_RETENTION_DAYS: int = 180
    NOTIFICATION_LOG_RETENTION_DAYS: int = 90

    # Rate Limiting
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_DEFAULT: str = "300/minute"

    # Observability
    LOG_FORMAT: str = "text"  # "text" or "json"
    METRICS_ENABLED: bool = True
    LOGFIRE_ENABLED: bool = False
    LOGFIRE_TOKEN: str = ""
    LOGFIRE_SERVICE_NAME: str = "student-management-api"

    # JWT
    JWT_SECRET: str = "change-me-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_MINUTES: int = 15
    REFRESH_TOKEN_DAYS: int = 7

    # Invite / Reset
    INVITE_EXPIRE_HOURS: int = 48
    RESET_EXPIRE_MINUTES: int = 30

    # Cookie
    COOKIE_SECURE: bool = False  # set True in production (HTTPS)

    # Email / Mailtrap SMTP
    EMAIL_BACKEND: str = "console"  # "console" or "smtp"
    SMTP_HOST: str = "sandbox.smtp.mailtrap.io"
    SMTP_PORT: int = 2525
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "noreply@school.local"
    SMTP_FROM_NAME: str = "School Management System"
    SMTP_TLS: bool = True
    SMTP_SSL: bool = False

    # Frontend
    FRONTEND_URL: str = "http://localhost:3000"

    # Attendance
    ATTENDANCE_EDIT_WINDOW_HOURS: int = 24
    TEACHER_ATTENDANCE_GRACE_MINUTES: int = 30

    # Feature flags
    ENABLE_ONLINE_APPLICATIONS: bool = False

    # Payments & Razorpay
    RAZORPAY_KEY_ID: str = "rzp_test_placeholder"
    RAZORPAY_KEY_SECRET: str = "rzp_secret_placeholder"
    RAZORPAY_WEBHOOK_SECRET: str = "rzp_webhook_secret_placeholder"

    # CORS
    CORS_ORIGINS: list[str] = [
        "http://localhost:3000",
        "https://student-management-6mcq.vercel.app",
    ]

    # LiveKit Video Conferencing
    LIVEKIT_URL: str = "wss://livekit.local"
    LIVEKIT_API_KEY: str = "devkey"
    LIVEKIT_API_SECRET: str = "secretsecretsecretsecretsecretsecret32"

    # Hugging Face AI Configuration
    HUGGINGFACE_API_TOKEN: str = ""
    HUGGINGFACE_MODEL_ID: str = "Qwen/Qwen2.5-7B-Instruct"
    HUGGINGFACE_EMBEDDING_MODEL_ID: str = "sentence-transformers/all-MiniLM-L6-v2"
    HUGGINGFACE_ENDPOINT_URL: str | None = None
    AI_FALLBACK_DETERMINISTIC: bool = True

    # Unified LLM Integration (OpenAI / Gemini / Ollama)
    LLM_ENABLED: bool = False
    LLM_PROVIDER: str = "openai"  # openai | gemini | ollama
    LLM_API_KEY: str = ""
    LLM_MODEL: str = "gpt-4o-mini"
    LLM_BASE_URL: str | None = None
    LLM_TIMEOUT_SECONDS: float = 15.0

    # Seed super admin (used by seed script only)
    SEED_SUPER_ADMIN_EMAIL: str = "admin@school.local"
    SEED_SUPER_ADMIN_PASSWORD: str = "ChangeMe@1234"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
