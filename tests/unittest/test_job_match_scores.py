"""Best matches first: how well a job fits a student's profile."""
from datetime import date
from types import SimpleNamespace

import pytest

from app.jobs import matching
from app.jobs.matching import Course, Profile, months_to_graduation, score

pytestmark = pytest.mark.unittest

TODAY = date(2027, 1, 15)


def student(**changes):
    values = {"major": "Computer Science", "graduation_year": "2027-11", "year": None,
              "school": "Strathmore University", "location": None, "job_matching": True}
    return SimpleNamespace(**{**values, **changes})


def job(**changes):
    values = {"courses": [], "years": [], "job_type": "internship", "location": None, "remote": False}
    return SimpleNamespace(**{**values, **changes})


def points(listing, **profile):
    return score(listing, Profile.of(student(**profile), TODAY))


@pytest.mark.parametrize("theirs, ours", [
    ("Computer Science", "BSc. Computer Science"),
    ("BCom", "Bachelor of Commerce"),
    ("Civil Engineering", "Engineering"),
    ("IT", "Information Technology"),
    ("Bachelor's in Human Resource Management", "HR"),
])
def test_the_same_course_written_differently(theirs, ours):
    assert Course.read(theirs).compare(Course.read(ours)) == matching.SAME_COURSE


@pytest.mark.parametrize("theirs, ours", [
    ("Computer Science", "Software Engineering"),
    ("Accounting", "Finance"),
    ("Electrical Engineering", "Mechanical Engineering"),
    ("BBIT", "Computer Science"),
])
def test_related_courses(theirs, ours):
    assert Course.read(theirs).compare(Course.read(ours)) == matching.RELATED_COURSE


@pytest.mark.parametrize("theirs, ours", [
    ("Law", "Computer Science"), ("Nursing", "Accounting"), ("Actuarial Science", "Journalism"),
])
def test_other_courses(theirs, ours):
    assert Course.read(theirs).compare(Course.read(ours)) == matching.OTHER_COURSE


def test_a_course_that_names_nothing_is_none():
    assert Course.read("Any relevant degree") is None
    assert Course.read("") is None


def test_a_job_for_the_students_course_comes_before_one_for_another():
    assert points(job(courses=["Computer Science"])) > points(job()) > points(job(courses=["Law"]))


def test_any_course_named_by_the_job_counts():
    assert points(job(courses=["Law", "Software Engineering"])) == matching.RELATED_COURSE


@pytest.mark.parametrize("graduation, months", [
    ("2027-11", 10), ("2027-1", 0), ("2026-12", -1), ("2029", 29), ("November 2028", 17), ("soon", None),
    (None, None),
])
def test_months_to_graduation(graduation, months):
    assert months_to_graduation(graduation, TODAY) == months


@pytest.mark.parametrize("graduation, year", [
    ("2027-11", 4), ("2028-06", 3), ("2029-06", 2), ("2031-06", 1), ("2026-11", None),
])
def test_year_of_study_is_worked_out_from_the_graduation_date(graduation, year):
    profile = Profile.of(student(graduation_year=graduation), TODAY)
    assert profile.year == year


def test_a_year_of_study_the_student_gave_is_used_as_it_is():
    profile = Profile.of(student(year="Year 2"), TODAY)
    assert (profile.year, profile.year_estimated) == (2, False)
    assert points(job(years=[3, 4]), year="2") == matching.YEAR_OTHER


def test_years_of_study():
    assert points(job(years=[3, 4])) == matching.YEAR_FITS
    # Worked out from the graduation date, so it may be off by one.
    assert points(job(years=[1, 2])) == matching.ESTIMATED_YEAR_OTHER


def test_graduate_programmes_suit_those_about_to_finish():
    graduate = job(job_type="graduate_programme")
    assert points(graduate) == matching.STAGE_FITS
    assert points(graduate, graduation_year="2028-06") == 0
    assert points(graduate, graduation_year="2030-06") == matching.STAGE_TOO_EARLY
    assert points(graduate, graduation_year="2025-11") == matching.STAGE_FITS


def test_attachments_are_not_for_those_who_have_finished():
    attachment = job(job_type="attachment")
    assert points(attachment) == 0
    assert points(attachment, graduation_year="2026-11") == matching.GRADUATED_FOR_ATTACHMENT


def test_jobs_near_where_the_student_lives_or_studies():
    assert points(job(location="Westlands, Nairobi")) == matching.NEARBY
    assert points(job(location="Mombasa")) == 0
    assert points(job(location="Mombasa"), location="Nyali, Mombasa, Kenya") == matching.NEARBY
    assert points(job(location="Eldoret"), school="Moi University") == matching.NEARBY
    # "Kenya" alone says nothing about where.
    assert points(job(location="Kenya"), school=None, location="Kenya") == 0
    assert points(job(remote=True)) == matching.REMOTE


@pytest.mark.parametrize("school, town", [
    ("JKUAT", "juja"), ("Jomo Kenyatta University of Agriculture and Technology", "juja"),
    ("Kenyatta University", "nairobi"), ("UoN", "nairobi"), ("St. Paul's University", "limuru"),
    ("Dedan Kimathi University of Technology", "nyeri"),
])
def test_universities_are_placed_in_their_towns(school, town):
    assert Profile.of(student(school=school), TODAY).places[0] == town


def test_the_best_fit_comes_first_and_equal_fits_keep_their_order():
    law = job(courses=["Law"], title="law")
    any_course = job(title="any")
    any_course_too = job(title="any too")
    ours = job(courses=["Computer Science"], location="Nairobi", title="ours")
    ordered = matching.best_first([law, any_course, ours, any_course_too], Profile.of(student(), TODAY))
    assert [j.title for j in ordered] == ["ours", "any", "any too", "law"]


@pytest.mark.parametrize("changes, missing", [
    ({}, ()), ({"major": ""}, ("course",)), ({"graduation_year": None}, ("graduation",)),
    ({"major": None, "graduation_year": "next year"}, ("course", "graduation")),
])
def test_what_a_profile_needs_for_matching(changes, missing):
    assert Profile.of(student(**changes), TODAY).missing == missing


def test_the_state_of_matching_for_a_student():
    assert matching.state_for(None, TODAY) == (matching.SIGNED_OUT, None)
    assert matching.state_for(student(job_matching=False), TODAY) == (matching.TURNED_OFF, None)
    assert matching.state_for(student(major=None), TODAY)[0] == matching.INCOMPLETE
    assert matching.state_for(student(), TODAY)[0] == matching.ON
