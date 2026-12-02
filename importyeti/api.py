"""The /importyeti/* endpoint functions (route_glue's route_table calls them
with the schema's loaded kwargs).

The endpoints that read one upstream page share its cached parse:
companies/details and companies/shipments slice ONE cached profile
(importyeti.profile, keyed on kind + slug), so both on the same company cost
one page; the same for a supplier. An HS code page and a location page are
cached by their path, so hs-codes/details with a country reuses the code's
own page for the country list.
"""
import re
from collections import OrderedDict

import config
from cache import cached_call
from importyeti import cache_config as ttl
from importyeti import fetch, parsers, refs
from importyeti.fetch import ImportyetiNotFound, ImportyetiUpstreamError

SEARCH_PAGE_SIZE = parsers.SEARCH_PAGE_SIZE
# Signed out, the name search answers pages 1-14 (3 queries, 2026-11-28 and 2026-12-02: page 14
# holds rows, page 15 none, whatever `totalPages` says); the site blurs later pages for visitors.
NAME_SEARCH_PAGES = 14
# What a profile carries that the site shows on no page (config.IMPORTYETI_UNSHOWN_FIELDS).
UNSHOWN_FIELDS = ("shipments_with_customs_value", "weekly_shipping_delays", "recent_changes")
# The site's own rule for what its search box suggests codes for (its script, 2026-11-28).
_LOOKS_LIKE_HS_CODE = re.compile(r"^\d{2,6}|^\d{2,4}\.\d{1,2}")


# ---- companies/search ----------------------------------------------------------------

def _search(query, search_by, type, active_within_months, min_shipments, include_related, page):
    by_name = search_by == "name"
    if by_name and page > NAME_SEARCH_PAGES:
        parsed = {"results": [], "total_count": None, "total_pages": None, "total_shipments": None}
    elif by_name:
        parsed = parsers.parse_search(fetch.fetch_search(
            query, type, active_within_months, min_shipments, bool(include_related), page))
    else:
        parsed = parsers.parse_search(fetch.fetch_address_search(
            query, type, active_within_months, min_shipments, page))
    total_pages = parsed["total_pages"]
    if by_name and total_pages is not None:
        total_pages = min(total_pages, NAME_SEARCH_PAGES)
    return {
        "query": query,
        "search_by": search_by,
        "total_shipments": parsed["total_shipments"],
        "results": parsed["results"],
        "pagination": {
            "page": page,
            "items_per_page": SEARCH_PAGE_SIZE,
            "total_pages": total_pages,
            "total_count": parsed["total_count"],
        },
    }


def companies_search(**data):
    return cached_call("importyeti.search", data, _search, ttl.SEARCH_CACHE)


# ---- the shared profile --------------------------------------------------------------

def _profile_record(kind, slug):
    record = parsers.parse_profile(fetch.fetch_profile(kind, slug))
    if record is None:
        raise ImportyetiUpstreamError(f"the {kind} page of {slug} holds no record")
    return record


def _profile(kind, slug):
    other = refs.SUPPLIER if kind == refs.COMPANY else refs.COMPANY
    try:
        return cached_call("importyeti.profile", {"kind": kind, "slug": slug}, _profile_record, ttl.PROFILE_CACHE)
    except ImportyetiNotFound:
        raise ImportyetiNotFound(
            f"ImportYeti has no {kind} '{slug}'. Find the slug with /importyeti/companies/search "
            f"(a {other} of that name is read with /importyeti/{'suppliers' if other == refs.SUPPLIER else 'companies'}"
            "/details).")


def _identity(record):
    return OrderedDict((key, record[key]) for key in ("slug", "name", "type", "link"))



def _details(record):
    """The profile without its shipment lists (companies/shipments, suppliers/shipments). A
    company's partners are its suppliers; a supplier's are its customers."""
    partners = "suppliers" if record["type"] == refs.COMPANY else "customers"
    partner = partners[:-1]
    renamed = {"partners": partners, "partner_hs_codes": f"{partner}_hs_codes",
               "partner_countries": f"{partner}_countries", "partner_continents": f"{partner}_continents",
               "internal_partners_count": f"internal_{partners}_count"}
    out = OrderedDict()
    for key, value in record.items():
        if key in ("shipments", "shipments_with_customs_value"):
            continue
        if key in UNSHOWN_FIELDS and not config.IMPORTYETI_UNSHOWN_FIELDS:
            continue
        if key == "address" and not config.IMPORTYETI_UNSHOWN_FIELDS:
            value = {name: item for name, item in value.items() if name != "as_written"}
        if key == "recent_changes" and value:
            value = {("new_" + partners if name == "new_partners" else name): item for name, item in value.items()}
        out[renamed.get(key, key)] = value
        if key == "partners":
            out[f"{partners}_count"] = len(value)
    out["recent_shipments_count"] = len(record["shipments"])
    return out


def _shipments(record):
    out = _identity(record)
    out["total_shipments"] = record["total_shipments"]
    out["first_shipment_date"] = record["first_shipment_date"]
    out["last_shipment_date"] = record["last_shipment_date"]
    out["shipments_count"] = len(record["shipments"])
    out["shipments"] = record["shipments"]
    if config.IMPORTYETI_UNSHOWN_FIELDS:
        out["shipments_with_customs_value"] = record["shipments_with_customs_value"]
    out["database_updated"] = record["database_updated"]
    return out


def company_details(company):
    """A US importer's profile: its addresses and website, totals, its top 50 suppliers, HS and HTS
    codes, carriers, trade lanes, containers and the monthly series."""
    return _details(_profile(refs.COMPANY, company))


def company_shipments(company):
    """The company's 50 newest bills of lading."""
    return _shipments(_profile(refs.COMPANY, company))


def supplier_details(supplier):
    """A foreign supplier's profile: the same record, with its top 50 customers."""
    return _details(_profile(refs.SUPPLIER, supplier))


def supplier_shipments(supplier):
    """The supplier's 50 newest bills of lading."""
    return _shipments(_profile(refs.SUPPLIER, supplier))


# ---- hs-codes/search, hs-codes/list --------------------------------------------------

def _hs_search(query, page):
    parsed = parsers.parse_hs_search(fetch.fetch_hs_search(query, page))
    return {
        "query": query,
        "results": parsed["results"],
        "pagination": {
            "page": page,
            "items_per_page": SEARCH_PAGE_SIZE,
            "total_pages": parsed["total_pages"],
            "total_count": None,
        },
    }


def hs_codes_search(**data):
    return cached_call("importyeti.hs_search", data, _hs_search, ttl.HS_SEARCH_CACHE)


def _hs_tree():
    tree = parsers.parse_hs_list(fetch.fetch_hs_list())
    if not tree:
        raise ImportyetiUpstreamError("the HS code list came back empty")
    return tree


def _count_codes(nodes):
    return sum(1 + _count_codes(node.get("children") or []) for node in nodes)


def hs_codes_list(chapter=None):
    """The site's whole HS tree (chapters, 4-digit headings, 6-digit codes), or one chapter of it."""
    tree = cached_call("importyeti.hs_tree", {}, _hs_tree, ttl.HS_LIST_CACHE)
    if chapter:
        tree = [node for node in tree if node["hs_code"] == chapter]
        if not tree:
            raise ImportyetiNotFound(f"ImportYeti lists no HS chapter {chapter}.")
    return {"chapter": chapter, "codes_count": _count_codes(tree), "results": tree}


# ---- hs-codes/details ----------------------------------------------------------------

def _hs_record(path):
    record = parsers.parse_hs_code(fetch.fetch_hs_code(path))
    if record is None:
        raise ImportyetiUpstreamError(f"the HS code page {path} holds no record")
    return record


def _hs_page(path):
    return cached_call("importyeti.hs_code", {"path": path}, _hs_record, ttl.HS_CODE_CACHE)


def _find_code(nodes, code):
    """The node of `code` ('8517.13', '8517', '85') in the HS tree, or None."""
    stack = list(nodes)
    while stack:
        node = stack.pop()
        if node.get("hs_code") == code:
            return node
        stack.extend(node.get("children") or [])
    return None


def _page_path(link):
    """'https://www.importyeti.com/hs-codes/851713-smartphones' -> '/hs-codes/851713-smartphones'; None else."""
    link = link or ""
    return link[len(refs.SITE):] if link.startswith(refs.SITE + "/hs-codes/") else None


def _hs_path(hs_code):
    """The page path of an HS code. The bare code ('/hs-codes/851762') is redirected to the code's full
    link for most codes, but answers 404 for some codes that have a page ('/hs-codes/851713-smartphones',
    2026-12-02), so the full link is looked up first:
      1. the site's HS tree (cached; the site does not count its call),
      2. for a 6-digit code the tree lacks (it follows an older HS edition: 8517.13 is not in it), the
         site's HS search, which names the code's page,
      3. else the bare code."""
    code = refs.hs_code_dotted(hs_code)
    try:
        tree = cached_call("importyeti.hs_tree", {}, _hs_tree, ttl.HS_LIST_CACHE)
    except ImportyetiUpstreamError:
        tree = []
    path = _page_path((_find_code(tree, code) or {}).get("link"))
    if path is None and len(hs_code) == 6:
        try:
            rows = hs_codes_search(query=code, page=1)["results"]
        except ImportyetiUpstreamError:
            rows = []
        path = next((_page_path(row["link"]) for row in rows if row["hs_code"] == code and _page_path(row["link"])),
                    None)
    return path or f"/hs-codes/{hs_code}"


def hs_code_details(hs_code, country=None):
    """An HS code's totals, monthly series, top 50 importers and top 50 suppliers, 50 newest
    shipments and tariff lines; with `country`, the same for shipments from that country."""
    try:
        record = _hs_page(_hs_path(hs_code))
    except ImportyetiNotFound:
        raise ImportyetiNotFound(f"ImportYeti has no HS code {refs.hs_code_dotted(hs_code)}. "
                                 "Find codes with /importyeti/hs-codes/search or /importyeti/hs-codes/list.")
    if not country:
        return record
    wanted = refs.hs_country_slug(country)
    page = next((item for item in record["country_pages"]
                 if item["link"] and (item["link"].rsplit("/", 1)[-1] == wanted
                                      or refs.hs_country_slug(item["country"]) == wanted)), None)
    if page is None:
        # the page lists its countries in no order of size
        largest = sorted(record["country_pages"], key=lambda item: -(item["shipments"] or 0))[:12]
        names = ", ".join(item["country"] for item in largest if item["country"])
        raise ImportyetiNotFound(f"HS code {record['hs_code']} has no shipments from '{country}' on ImportYeti. "
                                 f"Its largest supplier countries: {names}.")
    # the country's page is found by the code's full slug, which only the code's own page gives
    return _hs_page(page["link"][len(refs.SITE):])


# ---- locations/details ---------------------------------------------------------------

def _location_record(path):
    record = parsers.parse_location(fetch.fetch_location(path))
    if record is None:
        raise ImportyetiUpstreamError(f"the location page {path} holds no record")
    return record


def location_details(location, type=None):
    """A country, state, county or city: its totals, top 50 suppliers (or companies), newest
    shipments, HS codes, trade lanes and the places inside it."""
    path = refs.location_path(location, type)
    try:
        return cached_call("importyeti.location", {"path": path}, _location_record, ttl.LOCATION_CACHE)
    except ImportyetiNotFound:
        raise ImportyetiNotFound(f"ImportYeti has no location page {refs.SITE}{path}. Take a state, county or "
                                 "city link from `area_locations` of its country.")


# ---- companies/suggestions -----------------------------------------------------------

def _suggestions(query, type):
    hs_codes = type == "hs_code" or (type is None and bool(_LOOKS_LIKE_HS_CODE.match(query)))
    # a query of "/" alone leaves no term to send, and the site's search box makes no call for one
    payload = fetch.fetch_suggestions(query, hs_codes=hs_codes) if fetch.suggestion_term(query) else []
    results = parsers.parse_suggestions(payload)
    return {"query": query, "type": "hs_code" if hs_codes else "company", "results": results}


def companies_suggestions(**data):
    return cached_call("importyeti.suggestions", data, _suggestions, ttl.SUGGESTIONS_CACHE)
