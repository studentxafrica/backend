"""
A presentation set for staging: sample jobs in every state a listing, an
advert and a source can be in, with views, Apply clicks and reports, and
optionally sample students to sign in as. `flask jobs demo` adds it (again,
replacing the last one) and `flask jobs demo --remove` takes it out. Refused
in production.

The employers are made up. Apply links go to example.com, which answers any
address ending in a query, so the daily link check leaves them alone; the one
listing meant to show a failing link points somewhere that really fails.

Sample sources are paused, so collection never reads them and can't close or
reject what's here. Nothing is sent to the AI check either: no advert is left
waiting for it.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app import db
from app.jobs.collect import TAKEN_DOWN
from app.jobs.collect.upkeep import DEADLINE_PASSED, UNDATED_FOR_30_DAYS
from app.jobs.service import AUTOMATIC, advert_key, today, utcnow
from app.models.consumer import Consumer, VerificationRequestStatus
from app.models.job_activity import JobListingDailyCount, JobListingReport
from app.models.job_listing import JOB_STATUS, JobListing
from app.models.job_source import ADVERT_OUTCOMES, SOURCE_STATUS, CollectedAdvert, JobSource

ADDED_BY = "sample"
REVIEWER = "admin:sample"

LIVE, PENDING, REJECTED, CLOSED = (JOB_STATUS[s] for s in ("LIVE", "PENDING", "REJECTED", "CLOSED"))


def _link(slug: str) -> str:
    return f"https://example.com/?job={slug}"


# Sources ----------------------------------------------------------------

SOURCES = [
    {"name": "Sample: Savanna Pay", "kind": "greenhouse", "address": "savanna-pay-sample",
     "employer": "Savanna Pay", "found": 7, "new": 2},
    {"name": "Sample: Mlima Bank careers", "kind": "careers_page",
     "address": "https://example.com/mlima-bank/careers", "employer": "Mlima Bank", "found": 3, "new": 0,
     "failures": 3, "error": "The page wasn't found (404)"},
    {"name": "Sample: Coastline jobs", "kind": "workable", "address": "coastline-sample",
     "employer": "Coastline Hospitality Agency", "found": 4, "new": 1},
]
SAVANNA, MLIMA, COASTLINE = (s["name"] for s in SOURCES)


# Listings ---------------------------------------------------------------

# Filled in with the day it stopped, four days ago, as the link check would.
LINK_STOPPED = "link stopped"

@dataclass
class Sample:
    slug: str
    employer: str
    title: str
    type: str | None
    summary: str | None
    location: str | None = "Nairobi"
    remote: bool = False
    paid: bool | None = True
    # Days from today; None for no deadline.
    deadline: int | None = 21
    courses: tuple = ()
    years: tuple = ()
    status: str = LIVE
    # Days ago it was added, and approved (live and closed ones).
    added: int = 10
    approved: int | None = None
    source: str | None = None          # a sample source's name: collected, not added by hand
    drafted: bool = False
    asks_for_payment: bool = False
    rejected: str | None = None
    closed_by: str | None = None
    closed_reason: str | None = None
    returned: str | None = None
    apply_url: str | None = "default"
    failing_link: str | None = None
    # Views over the last two weeks, and the share of them that clicked Apply.
    views: int = 0
    applying: float = 0.15
    reports: tuple = ()


LISTINGS = [
    # On the Jobs tab
    Sample("savanna-pay-software-intern", "Savanna Pay", "Software Engineering Intern", "internship",
           "Three months on the payments team building features for merchants across Kenya. "
           "Mentored by senior engineers, with a stipend and lunch.",
           deadline=12, courses=("Computer Science", "Software Engineering"), years=(3, 4),
           added=9, approved=8, source=SAVANNA, drafted=True, views=240, applying=0.22),
    Sample("mlima-bank-graduate-finance", "Mlima Bank", "Graduate Trainee, Finance", "graduate_programme",
           "An 18-month programme rotating through treasury, credit and branch banking, "
           "for 2026 and 2027 graduates.",
           deadline=25, courses=("Commerce", "Accounting", "Finance", "Economics"),
           added=7, approved=6, views=410, applying=0.18),
    Sample("kijani-fields-agronomy-attachment", "Kijani Fields", "Agronomy Attachment", "attachment",
           "Spend your attachment on our farms around Nakuru, running trials with smallholder farmers.",
           location="Nakuru", paid=False, deadline=40, courses=("Agriculture", "Horticulture"), years=(2, 3),
           added=6, approved=5, views=95, applying=0.12),
    Sample("tausi-analytics-data-analyst", "Tausi Analytics", "Junior Data Analyst", "entry_level",
           "Clean, analyse and present data for NGO and government clients. Fully remote within Kenya.",
           location=None, remote=True, deadline=None,
           courses=("Statistics", "Mathematics", "Economics", "Computer Science"),
           added=14, approved=13, views=320, applying=0.2),
    Sample("afya-bora-nursing-attachment", "Afya Bora Hospital", "Nursing Attachment", "attachment",
           "A ten-week clinical attachment on the medical and maternity wards.",
           location="Kisumu", paid=None, deadline=4, courses=("Nursing",), years=(3,),
           added=12, approved=11, views=130, applying=0.25),
    Sample("jua-energy-marketing-intern", "Jua Energy", "Marketing and Communications Intern", "internship",
           "Help tell the story of solar power in rural Kenya: social media, customer stories and events.",
           remote=True, deadline=18, courses=("Communication", "Journalism", "Marketing"),
           added=4, approved=3, views=150),
    Sample("barabara-civil-graduate", "Barabara Construction", "Civil Engineering Graduate Programme",
           "graduate_programme",
           "Two years on road and bridge sites along the coast, working towards registration with the EBK.",
           location="Mombasa", deadline=60, courses=("Civil Engineering",),
           added=3, approved=2, views=60),
    Sample("haki-advocates-legal-intern", "Haki Advocates", "Legal Intern", "internship",
           "Research, drafting and court attendance with our commercial and family law teams.",
           paid=False, deadline=2, courses=("Law",), years=(4,), added=20, approved=19, views=210, applying=0.3),
    Sample("simu-mobile-customer-experience", "Simu Mobile", "Customer Experience Associate", "entry_level",
           "Help customers in person and on the phone at our Eldoret shop. Any degree or diploma.",
           location="Eldoret", deadline=None, added=2, approved=1, views=35),
    # Live, with reports from students to look at
    Sample("quickhire-sales-intern", "QuickHire Agency", "Sales Intern", "internship",
           "Sell office supplies to businesses in the CBD. Commission on every sale.",
           deadline=30, added=5, approved=4, views=180, applying=0.1,
           reports=(("fee", "They asked me to pay KES 1,500 for training before I could start."),
                    ("fake", "The phone number on the advert doesn't go through."))),
    # Live, but its apply link has stopped working: sent back for review after three days
    Sample("pwani-logistics-supply-chain", "Pwani Logistics", "Supply Chain Intern", "internship",
           "Learn how goods move through the port: warehousing, clearing and forwarding.",
           location="Mombasa", deadline=20, courses=("Procurement", "Supply Chain Management", "Logistics"),
           added=8, approved=7, views=75, apply_url="https://example.com/pwani-logistics/jobs/supply-chain-intern",
           failing_link="The page wasn't found (404)"),

    # Waiting for review
    Sample("utafiti-research-assistant", "Utafiti Institute", "Graduate Research Assistant", "entry_level",
           "Support a two-year study of youth employment in Nairobi and Kisumu: surveys, interviews and analysis.",
           deadline=15, courses=("Economics", "Sociology", "Statistics"), status=PENDING, added=1),
    Sample("savanna-pay-business-analyst", "Savanna Pay", "Business Analyst Intern", "internship",
           "Work with product managers to understand how merchants use Savanna Pay, and what to build next.",
           deadline=19, courses=("Business Administration", "Economics", "Computer Science"), years=(3, 4),
           status=PENDING, added=1, source=SAVANNA, drafted=True),
    Sample("coastline-hotel-trainee", "Coastline Hospitality Agency", "Hotel Management Trainee", "internship",
           "Placement in a beach hotel in Diani. Successful applicants pay a KES 3,000 registration "
           "fee before placement.",
           location="Diani", deadline=10, courses=("Hospitality", "Tourism"), status=PENDING, added=0,
           source=COASTLINE, drafted=True, asks_for_payment=True),
    Sample("mlima-bank-graduate-engineer", "Mlima Bank", "Graduate Engineer Trainee", None, None,
           location=None, deadline=None, status=PENDING, added=2, source=MLIMA),
    Sample("duka-retail-store-trainee", "Duka Retail", "Store Management Trainee", "graduate_programme",
           "A year learning to run a supermarket branch, from stock to staff.",
           location="Nakuru", deadline=None, status=PENDING, added=40, approved=39,
           returned=UNDATED_FOR_30_DAYS, views=140),
    Sample("maji-water-engineering-intern", "Maji Water Services", "Water Engineering Intern", "internship",
           "Join the team running Nyeri's water supply, from treatment works to repairs.",
           location="Nyeri", deadline=35, courses=("Civil Engineering", "Water Engineering"), status=PENDING,
           added=15, approved=14, views=90,
           returned=LINK_STOPPED),

    # Rejected
    Sample("mwanga-volunteer-teacher", "Mwanga Schools Trust", "Volunteer Teacher", "internship",
           "Teach maths in rural primary schools for six months. Unpaid; accommodation provided.",
           location="Kitui", paid=False, status=REJECTED, added=6,
           rejected="Volunteering rather than a job or internship."),

    # Closed
    Sample("tausi-analytics-research-intern", "Tausi Analytics", "Research Intern", "internship",
           "Three months helping with survey design and fieldwork.",
           deadline=-2, status=CLOSED, added=30, approved=29, closed_by=AUTOMATIC, closed_reason=DEADLINE_PASSED,
           views=260),
    Sample("savanna-pay-design-intern", "Savanna Pay", "Product Design Intern", "internship",
           "Design screens for our merchant app with the product team.",
           deadline=14, status=CLOSED, added=25, approved=24, source=SAVANNA, drafted=True,
           closed_by=AUTOMATIC, closed_reason=TAKEN_DOWN, views=190),
    Sample("jua-energy-field-sales", "Jua Energy", "Field Sales Graduate Trainee", "graduate_programme",
           "Six months selling solar home systems in western Kenya, then a permanent role.",
           location="Kakamega", deadline=9, status=CLOSED, added=21, approved=20, closed_by=REVIEWER,
           views=170),
]


# Collected adverts left out by the checks -----------------------------------

LEFT_OUT = [
    (SAVANNA, "Senior Backend Engineer", "Senior role"),
    (SAVANNA, "Head of Sales, East Africa", "AI check: Needs at least seven years' sales experience."),
    (COASTLINE, "Graduate Programme, London", "AI check: Based in the United Kingdom, not Kenya."),
    (COASTLINE, "Front Office Intern, Kampala", "Not in Kenya"),
    (MLIMA, "Accounts Intern", "Deadline has passed"),
    (MLIMA, "Branch Manager", "AI check: A management role needing banking experience."),
]


# Students ---------------------------------------------------------------

STUDENTS = [
    # Best matches: software and data jobs, then Nairobi
    {"first_name": "Wanjiru", "last_name": "Kamau", "email": "wanjiru.kamau@example.com",
     "school": "Strathmore University", "major": "BSc Computer Science", "graduation_year": "2027-11",
     "location": "Nairobi"},
    # Commerce, second year in Eldoret
    {"first_name": "Brian", "last_name": "Otieno", "email": "brian.otieno@example.com",
     "school": "Moi University", "major": "Bachelor of Commerce", "graduation_year": "2029-11",
     "location": "Eldoret"},
    # Nursing, final year in Kisumu
    {"first_name": "Achieng", "last_name": "Odhiambo", "email": "achieng.odhiambo@example.com",
     "school": "Maseno University", "major": "Nursing", "graduation_year": "2027-06", "location": "Kisumu"},
    # No course yet: asked to fill in the profile
    {"first_name": "Kevin", "last_name": "Mutua", "email": "kevin.mutua@example.com",
     "school": "JKUAT", "major": None, "graduation_year": "2028-06", "location": None},
    # Has turned best matches off
    {"first_name": "Faith", "last_name": "Njeri", "email": "faith.njeri@example.com",
     "school": "Egerton University", "major": "Agriculture", "graduation_year": "2028-06",
     "location": "Nakuru", "job_matching": False},
]


# Adding and removing ------------------------------------------------------

def _source_url(sample: Sample) -> str:
    return _link(sample.slug)


def _days_ago(days: int | None) -> datetime | None:
    return None if days is None else utcnow() - timedelta(days=days, hours=2)


def _listing(sample: Sample, today_: date) -> JobListing:
    source_url = _source_url(sample)
    apply_url = _link(sample.slug) if sample.apply_url == "default" else sample.apply_url
    listing = JobListing(
        employer=sample.employer, title=sample.title, job_type=sample.type, location=sample.location,
        remote=sample.remote, paid=sample.paid, summary=sample.summary,
        deadline=None if sample.deadline is None else today_ + timedelta(days=sample.deadline),
        courses=list(sample.courses), years=list(sample.years),
        apply_url=apply_url if sample.summary else None,
        asks_for_payment=sample.asks_for_payment,
        drafted_by="claude-haiku-5-5" if sample.drafted else None,
        source=sample.source or "manual", source_url=source_url, advert_key=advert_key(source_url),
        status=sample.status, added_by=sample.source or REVIEWER,
    )
    listing.created_at = _days_ago(sample.added)
    if sample.approved is not None:
        listing.approved_at, listing.approved_by = _days_ago(sample.approved), REVIEWER
    if sample.rejected:
        listing.rejected_at, listing.rejected_by, listing.rejection_reason = _days_ago(1), REVIEWER, sample.rejected
    if sample.status == CLOSED:
        listing.closed_at, listing.closed_by = _days_ago(1), sample.closed_by
        listing.closed_reason = sample.closed_reason
    if sample.returned:
        reason = sample.returned
        if reason == LINK_STOPPED:
            since = today_ - timedelta(days=4)
            reason = f"The apply link hasn't worked since {since.day} {since:%B} (The page wasn't found (404))."
        listing.returned_at, listing.return_reason = _days_ago(0), reason
    if sample.failing_link:
        listing.link_checked_on = today_
        listing.link_failures, listing.link_failing_since = 2, today_ - timedelta(days=1)
        listing.link_problem = sample.failing_link
    return listing


def _activity(listing: JobListing, sample: Sample, today_: date) -> list[JobListingDailyCount]:
    """Views spread over the days it has been live, busiest at first."""
    if not sample.views or sample.approved is None:
        return []
    days = min(sample.approved, 14) + 1
    weights = [days - i for i in range(days)]
    counts = []
    for i, weight in enumerate(weights):
        views = round(sample.views * weight / sum(weights))
        if views:
            day = today_ - timedelta(days=min(sample.approved, 14) - i)
            counts.append(JobListingDailyCount(listing_id=listing.id, day=day, views=views,
                                               apply_clicks=round(views * sample.applying)))
    return counts


def _fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def remove() -> dict:
    """Take out everything the presentation set added. Nothing else is touched."""
    keys = [advert_key(_source_url(sample)) for sample in LISTINGS]
    listing_ids = [i for (i,) in db.session.query(JobListing.id).filter(JobListing.advert_key.in_(keys))]
    source_ids = [i for (i,) in db.session.query(JobSource.id).filter(
        JobSource.name.in_([s["name"] for s in SOURCES]))]

    removed = {"listings": len(listing_ids), "sources": len(source_ids)}
    if listing_ids:
        for model in (JobListingDailyCount, JobListingReport):
            db.session.query(model).filter(model.listing_id.in_(listing_ids)).delete(synchronize_session=False)
        db.session.query(CollectedAdvert).filter(CollectedAdvert.listing_id.in_(listing_ids)).delete(
            synchronize_session=False)
        db.session.query(JobListing).filter(JobListing.id.in_(listing_ids)).delete(synchronize_session=False)
    if source_ids:
        db.session.query(CollectedAdvert).filter(CollectedAdvert.source_id.in_(source_ids)).delete(
            synchronize_session=False)
        db.session.query(JobSource).filter(JobSource.id.in_(source_ids)).delete(synchronize_session=False)

    students = db.session.query(Consumer).filter(Consumer.email.in_([s["email"] for s in STUDENTS])).all()
    for student in students:
        db.session.delete(student)
    removed["students"] = len(students)
    db.session.commit()
    return removed


def add(student_password: str | None = None) -> dict:
    """Add the presentation set, replacing the last one. Students only with a password."""
    remove()
    today_ = today()
    now = utcnow()

    sources = {}
    for spec in SOURCES:
        source = JobSource(name=spec["name"], kind=spec["kind"], address=spec["address"],
                           employer=spec["employer"], options={}, status=SOURCE_STATUS["PAUSED"],
                           added_by=ADDED_BY, last_run_at=now - timedelta(days=1), last_found=spec["found"],
                           last_new=spec["new"], failures=spec.get("failures", 0),
                           last_error=spec.get("error"))
        source.last_success_at = None if spec.get("failures") else source.last_run_at
        db.session.add(source)
        sources[spec["name"]] = source
    db.session.flush()

    listings = []
    for sample in LISTINGS:
        listing = _listing(sample, today_)
        db.session.add(listing)
        db.session.flush()
        listings.append(listing)
        db.session.add_all(_activity(listing, sample, today_))
        for reason, details in sample.reports:
            db.session.add(JobListingReport(listing_id=listing.id, reason=reason, details=details))
        if sample.source:
            db.session.add(CollectedAdvert(
                advert_key=listing.advert_key, source_id=sources[sample.source].id, url=listing.source_url,
                title=sample.title, description=sample.summary, fingerprint=_fingerprint(sample.slug),
                outcome=ADVERT_OUTCOMES["LISTED"], listing_id=listing.id, last_seen_at=now))

    for n, (source_name, title, reason) in enumerate(LEFT_OUT):
        url = _link(f"left-out-{n}")
        advert = CollectedAdvert(
            advert_key=advert_key(url), source_id=sources[source_name].id, url=url, title=title,
            description=None, fingerprint=_fingerprint(url), outcome=ADVERT_OUTCOMES["DROPPED"],
            drop_reason=reason, last_seen_at=now)
        advert.created_at = now - timedelta(hours=n + 1)
        db.session.add(advert)

    students = 0
    if student_password:
        for spec in STUDENTS:
            student = Consumer(**{k: v for k, v in spec.items() if k != "job_matching"}, password=student_password)
            student.job_matching = spec.get("job_matching", True)
            student.verification_status = VerificationRequestStatus.APPROVED
            student.verified_at = now
            db.session.add(student)
            students += 1

    db.session.commit()
    by_status = {}
    for listing in listings:
        by_status[listing.status] = by_status.get(listing.status, 0) + 1
    return {"listings": by_status, "sources": len(sources), "left_out": len(LEFT_OUT), "students": students}
