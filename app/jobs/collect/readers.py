"""
Reading adverts from each kind of source. Each reader takes a JobSource and
a Fetcher and returns Adverts, or raises SourceError.
"""
from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit

from flask import current_app

from app.jobs.collect.fetch import Fetcher, SourceError

# Links on a careers page whose text names one of these are taken as adverts.
STUDENT_ROLE = re.compile(
    r"\b(intern(ship)?s?|attach(ment|ee)s?|graduates?|trainees?|apprentice(ship)?s?|entry[- ]level|"
    r"young professionals?|fellowships?|early careers?)\b", re.I)
# Links that name a student role but are about the programme, not an opening.
NOT_AN_ADVERT = re.compile(
    r"\b(faqs?|frequently asked|stories|story|blog|news|life at|meet (our|the)|how to|tips|guide|"
    r"testimonials?|alumni|privacy|cookies?|policy)\b", re.I)
# Words that, beside a role, still only name a kind of opening, as in
# "Graduate programmes" or "Our internship opportunities".
_HEADING_WORDS = re.compile(
    r"\b(our|all|the|and|for|view|see|explore|current|open|programmes?|programs?|schemes?|opportunit(y|ies)|"
    r"jobs?|roles?|vacanc(y|ies)|openings?|positions?|careers?|early|students?)\b|[^\w\s]", re.I)


# Plural or general wording, which names a kind of opening rather than one:
# "Internships", "Graduate programmes", "Early careers", "… opportunities".
_GENERAL = re.compile(
    r"\b(internships|interns|attachments|attachees|graduates|trainees|apprenticeships|apprentices|fellowships|"
    r"programmes|programs|schemes|opportunities|jobs|roles|vacancies|openings|positions|careers|early career)\b",
    re.I)


def _only_a_heading(text: str, employer_words: set[str] = frozenset()) -> bool:
    """
    True for link text that names a kind of opening in general and nothing
    more, such as "Internships", "Graduate programmes" or "Acme early career
    opportunities": a section of the careers site, not an advert.
    "Finance graduate programme" names something in particular, and
    "Graduate Trainee Programme" or "Internship" may be the opening itself,
    so those are kept.
    """
    left = _HEADING_WORDS.sub(" ", STUDENT_ROLE.sub(" ", text)).split()
    return bool(_GENERAL.search(text)) and all(word.lower() in employer_words for word in left)


def _link_text(text: str) -> str:
    """Link text without wording meant for screen readers, such as "Link to … page"."""
    text = re.sub(r"^link to\s*", "", text, flags=re.I)
    return re.sub(r"\s+page$", "", text, flags=re.I).strip()


class Adverts(list):
    """
    What a reader found. complete is False when the source gave only some of
    its adverts (the newest hundred, say), so one missing from them may still
    be open.
    """

    def __init__(self, adverts=(), complete: bool = True):
        super().__init__(adverts)
        self.complete = complete


@dataclass
class Advert:
    title: str
    url: str
    employer: str | None = None
    apply_url: str | None = None
    location: str | None = None
    remote: bool = False
    deadline: date | None = None
    description: str | None = None
    extra: dict = field(default_factory=dict)


def text_of(markup: str | None) -> str | None:
    """Plain text from HTML: tags removed, entities decoded, spaces tidied."""
    if not markup:
        return None
    markup = re.sub(r"(?i)<\s*(br|/p|/li|/h\d|/div)\s*/?>", "\n", markup)
    text = html.unescape(re.sub(r"<[^>]+>", " ", markup))
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip() or None


def _date(value) -> date | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None


# Job boards ---------------------------------------------------------------

def _board_name(source) -> str:
    return quote(source.address.strip(), safe="")


def greenhouse(source, fetch: Fetcher) -> list[Advert]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{_board_name(source)}/jobs?content=true"
    jobs = fetch.get(url).json().get("jobs") or []
    return [Advert(
        title=job.get("title") or "",
        url=job.get("absolute_url") or "",
        location=(job.get("location") or {}).get("name"),
        remote="remote" in ((job.get("location") or {}).get("name") or "").lower(),
        description=text_of(html.unescape(job.get("content") or "")),
    ) for job in jobs]


def lever(source, fetch: Fetcher) -> list[Advert]:
    jobs = fetch.get(f"https://api.lever.co/v0/postings/{_board_name(source)}?mode=json").json()
    if not isinstance(jobs, list):
        raise SourceError("Lever sent something other than a list of jobs")
    adverts = []
    for job in jobs:
        categories = job.get("categories") or {}
        sections = "\n\n".join(f"{s.get('text', '')}\n{text_of(s.get('content')) or ''}" for s in job.get("lists") or [])
        adverts.append(Advert(
            title=job.get("text") or "",
            url=job.get("hostedUrl") or "",
            apply_url=job.get("applyUrl"),
            location=categories.get("location"),
            remote=job.get("workplaceType") == "remote",
            description="\n\n".join(p for p in (job.get("descriptionPlain"), sections, job.get("additionalPlain")) if p) or None,
        ))
    return adverts


def workable(source, fetch: Fetcher) -> list[Advert]:
    data = fetch.get(f"https://apply.workable.com/api/v1/widget/accounts/{_board_name(source)}?details=true").json()
    adverts = []
    for job in data.get("jobs") or []:
        place = ", ".join(p for p in (job.get("city"), job.get("state"), job.get("country")) if p)
        adverts.append(Advert(
            title=job.get("title") or "",
            url=job.get("url") or job.get("shortlink") or "",
            apply_url=job.get("application_url"),
            location=place or None,
            remote=bool(job.get("telecommuting")),
            description=text_of(job.get("description")),
        ))
    return adverts


def reliefweb(source, fetch: Fetcher) -> list[Advert]:
    """
    ReliefWeb's jobs API, for one country, early-career roles first. Its API
    needs an app name that ReliefWeb approves (RELIEFWEB_APPNAME); with it,
    the API is used as ReliefWeb permits, so its robots file (written for
    crawlers, and closed to all) isn't applied.
    """
    appname = current_app.config.get("RELIEFWEB_APPNAME")
    if not appname:
        raise SourceError("ReliefWeb needs an approved app name. Set RELIEFWEB_APPNAME on the server.")
    body = {
        "filter": {"operator": "AND", "conditions": [
            {"field": "country.iso3", "value": source.address.strip().lower()},
            {"field": "experience.name", "value": "0-2 years"},
        ]},
        "fields": {"include": ["title", "url_alias", "url", "source.name", "city.name", "date.closing", "body", "how_to_apply"]},
        "sort": ["date.created:desc"],
        "limit": 100,
    }
    data = fetch.get(f"https://api.reliefweb.int/v2/jobs?appname={quote(appname)}", method="POST",
                     json=body, check_robots=False).json()
    items = data.get("data") or []
    # Only the newest are sent when there are more than the limit.
    total = data.get("totalCount")
    adverts = Adverts(complete=isinstance(total, int) and total <= len(items))
    for item in items:
        fields = item.get("fields") or {}
        sources = fields.get("source") or []
        cities = [c.get("name") for c in fields.get("city") or [] if c.get("name")]
        adverts.append(Advert(
            title=fields.get("title") or "",
            url=fields.get("url_alias") or fields.get("url") or "",
            employer=sources[0].get("name") if sources else None,
            location=", ".join(cities) or None,
            deadline=_date((fields.get("date") or {}).get("closing")),
            description="\n\n".join(p for p in (fields.get("body"), fields.get("how_to_apply")) if p) or None,
        ))
    return adverts


# Careers pages ------------------------------------------------------------

class _PageReader(HTMLParser):
    """Collects links (address and text) and structured data from a page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self.structured: list[str] = []
        self._href: str | None = None
        self._text: list[str] = []
        self._in_json = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and attrs.get("href"):
            self._href, self._text = attrs["href"], []
        elif tag == "script" and (attrs.get("type") or "").lower() == "application/ld+json":
            self._in_json = True
            self.structured.append("")

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, re.sub(r"\s+", " ", "".join(self._text)).strip()))
            self._href = None
        elif tag == "script":
            self._in_json = False

    def handle_data(self, data):
        if self._in_json:
            self.structured[-1] += data
        elif self._href is not None:
            self._text.append(data)


def _job_postings(blob) -> list[dict]:
    """Every schema.org JobPosting in a JSON-LD block, however it's nested."""
    found = []
    if isinstance(blob, list):
        for item in blob:
            found += _job_postings(item)
    elif isinstance(blob, dict):
        kind = blob.get("@type")
        if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
            found.append(blob)
        for key in ("@graph", "itemListElement", "item"):
            if key in blob:
                found += _job_postings(blob[key])
    return found


def _place(posting: dict) -> str | None:
    places = posting.get("jobLocation") or []
    places = places if isinstance(places, list) else [places]
    names = []
    for place in places:
        address = (place or {}).get("address") or {}
        if isinstance(address, str):
            names.append(address)
        else:
            country = address.get("addressCountry")
            if isinstance(country, dict):
                country = country.get("name")
            names.append(", ".join(p for p in (address.get("addressLocality"), country) if isinstance(p, str) and p))
    return "; ".join(n for n in names if n) or None


def careers_page(source, fetch: Fetcher) -> list[Advert]:
    """
    Adverts on an employer's careers page: its structured job data if it has
    any, otherwise links that name student roles (or match the source's
    link_pattern option). Links that only name a kind of opening, such as
    "Internships", lead to a section of the site rather than an advert and
    are left out unless they match link_pattern.
    """
    page_url = source.address.strip()
    response = fetch.get(page_url)
    page = _PageReader()
    page.feed(response.text)
    base = response.url or page_url

    adverts = []
    for block in page.structured:
        try:
            postings = _job_postings(json.loads(block))
        except ValueError:
            continue
        for posting in postings:
            organisation = posting.get("hiringOrganization") or {}
            adverts.append(Advert(
                title=text_of(posting.get("title")) or "",
                url=urljoin(base, posting.get("url") or "") if posting.get("url") else base,
                employer=organisation.get("name") if isinstance(organisation, dict) else None,
                location=_place(posting),
                remote=posting.get("jobLocationType") == "TELECOMMUTE",
                deadline=_date(posting.get("validThrough")),
                description=text_of(posting.get("description")),
            ))
    if adverts:
        return adverts

    pattern = (source.options or {}).get("link_pattern")
    employer_words = {w.lower() for w in re.findall(r"\w+", f"{source.name or ''} {source.employer or ''}")}
    seen = set()
    for href, text in page.links:
        text = _link_text(text)
        url = urljoin(base, href).split("#")[0]
        if urlsplit(url).scheme not in ("http", "https") or url in seen or url.rstrip("/") == base.rstrip("/"):
            continue
        if not (8 <= len(text) <= 200):
            continue
        if not (STUDENT_ROLE.search(text) or (pattern and pattern in url)) or NOT_AN_ADVERT.search(text):
            continue
        if _only_a_heading(text, employer_words) and not (pattern and pattern in url):
            continue
        seen.add(url)
        adverts.append(Advert(title=text, url=url))
    return adverts


READERS = {
    "greenhouse": greenhouse,
    "lever": lever,
    "workable": workable,
    "reliefweb": reliefweb,
    "careers_page": careers_page,
}
