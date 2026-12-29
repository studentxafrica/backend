"""Fetching politely: robots rules, spacing requests out, and refusing bad replies."""
from __future__ import annotations

import json

import pytest
import requests

from app.jobs.collect.fetch import USER_AGENT, Blocked, Fetcher, SourceError


class FakeResponse:
    def __init__(self, url, status=200, body="", headers=None):
        self.url, self.status_code, self.headers = url, status, headers or {}
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.content = self.text.encode()

    def json(self):
        return json.loads(self.text)


class FakeWeb:
    """Answers requests from a table of address -> (status, body) and records them."""

    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def request(self, method, url, headers=None, timeout=None, **kwargs):
        self.calls.append((method, url, headers, kwargs))
        answer = self.pages.get(url, (404, ""))
        if isinstance(answer, Exception):
            raise answer
        status, body = answer[:2]
        return FakeResponse(url, status, body, answer[2] if len(answer) > 2 else None)


class Clock:
    def __init__(self):
        self.now, self.slept = 0.0, []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(round(seconds, 3))
        self.now += seconds


def fetcher(pages, delay=5.0):
    clock = Clock()
    web = FakeWeb(pages)
    return Fetcher(delay=delay, session=web, sleep=clock.sleep, clock=clock), web, clock


def test_pages_the_robots_rules_disallow_are_not_fetched():
    fetch, web, _ = fetcher({
        "https://bank.example/robots.txt": (200, "User-agent: *\nDisallow: /careers\n"),
        "https://bank.example/careers": (200, "jobs"),
    })
    with pytest.raises(Blocked, match="robots rules don't allow collecting /careers"):
        fetch.get("https://bank.example/careers")
    assert [url for _, url, _, _ in web.calls] == ["https://bank.example/robots.txt"]


def test_rules_for_our_own_name_are_followed():
    fetch, _, _ = fetcher({
        "https://bank.example/robots.txt": (200, "User-agent: StudentXJobs\nDisallow: /\n\nUser-agent: *\nAllow: /\n"),
    })
    with pytest.raises(Blocked):
        fetch.get("https://bank.example/careers")


@pytest.mark.parametrize("robots, allowed", [((404, ""), True), ((500, ""), True), ((403, ""), False), ((401, ""), False)])
def test_a_missing_robots_file_allows_and_a_forbidden_one_does_not(robots, allowed):
    fetch, _, _ = fetcher({"https://bank.example/robots.txt": robots, "https://bank.example/careers": (200, "ok")})
    if allowed:
        assert fetch.get("https://bank.example/careers").text == "ok"
    else:
        with pytest.raises(Blocked):
            fetch.get("https://bank.example/careers")


def test_robots_rules_are_read_once_per_site_and_requests_are_spaced_out():
    fetch, web, clock = fetcher({
        "https://bank.example/robots.txt": (404, ""),
        "https://bank.example/a": (200, "a"), "https://bank.example/b": (200, "b"),
        "https://other.example/robots.txt": (404, ""), "https://other.example/c": (200, "c"),
    })
    fetch.get("https://bank.example/a")
    fetch.get("https://bank.example/b")
    fetch.get("https://other.example/c")
    urls = [url for _, url, _, _ in web.calls]
    assert urls.count("https://bank.example/robots.txt") == 1
    # robots, then /a five seconds later, then /b five seconds after that; the other site waits only after its own robots.
    assert clock.slept == [5.0, 5.0, 5.0]


def test_a_longer_crawl_delay_is_respected():
    fetch, _, clock = fetcher({
        "https://bank.example/robots.txt": (200, "User-agent: *\nCrawl-delay: 12\n"),
        "https://bank.example/a": (200, "a"), "https://bank.example/b": (200, "b"),
    })
    fetch.get("https://bank.example/a")
    fetch.get("https://bank.example/b")
    assert clock.slept == [12.0, 12.0]


def test_requests_say_who_is_asking():
    fetch, web, _ = fetcher({"https://bank.example/robots.txt": (404, ""), "https://bank.example/a": (200, "a")})
    fetch.get("https://bank.example/a")
    assert all(headers["User-Agent"] == USER_AGENT for _, _, headers, _ in web.calls)


def test_apis_used_with_permission_skip_the_robots_file():
    fetch, web, _ = fetcher({"https://api.example/v2/jobs": (200, {"data": []})})
    fetch.get("https://api.example/v2/jobs", method="POST", json={"q": 1}, check_robots=False)
    assert [(m, url, kw) for m, url, _, kw in web.calls] == [("POST", "https://api.example/v2/jobs", {"json": {"q": 1}})]


@pytest.mark.parametrize("answer, message", [
    ((404, ""), "Nothing at https://bank.example/a (404). Check the address."),
    ((403, ""), "bank.example refused the request (403)"),
    ((503, ""), "bank.example answered 503"),
    ((200, "x", {"Content-Length": "9000000"}), "sent more than 5 MB"),
    (requests.ConnectionError("down"), "Couldn't reach bank.example: ConnectionError"),
])
def test_bad_replies_are_reported_plainly(answer, message):
    fetch, _, _ = fetcher({"https://bank.example/robots.txt": (404, ""), "https://bank.example/a": answer})
    with pytest.raises(SourceError, match=message.replace("(", r"\(").replace(")", r"\)").replace(".", r"\.")):
        fetch.get("https://bank.example/a")
