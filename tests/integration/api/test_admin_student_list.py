from __future__ import annotations

from datetime import datetime, timedelta

from tests.support import PASSWORD, bearer


def _student(n, created_at, status=None):
    from app.models import Consumer
    from app.models.consumer import VerificationRequestStatus

    user = Consumer(
        first_name=f"Student{n}",
        last_name="Test",
        email=f"student{n}@example.com",
        password=PASSWORD,
    )
    user.created_at = created_at
    user.verification_status = status or VerificationRequestStatus.PENDING
    if user.verification_status == VerificationRequestStatus.APPROVED:
        user.verified_at = created_at
    user.save()
    return user


def _students(client, token, **params):
    response = client.get("/api/v1/admin/users", query_string={"type": "students", **params},
                          headers=bearer(token))
    assert response.status_code == 200
    return response.get_json()


def test_every_student_can_be_reached_page_by_page(client, db_session, admin_token):
    now = datetime.utcnow()
    for n in range(130):
        _student(n, now - timedelta(hours=n))

    first = _students(client, admin_token, page=1, per_page=50)
    assert first["pagination"] == {"page": 1, "perPage": 50, "total": 130, "pages": 3}
    assert [u["name"] for u in first["users"]][:2] == ["Student0 Test", "Student1 Test"]

    last = _students(client, admin_token, page=3, per_page=50)
    assert len(last["users"]) == 30
    assert last["users"][-1]["name"] == "Student129 Test"


def test_students_waiting_for_review_are_listed_oldest_upload_first(client, db_session, admin_token):
    from app.models import VerificationRequest
    from app.models.consumer import VerificationRequestStatus

    now = datetime.utcnow()
    for n in range(120):
        _student(n, now - timedelta(hours=n))
    early = _student("early", now - timedelta(days=170), VerificationRequestStatus.IN_PROGRESS)
    recent = _student("recent", now - timedelta(days=1), VerificationRequestStatus.IN_PROGRESS)
    _student("verified", now - timedelta(days=2), VerificationRequestStatus.APPROVED)
    for user, uploaded in ((early, now - timedelta(days=170)), (recent, now - timedelta(hours=5))):
        request = VerificationRequest(user_id=user.id, verification_type="manual")
        request.save()
        request.created_at = uploaded
        request.save()

    body = _students(client, admin_token, status="review")
    assert [u["name"] for u in body["users"]] == ["Studentearly Test", "Studentrecent Test"]
    assert body["users"][0]["submittedAt"] is not None
    assert body["counts"] == {"review": 2, "unverified": 120, "verified": 1, "all": 123}
    assert body["pagination"]["total"] == 2


def test_counts_follow_the_search(client, db_session, admin_token):
    from app.models.consumer import VerificationRequestStatus

    now = datetime.utcnow()
    _student("a", now, VerificationRequestStatus.IN_PROGRESS)
    _student("b", now)

    body = _students(client, admin_token, search="studenta")
    assert body["counts"]["all"] == 1
    assert body["counts"]["review"] == 1
    assert [u["name"] for u in body["users"]] == ["Studenta Test"]


def test_a_student_with_an_unreviewed_upload_is_in_the_review_tab_whatever_their_status(
        client, db_session, admin_token):
    from app.models import VerificationRequest

    now = datetime.utcnow()
    student = _student("reset", now - timedelta(days=13))  # status left at "pending"
    VerificationRequest(user_id=student.id, verification_type="manual").save()
    _student("plain", now)

    body = _students(client, admin_token, status="review")
    assert [u["name"] for u in body["users"]] == ["Studentreset Test"]
    assert body["users"][0]["awaitingReview"] is True
    assert body["counts"] == {"review": 1, "unverified": 1, "verified": 0, "all": 2}
