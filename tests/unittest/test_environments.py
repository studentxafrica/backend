"""Which environment the app runs in, and what each refuses to start without."""
import logging

import pytest

import config
from config import check_settings, database_uri, environment_name

LONG = "x" * 48


@pytest.fixture
def clean_environment(monkeypatch):
    for name in ("APP_ENV", "FLASK_ENV", "DATABASE_URL", "DEV_DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


@pytest.mark.parametrize("given, expected", [
    ("production", "production"), ("staging", "staging"), ("development", "development"), ("test", "test"),
    ("testing", "test"), ("default", "development"), ("prod", "production"), (" Staging ", "staging"),
])
def test_an_environment_can_be_named_directly(clean_environment, given, expected):
    assert environment_name(given) == expected


def test_app_env_picks_the_environment_and_wins_over_flask_env(clean_environment):
    clean_environment.setenv("FLASK_ENV", "production")
    assert environment_name() == "production"  # older service files
    clean_environment.setenv("APP_ENV", "staging")
    assert environment_name() == "staging"


def test_with_nothing_set_it_is_development(clean_environment):
    assert environment_name() == "development"


def test_an_unknown_environment_is_refused(clean_environment):
    clean_environment.setenv("APP_ENV", "prodution")
    with pytest.raises(RuntimeError, match="'prodution'.*development, test, staging, production"):
        environment_name()


def test_database_passwords_are_escaped_in_the_address(clean_environment):
    for name, value in {"DB_HOST": "db.internal", "DB_PORT": "3307", "DB_USER": "app",
                        "DB_PASSWORD": "p@ss/w:rd%", "DB_NAME": "studentx"}.items():
        clean_environment.setenv(name, value)
    assert database_uri() == "mysql+pymysql://app:p%40ss%2Fw%3Ard%25@db.internal:3307/studentx"


def test_database_url_wins_and_only_development_falls_back_to_a_local_database(clean_environment):
    clean_environment.delenv("DB_PASSWORD")
    assert database_uri() is None
    assert database_uri(local_defaults=True).startswith("mysql+pymysql://")
    clean_environment.setenv("DATABASE_URL", "mysql+pymysql://u:p@h/d")
    assert database_uri() == "mysql+pymysql://u:p@h/d"


@pytest.fixture
def server_settings(clean_environment):
    """Everything staging needs, for tests to take away one at a time."""
    for cls in (config.ProductionConfig, config.StagingConfig):
        for name in ("SECRET_KEY", "JWT_SECRET_KEY", "SECURITY_PASSWORD_SALT"):
            clean_environment.setattr(cls, name, LONG + name)
    for name, value in {"MAILTRAP_SANDBOX_INBOX_ID": "123", "FRONTEND_URL": "https://staging.studentx.co.ke",
                        "FRONTEND_BASE_URL": "https://staging.studentx.co.ke",
                        "BACKEND_URL": "https://staging.api.studentx.co.ke"}.items():
        clean_environment.setenv(name, value)
    return clean_environment


def test_staging_starts_with_its_settings_and_says_so_on_healthz(server_settings):
    from app import create_app
    app = create_app("staging")
    assert (app.config["ENVIRONMENT"], app.debug, app.config["TRUSTED_PROXIES"]) == ("staging", False, 1)
    assert app.test_client().get("/healthz").get_json()["environment"] == "staging"


@pytest.mark.parametrize("missing", ["MAILTRAP_SANDBOX_INBOX_ID", "FRONTEND_URL", "FRONTEND_BASE_URL",
                                     "CLOUDINARY_API_SECRET"])
def test_staging_refuses_to_start_without_a_setting_it_needs(server_settings, missing):
    from app import create_app
    server_settings.delenv(missing)
    with pytest.raises(RuntimeError, match=f"Staging can't start without these settings: {missing}"):
        create_app("staging")


def test_production_refuses_to_start_without_a_database(server_settings):
    from app import create_app
    server_settings.delenv("DB_HOST")
    with pytest.raises(RuntimeError, match=r"DATABASE_URL \(or DB_HOST"):
        create_app("production")


def test_settings_that_look_wrong_for_the_environment_are_warned_about(server_settings):
    class App:
        config = {"ENVIRONMENT": "staging", "REQUIRED_SETTINGS": (), "SQLALCHEMY_DATABASE_URI": "sqlite://",
                  "BREVO_API_KEY": "key", "FRONTEND_URL": "https://studentx.co.ke", "BACKEND_URL": "https://x.test"}
    warnings = check_settings(App)
    assert any("BREVO_API_KEY" in w for w in warnings) and any("FRONTEND_URL points at the live site" in w
                                                               for w in warnings)
    App.config = {"ENVIRONMENT": "production", "SQLALCHEMY_DATABASE_URI": "sqlite://", "MAILTRAP_SANDBOX_INBOX_ID": "1"}
    assert check_settings(App) == [
        "MAILTRAP_SANDBOX_INBOX_ID is set on production, so every email goes to a test inbox."]


def test_an_environment_from_flask_env_is_warned_about(server_settings, caplog):
    from app import create_app
    server_settings.setenv("FLASK_ENV", "production")
    with caplog.at_level(logging.WARNING):
        app = create_app()
    assert app.config["ENVIRONMENT"] == "production"
    assert "Set APP_ENV=production in .env instead" in caplog.text
