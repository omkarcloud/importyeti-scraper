"""Offline tests for the /importyeti/* endpoint functions: what each one
slices from the cached page, what stays out, how a missing record reads. The
transport is replaced by the fixtures and the cache by a dict.

    python -m pytest importyeti/test_api.py -q
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from importyeti import api, fetch  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def body(name):
    path = os.path.join(FIXTURES, name)
    opener = gzip.open if name.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def site(monkeypatch):
    """The site, answered from the fixtures; `calls` lists what was fetched."""
    calls = []
    store = {}

    def cached_call(namespace, data, fn, ttl, **_kw):
        key = (namespace, json.dumps(data, sort_keys=True))
        if key not in store:
            store[key] = fn(**data)
        return store[key]

    def profile(kind, slug):
        calls.append(f"/{kind}/{slug}")
        pages = {("company", "apple"): "company_apple", ("company", "antigua-era-services"): "company_sparse",
                 ("supplier", "hon-hai-precision-industrial"): "supplier_hon_hai"}
        if (kind, slug) not in pages:
            raise fetch.ImportyetiNotFound(f"{kind} {slug} not found")
        return body(pages[(kind, slug)] + ".html.gz")

    def hs_code(path):
        calls.append(path)
        # the site's own paths: a code's full link answers; a bare code is redirected there for most
        # codes ("/hs-codes/851762") and answers 404 for some ("/hs-codes/851713")
        pages = {"/hs-codes/851762": "hs_code_851762",
                 "/hs-codes/851762-machines-for-the-reception-conversion": "hs_code_851762",
                 "/hs-codes/85-electrical-machinery-and-equipment-and": "hs_code_85",
                 "/hs-codes/851713-smartphones": "hs_code_851713_smartphones",
                 "/hs-codes/851762-machines-for-the-reception-conversion/china": "hs_code_851762_china"}
        if path not in pages:
            raise fetch.ImportyetiNotFound(f"HS code page {path} not found")
        return body(pages[path] + ".html.gz")

    def location(path):
        calls.append(path)
        pages = {"/location/supplier/china/country": "location_supplier_china",
                 "/location/company/united-states-of-america/country": "location_company_usa",
                 "/location/supplier/china/1796231-shanghai-shi": "location_supplier_shanghai"}
        if path not in pages:
            raise fetch.ImportyetiNotFound(f"location {path} not found")
        return body(pages[path] + ".html.gz")

    def search(query, kind=None, months=None, min_shipments=None, include_related=False, page=1):
        calls.append(("search", query, kind, months, min_shipments, include_related, page))
        return json.loads(body("search_apple.json" if query == "apple" else "search_no_result.json"))

    def address_search(query, kind=None, months=None, min_shipments=None, page=1):
        calls.append(("addresses", query, kind, months, min_shipments, page))
        return json.loads(body("search_addresses_apple.json" if page < 107 else "search_addresses_past_end.json"))

    def hs_search(query, page=1):
        calls.append(("hs_search", query, page))
        if query == "8517.13":
            return json.loads(body("hs_search_8517_13.json"))
        if query[:1].isdigit():
            return json.loads(body("hs_search_no_result.json"))
        return json.loads(body("hs_search_coffee.json" if page <= 5 else "hs_search_past_end.json"))

    def hs_list():
        calls.append("hs_list")
        return json.loads(body("hs_list.json.gz"))

    def suggestions(query, hs_codes=False):
        calls.append(("suggestions", query, hs_codes))
        return json.loads(body("suggestions_hs_coffee.json" if hs_codes else "suggestions_apple.json"))

    monkeypatch.setattr(api, "cached_call", cached_call)
    monkeypatch.setattr(fetch, "fetch_profile", profile)
    monkeypatch.setattr(fetch, "fetch_hs_code", hs_code)
    monkeypatch.setattr(fetch, "fetch_location", location)
    monkeypatch.setattr(fetch, "fetch_search", search)
    monkeypatch.setattr(fetch, "fetch_address_search", address_search)
    monkeypatch.setattr(fetch, "fetch_hs_search", hs_search)
    monkeypatch.setattr(fetch, "fetch_hs_list", hs_list)
    monkeypatch.setattr(fetch, "fetch_suggestions", suggestions)
    monkeypatch.setattr(config, "IMPORTYETI_UNSHOWN_FIELDS", False)
    return calls


def search(**params):
    data = {"query": "apple", "search_by": "name", "type": None, "active_within_months": None,
            "min_shipments": None, "include_related": None, "page": 1}
    data.update(params)
    return api.companies_search(**data)


def test_search_answer(site):
    answer = search()
    assert answer["query"] == "apple" and answer["search_by"] == "name" and answer["total_shipments"] == 35726
    assert len(answer["results"]) == 10 and answer["results"][0]["slug"] == "apple"
    # the site says 77 pages; signed out it serves 14
    assert answer["pagination"] == {"page": 1, "items_per_page": 10, "total_pages": 14, "total_count": 769}
    assert site == [("search", "apple", None, None, None, False, 1)]


def test_search_passes_its_filters_on(site):
    search(type="supplier", active_within_months=12, min_shipments=500, include_related=True, page=2)
    assert site == [("search", "apple", "supplier", 12, 500, True, 2)]


def test_name_search_past_page_14_is_an_empty_page_without_a_call(site):
    answer = search(page=15)
    assert answer["results"] == [] and answer["pagination"]["page"] == 15 and answer["pagination"]["total_pages"] is None
    assert site == []


def test_search_with_no_result(site):
    answer = search(query="zzqqxxyy")
    assert answer["results"] == [] and answer["pagination"]["total_pages"] == 0 and answer["pagination"]["total_count"] == 0


def test_address_search_keeps_the_site_s_page_count(site):
    answer = search(search_by="address", type="company", page=20)
    assert len(answer["results"]) == 10 and answer["total_shipments"] is None
    assert answer["pagination"] == {"page": 20, "items_per_page": 10, "total_pages": 106, "total_count": None}
    assert site == [("addresses", "apple", "company", None, None, 20)]
    assert search(search_by="address", page=200)["results"] == []


def test_details_and_shipments_share_one_page(site):
    details = api.company_details("apple")
    shipments = api.company_shipments("apple")
    assert site == ["/company/apple"]
    assert list(details)[:4] == ["slug", "name", "type", "link"] and details["name"] == "Apple"
    assert details["website"] == "apple.com" and list(details).index("other_websites") == list(details).index("website") + 1
    assert len(details["suppliers"]) == 50 and details["suppliers_count"] == 50 and "partners" not in details
    assert "customers" not in details and details["internal_suppliers_count"] == 5
    assert details["supplier_countries"][0]["country"] == "China" and details["supplier_hs_codes"]
    assert "shipments" not in details and details["recent_shipments_count"] == 50
    assert list(shipments) == ["slug", "name", "type", "link", "total_shipments", "first_shipment_date",
                               "last_shipment_date", "shipments_count", "shipments", "database_updated"]
    assert shipments["shipments_count"] == 50 and shipments["shipments"][0]["bill_of_lading"] == "GOLA156913307039"


def test_what_the_site_shows_nowhere_stays_out_until_switched_on(site, monkeypatch):
    details = api.company_details("apple")
    for key in api.UNSHOWN_FIELDS:
        assert key not in details
    assert "as_written" not in details["address"] and details["address"]["text"]
    assert "shipments_with_customs_value" not in api.company_shipments("apple")
    monkeypatch.setattr(config, "IMPORTYETI_UNSHOWN_FIELDS", True)
    details = api.company_details("apple")
    assert details["weekly_shipping_delays"] and details["recent_changes"]["new_shipments"] == 14
    assert "new_suppliers" in details["recent_changes"] and "new_partners" not in details["recent_changes"]
    assert details["address"]["as_written"].startswith("Ai Retail Hub")
    assert "shipments_with_customs_value" not in details
    assert len(api.company_shipments("apple")["shipments_with_customs_value"]) == 2


def test_supplier_details_name_its_customers(site):
    details = api.supplier_details("hon-hai-precision-industrial")
    assert details["type"] == "supplier" and len(details["customers"]) == 50 and details["customers_count"] == 50
    assert "suppliers" not in details and "customer_countries" in details and "internal_customers_count" in details
    shipments = api.supplier_shipments("hon-hai-precision-industrial")
    assert shipments["shipments"][0]["supplier"]["slug"] == "hon-hai-precision-industrial"
    assert site == ["/supplier/hon-hai-precision-industrial"]


def test_sparse_company(site):
    details = api.company_details("antigua-era-services")
    assert details["website"] is None and details["suppliers_count"] == 1 and details["recent_shipments_count"] == 1


def test_unknown_profile_says_where_to_look(site):
    with pytest.raises(fetch.ImportyetiNotFound) as caught:
        api.company_details("zzqqxxyy")
    assert "no company 'zzqqxxyy'" in str(caught.value) and "/importyeti/companies/search" in str(caught.value)
    assert "/importyeti/suppliers/details" in str(caught.value)
    with pytest.raises(fetch.ImportyetiNotFound, match="no supplier 'zzqqxxyy'"):
        api.supplier_shipments("zzqqxxyy")


def test_hs_search(site):
    answer = api.hs_codes_search(query="coffee", page=1)
    assert len(answer["results"]) == 10 and answer["results"][0]["hs_code"] == "0901.00"
    assert answer["pagination"] == {"page": 1, "items_per_page": 10, "total_pages": 5, "total_count": None}
    assert api.hs_codes_search(query="coffee", page=6)["results"] == []


def test_hs_list_whole_and_by_chapter(site):
    whole = api.hs_codes_list()
    assert whole["chapter"] is None and whole["codes_count"] == 7747 and len(whole["results"]) == 98
    chapter = api.hs_codes_list(chapter="85")
    assert chapter["chapter"] == "85" and len(chapter["results"]) == 1 and chapter["results"][0]["hs_code"] == "85"
    assert chapter["codes_count"] == 1 + sum(1 + len(h["children"]) for h in chapter["results"][0]["children"])
    assert site == ["hs_list"]                                    # one upstream call serves both
    with pytest.raises(fetch.ImportyetiNotFound, match="no HS chapter 77"):
        api.hs_codes_list(chapter="77")


def test_hs_code_details_asks_the_code_s_full_link_from_the_tree(site):
    record = api.hs_code_details("851762")
    assert record["hs_code"] == "8517.62" and record["total_shipments"] == 293682 and record["country"] is None
    assert site == ["hs_list", "/hs-codes/851762-machines-for-the-reception-conversion"]
    api.hs_code_details("85")
    assert site[-1] == "/hs-codes/85-electrical-machinery-and-equipment-and" and site.count("hs_list") == 1


def test_hs_code_details_of_a_code_the_tree_lacks_finds_its_page_through_the_search(site):
    # 8517.13 (Smartphones) is not in the site's HS tree and its bare path answers 404 (2026-12-02)
    record = api.hs_code_details("851713")
    assert record["hs_code"] == "8517.13" and record["description"] == "Smartphones"
    assert record["link"] == "https://www.importyeti.com/hs-codes/851713-smartphones"
    assert site == ["hs_list", ("hs_search", "8517.13", 1), "/hs-codes/851713-smartphones"]


def test_hs_code_details_falls_back_to_the_bare_code(site, monkeypatch):
    def refused():
        raise fetch.ImportyetiBlocked("refused")
    monkeypatch.setattr(fetch, "fetch_hs_list", refused)
    assert api.hs_code_details("851762")["hs_code"] == "8517.62"
    assert site == [("hs_search", "8517.62", 1), "/hs-codes/851762"]


@pytest.mark.parametrize("country", ["China", "china", " CHINA "])
def test_hs_code_details_of_one_country_reads_the_code_page_for_the_link(site, country):
    record = api.hs_code_details("851762", country=country.strip())
    assert record["country"] == "China" and record["total_shipments"] == 136236
    assert site == ["hs_list", "/hs-codes/851762-machines-for-the-reception-conversion",
                    "/hs-codes/851762-machines-for-the-reception-conversion/china"]


def test_hs_code_details_unknown_code_and_country(site):
    with pytest.raises(fetch.ImportyetiNotFound, match="no HS code 9999.99"):
        api.hs_code_details("999999")
    with pytest.raises(fetch.ImportyetiNotFound) as caught:
        api.hs_code_details("851762", country="Atlantis")
    assert "no shipments from 'Atlantis'" in str(caught.value)
    # largest first, whatever order the page lists them in (it has Republic of Korea and Israel before Taiwan)
    assert "countries: China, Taiwan, Vietnam, Hong Kong, Malaysia, Singapore, Thailand, " in str(caught.value)


def test_location_details(site):
    china = api.location_details("china")
    assert china["name"] == "China" and china["party_type"] == "supplier"
    usa = api.location_details("united-states-of-america", type="company")
    assert usa["party_type"] == "company"
    shanghai = api.location_details("/location/supplier/china/1796231-shanghai-shi")
    assert shanghai["name"] == "Shanghai Shi"
    assert site == ["/location/supplier/china/country", "/location/company/united-states-of-america/country",
                    "/location/supplier/china/1796231-shanghai-shi"]
    with pytest.raises(fetch.ImportyetiNotFound, match="no location page"):
        api.location_details("/location/supplier/china/1-nowhere")


def test_suggestions_pick_names_or_codes_like_the_site_s_search_box(site):
    names = api.companies_suggestions(query="appl", type=None)
    assert names["type"] == "company" and names["results"][0]["suggestion"] == "Apple Tree International"
    codes = api.companies_suggestions(query="0901", type=None)
    assert codes["type"] == "hs_code" and codes["results"][0]["hs_code"] == "0901.12"
    api.companies_suggestions(query="coffee", type="hs_code")
    api.companies_suggestions(query="8517.6", type=None)
    api.companies_suggestions(query="3m", type="company")
    assert site == [("suggestions", "appl", False), ("suggestions", "0901", True), ("suggestions", "coffee", True),
                    ("suggestions", "8517.6", True), ("suggestions", "3m", False)]


def test_suggestions_for_a_query_with_no_term_make_no_call(site):
    # the term sent is the query without "/": for "/" alone there is none, and /api/autocomplete/ is no suggestion call
    assert api.companies_suggestions(query="/", type=None) == {"query": "/", "type": "company", "results": []}
    assert api.companies_suggestions(query="//", type="hs_code")["results"] == []
    assert site == []
