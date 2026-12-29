"""
Best matches first: orders open jobs by how well they fit a student's profile.

Everything here runs on StudentX's own servers, on what the student has put in
their profile (course, university, expected graduation, location and, where
recorded, year of study). Nothing is sent anywhere else, and employers never
see it.

Each job gets points for what fits and loses some for what clearly doesn't;
jobs with the same points stay newest first. Students and listings both write
courses, universities and places in their own words, so they are compared
loosely: "BCom" and "Bachelor of Commerce" are the same course, and Commerce
and Accounting are related ones.

Matching is used only when JOBS_MATCHING is set, for signed-in students who
haven't turned it off and whose profile gives at least a course and an
expected graduation. Everyone else sees the newest jobs first.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date

from flask import current_app

from app.models.job_listing import JOB_TYPES, JobListing

# What the student's matching state is, for the Jobs tab.
ON = "on"
SIGNED_OUT = "signed_out"
TURNED_OFF = "turned_off"
INCOMPLETE = "incomplete_profile"

# Points. A course the listing names but the student doesn't study counts
# most, since the student probably can't apply.
SAME_COURSE = 4
RELATED_COURSE = 2
OTHER_COURSE = -3
YEAR_FITS = 2
YEAR_OTHER = -2
# When the year of study is worked out from the graduation date, it may be off by one.
ESTIMATED_YEAR_OTHER = -1
STAGE_FITS = 2
STAGE_TOO_EARLY = -2
GRADUATED_FOR_ATTACHMENT = -3
NEARBY = 2
REMOTE = 1

# Words that say nothing about which course it is.
_FILLER = {
    "a", "an", "and", "any", "b", "ba", "bachelor", "bachelors", "bsc", "certificate", "course",
    "courses", "degree", "degrees", "diploma", "field", "fields", "for", "higher", "honours",
    "hons", "in", "major", "minor", "msc", "national", "of", "or", "program", "programme",
    "related", "relevant", "s", "sc", "similar", "studies", "study", "the", "with",
}
# Short forms students and adverts use, written out.
_SHORT_FORMS = {
    "bcom": "commerce", "bbit": "business information technology", "bba": "business administration",
    "bit": "information technology", "it": "information technology", "ict": "information technology",
    "cs": "computer science", "hr": "human resource", "hrm": "human resource management",
    "llb": "law", "bed": "education", "mbchb": "medicine", "bpharm": "pharmacy",
    "maths": "mathematics", "math": "mathematics", "stats": "statistics", "econ": "economics",
    "ir": "international relations", "pr": "public relations", "comms": "communication",
    "resources": "resource", "communications": "communication", "engineer": "engineering",
    "accountancy": "accounting", "accounts": "accounting", "agricultural": "agriculture",
    "environment": "environmental", "telecommunications": "telecommunication",
}
# Courses in the same family are related. A key with a space is a phrase.
_FAMILIES = {
    "computing": {"computer", "computing", "software", "information technology", "informatics",
                  "data", "cyber", "cybersecurity", "programming", "web"},
    "business": {"business", "commerce", "accounting", "finance", "banking", "economics",
                 "marketing", "procurement", "supply chain", "logistics", "entrepreneurship",
                 "management", "human resource", "sales", "insurance", "cpa", "acca"},
    "engineering": {"engineering", "mechanical", "civil", "electrical", "electronic", "electronics",
                    "mechatronic", "mechatronics", "chemical", "structural", "telecommunication",
                    "aeronautical", "construction", "quantity surveying", "architecture", "survey",
                    "surveying", "geomatic", "geomatics"},
    "numbers": {"mathematics", "statistics", "actuarial", "data", "economics", "quantitative"},
    "health": {"medicine", "nursing", "pharmacy", "clinical", "health", "nutrition", "dietetics",
               "medical", "laboratory", "dental", "biomedical", "physiotherapy", "radiography"},
    "science": {"biology", "chemistry", "physics", "biochemistry", "microbiology", "biotechnology",
                "laboratory"},
    "agriculture": {"agriculture", "agribusiness", "agronomy", "horticulture", "animal",
                    "veterinary", "food", "crop", "soil", "forestry", "fisheries"},
    "law": {"law", "legal"},
    "communication": {"communication", "journalism", "media", "mass", "public relations",
                      "broadcasting", "film", "digital marketing"},
    "social": {"sociology", "psychology", "social", "development", "community",
               "international relations", "political", "anthropology", "gender", "criminology",
               "counselling", "counseling", "humanitarian", "peace"},
    "education": {"education", "teaching"},
    "hospitality": {"hospitality", "tourism", "hotel", "travel", "culinary", "catering"},
    "creative": {"design", "graphic", "art", "arts", "fashion", "music", "film", "animation",
                 "photography"},
    "environment": {"environmental", "climate", "conservation", "natural resource", "geography",
                    "geology", "wildlife", "water", "energy", "renewable"},
}

# Where universities' main campuses are, to count jobs near the student's
# university as nearby. The first name that appears in what the student wrote
# wins, so longer names that contain shorter ones come first.
_UNIVERSITY_TOWNS = [
    (("jomo kenyatta", "jkuat"), ("juja", "thika", "nairobi")),
    (("university of nairobi", "uon"), ("nairobi",)),
    (("kenyatta university", "ku"), ("nairobi", "kiambu")),
    (("technical university of kenya", "tuk"), ("nairobi",)),
    (("technical university of mombasa", "tum"), ("mombasa",)),
    (("strathmore",), ("nairobi",)),
    (("united states international", "usiu"), ("nairobi",)),
    (("multimedia university", "mmu"), ("nairobi",)),
    (("catholic university of eastern africa", "cuea"), ("nairobi",)),
    (("daystar",), ("nairobi", "athi river", "machakos")),
    (("kca",), ("nairobi",)),
    (("africa nazarene", "anu"), ("nairobi",)),
    (("co operative university", "cooperative university"), ("nairobi",)),
    (("tangaza",), ("nairobi",)),
    (("riara",), ("nairobi",)),
    (("zetech",), ("nairobi", "ruiru")),
    (("st paul s", "st pauls"), ("limuru", "nairobi")),
    (("mount kenya university", "mku"), ("thika",)),
    (("kabarak",), ("nakuru",)),
    (("egerton",), ("njoro", "nakuru")),
    (("moi university",), ("eldoret",)),
    (("university of eldoret",), ("eldoret",)),
    (("jaramogi", "jooust"), ("bondo", "kisumu")),
    (("great lakes university",), ("kisumu",)),
    (("maseno",), ("maseno", "kisumu")),
    (("masinde muliro", "mmust"), ("kakamega",)),
    (("kibabii",), ("bungoma",)),
    (("kisii university",), ("kisii",)),
    (("rongo",), ("rongo", "migori")),
    (("pwani",), ("kilifi", "mombasa")),
    (("taita taveta",), ("voi",)),
    (("dedan kimathi", "dekut"), ("nyeri",)),
    (("karatina",), ("karatina", "nyeri")),
    (("kirinyaga",), ("kerugoya", "kirinyaga")),
    (("murang a", "muranga"), ("murang a", "muranga")),
    (("chuka",), ("chuka",)),
    (("embu",), ("embu",)),
    (("kenya methodist", "kemu"), ("meru",)),
    (("meru university",), ("meru",)),
    (("machakos university",), ("machakos",)),
    (("south eastern kenya", "seku"), ("kitui",)),
    (("laikipia",), ("nyahururu", "laikipia")),
    (("maasai mara",), ("narok",)),
    (("garissa",), ("garissa",)),
]
# Too broad to say a job is near the student.
_NOT_A_PLACE = {"kenya", "ke", "east africa", "africa"}

# When only a graduation year is given, count it as the middle of that year.
_MID_YEAR = 6
_USUAL_YEARS = 4


def _plain(text: str | None) -> str:
    """Lower case, letters and digits only, single spaces."""
    text = (text or "").casefold().replace("&", " and ")
    return " ".join(re.sub(r"[^0-9a-z]+", " ", text).split())


def _has(text: str, key: str) -> bool:
    """Whether text (made plain) has key as whole words."""
    return f" {key} " in f" {text} "


@dataclass(frozen=True)
class Course:
    words: frozenset[str]
    families: frozenset[str]

    @classmethod
    def read(cls, text: str | None) -> Course | None:
        words = []
        for word in _plain(text).split():
            words.extend(_SHORT_FORMS.get(word, word).split())
        words = [w for w in words if w not in _FILLER]
        if not words:
            return None
        joined = " ".join(words)
        families = {name for name, keys in _FAMILIES.items() if any(_has(joined, k) for k in keys)}
        return cls(frozenset(words), frozenset(families))

    def compare(self, other: Course) -> int:
        if self.words <= other.words or other.words <= self.words:
            return SAME_COURSE
        if self.families & other.families:
            return RELATED_COURSE
        return OTHER_COURSE


def _places(location: str | None, school: str | None) -> tuple[str, ...]:
    """Places near the student: where they live, and where their university is."""
    places = []
    for part in re.split(r",|/|;|\band\b", (location or "").casefold()):
        part = _plain(part)
        if part and part not in _NOT_A_PLACE:
            places.append(part)
    school = _plain(school)
    for names, towns in _UNIVERSITY_TOWNS:
        if any(_has(school, name) for name in names):
            places.extend(towns)
            break
    return tuple(dict.fromkeys(places))


def months_to_graduation(graduation: str | None, today: date) -> int | None:
    """From "2027-06" (as the profile form saves it), or a year alone. None if unreadable."""
    found = re.search(r"(20\d\d)(?:-(\d{1,2}))?", graduation or "")
    if not found:
        return None
    month = int(found.group(2)) if found.group(2) and 1 <= int(found.group(2)) <= 12 else _MID_YEAR
    return (int(found.group(1)) - today.year) * 12 + month - today.month


@dataclass(frozen=True)
class Profile:
    course: Course | None
    places: tuple[str, ...] = ()
    months_left: int | None = None
    # Year of study, as the student gave it or worked out from the graduation date.
    year: int | None = None
    year_estimated: bool = False
    missing: tuple[str, ...] = field(default=())

    @classmethod
    def of(cls, consumer, today: date) -> Profile:
        course = Course.read(consumer.major)
        months_left = months_to_graduation(consumer.graduation_year, today)
        missing = tuple(name for name, value in (("course", course), ("graduation", months_left))
                        if value is None)

        stated = re.search(r"\d", consumer.year or "")
        year, estimated = (int(stated.group()), False) if stated else (None, False)
        if year is None and months_left is not None and months_left > 0:
            # A four-year degree: final year in the last 12 months, and so on back.
            year, estimated = max(1, _USUAL_YEARS + 1 - math.ceil(months_left / 12)), True
        return cls(course, _places(consumer.location, consumer.school), months_left,
                   year, estimated, missing)


def score(listing: JobListing, profile: Profile) -> int:
    points = 0

    courses = [c for c in (Course.read(name) for name in listing.courses or []) if c]
    if courses and profile.course:
        points += max(profile.course.compare(c) for c in courses)

    years = [y for y in listing.years or [] if isinstance(y, int)]
    if years and profile.year:
        if profile.year in years:
            points += YEAR_FITS
        else:
            points += ESTIMATED_YEAR_OTHER if profile.year_estimated else YEAR_OTHER

    left = profile.months_left
    if left is not None:
        if listing.job_type in (JOB_TYPES["GRADUATE_PROGRAMME"], JOB_TYPES["ENTRY_LEVEL"]):
            points += STAGE_FITS if left <= 12 else STAGE_TOO_EARLY if left > 24 else 0
        elif listing.job_type == JOB_TYPES["ATTACHMENT"] and left <= 0:
            points += GRADUATED_FOR_ATTACHMENT

    where = _plain(listing.location)
    if where and any(_has(where, place) for place in profile.places):
        points += NEARBY
    if listing.remote:
        points += REMOTE
    return points


def best_first(listings: list[JobListing], profile: Profile) -> list[JobListing]:
    """Best fit first; listings that fit equally well stay in the order given."""
    return sorted(listings, key=lambda listing: -score(listing, profile))


def switched_on() -> bool:
    return bool(current_app.config.get("JOBS_MATCHING"))


def state_for(consumer, today: date) -> tuple[str, Profile | None]:
    """Whether jobs can be put in best-match order for this student (ON), or why not."""
    if consumer is None:
        return SIGNED_OUT, None
    if not consumer.job_matching:
        return TURNED_OFF, None
    profile = Profile.of(consumer, today)
    return (INCOMPLETE if profile.missing else ON), profile
