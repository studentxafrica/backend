"""Best matches first in the Jobs tab, and the student's setting for it."""
from __future__ import annotations

import pytest

from tests.integration.api.test_jobs import JOBS, as_admin, act, add, publish, spread_out, titles  # noqa: F401
from tests.support import bearer

pytestmark = pytest.mark.integration


@pytest.fixture
def switched_on(app):
    app.config["JOBS_MATCHING"] = True
    yield
    app.config["JOBS_MATCHING"] = False


@pytest.fixture
def jobs(publish):
    """Newest last: Law in Mombasa, any course in Kisumu, Computer Science in Nairobi, Nursing."""
    made = [publish(1, title="Law", courses=["Law"], location="Mombasa", years=[]),
            publish(2, title="Any course", courses=[], location="Kisumu", years=[]),
            publish(3, title="Computer Science", courses=["Computer Science"], location="Nairobi", years=[]),
            publish(4, title="Nursing", courses=["Nursing"], location="Nakuru", years=[])]
    spread_out(*made)
    return made


@pytest.fixture
def student(consumer, consumer_token, db_session):
    consumer.major = "BSc Software Engineering"
    consumer.graduation_year = "2028-06"
    consumer.school = "Strathmore University"
    consumer.save()
    return bearer(consumer_token)


def listed(client, headers=None, **params):
    response = client.get(JOBS, query_string=params, headers=headers or {})
    return titles(response), response.json["data"]


def test_a_student_sees_their_best_matches_first(client, switched_on, jobs, student):
    order, data = listed(client, student)

    assert order == ["Computer Science", "Any course", "Nursing", "Law"]
    assert data["sort"] == "best"
    assert data["matching"] == {"status": "on", "missing": []}


def test_a_student_can_still_choose_newest_or_closing_soon(client, switched_on, jobs, student):
    order, data = listed(client, student, sort="newest")

    assert order == ["Nursing", "Computer Science", "Any course", "Law"]
    assert data["sort"] == "newest"


def test_best_matches_keep_filters_and_pages(client, switched_on, jobs, student):
    order, data = listed(client, student, per_page=2, page=2)
    assert order == ["Nursing", "Law"]
    assert data["pagination"] == {"page": 2, "perPage": 2, "total": 4, "pages": 2}

    order, _ = listed(client, student, location="Mombasa")
    assert order == ["Law"]


def test_signed_out_visitors_see_the_newest_first(client, switched_on, jobs, as_admin):
    order, data = listed(client, sort="best")

    assert order == ["Nursing", "Computer Science", "Any course", "Law"]
    assert data["sort"] == "newest"
    assert data["matching"] == {"status": "signed_out", "missing": []}


def test_an_incomplete_profile_sees_the_newest_first_and_what_is_missing(
        client, switched_on, jobs, consumer, student):
    consumer.major = None
    consumer.save()

    order, data = listed(client, student)

    assert order[0] == "Nursing"
    assert data["matching"] == {"status": "incomplete_profile", "missing": ["course"]}


def test_a_student_who_turned_it_off_sees_the_newest_first(client, switched_on, jobs, student):
    response = client.put("/api/v1/user/me/job-matching", json={"on": False}, headers=student)
    assert response.status_code == 200
    assert response.json["data"] == {"jobMatching": False}

    order, data = listed(client, student)
    assert order[0] == "Nursing"
    assert data["matching"]["status"] == "turned_off"
    assert client.get("/api/v1/user/me", headers=student).json["data"]["jobMatching"] is False

    client.put("/api/v1/user/me/job-matching", json={"on": True}, headers=student)
    assert listed(client, student)[0][0] == "Computer Science"


@pytest.mark.parametrize("body", [{}, {"on": "no"}, {"on": 0}])
def test_the_setting_needs_true_or_false(client, student, body):
    assert client.put("/api/v1/user/me/job-matching", json=body, headers=student).status_code == 400


def test_while_switched_off_nobody_gets_matches_or_the_setting(client, jobs, student):
    order, data = listed(client, student, sort="best")

    assert order == ["Nursing", "Computer Science", "Any course", "Law"]
    assert data["sort"] == "newest"
    assert data["matching"] is None
    assert client.get("/api/v1/user/me", headers=student).json["data"]["jobMatching"] is None


def test_an_unknown_order_is_refused(client, jobs):
    assert client.get(JOBS, query_string={"sort": "random"}).status_code == 400


def test_the_university_from_the_profile_form_is_saved(client, consumer, student):
    response = client.put("/api/v1/user/me", json={"university": "Moi University"}, headers=student)

    assert response.status_code == 200
    assert response.json["data"]["university"] == "Moi University"
