"""Recognising the same job advert from its address."""
import pytest

from app.jobs.service import advert_key

pytestmark = pytest.mark.unittest

ADVERT = "https://careers.example.co.ke/jobs/42"


@pytest.mark.parametrize("same", [
    "http://careers.example.co.ke/jobs/42",
    "https://www.careers.example.co.ke/jobs/42",
    "https://CAREERS.example.co.ke/jobs/42/",
    "https://careers.example.co.ke:443/jobs/42",
    "https://careers.example.co.ke/jobs/42?utm_source=linkedin&UTM_Campaign=x&gclid=1",
])
def test_addresses_that_lead_to_the_same_advert_match(same):
    assert advert_key(same) == advert_key(ADVERT)


@pytest.mark.parametrize("different", [
    "https://careers.example.co.ke/jobs/43",
    "https://careers.example.co.ke/Jobs/42",
    "https://other.example.co.ke/jobs/42",
    "https://careers.example.co.ke/jobs/42?role=2",
    "https://careers.example.co.ke/jobs/42#/role/2",
    "https://careers.example.co.ke:8443/jobs/42",
])
def test_addresses_that_lead_elsewhere_do_not(different):
    assert advert_key(different) != advert_key(ADVERT)


def test_the_order_of_the_query_does_not_matter():
    assert advert_key(f"{ADVERT}?a=1&b=2") == advert_key(f"{ADVERT}?b=2&a=1")
