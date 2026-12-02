"""Offline tests for the ImportYeti parsers and reference resolvers: every
parser against every fixture (a full record, a sparse one, a page with no
record).

    python -m pytest importyeti/test_parsers.py -q
"""
import gzip
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from importyeti import parsers, refs  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NO_RECORD_PAGES = ("company_not_found", "hs_code_not_found", "location_not_found", "limit_wall", "challenge_429")


def raw(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return json.load(f)


def page(name):
    with gzip.open(os.path.join(FIXTURES, name + ".html.gz"), "rt", encoding="utf-8") as f:
        return f.read()


def packed(name):
    with gzip.open(os.path.join(FIXTURES, name + ".json.gz"), "rt", encoding="utf-8") as f:
        return json.load(f)


def walk(value):
    """Every (key, value) pair anywhere inside a parsed answer."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield key, item
            yield from walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item)


def assert_clean(record):
    """The response rules every answer keeps: snake_case keys, no `url`, no empty text, no site
    path left where a link belongs, ISO dates."""
    for key, value in walk(record):
        assert re.match(r"^[a-z][a-z0-9_]*$", key), key
        assert key != "url" and not key.endswith("_url"), key
        if isinstance(value, str):
            assert value.strip() and value not in ("N/A", parsers.UNNAMED, parsers.REMOVED), (key, value)
            assert not value.startswith("$"), (key, value)            # a flight reference left unresolved
        if key == "link" or key.endswith("_link"):
            assert value is None or value.startswith("https://"), (key, value)
        if key.endswith("_date") or key in ("database_updated", "quarter_start", "week_start"):
            assert value is None or ISO_DATE.match(value), (key, value)


# ---- search --------------------------------------------------------------------------

def test_search_rows():
    parsed = parsers.parse_search(raw("search_apple.json"))
    assert parsed["total_count"] == 769 and parsed["total_pages"] == 77 and parsed["total_shipments"] == 35726
    assert len(parsed["results"]) == 10
    assert parsed["results"][0] == {
        "name": "Apple", "slug": "apple", "type": "company", "link": "https://www.importyeti.com/company/apple",
        "address": "568 Aldi Blvd, Mount Juliet, Tn 37122, Us", "country_code": "US", "total_shipments": 2611,
        "most_recent_shipment_date": "2026-11-22", "other_addresses_count": 93, "other_names_count": 5}
    assert {row["type"] for row in parsed["results"]} == {"company", "supplier"}
    supplier = next(row for row in parsed["results"] if row["type"] == "supplier")
    assert supplier["link"] == f"https://www.importyeti.com/supplier/{supplier['slug']}"
    assert_clean(parsed)


def test_search_dates_are_read_day_first():
    parsed = parsers.parse_search({"searchResults": [{"title": "X", "url": "company/x", "mostRecentShipment": "02/12/2022"}]})
    assert parsed["results"][0]["most_recent_shipment_date"] == "2022-12-02"


def test_search_without_rows():
    empty = parsers.parse_search(raw("search_no_result.json"))
    assert empty == {"results": [], "total_count": 0, "total_pages": 0, "total_shipments": 0}
    past = parsers.parse_search(raw("search_past_end.json"))            # no totalPages in this answer
    assert past["results"] == [] and past["total_pages"] is None and past["total_count"] == 0
    assert parsers.parse_search(None)["results"] == [] and parsers.parse_search([])["results"] == []


def test_address_search_has_no_hit_count():
    parsed = parsers.parse_search(raw("search_addresses_apple.json"))
    assert len(parsed["results"]) == 10 and parsed["total_pages"] == 106
    assert parsed["total_count"] is None and parsed["total_shipments"] is None
    assert "Apple" in parsed["results"][0]["address"]
    past = parsers.parse_search(raw("search_addresses_past_end.json"))
    assert past["results"] == [] and past["total_pages"] == 106
    assert_clean(parsed)


def test_hs_search():
    parsed = parsers.parse_hs_search(raw("hs_search_coffee.json"))
    assert parsed["total_pages"] == 5 and len(parsed["results"]) == 10
    first = parsed["results"][0]
    assert first["hs_code"] == "0901.00" and first["total_shipments"] == 475
    assert first["link"] == "https://www.importyeti.com/hs-codes/090100-coffee-whether-or-not-roasted-or"
    assert first["description"].startswith("Coffee, whether or not roasted")
    assert first["full_description"].startswith("Coffee, tea, maté and spices")
    assert parsers.parse_hs_search(raw("hs_search_past_end.json")) == {"results": [], "total_pages": 5}
    assert parsers.parse_hs_search(raw("hs_search_no_result.json")) == {"results": [], "total_pages": 0}
    assert_clean(parsed)


def test_hs_list_is_unpacked_into_a_tree():
    tree = parsers.parse_hs_list(packed("hs_list"))

    def count(nodes):
        return sum(1 + count(node["children"]) for node in nodes)

    def codes(nodes):
        for node in nodes:
            yield node["hs_code"]
            yield from codes(node["children"])
    # 98 chapters, 1,256 headings, 6,393 codes; the site's 71 empty entries ({"childCodes": []}) are left out
    assert len(tree) == 98 and count(tree) == 7747
    assert all(codes(tree)) and sorted({len(code.replace(".", "")) for code in codes(tree)}) == [2, 4, 6]
    assert tree[0]["hs_code"] == "01" and tree[0]["description"] == "Live animals"
    assert tree[0]["link"] == "https://www.importyeti.com/hs-codes/01-live-animals"
    heading = tree[0]["children"][0]
    assert heading["hs_code"] == "0101" and heading["children"][0]["hs_code"] == "0101.00"
    assert isinstance(tree[0]["shipments"], int) and tree[0]["shipments"] > 100000
    assert parsers.parse_hs_list({}) == [] and parsers.parse_hs_list({"data": "junk"}) == []
    assert_clean(tree)


def test_suggestions():
    names = parsers.parse_suggestions(raw("suggestions_apple.json"))
    assert len(names) == 5
    assert names[0] == {"suggestion": "Apple Tree International", "type": "company", "hs_code": None, "description": None}
    codes = parsers.parse_suggestions(raw("suggestions_hs_coffee.json"))
    assert codes[0]["type"] == "hs_code" and codes[0]["hs_code"] == "0901.12"
    assert codes[0]["description"].startswith("Coffee, tea, maté, and spices")
    assert all(re.match(r"^\d{4}\.\d{2}$", row["hs_code"]) for row in codes)
    assert parsers.parse_suggestions(raw("suggestions_none.json")) == [] and parsers.parse_suggestions(None) == []


# ---- profiles ------------------------------------------------------------------------

@pytest.fixture(scope="module")
def apple():
    return parsers.parse_profile(page("company_apple"))


def test_company_profile_identity_and_totals(apple):
    assert (apple["slug"], apple["name"], apple["type"]) == ("apple", "Apple", "company")
    assert apple["link"] == "https://www.importyeti.com/company/apple"
    assert apple["also_known_as"] == ["Apple Aps", "Apple Canada", "Apple Canada Inc", "Apple Inc", "Apple Inc Canada"]
    assert apple["website"] == "apple.com" and apple["other_websites"] == []
    assert apple["country_code"] == "US" and apple["total_shipments"] == 2611 and apple["shipments_last_12_months"] == 22
    assert apple["first_shipment_date"] == "2015-02-22" and apple["last_shipment_date"] == "2026-11-22"
    assert apple["database_updated"] == "2026-11-18"                     # the one month-first date of the record
    assert apple["quarterly_growth"] == {"months": ["2026-11", "2026-10", "2026-09"], "shipments_change": 15,
                                         "percent_change": 750}
    assert apple["estimated_shipping_cost_usd"] == 2053818.47 and apple["shipping_cost_coverage_percent"] == 32.4
    assert apple["avg_teu_per_shipment"]["last_12_months"] == 3.64
    assert apple["avg_teu_per_shipment"]["months_13_to_24"] == 1.89
    assert apple["top_hs_chapters"][0] == {"chapter": "84", "description": "Boilers/machinery", "shipments": 593}
    assert apple["is_on_forced_labor_list"] is False and apple["has_internal_shipments"] is True
    assert_clean(apple)


def test_company_profile_address(apple):
    address = apple["address"]
    assert address["text"] == "568 Aldi Blvd, Mount Juliet, Tn 37122, Us" and address["country_code"] == "US"
    assert address["as_written"].startswith("Ai Retail Hub Central")
    assert address["location_link"].endswith("/district/4643336-mount-juliet")
    assert [area["name"] for area in address["areas"]] == ["Tennessee", "Wilson County", "Mount Juliet"]
    assert address["areas"][0] == {
        "name": "Tennessee", "type": "State", "latitude": 35.75035, "longitude": -86.25027,
        "link": "https://www.importyeti.com/location/company/united-states-of-america/state/4662168-tennessee"}


def test_company_profile_partners(apple):
    assert len(apple["partners"]) == 50
    first = apple["partners"][0]
    assert first["name"] == "Hon Hai Precision Industrial" and first["type"] == "supplier"
    assert first["slug"] == "hon-hai-precision-industrial"
    assert first["link"] == "https://www.importyeti.com/supplier/hon-hai-precision-industrial"
    assert first["shipments"] == 935 and first["shipments_last_12_months"] == 0
    assert first["weight_kg"] == 3662083 and first["teu"] == 1627 and first["country_code"] == "CN"
    assert first["hs_codes"] == ["8504.40", "8517.62", "8471.30", "8544.42", "8473.30"]
    assert first["hs_chapters"][0]["chapter"] == "85" and first["hs_chapters"][0]["shipments_percent"] == 60.43
    assert first["top_trading_partners"][0] == {"name": "Amazon Com Services", "shipments": 1857,
                                                "shipments_last_12_months": 658}
    assert first["is_internal"] is False and first["is_on_forced_labor_list"] is False
    assert first["quarterly_shipments"][0] == {"quarter_start": "2015-04-01", "shipments": 4, "weight_kg": 7223, "teu": 7}
    # every code a partner row names is described once, in the index
    index = {row["hs_code"]: row for row in apple["partner_hs_codes"]}
    assert set(first["hs_codes"]) <= set(index)
    assert index["8504.40"]["link"] == "https://www.importyeti.com/hs-codes/850440-static-converters"


def test_company_profile_breakdowns(apple):
    assert apple["partner_countries"][0] == {"country": "China", "continent": "Asia", "shipments": 2431,
                                             "link": "https://www.importyeti.com/location/supplier/china/country"}
    assert apple["partner_continents"][0] == {"continent": "Asia", "shipments": 2569}
    chapter = apple["hs_codes"][0]
    assert chapter["hs_code"] == "85" and chapter["children"][0]["hs_code"] == "8517"
    assert chapter["children"][0]["children"][0]["hs_code"] == "8517.62"
    assert apple["hts_codes"][0]["hts_code"] == "8504.40.9999"
    assert apple["hts_codes"][0]["most_recent_shipment_date"] == "2019-07-26"
    carrier = apple["carriers"][0]
    assert carrier["scac_code"] == "FTNV" and carrier["shipments"] == 1767
    assert carrier["service_types"][0] == {"service_type": "HH", "shipments": 1162, "percent": 65.76}
    assert apple["carriers_by_country"][0]["country"] == "China" and len(apple["carriers_by_country"]) == 10
    assert apple["carrier_diversity"] == 1.23 and apple["carrier_diversity_normalized"] == 0.34
    assert apple["containers"][0]["type"] == "45G0" and apple["containers"][0]["containers"] == 619
    assert apple["container_loads"] == [{"load_type": "LCL", "shipments": 192, "percent": 7.35},
                                        {"load_type": "FCL", "shipments": 2419, "percent": 92.65}]
    assert {"bill_type": "House FROB", "shipments": 48} in apple["bill_types"]
    lane = apple["trade_lanes"][0]
    assert lane["exit_port"] == "Hong Kong" and lane["entry_port"] == "Los Angeles, California"
    assert lane["exit_port_link"] == "https://www.importyeti.com/ports/loading/58201"
    assert lane["shipments"] == 620 and lane["estimated_shipping_cost_usd"] == 542792
    notify = apple["notify_parties"]
    assert notify["shipments"] == 495 and notify["internal_percent"] == 91.11 and len(notify["parties"]) == 15
    assert notify["parties"][0]["name"] == "Apple" and notify["parties"][0]["is_internal"] is True
    assert len(apple["other_addresses"]) == 93
    assert apple["other_addresses"][0]["link"].endswith("/addresses/company/100-goodman-drive-carlisle-pa-17013-us")
    assert apple["product_tags"][0] == {"name": "puter", "shipments": 616, "link": "https://www.importyeti.com/tags/puter"}
    assert apple["trademarks"] == [{"name": "Apple", "trademarks_count": 1620,
                                    "link": "https://trademarkfetch.com/company/apple"}]
    assert apple["mexico_profiles"][0]["link"] == "https://www.importyeti.com/mx/company/apple"
    assert apple["confidentiality_periods"][0] == {"start_date": "2019-07-01", "end_date": "2023-08-01"}
    assert apple["charts"]["imports_per_country"].endswith("apple-imports-per-country.png")


def test_company_profile_monthly_series_is_resolved_from_its_reference(apple):
    series = apple["monthly_shipments"]
    assert len(series) == 118 and series[0] == {
        "month": "2015-02", "shipments": 2, "weight_kg": 20600, "teu": 2, "china_shipments": 0,
        "china_weight_kg": 0, "china_teu": 0}
    assert [row["month"] for row in series] == sorted(row["month"] for row in series)


def test_company_shipments(apple):
    assert len(apple["shipments"]) == 50
    first = apple["shipments"][0]
    assert first["bill_of_lading"] == "GOLA156913307039" and first["master_bill_of_lading"] == "HLCUSHA2609HDKI7"
    assert first["house_bill_of_lading"] == "GOLA156913307039" and first["bill_type_code"] == "HF"
    assert first["link"] == "https://www.importyeti.com/us-bill-of-ladings/GOLA156913307039"
    assert first["arrival_date"] == "2026-11-22"
    assert first["supplier"] == {
        "name": "Modern Space Design Co Ltd", "slug": "modern-space-design-decoration",
        "link": "https://www.importyeti.com/supplier/modern-space-design-decoration",
        "address": "1199 Songfu Road Shanghai 201706 Cn", "city": "Shanghai Shi",
        "city_link": "https://www.importyeti.com/location/supplier/china/1796231-shanghai-shi",
        "country": "China", "country_code": "CN",
        "country_link": "https://www.importyeti.com/location/supplier/china/country"}
    assert first["company"]["name"] == "Apple" and first["company"]["slug"] == "apple"
    assert first["company"]["address"] == "120 Bremner Blvd Toronto On M5J0A8 Ca" and first["company"]["country_code"] == "CA"
    assert first["weight_kg"] == 18197 and first["quantity"] == 73 and first["quantity_unit"] == "PKG"
    assert first["containers"] == 4 and first["estimated_shipping_cost_usd"] == 35314.96
    assert first["shipping_route"] == "Asia,Pacific"


def test_what_the_page_does_not_show_is_parsed_too(apple):
    valued = apple["shipments_with_customs_value"]
    assert len(valued) == 2 and valued[0]["customs_value_usd"] == 75753 and valued[0]["arrival_date"] == "2017-03-21"
    assert valued[0]["bill_type"] == "House FROB" and valued[0]["supplier"]["name"] == "Cap Design Spa"
    assert apple["weekly_shipping_delays"][0] == {"week_start": "2025-01-06", "average_delay": 2}
    assert apple["recent_changes"]["new_shipments"] == 14


def test_a_website_is_a_domain_or_null():
    assert parsers._domain("apple.com") == "apple.com" and parsers._domain(" www.wal-mart.com ") == "www.wal-mart.com"
    assert parsers._domain("tes") is None and parsers._domain("apple .com") is None and parsers._domain(".com") is None
    assert parsers._domain("") is None and parsers._domain(None) is None and parsers._domain(42) is None
    assert parsers._domain("sea.samsung.") is None and parsers._domain("samsung.c") is None
    assert parsers._domain("samsung.co") == "samsung.co"


def test_websites_cut_short_by_the_site_give_way_to_the_whole_domain():
    # Samsung Electronics America as the site lists it (2026-12-02), after _domain dropped
    # 'sea.samsung.', 'samsung.c' and 'sea.samsung.c'.
    listed = [{"website": "sea.samsung.com", "mentions": 222}, {"website": "samsung.co", "mentions": 38},
              {"website": "partner.sea.samsung.com", "mentions": 11}, {"website": "samsung.com", "mentions": 10734},
              {"website": "partner.samsu", "mentions": 8}, {"website": "partner.samsung.com", "mentions": 1},
              {"website": "partner.sea.samsung.co", "mentions": 1}, {"website": "lowes.com", "mentions": 3}]
    website, whole = parsers._websites("sea.samsung.co", listed)
    assert website == "sea.samsung.com"
    assert [item["website"] for item in whole] == ["sea.samsung.com", "partner.sea.samsung.com", "samsung.com",
                                                   "partner.samsung.com", "lowes.com"]
    # a domain followed by more labels is another domain, and a website nobody continues stays
    website, whole = parsers._websites("foo.com", [{"website": "foo.com.cn", "mentions": 4}])
    assert website == "foo.com" and whole == [{"website": "foo.com.cn", "mentions": 4}]
    assert parsers._websites(None, []) == (None, [])


def test_largest_profile_resolves_its_other_websites():
    walmart = parsers.parse_profile(page("company_walmart"))
    assert walmart["slug"] == "wal-mart" and walmart["name"] == "Wal Mart" and walmart["total_shipments"] == 603252
    assert walmart["website"] == "wal-mart.com"
    assert walmart["other_websites"][0] == {"website": "walmart.com", "mentions": 41} and len(walmart["other_websites"]) == 4
    assert len(walmart["also_known_as"]) == 251 and len(walmart["mexico_profiles"]) == 9
    assert walmart["partners"][0]["name"] is None                       # the site's "Missing in source document" row
    assert walmart["partners"][0]["shipments"] == 112512 and walmart["partners"][0]["country_code"] == "CN"
    assert walmart["recent_changes"]["new_partners"][0] == {"name": "Maersk Viet Nam", "country": "Hong Kong",
                                                            "country_code": "HK"}
    assert len(walmart["shipments_with_customs_value"]) == 50
    assert_clean(walmart)


def test_sparse_company():
    sparse = parsers.parse_profile(page("company_sparse"))
    assert sparse["slug"] == "antigua-era-services" and sparse["name"] == "Antigua Era Services"
    assert sparse["website"] is None and sparse["other_websites"] == [] and sparse["also_known_as"] == []
    assert sparse["address"]["areas"] == [] and sparse["address"]["as_written"] is None
    assert sparse["total_shipments"] == 1 and len(sparse["partners"]) == 1 and len(sparse["shipments"]) == 1
    assert sparse["hts_codes"] == [] and sparse["trademarks"] == [] and sparse["mexico_profiles"] == []
    assert sparse["notify_parties"]["parties"] == [] and sparse["confidentiality_periods"] == []
    assert sparse["quarterly_growth"]["percent_change"] is None
    assert_clean(sparse)


def test_supplier_profile_lists_customers():
    supplier = parsers.parse_profile(page("supplier_hon_hai"))
    assert supplier["slug"] == "hon-hai-precision-industrial" and supplier["type"] == "supplier"
    assert supplier["link"] == "https://www.importyeti.com/supplier/hon-hai-precision-industrial"
    assert supplier["website"] == "foxconn.com" and supplier["total_shipments"] == 36440
    assert supplier["address"]["country_code"] == "TW" and supplier["address"]["location_link"]
    assert supplier["partners"][0]["type"] == "company"
    assert supplier["partners"][0]["link"] == "https://www.importyeti.com/company/hon-hai-precision-industrial"
    first = supplier["shipments"][0]
    # on a supplier's page the bill names the customer; the supplier is the page's own
    assert first["supplier"]["slug"] == "hon-hai-precision-industrial" and first["supplier"]["name"] == supplier["name"]
    assert first["company"]["name"] == "Jusda Supply Chain Management Corpo"
    assert first["company"]["link"] == "https://www.importyeti.com/company/jusda-supply-chain-management-corpo"
    assert first["company"]["city"] == "Walnut" and first["estimated_shipping_cost_usd"] is None
    assert supplier["trademarks"] == [] and supplier["mexico_profiles"] == [] and supplier["recent_changes"] is None
    assert_clean(supplier)


def test_sparse_supplier_keeps_removed_values_null():
    sparse = parsers.parse_profile(page("supplier_sparse"))
    assert sparse["slug"] == "doneld-phillip" and sparse["name"] == "Doneld Phillip" and sparse["total_shipments"] == 1
    bill = sparse["shipments"][0]
    assert bill["product_description"] is None and bill["company"]["address"] is None      # "[Sensitive information removed]"
    assert bill["company"]["name"] is None and bill["company"]["country_code"] == "US"
    assert sparse["partners"][0]["name"] is None and sparse["partners"][0]["link"] is None
    assert_clean(sparse)


@pytest.mark.parametrize("name", NO_RECORD_PAGES)
def test_a_page_without_a_record_parses_to_none(name):
    html = page(name)
    assert parsers.parse_profile(html) is None
    assert parsers.parse_hs_code(html) is None
    assert parsers.parse_location(html) is None
    assert parsers.parse_profile("") is None and parsers.parse_hs_code(None) is None


# ---- HS codes ------------------------------------------------------------------------

def test_hs_code_page():
    code = parsers.parse_hs_code(page("hs_code_851762"))
    assert code["hs_code"] == "8517.62" and code["slug"] == "851762-machines-for-the-reception-conversion"
    assert code["link"] == "https://www.importyeti.com/hs-codes/851762-machines-for-the-reception-conversion"
    assert code["country"] is None and code["country_slug"] is None
    assert code["description"].startswith("Machines for the reception, conversion and transmission")
    assert code["full_description"].startswith("Electrical machinery and equipment")
    assert code["total_shipments"] == 293682 and code["total_weight_kg"] == 343696113836 and code["total_teu"] == 16377225
    assert code["first_shipment_date"] == "2015-01-01" and code["last_shipment_date"] == "2026-11-18"
    assert [line["hs_code"] for line in code["tariff_lines"]] == ["8517.62", "8517.62.0010", "8517.62.0020", "8517.62.0090"]
    assert code["tariff_lines"][0]["tariff"] == "Free"
    assert len(code["companies"]) == 50 and len(code["suppliers"]) == 50
    netgear = code["companies"][1]
    assert netgear["name"] == "Netgear" and netgear["type"] == "company" and netgear["shipments"] == 4885
    assert netgear["shipments_last_12_months"] == 294 and netgear["is_top"] is True and netgear["is_new"] is False
    assert code["supplier_countries"][0]["country"] == "China" and len(code["supplier_countries"]) == 188
    china = code["country_pages"][0]
    assert china == {"country": "China", "shipments": 136236,
                     "link": "https://www.importyeti.com/hs-codes/851762-machines-for-the-reception-conversion/china"}
    assert code["entry_ports"][0] == {"port": "Los Angeles, California", "latitude": 33.7315, "longitude": -118.265,
                                      "shipments": 102538}
    assert code["exit_ports"][0]["port"] == "Yantian" and len(code["port_pairs"]) == 692
    assert code["port_pairs"][0] == {"exit_port": "Shanghai", "exit_port_country": "China", "entry_port": "Tacoma, Washington"}
    assert code["container_types"][0] == {"type": "45G0", "containers": 92132}
    assert code["monthly_shipments"][0] == {"month": "2015-01", "shipments": 1326, "weight_kg": 14944310, "teu": 2666,
                                            "companies": 483, "suppliers": 503}
    bill = code["shipments"][0]
    assert bill["supplier"]["name"] == "Benchmark Electronics Thailand Pcl" and bill["supplier"]["country_code"] == "TH"
    assert bill["company"]["slug"] == "iridium-satellite-l-l-c" and bill["company"]["name"] is None
    assert code["database_updated"] == "2026-11-18"
    assert_clean(code)


def test_hs_code_page_of_a_newer_code():
    smartphones = parsers.parse_hs_code(page("hs_code_851713_smartphones"))
    assert smartphones["hs_code"] == "8517.13" and smartphones["description"] == "Smartphones"
    assert smartphones["link"] == "https://www.importyeti.com/hs-codes/851713-smartphones"
    assert smartphones["total_shipments"] == 3153 and len(smartphones["companies"]) == 50
    assert smartphones["companies"][0]["name"] == "Samsung Electronics America Incorpo"
    assert smartphones["database_updated"] == "2026-11-18"
    assert_clean(smartphones)


def test_bills_of_a_page_take_the_importer_name_from_its_company_table():
    # the bills of an HS code or a location give the US importer by its link only; the page's own
    # company table names it when it lists the same slug
    smartphones = parsers.parse_hs_code(page("hs_code_851713_smartphones"))
    bill = smartphones["shipments"][0]
    assert bill["company"]["slug"] == "samsung-electronics-mexico-s-a-de"
    assert bill["company"]["name"] == "Samsung Electronics Mexico S A De"
    assert all(bill["company"]["name"] for bill in smartphones["shipments"])
    code = parsers.parse_hs_code(page("hs_code_851762"))
    assert code["shipments"][0]["company"]["name"] is None            # Iridium is not in the page's top 50
    assert sum(1 for bill in code["shipments"] if bill["company"]["name"]) == 37
    china = parsers.parse_location(page("location_supplier_china"))  # its table holds suppliers
    assert not any(bill["company"]["name"] for bill in china["shipments"])


def test_hs_search_of_one_code():
    parsed = parsers.parse_hs_search(raw("hs_search_8517_13.json"))
    assert [(row["hs_code"], row["description"]) for row in parsed["results"]] == [("8517.13", "Smartphones")]
    assert parsed["results"][0]["link"] == "https://www.importyeti.com/hs-codes/851713-smartphones"


def test_hs_chapter_page_has_no_tariff_lines():
    chapter = parsers.parse_hs_code(page("hs_code_85"))
    assert chapter["hs_code"] == "85" and chapter["tariff_lines"] == [] and chapter["total_shipments"] == 9420941
    assert chapter["link"] == "https://www.importyeti.com/hs-codes/85-electrical-machinery-and-equipment-and"
    assert len(chapter["party_hs_codes"]) == 94 and len(chapter["supplier_countries"]) == 244
    assert_clean(chapter)


def test_hs_code_page_of_one_country():
    code = parsers.parse_hs_code(page("hs_code_851762_china"))
    assert code["hs_code"] == "8517.62" and code["country"] == "China" and code["country_slug"] == "china"
    assert code["link"].endswith("/hs-codes/851762-machines-for-the-reception-conversion/china")
    assert code["total_shipments"] == 136236                      # the whole code has 293,682
    assert [row["country"] for row in code["supplier_countries"]] == ["China"]
    assert code["country_pages"] == [] and code["database_updated"] is None
    # this page sends its map as it is, not packed
    assert len(code["port_pairs"]) == 160 and len(code["entry_ports"]) == 24 and code["exit_ports"][0]["shipments"] > 0
    assert len(code["suppliers"]) == 50 and all(row["country_code"] in ("CN", None) for row in code["suppliers"])
    assert_clean(code)


# ---- locations -----------------------------------------------------------------------

def test_country_page():
    china = parsers.parse_location(page("location_supplier_china"))
    assert china["name"] == "China" and china["type"] == "Country" and china["party_type"] == "supplier"
    assert china["link"] == "https://www.importyeti.com/location/supplier/china/country"
    assert china["country_code"] == "CN" and china["latitude"] == 35.86166 and china["parents"] == []
    assert china["total_shipments"] == 64878568 and len(china["parties"]) == 50 and len(china["shipments"]) == 50
    assert china["parties"][0]["type"] == "supplier" and china["parties"][0]["link"].startswith("https://www.importyeti.com/supplier/")
    assert len(china["area_locations"]) == 250                    # a country's page lists every country
    assert {"name": "China", "is_current": True}.items() <= china["nearby_locations"][0].items()
    assert china["hs_codes"][0]["children"] and china["trade_lanes"][0]["shipments"] > 0
    assert china["database_updated"] == "2026-11-18"
    assert_clean(china)


def test_city_page_has_parents_and_sub_areas():
    shanghai = parsers.parse_location(page("location_supplier_shanghai"))
    assert shanghai["name"] == "Shanghai Shi" and shanghai["type"] is None and shanghai["geo_code"] == "1796231"
    assert shanghai["parents"] == [{"name": "China", "type": "Country",
                                    "link": "https://www.importyeti.com/location/supplier/china/country"}]
    assert shanghai["total_shipments"] == 6993579 and shanghai["total_teu"] == 23598808
    assert len(shanghai["area_locations"]) == 31 and shanghai["area_locations"][0]["name"] == "Jiangsu Sheng"
    assert shanghai["exit_ports"][0]["port"] == "Shanghai" and len(shanghai["port_pairs"]) == 438
    assert_clean(shanghai)


def test_company_side_of_a_location():
    usa = parsers.parse_location(page("location_company_usa"))
    assert usa["party_type"] == "company" and usa["country_code"] == "US" and usa["total_shipments"] == 153848919
    assert usa["parties"][0]["type"] == "company" and usa["parties"][0]["name"] == "Expeditors International Of Washing"
    assert usa["shipments"][0]["supplier"]["slug"] == "northwestern-selecta"
    assert usa["shipments"][0]["company"]["slug"] == "the-bistro"
    assert_clean(usa)


# ---- reference resolvers -------------------------------------------------------------

def test_resolve_company_and_supplier():
    assert refs.resolve_company("apple") == "apple" and refs.resolve_company("Apple") == "apple"
    assert refs.resolve_company("Wal Mart") == "wal-mart" and refs.resolve_company("Hon Hai Precision Industrial") == "hon-hai-precision-industrial"
    assert refs.resolve_company("https://www.importyeti.com/company/apple?x=1") == "apple"
    assert refs.resolve_company("importyeti.com/company/Wal-Mart") == "wal-mart"
    # a scheme and a host are read in any case: a link is never taken for a name
    assert refs.resolve_company("Https://WWW.ImportYeti.com/company/apple") == "apple"
    assert refs.resolve_company("WWW.ImportYeti.com/company/apple") == "apple"
    assert refs.resolve_company("company/apple") == "apple" and refs.resolve_company("/company/apple") == "apple"
    assert refs.resolve_company("Apple Industries / Faceplace Photo") == "apple-industries-faceplace-photo"
    assert refs.resolve_supplier("https://www.importyeti.com/supplier/hon-hai-precision-industrial") == "hon-hai-precision-industrial"
    assert refs.resolve_supplier("supplier/apple-fashion") == "apple-fashion"
    for bad in ("https://example.com/company/apple", "HTTPS://EXAMPLE.COM/company/apple",
                "https://www.importyeti.com/hs-codes/85", "!!!"):
        with pytest.raises(ValueError):
            refs.resolve_company(bad)
    with pytest.raises(ValueError, match="supplier link"):
        refs.resolve_company("https://www.importyeti.com/supplier/foxconn")
    with pytest.raises(ValueError, match="company link"):
        refs.resolve_supplier("https://www.importyeti.com/company/apple")


def test_resolve_hs_code():
    for value in ("851762", "8517.62", " 8517.62 ", "8517.62.0090", "8517620090",
                  "https://www.importyeti.com/hs-codes/851762-machines-for-the-reception-conversion",
                  "https://www.importyeti.com/hs-codes/851762-machines-for-the-reception-conversion/china"):
        assert refs.resolve_hs_code(value) == "851762", value
    assert refs.resolve_hs_code("85") == "85" and refs.resolve_hs_code("8517") == "8517"
    assert refs.resolve_hs_code("hs-codes/85-electrical-machinery-and-equipment-and") == "85"
    for bad in ("8", "851", "85176", "coffee", "https://example.com/hs-codes/85", "https://www.importyeti.com/company/apple"):
        with pytest.raises(ValueError):
            refs.resolve_hs_code(bad)
    assert refs.hs_code_dotted("851762") == "8517.62" and refs.hs_code_dotted("8517") == "8517" and refs.hs_code_dotted("85") == "85"


def test_resolve_location():
    assert refs.resolve_location("China") == "china" and refs.resolve_location("united states of america") == "united-states-of-america"
    assert refs.resolve_location("USA") == "united-states-of-america" and refs.resolve_location("South Korea") == "republic-of-korea"
    assert refs.resolve_location("Viet Nam") == "vietnam" and refs.resolve_location("UK") == "united-kingdom"
    link = "https://www.importyeti.com/location/supplier/china/1796231-shanghai-shi"
    assert refs.resolve_location(link) == "/location/supplier/china/1796231-shanghai-shi"
    assert refs.resolve_location("/location/company/united-states-of-america/state/5332921-california") == \
        "/location/company/united-states-of-america/state/5332921-california"
    # /location/supplier/vietnam answers HTTP 200 with an empty page: a link must name its place
    for bad in ("Atlantis", "Shanghai", "https://www.importyeti.com/company/apple", "https://example.com/location/supplier/china/country",
                "https://www.importyeti.com/location/supplier/vietnam", "/location/supplier/china"):
        with pytest.raises(ValueError):
            refs.resolve_location(bad)
    assert len(refs.COUNTRY_SLUGS) == 250 and set(refs.COUNTRY_ALIASES.values()) <= refs.COUNTRY_SLUGS


def test_location_path():
    assert refs.location_path("china", None) == "/location/supplier/china/country"
    assert refs.location_path("china", "company") == "/location/company/china/country"
    path = "/location/supplier/china/1796231-shanghai-shi"
    assert refs.location_path(path, None) == path
    assert refs.location_path(path, "company") == "/location/company/china/1796231-shanghai-shi"


def test_link_helpers():
    assert refs.site_link("/company/apple") == "https://www.importyeti.com/company/apple"
    assert refs.site_link("company/apple") == "https://www.importyeti.com/company/apple"
    assert refs.site_link("https://trademarkfetch.com/company/apple") == "https://trademarkfetch.com/company/apple"
    assert refs.site_link(None) is None and refs.site_link("") is None
    assert refs.slug_of("/supplier/hon-hai") == "hon-hai" and refs.kind_of("/supplier/hon-hai") == "supplier"
    assert refs.slug_of("/hs-codes/85") is None and refs.kind_of(None) is None
    assert refs.hs_country_slug("South Korea") == "republic-of-korea" and refs.hs_country_slug("Netherland Antilles") == "netherland-antilles"
