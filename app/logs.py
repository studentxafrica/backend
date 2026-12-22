"""
Logging for the API, its command-line tasks and its workers.

Everything goes to standard error, once, in one format. Under systemd that is
the journal, which timestamps, rotates and filters it:

    journalctl -u studentx-backend -f               # follow the API
    journalctl -u studentx-backend -p warning       # warnings and errors only
    journalctl -u studentx-jobs-check --since today

There, each line carries its level in the form systemd understands, so
`-p` works; elsewhere (a terminal, a test run) lines start with the time.

LOG_LEVEL sets how much is logged (INFO by default). LOG_FILE also writes the
same lines to that file; it is reopened when logrotate moves it, so several
gunicorn workers can share it safely.
"""
from __future__ import annotations

import logging
import logging.handlers
import os

# Libraries that log a line for every outgoing request. Their warnings and
# errors still show; set LOG_LEVEL=DEBUG to see every request.
CHATTY_LIBRARIES = ("httpx", "httpx2", "httpcore", "httpcore2", "openai", "anthropic", "urllib3", "cloudinary")

# The syslog priority of each level, which systemd reads from a "<N>" prefix.
_PRIORITY = {logging.DEBUG: 7, logging.INFO: 6, logging.WARNING: 4, logging.ERROR: 3, logging.CRITICAL: 2}


class JournalFormatter(logging.Formatter):
    """Lines for the systemd journal: the priority prefix, no timestamp (the journal adds one)."""

    def __init__(self):
        super().__init__("%(levelname)s %(name)s: %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        priority = _PRIORITY.get(record.levelno, 6)
        # Each line of a traceback gets the prefix, so it stays with its level.
        return "\n".join(f"<{priority}>{line}" for line in super().format(record).splitlines())


def _plain_formatter() -> logging.Formatter:
    return logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")


def _to_journal() -> bool:
    """True when standard error is connected to the systemd journal."""
    return bool(os.environ.get("JOURNAL_STREAM"))


def configure_logging(app) -> None:
    """
    Send this process's logs to standard error (and LOG_FILE, if set), once.

    Safe to call again, as the tests do when they create apps: the handlers
    added the last time are replaced rather than added to.
    """
    level = logging.getLevelName(str(app.config.get("LOG_LEVEL") or "INFO").upper())
    if not isinstance(level, int):
        raise RuntimeError(f"LOG_LEVEL is {app.config.get('LOG_LEVEL')!r}; use DEBUG, INFO, WARNING or ERROR.")

    root = logging.getLogger()
    for handler in [h for h in root.handlers if getattr(h, "_studentx", False)]:
        root.removeHandler(handler)
        handler.close()

    console = logging.StreamHandler()
    console.setFormatter(JournalFormatter() if _to_journal() else _plain_formatter())
    handlers = [console]
    log_file = app.config.get("LOG_FILE")
    if log_file:
        file_handler = logging.handlers.WatchedFileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(_plain_formatter())
        handlers.append(file_handler)
    for handler in handlers:
        handler._studentx = True
        root.addHandler(handler)
    root.setLevel(level)

    # Flask gives app.logger a handler of its own; with it, every line would
    # appear twice. app.logger's lines reach the handlers above through the root.
    from flask.logging import default_handler
    app.logger.removeHandler(default_handler)
    app.logger.setLevel(logging.NOTSET)

    for name in CHATTY_LIBRARIES:
        logging.getLogger(name).setLevel(logging.DEBUG if level <= logging.DEBUG else logging.WARNING)
