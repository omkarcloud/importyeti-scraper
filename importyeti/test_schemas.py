"""Offline tests for the /importyeti/* request schemas: accepted forms,
rejected forms, the error message.

    python -m pytest importyeti/test_schemas.py -q
"""
import os
import sys

import pytest
from marshmallow import ValidationError

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from importyeti import schemas  # noqa: E402


def errors_of(schema, params):
    with pytest.raises(ValidationError) as caught:
        schema().load(params)
    return caught.value.messages


def test_search_schema_defaults():
    assert schemas.CompaniesSearchSchema().load({"query": "  apple  "}) == {
        "query": "apple", "search_by": "name", "type": None, "active_within_months": None,
        "min_shipments": None, "include_related": None, "page": 1}


def test_search_schema_accepts_every_filter():
    loaded = schemas.CompaniesSearchSchema().load({
        "query": "apple", "search_by": "Name", "type": "Supplier", "active_within_months": "12",
        "min_shipments": "500", "include_related": "true", "page": "3"})
    assert loaded == {"query": "apple", "search_by": "name", "type": "supplier", "active_within_months": 12,
                      "min_shipments": 500, "include_related": True, "page": 3}
    assert schemas.CompaniesSearchSchema().load({"query": "aldi blvd", "search_by": "address"})["search_by"] == "address"


@pytest.mark.parametrize("params, field", [
    ({}, "query"),
    ({"query": ""}, "query"),
    ({"query": "apple", "type": "any"}, "type"),                    # the site answers no rows for type=any
    ({"query": "apple", "type": "broker"}, "type"),
    ({"query": "apple", "search_by": "phone"}, "search_by"),
    ({"query": "apple", "active_within_months": "0"}, "active_within_months"),
    ({"query": "apple", "active_within_months": "37"}, "active_within_months"),
    ({"query": "apple", "active_within_months": "6mo"}, "active_within_months"),
    ({"query": "apple", "min_shipments": "-1"}, "min_shipments"),
    ({"query": "apple", "min_shipments": "many"}, "min_shipments"),
    ({"query": "apple", "include_related": "maybe"}, "include_related"),
    ({"query": "apple", "page": "0"}, "page"),
    ({"query": "apple", "page": "1001"}, "page"),
    ({"query": "apple", "sort": "shipments"}, "sort"),              # the site has no sort: a 400, not an ignored param
    ({"query": "apple", "country": "cn"}, "country"),
    ({"query": "apple", "search_by": "address", "include_related": "true"}, "include_related"),
])
def test_search_schema_rejects(params, field):
    assert field in errors_of(schemas.CompaniesSearchSchema, params)


def test_search_schema_says_why_related_needs_names():
    message = errors_of(schemas.CompaniesSearchSchema,
                        {"query": "apple", "search_by": "address", "include_related": "true"})["include_related"][0]
    assert "search_by=name" in message


def test_company_schema_accepts_slug_name_and_link():
    assert schemas.CompanySchema().load({"company": "apple"}) == {"company": "apple"}
    assert schemas.CompanySchema().load({"company": "Wal Mart"}) == {"company": "wal-mart"}
    assert schemas.CompanySchema().load({"company": "https://www.importyeti.com/company/apple"}) == {"company": "apple"}
    assert schemas.CompanySchema().load({"company": "company/apple"}) == {"company": "apple"}


@pytest.mark.parametrize("value", ["", "   ", "https://example.com/company/apple",
                                   "https://www.importyeti.com/supplier/foxconn",
                                   "https://www.importyeti.com/hs-codes/85"])
def test_company_schema_rejects(value):
    assert "company" in errors_of(schemas.CompanySchema, {"company": value})


def test_company_schema_points_a_supplier_link_at_its_endpoint():
    message = errors_of(schemas.CompanySchema, {"company": "https://www.importyeti.com/supplier/foxconn"})["company"][0]
    assert "/importyeti/suppliers/details" in message


def test_company_schema_rejects_sibling_params():
    assert "slug" in errors_of(schemas.CompanySchema, {"company": "apple", "slug": "apple"})
    assert "company" in errors_of(schemas.CompanySchema, {})


def test_supplier_schema():
    assert schemas.SupplierSchema().load({"supplier": "Hon Hai Precision Industrial"}) == \
        {"supplier": "hon-hai-precision-industrial"}
    assert schemas.SupplierSchema().load({"supplier": "https://www.importyeti.com/supplier/foxconn"}) == \
        {"supplier": "foxconn"}
    message = errors_of(schemas.SupplierSchema, {"supplier": "https://www.importyeti.com/company/apple"})["supplier"][0]
    assert "/importyeti/companies/details" in message
    assert "supplier" in errors_of(schemas.SupplierSchema, {})


def test_hs_search_schema():
    assert schemas.HsCodesSearchSchema().load({"query": "coffee"}) == {"query": "coffee", "page": 1}
    assert schemas.HsCodesSearchSchema().load({"query": "8517.62", "page": "2"}) == {"query": "8517.62", "page": 2}
    assert "query" in errors_of(schemas.HsCodesSearchSchema, {})
    assert "page" in errors_of(schemas.HsCodesSearchSchema, {"query": "coffee", "page": "x"})


def test_hs_code_schema():
    assert schemas.HsCodeSchema().load({"hs_code": "8517.62"}) == {"hs_code": "851762", "country": None}
    assert schemas.HsCodeSchema().load({"hs_code": "85", "country": " South  Korea "}) == \
        {"hs_code": "85", "country": "South Korea"}
    loaded = schemas.HsCodeSchema().load(
        {"hs_code": "https://www.importyeti.com/hs-codes/851762-machines-for-the-reception-conversion"})
    assert loaded["hs_code"] == "851762"
    message = errors_of(schemas.HsCodeSchema, {"hs_code": "coffee"})["hs_code"][0]
    assert "2, 4 or 6 digits" in message
    assert "hs_code" in errors_of(schemas.HsCodeSchema, {"hs_code": "851"})
    assert "hs_code" in errors_of(schemas.HsCodeSchema, {})
    assert "country" in errors_of(schemas.HsCodeSchema, {"hs_code": "85", "country": "x" * 61})
    assert schemas.HsCodeSchema().load({"hs_code": "85", "country": ""})["country"] is None      # empty = not given


def test_hs_list_schema():
    assert schemas.HsCodesListSchema().load({}) == {"chapter": None}
    assert schemas.HsCodesListSchema().load({"chapter": "85"}) == {"chapter": "85"}
    assert schemas.HsCodesListSchema().load({"chapter": ""}) == {"chapter": None}                # empty = not given
    assert schemas.HsCodesListSchema().load({"chapter": "  "}) == {"chapter": None}
    for bad in ("8", "851", "ab", "8517.62"):
        assert "2-digit" in errors_of(schemas.HsCodesListSchema, {"chapter": bad})["chapter"][0]


def test_location_schema():
    assert schemas.LocationSchema().load({"location": "China"}) == {"location": "china", "type": None}
    assert schemas.LocationSchema().load({"location": "usa", "type": "Company"}) == \
        {"location": "united-states-of-america", "type": "company"}
    loaded = schemas.LocationSchema().load(
        {"location": "https://www.importyeti.com/location/supplier/china/1796231-shanghai-shi"})
    assert loaded == {"location": "/location/supplier/china/1796231-shanghai-shi", "type": None}
    message = errors_of(schemas.LocationSchema, {"location": "Shanghai"})["location"][0]
    assert "country" in message and "link" in message
    # a link cut before its place: the site answers it with an empty page, so it is a 400 here
    assert "location" in errors_of(schemas.LocationSchema, {"location": "https://www.importyeti.com/location/supplier/vietnam"})
    assert "type" in errors_of(schemas.LocationSchema, {"location": "china", "type": "port"})
    assert "location" in errors_of(schemas.LocationSchema, {})


def test_suggestions_schema():
    assert schemas.SuggestionsSchema().load({"query": "appl"}) == {"query": "appl", "type": None}
    assert schemas.SuggestionsSchema().load({"query": "coffee", "type": "HS_CODE"}) == {"query": "coffee", "type": "hs_code"}
    assert "query" in errors_of(schemas.SuggestionsSchema, {"query": "x" * 51})
    assert "type" in errors_of(schemas.SuggestionsSchema, {"query": "appl", "type": "address"})
    assert "query" in errors_of(schemas.SuggestionsSchema, {})


def test_every_field_has_a_description():
    for schema in (schemas.CompaniesSearchSchema, schemas.CompanySchema, schemas.SupplierSchema,
                   schemas.HsCodesSearchSchema, schemas.HsCodeSchema, schemas.HsCodesListSchema,
                   schemas.LocationSchema, schemas.SuggestionsSchema):
        for name, field in schema().fields.items():
            assert field.metadata.get("description"), f"{schema.__name__}.{name}"
