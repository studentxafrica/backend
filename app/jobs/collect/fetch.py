"""
Fetching pages and feeds politely: robots rules are respected, requests to
the same site are spaced out, and replies are capped in time and size.
"""
from __future__ import annotations

import time
import urllib.robotparser
from urllib.parse import urlsplit

import requests

USER_AGENT = "StudentXJobs/1.0 (+https://studentx.co.ke/jobs)"
TIMEOUT = (10, 30)          # seconds to connect, seconds to read
MAX_BYTES = 5_000_000       # bigger replies are refused
DEFAULT_DELAY = 5.0         # seconds between requests to the same site


class SourceError(Exception):
    """A source couldn't be read. The message is shown to administrators."""


class Blocked(SourceError):
    """The site's robots rules don't allow the request."""


class Unreachable(SourceError):
    """No answer from the site: it couldn't be found, refused the connection, or took too long."""


class Fetcher:
    def __init__(self, delay: float = DEFAULT_DELAY, session=None, sleep=time.sleep, clock=time.monotonic):
        self.delay = delay
        self.session = session or requests.Session()
        self.sleep, self.clock = sleep, clock
        self._robots: dict[str, urllib.robotparser.RobotFileParser | bool] = {}
        self._last_request: dict[str, float] = {}

    def _origin(self, url: str) -> str:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}"

    def _wait_for(self, origin: str, crawl_delay: float | None = None) -> None:
        gap = max(self.delay, crawl_delay or 0)
        last = self._last_request.get(origin)
        if last is not None:
            remaining = gap - (self.clock() - last)
            if remaining > 0:
                self.sleep(remaining)
        self._last_request[origin] = self.clock()

    def _request(self, method: str, url: str, **kwargs):
        try:
            response = self.session.request(
                method, url, headers={"User-Agent": USER_AGENT, **kwargs.pop("headers", {})},
                timeout=TIMEOUT, **kwargs)
        except requests.RequestException as error:
            raise Unreachable(f"Couldn't reach {urlsplit(url).netloc}: {type(error).__name__}") from error
        size = response.headers.get("Content-Length")
        if (size and size.isdigit() and int(size) > MAX_BYTES) or len(response.content) > MAX_BYTES:
            raise SourceError(f"{urlsplit(url).netloc} sent more than {MAX_BYTES // 1_000_000} MB")
        return response

    def _rules(self, origin: str):
        """The site's robots rules: a parser, True (anything goes) or False (nothing allowed)."""
        if origin not in self._robots:
            self._wait_for(origin)
            response = self._request("GET", f"{origin}/robots.txt")
            if response.status_code in (401, 403):
                rules = False
            elif response.status_code >= 400:
                # No robots file (or none that can be read): nothing is ruled out.
                rules = True
            else:
                rules = urllib.robotparser.RobotFileParser()
                rules.parse(response.text.splitlines())
            self._robots[origin] = rules
        return self._robots[origin]

    def get(self, url: str, *, method: str = "GET", check_robots: bool = True, any_status: bool = False, **kwargs):
        """
        Fetch url and return the response, or raise SourceError. check_robots is
        False only for documented APIs used with the provider's permission.
        any_status returns the response whatever its status, for callers that
        want to know whether a page is there.
        """
        origin = self._origin(url)
        crawl_delay = None
        if check_robots:
            rules = self._rules(origin)
            if rules is False or (rules is not True and not rules.can_fetch(USER_AGENT, url)):
                raise Blocked(f"{urlsplit(url).netloc}'s robots rules don't allow collecting {urlsplit(url).path or '/'}")
            if rules not in (True, False):
                crawl_delay = rules.crawl_delay(USER_AGENT)
        self._wait_for(origin, float(crawl_delay) if crawl_delay else None)
        response = self._request(method, url, **kwargs)
        if any_status:
            return response
        if response.status_code in (401, 403):
            raise SourceError(f"{urlsplit(url).netloc} refused the request ({response.status_code})")
        if response.status_code == 404:
            raise SourceError(f"Nothing at {url} (404). Check the address.")
        if response.status_code >= 400:
            raise SourceError(f"{urlsplit(url).netloc} answered {response.status_code}")
        return response
