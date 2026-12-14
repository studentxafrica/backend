import os
import dotenv

basedir = os.path.abspath(os.path.dirname(__file__))
dotenv.load_dotenv(os.path.join(basedir, ".env"))

env_file = {
    'default': os.path.join(basedir, '.env'),
    'development': os.path.join(basedir, '.env.dev'),
    'production': os.path.join(basedir, '.env'),
    'testing': os.path.join(basedir, '.env.test')
}


def save_config_from_input(display_text, config_name):
    """
    Save a configuration setting to the .env file.
    """
    value = input(display_text).rstrip()
    os.environ[config_name] = value
    return value


class Config:
    """
    Configuration class for the StudentX application.
    """
    # Application configuration
    APP_NAME = "StudentX"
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

    # Database configuration
    DB_HOST = os.environ.get('DB_HOST') or save_config_from_input(
        f"Enter your database host (default: localhost): ", 'DB_HOST') or "localhost"
    # Default values for database credentials
    DB_USER = os.environ.get('DB_USER') or save_config_from_input(
        f"Enter your database user (default: {APP_NAME.lower()}_dev_user): ", 'DB_USER') or f"{APP_NAME.lower()}_dev_user"
    # Default values for database password
    DB_PASSWORD = os.environ.get('DB_PASSWORD') or save_config_from_input(
        f"Enter your database password (default: {APP_NAME.lower()}_dev_password): ", 'DB_PASSWORD') or f"{APP_NAME.lower()}_dev_password"
    DB_NAME = os.environ.get('DB_NAME') or save_config_from_input(
        f"Enter your database name (default: {APP_NAME.lower()}_dev): ", 'DB_NAME') or f"{APP_NAME.lower()}_dev"
    # Default port for MySQL
    DB_PORT = os.environ.get('DB_PORT') or save_config_from_input(
        f"Enter your database port (default: 3306): ", 'DB_PORT') or "3306"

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
    """
    Development configuration class.
    Inherits from Config and can override specific settings for development.
    """
    DEBUG = True
    SQLALCHEMY_DATABASE_URI = os.environ.get('DEV_DATABASE_URL') or \
        f"mysql+pymysql://{Config.DB_USER}:{Config.DB_PASSWORD}@{Config.DB_HOST}:{Config.DB_PORT}/{Config.DB_NAME}"
    SQLALCHEMY_ECHO = False  # Enable SQL query logging for debugging
    LOG_FILE = 'app_dev.log'
    LOG_FILE_MODE = 'w'

    @staticmethod
    def init_app(app):
        print("Initializing DevelopmentConfig...")
        if os.path.exists(env_file['development']):
            app.logger.info(
                f"Loading environment variables from {os.path.basename(env_file['development'])}.")
            dotenv.load_dotenv(env_file['development'])
        elif os.path.exists(env_file['default']):
            app.logger.warning(
                f"Development env file not found: {os.path.basename(env_file['development'])}. Defaulting to {os.path.basename(env_file['default'])}.")
            dotenv.load_dotenv(env_file['default'])
        else:
            app.logger.warning("No env file found. Using default settings.")
            dotenv.load_dotenv(env_file['default'])


class ProductionConfig(Config):
    """
    Production configuration class.
    Inherits from Config and can override specific settings for production.
    """
    DEBUG = False
    # Also used by staging; staging is told apart by MAILTRAP_SANDBOX_INBOX_ID.
    IS_PRODUCTION_CONFIG = True
    # Production runs behind one nginx proxy.
    TRUSTED_PROXIES = int(os.environ.get("TRUSTED_PROXIES", "1"))
    SQLALCHEMY_DATABASE_URI = os.environ.get('DEV_DATABASE_URL') or \
        f"mysql+pymysql://{Config.DB_USER}:{Config.DB_PASSWORD}@{Config.DB_HOST}:{Config.DB_PORT}/{Config.DB_NAME}"
    SQLALCHEMY_ECHO = False  # Disable SQL query logging in production
    LOG_FILE = 'app_prod.log'
    LOG_FILE_MODE = 'a'  # Append to log file in production

    @staticmethod
    def init_app(app):
        print("Initializing ProductionConfig...")
        if os.path.exists(env_file['production']):
            app.logger.info(
                f"Loading environment variables from {os.path.basename(env_file['production'])}.")
            dotenv.load_dotenv(env_file['production'])
        elif os.path.exists(env_file['default']):
            app.logger.warning(
                f"Production env file not found: {os.path.basename(env_file['production'])}. Defaulting to {os.path.basename(env_file['default'])}.")
            dotenv.load_dotenv(env_file['default'])
        else:
            app.logger.warning("No env file found. Using default settings.")
            dotenv.load_dotenv(env_file['default'])


class TestingConfig(Config):
    """
    Testing configuration class.
    Inherits from Config and can override specific settings for testing.
    """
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
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "TEST_DATABASE_URL",
        f"sqlite:///{os.path.join(basedir, 'tests', '.pytest', 'studentx_test.sqlite')}"
    )
    SQLALCHEMY_ENGINE_OPTIONS = {
        'pool_pre_ping': True
    }
    WTF_CSRF_ENABLED = False  # Disable CSRF protection for testing
    LOG_FILE = 'app_test.log'
    LOG_FILE_MODE = 'w'  # Write to log file in testing mode
    RATELIMIT_ENABLED = False

    def __init__(self):
        super().__init__()

    @staticmethod
    def init_app(app):
        """
        Initialize the application with testing-specific settings.
        """
        test_db_url = os.environ.get("TEST_DATABASE_URL")
        if test_db_url:
            app.config['SQLALCHEMY_DATABASE_URI'] = test_db_url

        print("Initializing TestingConfig...")
        if os.path.exists(env_file['testing']):
            app.logger.info(
                f"Loading environment variables from {os.path.basename(env_file['testing'])}.")
            dotenv.load_dotenv(env_file['testing'])
        elif os.path.exists(env_file['default']):
            app.logger.warning(
                f"Testing env file not found: {os.path.basename(env_file['testing'])}. Defaulting to {os.path.basename(env_file['default'])}.")
            dotenv.load_dotenv(env_file['default'])
        else:
            app.logger.warning("No env file found. Using default settings.")
            dotenv.load_dotenv(env_file['default'])


config = {
    'default': DevelopmentConfig,
    'development': DevelopmentConfig,
    'production': ProductionConfig,
    'testing': TestingConfig
}
