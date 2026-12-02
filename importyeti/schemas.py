"""Marshmallow request schemas for every /importyeti/* route.

ONE param per input (never a sibling `url` / `id` pair):

    company    a company slug ("apple", "wal-mart"), its name, or an
               importyeti.com /company/ link
    supplier   a supplier slug ("hon-hai-precision-industrial"), its name, or
               an importyeti.com /supplier/ link
    hs_code    2, 4 or 6 digits ("85", "8517", "8517.62") or an importyeti.com
               /hs-codes/ link
    location   a country ("China", "usa") or an importyeti.com /location/ link
               (a state, a county, a city)

Every filter is one the site's own search offers. A value the site would
ignore is refused here with a 400 instead of answered unfiltered.
"""
import re

from marshmallow import ValidationError, validates_schema

from importyeti import refs
from schema_fields import BaseSchema, ChoiceField, Flag, PageField, PositiveInt, QueryField, RefField, StrippedString
from scraper_utils.schema import max_length

SEARCH_BY = ("name", "address")
SUGGESTION_TYPES = ("company", "hs_code")
# The address search was walked to page 104 of 106; the name search answers 14 pages signed out.
MAX_PAGE = 1000
# `mostrecentshipment=<N>mo` was sent with 1, 3, 6, 12, 18, 24 and 36 months: each kept only the
# companies whose latest shipment is that recent.
MAX_MONTHS = 36


class CompanyRefField(RefField):
    resolver = staticmethod(refs.resolve_company)


class SupplierRefField(RefField):
    resolver = staticmethod(refs.resolve_supplier)


class HsCodeRefField(RefField):
    resolver = staticmethod(refs.resolve_hs_code)


class LocationRefField(RefField):
    resolver = staticmethod(refs.resolve_location)


class CompaniesSearchSchema(BaseSchema):
    query = QueryField(metadata={
        "description": "a company or supplier name, or a website domain (apple.com); with search_by=address, "
                       "words of an address"})
    search_by = ChoiceField(SEARCH_BY, load_default="name", metadata={
        "description": "what the query is matched against: name (default) or address"})
    type = ChoiceField(refs.KINDS, metadata={
        "description": "company (US importers) or supplier (foreign shippers); both when left out"})
    active_within_months = PositiveInt(max_value=MAX_MONTHS, metadata={
        "description": "only those whose latest shipment is within this many months (1-36)"})
    min_shipments = PositiveInt(max_value=10_000_000, metadata={
        "description": "only those with at least this many shipments in total"})
    include_related = Flag(metadata={
        "description": "true adds related companies, found through trademark names (name search only)"})
    page = PageField(max_page=MAX_PAGE, metadata={
        "description": "page of 10 results; a name search has 14 pages at most"})

    @validates_schema
    def _related_is_for_names(self, data, **kwargs):
        if data.get("include_related") and data.get("search_by") == "address":
            raise ValidationError("include_related works with search_by=name only: the address search has no "
                                  "related companies.", "include_related")


class CompanySchema(BaseSchema):
    company = CompanyRefField(metadata={
        "description": "company slug (apple), its name, or an importyeti.com company link"})


class SupplierSchema(BaseSchema):
    supplier = SupplierRefField(metadata={
        "description": "supplier slug (hon-hai-precision-industrial), its name, or an importyeti.com supplier link"})


class HsCodesSearchSchema(BaseSchema):
    query = QueryField(metadata={
        "description": "a 6-digit HS code (8517.62) or a product word (coffee)"})
    page = PageField(max_page=MAX_PAGE, metadata={"description": "page of 10 results"})


class HsCodeSchema(BaseSchema):
    hs_code = HsCodeRefField(metadata={
        "description": "HS code of 2, 4 or 6 digits (85, 8517, 8517.62), or an importyeti.com HS code link"})
    country = StrippedString(validate=max_length(60), load_default=None, metadata={
        "description": "a supplier country (China, Vietnam): the same record for shipments from that country only"})


def _two_digit_chapter(value):
    """A 2-digit chapter. An empty `chapter=` reaches the validator as None (StrippedString) and
    means "not given": validate.Regexp is run on that None and raises a TypeError, a 500."""
    if value is not None and not re.match(r"^\d{2}$", value):
        raise ValidationError("Must be a 2-digit HS chapter (01-99).")


class HsCodesListSchema(BaseSchema):
    chapter = StrippedString(validate=_two_digit_chapter,
                             load_default=None, metadata={
        "description": "a 2-digit chapter (85): only that chapter with its headings and codes; "
                       "the whole tree when left out"})


class LocationSchema(BaseSchema):
    location = LocationRefField(metadata={
        "description": "a country (China, Vietnam, United States of America) or an importyeti.com location link "
                       "of a state, county or city"})
    type = ChoiceField(refs.KINDS, metadata={
        "description": "supplier (who ships from there; the default for a country) or company (who imports "
                       "there); a link carries its own"})


class SuggestionsSchema(BaseSchema):
    query = QueryField(max_length=50, metadata={
        "description": "the first letters of a name, or the first digits of an HS code"})
    type = ChoiceField(SUGGESTION_TYPES, metadata={
        "description": "company (names) or hs_code (codes, also found by a product word); left out, a query "
                       "that starts with digits suggests codes and any other suggests names"})
