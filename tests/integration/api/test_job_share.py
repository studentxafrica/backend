"""The page a shared job link opens: the job's own preview, then on to the web app."""
from __future__ import annotations

import pytest

from tests.integration.api.test_jobs import act, add, as_admin, expire, publish  # noqa: F401  (fixtures)

pytestmark = pytest.mark.integration

SHARE = "/share/jobs"


def meta(html: str, name: str) -> str | None:
    import re
    found = re.search(rf'<meta (?:property|name)="{name}" content="([^"]*)"', html)
    return found and found.group(1)


def test_a_shared_job_shows_its_title_employer_and_closing_date(client, app, publish):
    from app.jobs.service import today
    from datetime import timedelta
    job = publish(location="Nairobi", remote=True)
    response = client.get(f"{SHARE}/{job['id']}")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    deadline = today() + timedelta(days=14)
    assert meta(html, "og:title") == "Software Intern 1 at Safaricom"
    assert meta(html, "og:description") == (
        f"Internship · Nairobi or remote · Apply by {deadline.day} {deadline:%B %Y}")
    site = app.config["FRONTEND_URL"].rstrip("/")
    assert meta(html, "og:image") == f"{site}/logo.png"
    assert meta(html, "og:url").endswith(f"/share/jobs/{job['id']}")
    # People are sent straight on to the job in the web app.
    assert f'window.location.replace("{site}/jobs/{job["id"]}")' in html
    assert f'href="{site}/jobs/{job["id"]}"' in html
    assert "max-age" in response.headers["Cache-Control"]


def test_a_job_without_a_closing_date_says_so(client, publish):
    job = publish(deadline=None, location=None, remote=True, type="entry_level")
    html = client.get(f"{SHARE}/{job['id']}").get_data(as_text=True)
    assert meta(html, "og:description") == "Entry-level job · Remote · No closing date given"


def test_a_closed_jobs_link_still_opens_and_says_it_has_closed(client, publish, act):
    expired, closed = publish(1), publish(2)
    expire(expired)
    assert act(closed, "close").status_code == 200
    for job in (expired, closed):
        response = client.get(f"{SHARE}/{job['id']}")
        html = response.get_data(as_text=True)
        assert response.status_code == 200
        assert meta(html, "og:title").endswith("at Safaricom (closed)")
        assert "This job has closed" in meta(html, "og:description")
        assert f'/jobs/{job["id"]}"' in html  # the job page, which says it has closed


def test_listings_never_published_are_not_shown(client, add, act):
    waiting, rejected = add(1), add(2)
    assert act(rejected, "reject", reason="Not for students").status_code == 200
    for job_id in (waiting["id"], rejected["id"], "no-such-job"):
        response = client.get(f"{SHARE}/{job_id}")
        html = response.get_data(as_text=True)
        assert response.status_code == 404
        assert "Software Intern" not in html
        assert meta(html, "og:title") == "Jobs on StudentX"


def test_text_from_the_advert_is_escaped(client, publish):
    job = publish(title='Intern "<script>alert(1)</script>', employer="A & B")
    html = client.get(f"{SHARE}/{job['id']}").get_data(as_text=True)
    assert "<script>alert(1)" not in html
    assert meta(html, "og:title") == "Intern &#34;&lt;script&gt;alert(1)&lt;/script&gt; at A &amp; B"


def test_the_preview_is_also_given_as_json_for_the_web_apps_host(client, app, publish, act, add):
    site = app.config["FRONTEND_URL"].rstrip("/")
    job = publish(deadline=None, location="Mombasa")
    response = client.get(f"{SHARE}/{job['id']}.json")
    assert response.status_code == 200 and "max-age" in response.headers["Cache-Control"]
    assert response.json == {"title": "Software Intern 1 at Safaricom",
                             "description": "Internship · Mombasa · No closing date given",
                             "image": f"{site}/logo.png", "url": f"{site}/jobs/{job['id']}", "closed": False}
    assert act(job, "close").status_code == 200
    assert client.get(f"{SHARE}/{job['id']}.json").json["closed"] is True
    waiting = add(2)
    response = client.get(f"{SHARE}/{waiting['id']}.json")
    assert response.status_code == 404 and response.json["title"] == "Jobs on StudentX"
