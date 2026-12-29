"""
Settings for each environment the API runs in.

APP_ENV picks the environment: development (the default), test, staging or
production. Each checkout keeps its settings, APP_ENV included, in a .env file
next to this one (see .env.example); a value already in the process
environment wins over the file. Staging and production refuse to start while
a setting they need is missing (check_settings), and say which.
"""
import os
from urllib.parse import urlsplit

import dotenv
from sqlalchemy.engine import URL

basedir = os.path.abspath(os.path.dirname(__file__))
dotenv.load_dotenv(os.path.join(basedir, ".env"))

ENVIRONMENTS = ("development", "test", "staging", "production")
# Other names people use for the same environments.
_ENVIRONMENT_ALIASES = {"default": "development", "dev": "development", "testing": "test", "prod": "production"}


def environment_name(name: str | None = None) -> str:
    """
    The environment to run in: the name given, else APP_ENV, else FLASK_ENV
    (which older service files set), else development.
    """
    raw = name or os.environ.get("APP_ENV") or os.environ.get("FLASK_ENV") or "development"
    resolved = _ENVIRONMENT_ALIASES.get(raw.strip().lower(), raw.strip().lower())
    if resolved not in ENVIRONMENTS:
        raise RuntimeError(f"APP_ENV is {raw!r}; it must be one of: {', '.join(ENVIRONMENTS)}.")
    return resolved


def database_uri(local_defaults: bool = False) -> str | None:
    """
    DATABASE_URL, or one built from DB_HOST, DB_PORT, DB_USER, DB_PASSWORD and
    DB_NAME. With local_defaults, missing parts fall back to a local
    development database; otherwise a missing part means no address.
    """
    url = os.environ.get("DATABASE_URL") or os.environ.get("DEV_DATABASE_URL")
    if url:
        return url
    defaults = {"DB_HOST": "localhost", "DB_PORT": "3306", "DB_USER": "studentx_dev_user",
                "DB_PASSWORD": "studentx_dev_password", "DB_NAME": "studentx_dev"} if local_defaults else {}
    parts = {name: os.environ.get(name) or defaults.get(name) for name in
             ("DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME")}
    if not parts["DB_PORT"]:
        parts["DB_PORT"] = "3306"
    if not all(parts.values()):
        return None
    return URL.create("mysql+pymysql", username=parts["DB_USER"], password=parts["DB_PASSWORD"],
                      host=parts["DB_HOST"], port=int(parts["DB_PORT"]), database=parts["DB_NAME"],
                      ).render_as_string(hide_password=False)


class Config:
    """
    Configuration class for the StudentX application.
    """
    # Application configuration
    APP_NAME = "StudentX"
    # Set by each environment below; see environment_name().
    ENVIRONMENT = None
    DEBUG = False
    # Settings an environment refuses to start without (see check_settings).
    REQUIRED_SETTINGS = ()
    # Signing secrets. Read from the environment only; the app refuses to
    # start without them (see app.security.check_signing_secrets).
    SECRET_KEY = os.environ.get("SECRET_KEY")
    JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY")
    SECURITY_PASSWORD_SALT = os.environ.get("SECURITY_PASSWORD_SALT")

    # Reverse proxies in front of the app. The client address is taken from
    # X-Forwarded-For only when this is set, so leave it at 0 unless a proxy
    # you control sits in front of the app.
    TRUSTED_PROXIES = int(os.environ.get("TRUSTED_PROXIES", "0"))

    FRONTEND_URL = os.environ.get("FRONTEND_URL", "https://studentx.co.ke")
    BACKEND_URL = os.environ.get("BACKEND_URL", "https://api.studentx.co.ke")

    JWT_TOKEN_LOCATION = ['cookies']
    JWT_COOKIE_SECURE = True  # Only if using HTTPS
    JWT_ACCESS_COOKIE_NAME = 'access_token'
    JWT_COOKIE_SAMESITE = 'None'
    JWT_COOKIE_CSRF_PROTECT = False
    JWT_ACCESS_CSRF_HEADER_NAME = 'X-CSRF-Token'
    JWT_ACCESS_CSRF_FIELD_NAME = 'csrf_token'
    JWT_REFRESH_CSRF_HEADER_NAME = 'X-CSRF-Token'
    JWT_REFRESH_CSRF_FIELD_NAME = 'csrf_token'

    # Mail connection configuration options - Mailtrap SDK
    MAILTRAP_API_TOKEN = os.environ.get("MAILTRAP_API_TOKEN")
    # Set on staging: every email goes to this Mailtrap test inbox instead of
    # the person it is addressed to.
    MAILTRAP_SANDBOX_INBOX_ID = os.environ.get("MAILTRAP_SANDBOX_INBOX_ID")

    # The app name ReliefWeb approved for its jobs API. Without it, ReliefWeb
    # sources can't be read (see app/jobs/collect/readers.py).
    RELIEFWEB_APPNAME = os.environ.get("RELIEFWEB_APPNAME")

    # Show each signed-in student the jobs that best fit their profile first
    # (app/jobs/matching.py). Off until the privacy notice covers it; the Jobs
    # tab works either way, newest first.
    JOBS_MATCHING = os.environ.get("JOBS_MATCHING", "").strip().lower() in ("1", "true", "yes", "on")

    # The AI services that check collected adverts and draft their summaries
    # (app/jobs/collect/check.py). JOBS_AI_MODELS lists models in order of
    # preference; those whose service has no key are skipped, and the next is
    # used when one is unavailable or over its limit. With no key at all,
    # adverts that pass the keyword check go straight to review, as before.
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
    OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
    JOBS_AI_MODELS = os.environ.get("JOBS_AI_MODELS", "claude-haiku-5-5,gpt-6-luna")
    JOBS_AI_EFFORT = os.environ.get("JOBS_AI_EFFORT", "low")
    # US dollars per calendar month (UTC), for each service.
    ANTHROPIC_MONTHLY_LIMIT_USD = float(os.environ.get("ANTHROPIC_MONTHLY_LIMIT_USD", "5"))
    OPENAI_MONTHLY_LIMIT_USD = float(os.environ.get("OPENAI_MONTHLY_LIMIT_USD", "5"))

    # Mail Sender Settings
    MAIL_DEFAULT_SENDER_EMAIL = os.environ.get("MAIL_DEFAULT_SENDER_EMAIL", "info@studentx.co.ke")
    MAIL_DEFAULT_SENDER_NAME = os.environ.get("MAIL_DEFAULT_SENDER_NAME", "StudentX")

    # Administrator Mail Settings
    ADMINISTRATOR_SENDER = "Administrator <admin@studentx.co.ke>"
    ADMINISTRATOR_MAIL = os.environ.get(
        "ADMINISTRATOR_MAIL", "info@studentx.co.ke"
    )

    # The database: DATABASE_URL, or DB_HOST, DB_PORT, DB_USER, DB_PASSWORD
    # and DB_NAME (see database_uri). Read when the app starts.
    SQLALCHEMY_DATABASE_URI = None

    # Media uploads (cloudinary.com)
    CLOUDINARY_CLOUD_NAME = os.environ.get("CLOUDINARY_CLOUD_NAME")
    CLOUDINARY_API_KEY = os.environ.get("CLOUDINARY_API_KEY")
    CLOUDINARY_API_SECRET = os.environ.get("CLOUDINARY_API_SECRET")

    # Logs go to standard error, which systemd keeps in the journal. LOG_FILE
    # also writes them to that file (rotate it with logrotate). See app/logs.py.
    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
    LOG_FILE = os.environ.get("LOG_FILE")

    # SQLAlchemy engine options
    SQLALCHEMY_ENGINE_OPTIONS = {
        # Optimal for most web apps (reduced from 10)
        'pool_size': 8,
        'pool_recycle': 300,         # 5 minutes (matches wait_timeout)
        'pool_pre_ping': True,       # Essential for stability
        'max_overflow': 8,           # Matches pool_size (reduced from 20)
        'pool_timeout': 10,          # Wait max 10 sec for connection
        'pool_use_lifo': True,       # Better performance for web apps
        'isolation_level': 'READ COMMITTED'  # Better performance than REPEATABLE READ
    }
    # The SQLAlchemy connection string.
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Flask-WTF flag for CSRF
    # CSRF_ENABLED = True

    # Coupon upload configuration
    COUPON_UPLOAD_MAX_SIZE = 5 * 1024 * 1024  # 5MB
    COUPON_UPLOAD_DIR = os.environ.get(
        "COUPON_UPLOAD_DIR",
        os.path.join(basedir, "uploads", "coupon_uploads")
    )

    # Celery configuration
    CELERY_BROKER_URL = os.environ.get(
        "CELERY_BROKER_URL", "redis://localhost:6379/0"
    )
    CELERY_RESULT_BACKEND = os.environ.get(
        "CELERY_RESULT_BACKEND", "redis://localhost:6379/0"
    )

    # Email providers to try, in order (see app/email.py). Brevo uses
    # BREVO_API_KEY below, so it also sends when Mailtrap can't.
    EMAIL_PROVIDERS = os.environ.get("EMAIL_PROVIDERS", "mailtrap,brevo")

    # Brevo marketing list (see app/brevo.py); unset means no syncing
    BREVO_API_KEY = os.environ.get("BREVO_API_KEY")
    BREVO_LIST_ID = os.environ.get("BREVO_LIST_ID")
    BREVO_API_URL = os.environ.get("BREVO_API_URL", "https://api.brevo.com/v3")
    BREVO_WEBHOOK_TOKEN = os.environ.get("BREVO_WEBHOOK_TOKEN")


class DevelopmentConfig(Config):
    """A developer's machine: debug on, and a local database if none is set."""
    ENVIRONMENT = "development"
    DEBUG = True
    SQLALCHEMY_ECHO = False  # True logs every SQL statement

    @staticmethod
    def init_app(app):
        app.config["SQLALCHEMY_DATABASE_URI"] = database_uri(local_defaults=True)


class ProductionConfig(Config):
    """The live service at api.studentx.co.ke."""
    ENVIRONMENT = "production"
    DEBUG = False
    # Production runs behind one nginx proxy.
    TRUSTED_PROXIES = int(os.environ.get("TRUSTED_PROXIES", "1"))
    SQLALCHEMY_ECHO = False
    # Settings it refuses to start without (besides the database and the
    # signing secrets, which are checked on their own).
    REQUIRED_SETTINGS = ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET")

    @staticmethod
    def init_app(app):
        app.config["SQLALCHEMY_DATABASE_URI"] = database_uri()


class StagingConfig(ProductionConfig):
    """
    The staging service at staging.api.studentx.co.ke: production's settings,
    with every email going to the Mailtrap test inbox and its own addresses,
    so nothing it does reaches real people or links to the live sites.
    """
    ENVIRONMENT = "staging"
    REQUIRED_SETTINGS = ProductionConfig.REQUIRED_SETTINGS + (
        "MAILTRAP_SANDBOX_INBOX_ID", "FRONTEND_URL", "FRONTEND_BASE_URL", "BACKEND_URL")


class TestingConfig(Config):
    """The test suite: a throwaway database, and no outside services."""
    ENVIRONMENT = "test"
    # Tests never reach Brevo unless a test points it at a stand-in
    BREVO_API_KEY = None
    BREVO_LIST_ID = None
    BREVO_WEBHOOK_TOKEN = None
    # ...nor the AI services unless a test sets a key and a stand-in client.
    ANTHROPIC_API_KEY = None
    OPENAI_API_KEY = None
    TESTING = True
    # Fixed values so tests never depend on the developer's environment.
    SECRET_KEY = "test-secret-key-not-used-outside-the-test-suite"
    JWT_SECRET_KEY = "test-jwt-secret-key-not-used-outside-the-test-suite"
    SECURITY_PASSWORD_SALT = "test-password-salt-not-used-outside-the-test-suite"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        'pool_pre_ping': True
    }
    WTF_CSRF_ENABLED = False  # Disable CSRF protection for testing
    RATELIMIT_ENABLED = False
    # Placeholders, so nothing reaches a real Cloudinary account.
    CLOUDINARY_CLOUD_NAME = "test-cloud"
    CLOUDINARY_API_KEY = "test-key"
    CLOUDINARY_API_SECRET = "test-secret"
    LOG_FILE = None

    @staticmethod
    def init_app(app):
        app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
            "TEST_DATABASE_URL", f"sqlite:///{os.path.join(basedir, 'tests', '.pytest', 'studentx_test.sqlite')}")


config = {
    "development": DevelopmentConfig,
    "test": TestingConfig,
    "staging": StagingConfig,
    "production": ProductionConfig,
}


def check_settings(app) -> list[str]:
    """
    Refuse to start staging or production while a setting it needs is missing,
    naming each one (never its value). Returns warnings about settings that
    are present but look wrong for the environment, for the caller to log.
    """
    environment = app.config["ENVIRONMENT"]
    if environment not in ("staging", "production"):
        return []
    missing = [name for name in app.config.get("REQUIRED_SETTINGS", ()) if not os.environ.get(name)]
    if not app.config.get("SQLALCHEMY_DATABASE_URI"):
        missing.append("DATABASE_URL (or DB_HOST, DB_USER, DB_PASSWORD and DB_NAME)")
    if missing:
        raise RuntimeError(f"{environment.capitalize()} can't start without these settings: {', '.join(missing)}. "
                           f"Set them in {os.path.join(basedir, '.env')}.")

    warnings = []
    if environment == "staging" and app.config.get("BREVO_API_KEY"):
        warnings.append("BREVO_API_KEY is set on staging, so it can reach the real members list. Remove it.")
    if environment == "staging":
        for name in ("FRONTEND_URL", "FRONTEND_BASE_URL", "BACKEND_URL"):
            host = urlsplit(app.config.get(name) or os.environ.get(name) or "").hostname or ""
            if host in ("studentx.co.ke", "api.studentx.co.ke"):
                warnings.append(f"{name} points at the live site ({host}) on staging.")
    if environment == "production" and app.config.get("MAILTRAP_SANDBOX_INBOX_ID"):
        warnings.append("MAILTRAP_SANDBOX_INBOX_ID is set on production, so every email goes to a test inbox.")
    return warnings
