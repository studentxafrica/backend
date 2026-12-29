"""Job listings: adding, reviewing and publishing them, and what students see."""
from __future__ import annotations

from datetime import timedelta

import pytest

from app.jobs import service
from app.jobs.service import DuplicateListing, today
from tests.support import PASSWORD, access_token_from, bearer

pytestmark = pytest.mark.integration

JOBS = "/api/v1/jobs"
ADMIN = f"{JOBS}/admin/listings"


def day(days: int) -> str:
    return (today() + timedelta(days=days)).isoformat()


def details(n: int = 1, **changes) -> dict:
    return {"employer": "Safaricom", "title": f"Software Intern {n}", "type": "internship",
            "location": "Nairobi", "remote": False, "paid": True, "deadline": day(14),
            "summary": "Three months with the payments team.", "courses": ["Computer Science"],
            "years": [4, 3], "applyUrl": f"https://careers.example.co.ke/jobs/{n}",
            "sourceUrl": f"https://careers.example.co.ke/adverts/{n}", **changes}


@pytest.fixture
def as_admin(client, admin_token):
    """Headers for a signed-in administrator. The login cookie is cleared so
    that requests without these headers are signed out."""
    client.delete_cookie("access_token")
    return bearer(admin_token)


@pytest.fixture
def add(client, as_admin):
    def _add(n=1, **changes):
        response = client.post(ADMIN, json=details(n, **changes), headers=as_admin)
        assert response.status_code == 201, response.json
        return response.json["data"]
    return _add


@pytest.fixture
def act(client, as_admin):
    """Approve, reject, close or reopen a listing."""
    def _act(listing, action, **body):
        return client.post(f"{ADMIN}/{listing['id']}/{action}", json=body, headers=as_admin)
    return _act


@pytest.fixture
def publish(add, act):
    def _publish(n=1, **changes):
        response = act(add(n, **changes), "approve")
        assert response.status_code == 200, response.json
        return response.json["data"]
    return _publish


def expire(listing):
    """Move a live listing's deadline to yesterday, as time passing would."""
    from app import db
    from app.models import JobListing
    db.session.get(JobListing, listing["id"]).deadline = today() - timedelta(days=1)
    db.session.commit()


def spread_out(*listings):
    """Space out when listings were added and approved, in the order given.
    MariaDB keeps times to the second, so ones made together would tie."""
    from app import db
    from app.models import JobListing
    for minutes, listing in enumerate(listings):
        row = db.session.get(JobListing, listing["id"])
        row.created_at += timedelta(minutes=minutes)
        if row.approved_at:
            row.approved_at += timedelta(minutes=minutes)
    db.session.commit()


def titles(response):
    assert response.status_code == 200, response.json
    return [job["title"] for job in response.json["data"]["jobs"]]


# Adding -----------------------------------------------------------------

def test_a_listing_keeps_everything_it_was_given(client, add, as_admin):
    added = add(remote=True)

    saved = client.get(f"{ADMIN}/{added['id']}", headers=as_admin).json["data"]
    expected = details(remote=True, years=[3, 4])
    assert {key: saved[key] for key in expected} == expected
    assert saved["status"] == "pending"
    assert saved["source"] == "manual"
    assert saved["addedBy"] == "admin:ops-admin"
    assert saved["approvedAt"] is None and saved["publishedAt"] is None


def test_a_listing_cannot_be_added_already_live(client, as_admin, db_session):
    response = client.post(ADMIN, json=details(status="live", approvedBy="admin:x"), headers=as_admin)

    assert response.json["data"]["status"] == "pending"
    assert response.json["data"]["approvedBy"] is None


@pytest.mark.parametrize("changes", [
    {"employer": "  "}, {"title": None}, {"title": "x" * 201}, {"title": 5},
    {"type": "volunteering"}, {"remote": "yes"}, {"paid": "yes"},
    {"deadline": "31/01/2027"}, {"deadline": 5}, {"courses": "Law"}, {"courses": [1]},
    {"years": [0]}, {"years": ["4"]}, {"years": [True]}, {"years": 4},
    {"applyUrl": "javascript:alert(1)"}, {"applyUrl": "javascript://example.co.ke/%0aalert(1)"},
    {"sourceUrl": "ftp://example.co.ke/job"}, {"applyUrl": "careers.example.co.ke"},
    {"applyUrl": "https://safaricom.co.ke@example.com/jobs"}, {"applyUrl": "https://x.co.ke:port/"},
    {"applyUrl": "https://localhost/jobs"}, {"applyUrl": None, "sourceUrl": None},
])
def test_details_that_do_not_make_sense_are_refused(client, as_admin, changes):
    response = client.post(ADMIN, json=details(**changes), headers=as_admin)

    assert response.status_code == 400
    assert response.json["message"]
    assert client.get(ADMIN, headers=as_admin).json["data"]["pagination"]["total"] == 0


@pytest.mark.parametrize("body", [[], "text", None])
def test_a_body_that_is_not_an_object_is_refused(client, as_admin, body):
    assert client.post(ADMIN, json=body, headers=as_admin).status_code == 400


def test_the_original_advert_defaults_to_the_apply_link(client, as_admin):
    response = client.post(ADMIN, json=details(sourceUrl=None), headers=as_admin)

    assert response.json["data"]["sourceUrl"] == response.json["data"]["applyUrl"]


# The same advert twice --------------------------------------------------

def test_the_same_advert_added_by_hand_twice_is_refused(client, add, as_admin):
    first = add()
    again = details(title="Reworded", sourceUrl="http://www.careers.example.co.ke/adverts/1/?utm_source=x")

    response = client.post(ADMIN, json=again, headers=as_admin)

    assert response.status_code == 409
    assert response.json["existingId"] == first["id"]


@pytest.mark.parametrize("ends_as", ["pending", "live", "rejected", "closed"])
def test_an_advert_collected_again_changes_nothing(client, add, act, as_admin, ends_as):
    listing = add()
    if ends_as == "rejected":
        act(listing, "reject", reason="Asks for a fee")
    elif ends_as != "pending":
        act(listing, "approve")
        if ends_as == "closed":
            act(listing, "close")

    with pytest.raises(DuplicateListing):
        service.add_listing({"employer": "Safaricom", "title": "Software Intern 1", "source": "careers-page",
                             "sourceUrl": "https://careers.example.co.ke/adverts/1"})

    found = client.get(ADMIN, headers=as_admin).json["data"]["listings"]
    assert [(x["id"], x["status"]) for x in found] == [(listing["id"], ends_as)]


def test_two_people_adding_the_same_advert_at_once_make_one_listing(client, add, as_admin, monkeypatch):
    first = add()
    look_up = service._listing_for_advert
    missed = iter([None])  # the first check happens before the other person saves
    monkeypatch.setattr(service, "_listing_for_advert", lambda key: next(missed, look_up(key)))

    response = client.post(ADMIN, json=details(), headers=as_admin)

    assert response.status_code == 409
    assert response.json["existingId"] == first["id"]


# Editing ----------------------------------------------------------------

def test_editing_changes_only_what_was_sent(client, add, as_admin):
    listing = add()

    response = client.put(f"{ADMIN}/{listing['id']}", json={"title": "Data Intern", "deadline": None},
                          headers=as_admin)

    assert response.status_code == 200
    changed = {key for key in listing if response.json["data"][key] != listing[key]}
    assert changed == {"title", "deadline"}


def test_editing_cannot_publish(client, add, as_admin):
    listing = add()

    client.put(f"{ADMIN}/{listing['id']}", json={"status": "live"}, headers=as_admin)

    assert client.get(f"{JOBS}/{listing['id']}").status_code == 404


def test_editing_cannot_take_another_listings_advert(client, add, as_admin):
    first, second = add(1), add(2)

    response = client.put(f"{ADMIN}/{second['id']}", json={"sourceUrl": first["sourceUrl"]}, headers=as_admin)

    assert response.status_code == 409
    unchanged = client.put(f"{ADMIN}/{first['id']}", json={"sourceUrl": first["sourceUrl"]}, headers=as_admin)
    assert unchanged.status_code == 200


def test_a_live_listing_cannot_lose_what_students_need(client, publish, as_admin):
    listing = publish()

    response = client.put(f"{ADMIN}/{listing['id']}", json={"title": "Changed", "applyUrl": ""}, headers=as_admin)

    assert response.status_code == 400
    job = client.get(f"{JOBS}/{listing['id']}").json["data"]
    assert (job["title"], job["applyUrl"]) == (listing["title"], listing["applyUrl"])


# Reviewing --------------------------------------------------------------

def test_approving_makes_it_live_and_records_who_and_when(client, add, act):
    listing = add()

    approved = act(listing, "approve").json["data"]

    assert approved["status"] == "live"
    assert approved["approvedBy"] == "admin:ops-admin"
    assert approved["approvedAt"].endswith("Z")
    assert titles(client.get(JOBS)) == [listing["title"]]


@pytest.mark.parametrize("changes, needs", [
    ({"type": None}, "type"), ({"location": None}, "location"),
    ({"summary": " "}, "summary"), ({"applyUrl": None}, "apply link"),
])
def test_an_unfinished_listing_can_be_saved_but_not_approved(add, act, changes, needs):
    response = act(add(**changes), "approve")

    assert response.status_code == 400
    assert needs in response.json["message"]


def test_a_remote_job_needs_no_location(publish):
    assert publish(location=None, remote=True)["status"] == "live"


def test_a_job_past_its_deadline_cannot_be_approved(add, act):
    assert act(add(1, deadline=day(-1)), "approve").status_code == 400
    assert act(add(2, deadline=day(0)), "approve").status_code == 200


def test_rejecting_needs_a_reason(client, add, act):
    listing = add()

    assert act(listing, "reject", reason=" ").status_code == 400
    rejected = act(listing, "reject", reason="Asks for a fee").json["data"]

    assert (rejected["status"], rejected["rejectionReason"]) == ("rejected", "Asks for a fee")
    assert rejected["rejectedBy"] == "admin:ops-admin"


def test_closing_takes_it_down_and_keeps_who_approved_it(client, publish, act):
    listing = publish()

    closed = act(listing, "close").json["data"]

    assert (closed["status"], closed["closedBy"]) == ("closed", "admin:ops-admin")
    assert closed["approvedBy"] == "admin:ops-admin"
    assert titles(client.get(JOBS)) == []


def test_steps_that_do_not_follow_are_refused(add, publish, act):
    waiting, live = add(1), publish(2)

    assert act(waiting, "close").status_code == 409
    assert act(waiting, "reopen").status_code == 409
    assert act(live, "approve").status_code == 409
    assert act(live, "reject", reason="x").status_code == 409
    assert act(live, "reopen").status_code == 409


def test_approving_does_not_undo_someone_elses_decision(client, add, publish, act):
    rejected, closed = add(1), publish(2)
    act(rejected, "reject", reason="Asks for a fee")
    act(closed, "close")

    assert act(rejected, "approve").status_code == 409
    assert act(closed, "approve").status_code == 409
    assert titles(client.get(JOBS)) == []


def test_rejected_and_closed_listings_can_be_sent_back_for_review(client, add, publish, act):
    rejected, closed = add(1), publish(2)
    act(rejected, "reject", reason="Mistake")
    act(closed, "close")

    for listing in (rejected, closed):
        again = act(listing, "reopen").json["data"]
        assert again["status"] == "pending"
        assert not any(again[key] for key in ("approvedAt", "approvedBy", "rejectedAt", "rejectedBy",
                                              "rejectionReason", "closedAt", "closedBy"))
        assert client.get(f"{JOBS}/{listing['id']}").status_code == 404
        assert act(listing, "approve").json["data"]["status"] == "live"


# The review screen ------------------------------------------------------

def test_listings_waiting_for_review_come_first_and_oldest_first(client, add, publish, as_admin):
    live, older, newer = publish(1), add(2), add(3)
    spread_out(live, older, newer)

    data = client.get(ADMIN, headers=as_admin).json["data"]

    assert [x["title"][-1] for x in data["listings"]] == ["2", "3", "1"]
    assert data["counts"] == {"pending": 2, "live": 1, "rejected": 0, "closed": 0, "reported": 0}


def test_the_review_screen_filters_searches_and_pages(client, add, publish, as_admin):
    publish(1), add(2), add(3, employer="KCB")

    def found(**params):
        return [x["title"][-1] for x in
                client.get(ADMIN, query_string=params, headers=as_admin).json["data"]["listings"]]

    assert found(status="live") == ["1"]
    assert found(search="kcb") == ["3"]
    assert found(search="intern 2") == ["2"]
    assert found(search="%") == []
    assert found(per_page=2, page=2) == ["1"]
    assert client.get(ADMIN, query_string={"status": "x"}, headers=as_admin).status_code == 400


# Who can do what --------------------------------------------------------

ADMIN_REQUESTS = [("get", ""), ("post", ""), ("get", "/{id}"), ("put", "/{id}"), ("post", "/{id}/approve"),
                  ("post", "/{id}/reject"), ("post", "/{id}/close"), ("post", "/{id}/reopen")]


def merchant_headers(client):
    from tests.support import make_merchant
    make_merchant("shop@example.com", approved=True)
    response = client.post("/api/v1/auth/merchant/login", json={"email": "shop@example.com", "password": PASSWORD})
    if response.status_code != 200:
        pytest.fail(f"merchant login: {response.status_code} {response.json}")
    client.delete_cookie("access_token")
    return bearer(access_token_from(response))


@pytest.mark.parametrize("method, path", ADMIN_REQUESTS)
@pytest.mark.parametrize("who", ["signed out", "student", "merchant"])
def test_only_administrators_can_manage_listings(client, add, as_admin, request, method, path, who):
    listing = add()
    headers = {}
    if who == "student":
        headers = bearer(request.getfixturevalue("consumer_token"))
        client.delete_cookie("access_token")
    elif who == "merchant":
        headers = merchant_headers(client)

    response = getattr(client, method)(ADMIN + path.format(id=listing["id"]), headers=headers,
                                       json=None if method == "get" else details(2, reason="x"))

    assert response.status_code in (401, 403)
    everything = client.get(ADMIN, headers=as_admin).json["data"]["listings"]
    assert [(x["id"], x["status"], x["title"]) for x in everything] == [(listing["id"], "pending", listing["title"])]


@pytest.mark.parametrize("method, path", [r for r in ADMIN_REQUESTS if "{id}" in r[1]])
def test_a_listing_that_does_not_exist_is_not_found(client, as_admin, method, path):
    response = getattr(client, method)(ADMIN + path.format(id="nope"), headers=as_admin,
                                       json=None if method == "get" else {"reason": "x"})

    assert response.status_code == 404


# What students see ------------------------------------------------------

def test_only_open_jobs_are_public(client, add, publish, act):
    live, waiting, rejected = publish(1), add(2), add(3)
    act(rejected, "reject", reason="x")
    closed, expired = publish(4), publish(5)
    act(closed, "close")
    expire(expired)

    assert titles(client.get(JOBS)) == [live["title"]]
    statuses = {name: client.get(f"{JOBS}/{x['id']}").status_code for name, x in {
        "live": live, "waiting": waiting, "rejected": rejected, "closed": closed, "expired": expired}.items()}
    assert statuses == {"live": 200, "waiting": 404, "rejected": 404, "closed": 410, "expired": 410}
    assert client.get(f"{JOBS}/nope").status_code == 404
    assert "data" not in client.get(f"{JOBS}/{closed['id']}").json


def test_a_public_job_leaves_out_the_review_record(client, publish):
    listing = publish()
    public = {"id", "employer", "title", "type", "location", "remote", "paid", "deadline", "summary",
              "courses", "years", "applyUrl", "publishedAt"}

    assert set(client.get(f"{JOBS}/{listing['id']}").json["data"]) == public
    assert set(client.get(JOBS).json["data"]["jobs"][0]) == public


def test_a_job_can_be_applied_for_until_the_end_of_its_deadline(client, publish):
    listing = publish(deadline=day(0))

    assert client.get(f"{JOBS}/{listing['id']}").status_code == 200
    assert titles(client.get(JOBS)) == [listing["title"]]


@pytest.fixture
def four_jobs(publish):
    spread_out(publish(1, type="internship", location="Nairobi, Westlands", deadline=day(10)),
               publish(2, type="attachment", location="Mombasa", deadline=day(3)),
               publish(3, type="graduate_programme", location=None, remote=True, deadline=None),
               publish(4, type="entry_level", location="Nairobi", deadline=day(30)))


@pytest.mark.parametrize("params, expected", [
    ({}, "4321"),
    ({"type": "attachment"}, "2"),
    ({"type": ["attachment", "internship"]}, "21"),
    ({"location": "nairobi"}, "41"),
    ({"location": "%"}, ""),
    ({"remote": "true"}, "3"),
    ({"deadline_to": day(10)}, "21"),
    ({"deadline_from": day(10)}, "41"),
    ({"type": "internship", "location": "Nairobi", "deadline_to": day(10)}, "1"),
    ({"type": "internship", "location": "Mombasa"}, ""),
    ({"sort": "deadline"}, "2143"),
    ({"per_page": 3}, "432"),
    ({"per_page": 3, "page": 2}, "1"),
    ({"page": "x", "per_page": "x"}, "4321"),
    ({"page": 10 ** 30}, ""),
])
def test_jobs_can_be_filtered_sorted_and_paged(client, four_jobs, params, expected):
    assert "".join(t[-1] for t in titles(client.get(JOBS, query_string=params))) == expected


def test_paging_says_how_many_there_are(client, four_jobs):
    pagination = client.get(JOBS, query_string={"per_page": 3}).json["data"]["pagination"]

    assert pagination == {"page": 1, "perPage": 3, "total": 4, "pages": 2}


@pytest.mark.parametrize("params", [{"type": "x"}, {"deadline_to": "soon"}, {"deadline_from": "x"}, {"sort": "x"}])
def test_filters_that_do_not_make_sense_are_refused(client, db_session, params):
    assert client.get(JOBS, query_string=params).status_code == 400


def test_admins_see_drafted_listings_and_payment_flags_students_dont(client, add, publish, as_admin):
    from app import db
    from app.models import JobListing
    listing = publish(1)
    row = db.session.get(JobListing, listing["id"])
    row.asks_for_payment, row.drafted_by = True, "claude-haiku-5-5"
    db.session.commit()

    admin = client.get(f"{ADMIN}/{listing['id']}", headers=as_admin).json["data"]
    assert (admin["asksForPayment"], admin["draftedAutomatically"]) == (True, True)
    assert add(2)["asksForPayment"] is False and add(3)["draftedAutomatically"] is False
    student = client.get(f"{JOBS}/{listing['id']}").json["data"]
    assert "asksForPayment" not in student and "draftedAutomatically" not in student
