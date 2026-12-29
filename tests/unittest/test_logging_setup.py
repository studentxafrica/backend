"""Where logs go, and in what form."""
import logging

import pytest
from flask import Flask

from app.logs import configure_logging


@pytest.fixture
def make_app(monkeypatch):
    """A bare app to configure logging for; the test run's own logging is put back afterwards."""
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    monkeypatch.delenv("JOURNAL_STREAM", raising=False)

    def make(**settings):
        app = Flask("logging_test")
        app.config.update({"LOG_LEVEL": "INFO", "LOG_FILE": None, **settings})
        configure_logging(app)
        return app
    yield make
    for handler in [h for h in root.handlers if getattr(h, "_studentx", False)]:
        root.removeHandler(handler)
        handler.close()
    root.handlers[:], root.level = saved


def test_each_line_is_logged_once_with_its_time_level_and_source(make_app, capsys):
    app = make_app()
    app.logger.info("Hello")
    logging.getLogger("app.jobs").warning("Careful")
    lines = capsys.readouterr().err.splitlines()
    assert [line.split(" ", 2)[2] for line in lines] == ["INFO logging_test: Hello", "WARNING app.jobs: Careful"]


def test_under_systemd_lines_carry_their_level_for_the_journal(make_app, capsys, monkeypatch):
    monkeypatch.setenv("JOURNAL_STREAM", "8:12345")
    app = make_app()
    app.logger.info("Started")
    try:
        raise ValueError("boom")
    except ValueError:
        app.logger.exception("It failed")
    err = capsys.readouterr().err.splitlines()
    assert err[0] == "<6>INFO logging_test: Started"
    assert err[1] == "<3>ERROR logging_test: It failed"
    assert all(line.startswith("<3>") for line in err[1:]) and "ValueError: boom" in err[-1]


def test_libraries_logging_every_request_are_quiet_unless_debugging(make_app, capsys):
    make_app()
    logging.getLogger("httpx2").info('HTTP Request: POST https://api.openai.com/v1/responses "200 OK"')
    assert capsys.readouterr().err == ""
    make_app(LOG_LEVEL="DEBUG")
    logging.getLogger("httpx2").info("HTTP Request")
    assert "HTTP Request" in capsys.readouterr().err


def test_log_file_gets_the_same_lines(make_app, tmp_path, capsys):
    path = tmp_path / "api.log"
    app = make_app(LOG_FILE=str(path))
    app.logger.warning("Written twice")
    assert "WARNING logging_test: Written twice" in path.read_text()
    assert "Written twice" in capsys.readouterr().err


def test_configuring_again_replaces_rather_than_adds(make_app, capsys):
    make_app()
    app = make_app()
    app.logger.info("Once")
    assert capsys.readouterr().err.count("Once") == 1


def test_an_unknown_level_is_refused(make_app):
    with pytest.raises(RuntimeError, match="LOG_LEVEL is 'LOUD'"):
        make_app(LOG_LEVEL="LOUD")
