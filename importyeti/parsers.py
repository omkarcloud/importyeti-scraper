"""Raw ImportYeti answers -> clean dicts for every /importyeti/* endpoint.
Pure functions, no I/O.

Fixtures (importyeti/fixtures/, raw answers as the site sent them through a
proxy exit, captured 2026-11-28 unless a date is given):

  search_apple.json                 /api/search?q=apple&page=1
  search_no_result.json             /api/search?q=zzqqxxyy
  search_past_end.json              /api/search?q=apple&page=77 (page 15 and later look the same)
  search_addresses_apple.json       /api/search/addresses?q=apple
  search_addresses_past_end.json    /api/search/addresses?q=apple&page=200
  hs_search_coffee.json             /api/search/hs-codes?q=coffee
  hs_search_past_end.json           /api/search/hs-codes?q=coffee&page=6
  hs_search_no_result.json          /api/search/hs-codes?q=zzqqxxyy
  hs_list.json.gz                   /api/hscodes-list (2026-12-02): 7,818 codes, packed
  suggestions_apple.json            /api/autocomplete/apple
  suggestions_hs_coffee.json        /api/autocomplete-hs-codes/coffee
  suggestions_none.json             /api/autocomplete/zzqqxxyy
  company_apple.html.gz             /company/apple
  company_walmart.html.gz           /company/walmart: the largest profile, other websites, 251 names
  company_sparse.html.gz            /company/antigua-era-services: 3 shipments, no website
  company_not_found.html.gz         /company/zzqqxxyy-not-a-company (HTTP 404)
  supplier_hon_hai.html.gz          /supplier/hon-hai-precision-industrial
  supplier_sparse.html.gz           /supplier/doneld-phillip: 1 shipment
  hs_code_85.html.gz                /hs-codes/85-electrical-machinery-and-equipment-and (a chapter)
  hs_code_851762.html.gz            /hs-codes/851762 (a 6-digit code, with its tariff lines)
  hs_code_851762_china.html.gz      /hs-codes/851762-machines-for-the-reception-conversion/china (2026-12-02)
  hs_code_851713_smartphones.html.gz  /hs-codes/851713-smartphones (2026-12-02): a code newer than the
                                    site's HS tree; its bare path /hs-codes/851713 answers 404
  hs_search_8517_13.json            /api/search/hs-codes?q=8517.13 (2026-12-02): the search names its page
  hs_code_not_found.html.gz         /hs-codes/999999-nothing (HTTP 404)
  location_supplier_china.html.gz   /location/supplier/china/country
  location_supplier_shanghai.html.gz  /location/supplier/china/1796231-shanghai-shi
  location_company_usa.html.gz      /location/company/united-states-of-america/country
  location_not_found.html.gz        /location/supplier/atlantis/country (HTTP 404)
  limit_wall.html.gz                HTTP 200: the sign-up wall of an address out of pageviews
  challenge_429.html.gz             HTTP 429: the check page of an address out of pageviews
  limit_429.json                    HTTP 429: the JSON calls' refusal
  bad_gateway_502.json              HTTP 502 (2026-12-02): the origin failing for one call

How the site writes things:
  * a record sits in the page's flight data (scraper_utils.flight); a value
    already sent elsewhere in the page is a path reference ("$38:props:…")
  * `map_table` and the HS tree are packed (scraper_utils.compress_json)
  * dates are day first (22/11/2026), a shipment's `date` is ISO, and
    `databaseUpdated` alone is month first (11/18/2026)
  * weights are kilograms, costs are US dollars (the site's own estimate),
    a TEU is one twenty-foot container
  * a supplier's record uses the same `company_*` keys as a company's, and its
    `vendor_table` lists its customers
"""
from importyeti import refs
from scraper_utils import compress_json, flight
from scraper_utils.dates import day_first_date as _date, iso_date as _month_first_date, iso_day as _iso_day
from scraper_utils.text import clean
from scraper_utils.values import amount, as_dict, as_list, bool_or_none, number, to_int

SEARCH_PAGE_SIZE = 10

# The site's own name for a party a bill of lading does not name.
UNNAMED = "Missing in source document"
# What the site writes in place of a value it took out of a bill of lading.
REMOVED = "[Sensitive information removed]"

_PERIODS = (("12m", "last_12_months"), ("24m", "last_24_months"), ("36m", "last_36_months"),
            ("12_24m", "months_13_to_24"), ("24_36m", "months_25_to_36"))
_BILL_TYPES = {"house": "House", "house_frob": "House FROB", "regular": "Regular",
               "in_bond_regular": "In-Bond Regular", "simple_frob": "Simple FROB", "master": "Master",
               "in_bond_house": "In-Bond House", "in_bond_master": "In-Bond Master"}


# ---- small helpers -------------------------------------------------------------------

def _text(value):
    """A trimmed text; None for nothing and for the site's own '[Sensitive information removed]'."""
    text = clean(value) if isinstance(value, str) else None
    return None if text == REMOVED else text


def _name(value):
    """A party's name; None for the site's 'Missing in source document'."""
    name = _text(value)
    return None if name == UNNAMED else name


def _domain(value):
    """A website as the site writes it ('apple.com'); None for a value that is no domain (the site
    gives Tesla's as 'tes', 2026-12-02) or a domain cut short at a dot or one letter after it
    ('sea.samsung.', 'samsung.c')."""
    site = _text(value)
    if not site or " " in site or site.endswith(".") or "." not in site.lstrip("."):
        return None
    return site if len(site.rsplit(".", 1)[1]) >= 2 else None


def _cut_short(domain, domains):
    """True when another listed domain goes on from `domain` in the middle of a label: the site read
    the domain off a bill that cut it ('sea.samsung.co' next to 'sea.samsung.com'). 'foo.com' next to
    'foo.com.cn' is two domains."""
    return any(len(other) > len(domain) and other.startswith(domain) and other[len(domain)] != "."
               for other in domains)


def _websites(website, listed):
    """The website and the other websites, without the copies the site cut short (Samsung Electronics
    America: 'sea.samsung.co' as the website, 'sea.samsung.com' among the others, 2026-12-02). A website
    that is such a copy becomes the most mentioned listed domain it starts."""
    domains = [item["website"] for item in listed]
    whole = [item for item in listed if not _cut_short(item["website"], domains)]
    if website and _cut_short(website, domains):
        longer = [item for item in whole if item["website"].startswith(website)]
        website = max(longer, key=lambda item: item["mentions"] or 0)["website"] if longer else website
    return website, whole


def _month(value):
    """'01/02/2015' (the first of a month, day first) -> '2015-02'."""
    day = _date(value)
    return day[:7] if day else None


def _periods(value):
    """{12m, 24m, 36m, 12_24m, 24_36m} -> the same numbers under readable names; None for nothing."""
    value = as_dict(value)
    if not value:
        return None
    return {name: number(value.get(key)) for key, name in _PERIODS}


def _series(value, extra=()):
    """{'01/02/2015': {shipments, weight, teu, ...}} -> [{month, shipments, weight_kg, teu, ...}], oldest first."""
    rows = []
    for key, item in as_dict(value).items():
        item = as_dict(item)
        row = {"month": _month(key), "shipments": to_int(item.get("shipments")),
               "weight_kg": number(item.get("weight")), "teu": number(item.get("teu"))}
        for raw, name in extra:
            row[name] = number(item.get(raw))
        rows.append(row)
    return sorted(rows, key=lambda row: row["month"] or "")


def _hs_tree(nodes):
    """The site's HS breakdown, children nested: [{hs_code, description, shipments, weight_kg, teu, link, children}]."""
    out = []
    for node in as_list(nodes):
        node = as_dict(node)
        row = {"hs_code": _text(node.get("hs_code")), "description": _text(node.get("description")),
               "shipments": to_int(node.get("shipments")), "weight_kg": number(node.get("weight")),
               "teu": number(node.get("teu")), "link": refs.site_link(node.get("url"))}
        if "children" in node:
            row["children"] = _hs_tree(node.get("children"))
        out.append(row)
    return out


def _tags(value):
    return [{"name": _text(tag.get("tag")), "shipments": to_int(tag.get("shipments")),
             "link": refs.site_link(tag.get("url"))} for tag in map(as_dict, as_list(value))]


def _lanes(value):
    """Port-to-port lanes with their volumes."""
    out = []
    for lane in map(as_dict, as_list(value)):
        row = {
            "exit_port": _text(lane.get("exit_port")),
            "exit_port_country": _text(lane.get("exit_port_country")),
            "exit_port_link": refs.site_link(lane.get("exit_port_url")),
            "entry_port": _text(lane.get("entry_port")),
            "entry_port_country": _text(lane.get("entry_port_country")),
            "entry_port_region": _text(lane.get("entry_port_region")),
            "entry_port_link": refs.site_link(lane.get("entry_port_url")),
            "entry_port_region_link": refs.site_link(lane.get("entry_port_region_url")),
            "shipments": to_int(lane.get("shipments")),
        }
        if "shipments_12m" in lane:
            row["shipments_last_12_months"] = to_int(lane.get("shipments_12m"))
            row["shipments_months_13_to_24"] = to_int(lane.get("shipments_12_24m"))
            row["yoy_change_percent"] = number(lane.get("yoy"))
        row["weight_kg"] = number(lane.get("weight"))
        row["teu"] = number(lane.get("teu"))
        row["estimated_shipping_cost_usd"] = amount(lane.get("shipping_cost"))
        out.append(row)
    return out


def _countries(legend):
    """`country_graph_legend` -> (the countries, largest first; the continents)."""
    countries, continents = [], []
    for continent in map(as_dict, as_list(as_dict(legend).get("continentData"))):
        continents.append({"continent": _text(continent.get("continent")),
                           "shipments": to_int(continent.get("totalShipments"))})
        for country in map(as_dict, as_list(continent.get("countriesShipmentData"))):
            countries.append({"country": _text(country.get("country")),
                              "continent": _text(country.get("continent")) or _text(continent.get("continent")),
                              "shipments": to_int(country.get("shipments")),
                              "link": refs.site_link(country.get("countryLocationLink"))})
    countries.sort(key=lambda row: -(row["shipments"] or 0))
    return countries, continents


def _containers(value):
    out = []
    for item in map(as_dict, as_list(value)):
        row = {"type": _text(item.get("type")), "length": _text(item.get("length")),
               "group": _text(item.get("group")), "shipments": to_int(item.get("shipments"))}
        if "shipments_12m" in item:
            row["shipments_last_12_months"] = to_int(item.get("shipments_12m"))
            row["shipments_months_13_to_24"] = to_int(item.get("shipments_12_24m"))
            row["yoy_change_percent"] = number(item.get("yoy"))
        row["weight_kg"] = number(item.get("weight"))
        row["teu"] = number(item.get("teu"))
        row["containers"] = to_int(item.get("count"))
        out.append(row)
    return out


def _container_loads(value):
    return [{"load_type": _text(item.get("load_type")), "shipments": to_int(item.get("shipments")),
             "percent": number(item.get("shipments_perc"))} for item in map(as_dict, as_list(value))]


def _hs_code_index(lookup):
    """The page's table of the HS codes its party rows name ({code: {link, description}}) ->
    [{hs_code, description, link}], in code order."""
    return [{"hs_code": _text(code), "description": _text(as_dict(about).get("description")),
             "link": refs.site_link(as_dict(about).get("link"))}
            for code, about in sorted(as_dict(lookup).items())]


def _chapters(value):
    out = []
    for item in map(as_dict, as_list(value)):
        out.append({"chapter": _text(item.get("chapter")), "name": _text(item.get("name")),
                    "shipments": to_int(item.get("shipments")), "shipments_percent": number(item.get("shipments_perc")),
                    "weight_kg": number(item.get("weight")), "weight_percent": number(item.get("weight_perc")),
                    "teu": number(item.get("teu")), "teu_percent": number(item.get("teu_perc"))})
    return out


def _party_row(row):
    """One row of a `vendor_table` / `company_table`: a supplier or a company with its volumes.
    Its `hs_codes` are codes alone; the page's index (_hs_code_index) describes each once."""
    row = as_dict(row)
    path = row.get("url")
    out = {
        "name": _name(row.get("vendor_name")),
        "slug": refs.slug_of(path),
        "type": refs.kind_of(path),
        "link": refs.site_link(path),
        "address": _text(row.get("vendor_address")),
        "city": _text(row.get("vendor_address_location")),
        "city_link": refs.site_link(row.get("vendor_address_location_url")),
        "country": _text(row.get("country")) or _text(row.get("vendor_address_country")),
        "country_code": _text(row.get("country_code")) or _text(row.get("vendor_address_country_code")),
        "country_link": refs.site_link(row.get("vendor_address_country_url")),
    }
    if "total_shipments" in row:           # an HS code / location table: the party's volume in that code or place
        out["shipments"] = to_int(row.get("total_shipments"))
    else:                                   # a profile: the volume between the two parties
        out["shipments"] = to_int(row.get("total_shipments_company"))
    out["shipments_last_12_months"] = to_int(row.get("shipments_12m"))
    out["weight_kg"] = number(row.get("total_weight"))
    out["teu"] = number(row.get("total_teus"))
    out["product_descriptions"] = _text(row.get("product_descriptions"))
    out["hs_codes"] = [code for code in map(_text, as_list(row.get("hs_codes"))) if code]
    out["hs_chapters"] = _chapters(row.get("hs_code_chapters"))
    if "top_companies" in row:
        out["top_trading_partners"] = [
            {"name": _name(item.get("company_name")), "shipments": to_int(item.get("total_shipments")),
             "shipments_last_12_months": to_int(item.get("shipments_12m"))}
            for item in map(as_dict, as_list(row.get("top_companies")))]
    if "internal" in row:
        out["is_internal"] = bool_or_none(row.get("internal"))
    if "uflpa" in row:
        out["is_on_forced_labor_list"] = bool_or_none(row.get("uflpa"))
        out["forced_labor_list_link"] = _text(row.get("uflpa_url"))
    for raw, name in (("is_top_filter", "is_top"), ("is_fastest_growing_filter", "is_fastest_growing"),
                      ("is_new_filter", "is_new")):
        if raw in row:
            out[name] = bool_or_none(row.get(raw))
    out["quarterly_shipments"] = _quarters(row.get("vendor_time_series"))
    return out


def _quarters(value):
    """{'01/04/2015': {shipments, weight, teu}} -> [{quarter_start: '2015-04-01', ...}], oldest first."""
    rows = [{"quarter_start": _date(key), "shipments": to_int(as_dict(item).get("shipments")),
             "weight_kg": number(as_dict(item).get("weight")), "teu": number(as_dict(item).get("teu"))}
            for key, item in as_dict(value).items()]
    return sorted(rows, key=lambda row: row["quarter_start"] or "")


def _bill_party(org):
    """The party a bill of lading names (`organization`): a supplier or a company."""
    org = as_dict(org)
    path = org.get("url")
    return {"name": _name(org.get("title")), "slug": refs.slug_of(path), "link": refs.site_link(path),
            "address": _text(org.get("address")), "city": _text(org.get("addressLoc")),
            "city_link": refs.site_link(org.get("addressLocUrl")),
            "country": _text(org.get("country")) or _text(org.get("addressCountry")),
            "country_code": _text(org.get("countryCode")),
            "country_link": refs.site_link(org.get("addressCountryUrl"))}


def _shipment(row, owner=None):
    """One recent bill of lading (`minimal_bol`). `owner` is the profile the page is about
    ({name, slug, type, link}); an HS code or location page has none."""
    row = as_dict(row)
    named = as_dict(row.get("organization"))
    named_kind = refs.kind_of(named.get("url"))
    company_path = row.get("companyUrl")
    company = {"name": None, "slug": refs.slug_of(company_path), "link": refs.site_link(company_path),
               "address": _text(row.get("companyAddress")), "city": None, "city_link": None,
               "country": _text(row.get("companyCountry")), "country_code": _text(row.get("companyCountryCode")),
               "country_link": None}
    supplier = None
    if named_kind == refs.COMPANY or (owner and owner["type"] == refs.SUPPLIER):
        # a supplier's page: the bill names the customer; the supplier is the page's own
        named_party = _bill_party(named)
        company = dict(named_party, address=named_party["address"] or company["address"])
        if owner:
            supplier = {"name": owner["name"], "slug": owner["slug"], "link": owner["link"], "address": None,
                        "city": None, "city_link": None, "country": None, "country_code": None,
                        "country_link": None}
    else:
        supplier = _bill_party(named)
        if owner:
            company["name"] = owner["name"]
            company["slug"] = company["slug"] or owner["slug"]
            company["link"] = company["link"] or owner["link"]
    bol = _text(row.get("bol"))
    return {
        "bill_of_lading": bol,
        "master_bill_of_lading": _text(row.get("masterBol")),
        "house_bill_of_lading": _text(row.get("houseBol")),
        "bill_type_code": _text(row.get("billCode")),
        "link": f"{refs.SITE}/us-bill-of-ladings/{bol}" if bol else None,
        "arrival_date": _iso_day(row.get("date")),
        "supplier": supplier,
        "company": company,
        "product_description": _text(row.get("description")),
        "weight_kg": number(row.get("weight")),
        "quantity": number(row.get("quantity")),
        "quantity_unit": _text(row.get("quantityUnit")),
        "containers": to_int(row.get("containersCount")),
        "shipping_route": _text(row.get("shippingRoute")),
        "estimated_shipping_cost_usd": amount(row.get("shippingCost")),
    }


def _name_bill_companies(shipments, parties):
    """An HS code or location page's bills give the US importer by its link, address and country only;
    the page's own table of companies often names it (the same slug). Fills those names in place."""
    names = {row["slug"]: row["name"] for row in parties
             if row["type"] == refs.COMPANY and row["slug"] and row["name"]}
    for bill in shipments:
        company = bill["company"]
        if not company["name"]:
            company["name"] = names.get(company["slug"])


def _valued_shipment(row):
    """One bill of lading with its customs value (`cif_bol`)."""
    row = as_dict(row)
    bol = _text(row.get("Bill_of_Lading"))
    path = row.get("supplier_url")
    return {
        "bill_of_lading": bol,
        "master_bill_of_lading": _text(row.get("Master_Bill_of_Lading")),
        "house_bill_of_lading": _text(row.get("house_bill_of_lading")),
        "bill_type_code": _text(row.get("Bill_Type_Code")),
        "bill_type": _text(row.get("bol_bill_type_ext")),
        "link": f"{refs.SITE}/us-bill-of-ladings/{bol}" if bol else None,
        "arrival_date": _date(row.get("date_formatted")),
        "supplier": {"name": _name(row.get("Shipper_Name")), "slug": refs.slug_of(path),
                     "link": refs.site_link(path),
                     "country": _text(row.get("Country")) or _text(row.get("supplier_address_country")),
                     "country_code": _text(row.get("country_code")) or _text(row.get("supplier_address_country_code"))},
        "product_description": _text(row.get("Product_Description")),
        "weight_kg": number(row.get("Weight_in_KG")),
        "quantity": number(row.get("Quantity")),
        "quantity_unit": _text(row.get("Quantity_Unit")),
        "customs_value_usd": amount(row.get("CIF")),
    }


def _ports(value):
    """{'Shanghai': {port_location: {lat, lon}, shipments}} -> [{port, latitude, longitude, shipments}], largest first."""
    rows = [{"port": _text(name), "latitude": number(as_dict(as_dict(item).get("port_location")).get("lat")),
             "longitude": number(as_dict(as_dict(item).get("port_location")).get("lon")),
             "shipments": to_int(as_dict(item).get("shipments"))} for name, item in as_dict(value).items()]
    return sorted(rows, key=lambda row: -(row["shipments"] or 0))


def _map_table(value):
    """The map of an HS code or location page -> its parts, {} when the page has none. Most pages
    send it packed; an HS code's country page sends it as it is."""
    if isinstance(value, dict):
        return value
    return as_dict(compress_json.unpack(value)) if isinstance(value, list) else {}


def _port_pairs(value):
    return [{"exit_port": _text(pair.get("exit_port")), "exit_port_country": _text(pair.get("exit_port_country")),
             "entry_port": _text(pair.get("entry_port"))} for pair in map(as_dict, as_list(value))]


def _first(rows, *keys):
    """The first dict in the page's flight rows that has all of `keys`, its references followed."""
    found = flight.props_with(rows, *keys)
    return found[0] if found else None


def _route(rows):
    """The page's own path segments (row 0 holds them: ['', 'hs-codes', '<slug>', 'china']), empties dropped."""
    return [part for part in as_list(as_dict(rows.get("0")).get("c")) if isinstance(part, str) and part]


def _page_slug(rows):
    """The slug of the page's own route (row 0 holds its path segments: ['', 'supplier', '<slug>'])."""
    segments = _route(rows)
    if len(segments) >= 2 and segments[0] in refs.KINDS:
        return segments[1].lower()
    return None


def _referenced(value, rows):
    """A value the record names by a path reference ("$6:props:…") -> the value; anything else as it is."""
    if isinstance(value, str) and value.startswith("$") and ":" in value:
        return flight.path_value(value, rows)
    return value


# ---- search --------------------------------------------------------------------------

def parse_search(payload):
    """A /api/search or /api/search/addresses answer -> {results, total_count, total_pages, total_shipments}.
    The address search publishes no hit count; a page past the end has no rows."""
    payload = as_dict(payload)
    results = []
    for row in map(as_dict, as_list(payload.get("searchResults"))):
        path = row.get("url")
        results.append({
            "name": _text(row.get("title")),
            "slug": refs.slug_of(path),
            "type": _text(row.get("type")),
            "link": refs.site_link(path),
            "address": _text(row.get("address")),
            "country_code": _text(row.get("countryCode")),
            "total_shipments": to_int(row.get("totalShipments")),
            "most_recent_shipment_date": _date(row.get("mostRecentShipment")),
            "other_addresses_count": to_int(row.get("otherAddressesCount")),
            "other_names_count": to_int(row.get("otherNamesCount")),
        })
    return {
        "results": results,
        "total_count": to_int(payload.get("totalHits")) if "totalHits" in payload else None,
        "total_pages": to_int(payload.get("totalPages")),
        "total_shipments": to_int(payload.get("totalShipments")),
    }


def parse_hs_search(payload):
    """A /api/search/hs-codes answer -> {results, total_pages}."""
    payload = as_dict(payload)
    results = []
    for row in map(as_dict, as_list(payload.get("searchResults"))):
        slug = _text(row.get("url"))
        results.append({
            "hs_code": _text(row.get("title")),
            "description": _text(row.get("shortHsCodeData")),
            "full_description": _text(row.get("exactHsCodeData")),
            "link": f"{refs.SITE}/hs-codes/{slug}" if slug else None,
            "total_shipments": to_int(row.get("totalShipments")),
        })
    return {"results": results, "total_pages": to_int(payload.get("totalPages"))}


def parse_hs_list(payload):
    """The /api/hscodes-list answer -> the HS tree: [{hs_code, description, shipments, link, children}]
    (chapters, their 4-digit headings, their 6-digit codes). [] when the answer holds no tree. The
    site's tree also holds empty entries ({"childCodes": []}: 71 of them on 2026-12-02, no code, no
    name, no link); they are left out."""
    def nodes(items):
        out = []
        for item in map(as_dict, as_list(items)):
            if not _text(item.get("hs_code")):
                continue
            out.append({"hs_code": _text(item.get("hs_code")), "description": _text(item.get("description")),
                        "shipments": to_int(item.get("shipments")), "link": refs.site_link(item.get("url")),
                        "children": nodes(item.get("childCodes"))})
        return out
    return nodes(compress_json.unpack(as_dict(payload).get("data")))


def parse_suggestions(payload):
    """An autocomplete answer -> [{suggestion, type, hs_code, description}]. A name suggestion has no
    code; a code suggestion ('090112 - Coffee, tea…') is split into its code ('0901.12') and text."""
    out = []
    for item in map(as_dict, as_list(payload)):
        text = _text(item.get("suggestion"))
        if not text:
            continue
        if item.get("type") == "hsCode":
            code, _, description = text.partition(" - ")
            digits = code.strip()
            out.append({"suggestion": text, "type": "hs_code",
                        "hs_code": refs.hs_code_dotted(digits) if digits.isdigit() else None,
                        "description": _text(description)})
        else:
            out.append({"suggestion": text, "type": _text(item.get("type")), "hs_code": None, "description": None})
    return out


# ---- a company or supplier profile ---------------------------------------------------

def _areas(data):
    """The address's places, widest first (state, county, ..., city): loc1 ... loc5."""
    out = []
    for index in range(1, 6):
        name = _text(data.get(f"company_address_loc{index}"))
        if not name:
            continue
        out.append({"name": name, "type": _text(data.get(f"company_address_loc{index}_type")),
                    "latitude": number(data.get(f"company_address_loc{index}_lat")),
                    "longitude": number(data.get(f"company_address_loc{index}_long")),
                    "link": refs.site_link(data.get(f"company_address_loc{index}_url"))})
    return out


def parse_profile(html):
    """A /company/<slug> or /supplier/<slug> page -> the full record, its 50 newest shipments
    included. None when the page holds no profile (a not-found page, the sign-up wall)."""
    rows = flight.rows(html)
    top = _first(rows, "organization", "companySlug")
    org = as_dict(top.get("organization")) if top else {}
    data = as_dict(org.get("data"))
    if not data:
        return None
    kind = _text(org.get("type"))
    slug = _text(top.get("companySlug")) or _page_slug(rows)      # a supplier page leaves companySlug undefined
    hs_lookup = data.get("vendor_table_hs_codes")
    date_range = as_dict(data.get("company_date_range"))
    growth = as_dict(data.get("quarterly_growth_shipments"))
    countries, continents = _countries(data.get("country_graph_legend"))
    owner = {"name": _text(data.get("company_name")), "slug": slug, "type": kind,
             "link": f"{refs.SITE}/{kind}/{slug}" if kind and slug else None}
    website, other_websites = _websites(
        _domain(data.get("company_website")),
        [{"website": _domain(item.get("website")), "mentions": to_int(item.get("frequency"))}
         for item in map(as_dict, as_list(_referenced(data.get("company_other_websites"), rows)))
         if _domain(as_dict(item).get("website"))])
    bookmarks = as_dict(data.get("bookmarks"))
    record = {
        "slug": slug,
        "name": owner["name"],
        "type": kind,
        "link": owner["link"],
        "also_known_as": [name for name in map(_text, as_list(data.get("company_also_known_names"))) if name],
        "website": website,
        "other_websites": other_websites,
        "country": _text(data.get("serp_country")),
        "country_code": _text(data.get("serp_country_code")),
        "address": {
            "text": _text(data.get("company_address")),
            "as_written": _text(data.get("company_address_plain")),
            "country": _text(data.get("company_address_country_name")),
            "country_code": _text(data.get("company_address_country")),
            "country_link": refs.site_link(data.get("company_address_country_url")),
            "shipments": to_int(data.get("company_address_shipments")),
            "link": refs.site_link(data.get("company_address_url")),
            "location_link": refs.site_link(data.get("company_address_loc_url")
                                            or data.get("supplier_address_loc_url")),
            "areas": _areas(data),
        },
        "total_shipments": to_int(data.get("total_shipments")),
        "shipments_last_12_months": to_int(data.get("shipments_12m")),
        "first_shipment_date": _date(date_range.get("start_date")),
        "last_shipment_date": _date(date_range.get("end_date")),
        "quarterly_growth": {
            "months": [month for month in map(_month, as_list(growth.get("months"))) if month],
            "shipments_change": to_int(growth.get("shipments")),
            "percent_change": number(growth.get("shipments_percents")),
        } if growth else None,
        "estimated_shipping_cost_usd": amount(data.get("total_shipping_cost")),
        "shipping_cost_coverage_percent": number(data.get("shipping_cost_coverage")),
        "avg_teu_per_shipment": _periods(data.get("avg_teu_per_shipment")),
        "avg_teu_per_month": _periods(data.get("avg_teu_per_month")),
        "top_hs_chapters": [{"chapter": _text(chapter), "description": _text(as_dict(item).get("description")),
                             "shipments": to_int(as_dict(item).get("shipments"))}
                            for chapter, item in as_dict(data.get("serp_top_three_imports")).items()],
        "is_on_forced_labor_list": bool_or_none(data.get("uflpa")),
        "forced_labor_list_link": _text(data.get("uflpa_url")),
        "has_internal_shipments": bool_or_none(data.get("has_internal_shipments")),
        "internal_partners_count": to_int(data.get("internal_suppliers_count")),
        "other_companies_at_address": to_int(data.get("other_companies")),
        "partners": [_party_row(row) for row in as_list(data.get("vendor_table"))],
        "partner_hs_codes": _hs_code_index(hs_lookup),
        "partner_countries": countries,
        "partner_continents": continents,
        "hs_codes": _hs_tree(data.get("company_hs_codes")),
        "hts_codes": [{"hts_code": _text(item.get("hts_code")), "description": _text(item.get("description")),
                       "shipments": to_int(item.get("shipments")),
                       "most_recent_shipment_date": _date(item.get("most_recent_shipment")),
                       "bill_of_lading": _text(item.get("bol_number")),
                       "product_description": _text(item.get("product_description"))}
                      for item in map(as_dict, as_list(data.get("company_hts_codes")))],
        "carriers": [{"scac_code": _text(item.get("code")), "name": _text(item.get("name")),
                      "link": refs.site_link(item.get("url")), "shipments": to_int(item.get("shipments")),
                      "shipments_last_12_months": to_int(item.get("shipments_12m")),
                      "shipments_months_13_to_24": to_int(item.get("shipments_12_24m")),
                      "yoy_change_percent": number(item.get("yoy")),
                      "service_types": [{"service_type": _text(kind_.get("service_type")),
                                         "shipments": to_int(kind_.get("shipments")),
                                         "percent": number(kind_.get("shipments_perc"))}
                                        for kind_ in map(as_dict, as_list(item.get("service_types")))]}
                     for item in map(as_dict, as_list(data.get("top_scac_codes")))],
        "carriers_by_country": [{"country": _text(country), "carriers": [c for c in map(_text, as_list(names)) if c]}
                                for country, names in as_dict(data.get("carriers_per_country")).items()],
        "carrier_diversity": number(data.get("scac_codes_diversity")),
        "carrier_diversity_normalized": number(data.get("scac_codes_diversity_normalized")),
        "containers": _containers(data.get("company_containers")),
        "container_loads": _container_loads(data.get("company_containers_load")),
        "bill_types": [{"bill_type": _BILL_TYPES.get(item.get("bill_type"), _text(item.get("bill_type"))),
                        "shipments": to_int(item.get("shipments"))}
                       for item in map(as_dict, as_list(data.get("bill_type_shipments")))],
        "trade_lanes": _lanes(data.get("lane_permutations")),
        "notify_parties": {
            "shipments": to_int(data.get("notify_party_shipments")),
            "percent": number(data.get("notify_party_shipments_perc")),
            "internal_shipments": to_int(data.get("internal_notify_party_shipments")),
            "internal_percent": number(data.get("internal_notify_party_shipments_perc")),
            "parties": [{"name": _name(item.get("notify_party")), "link": refs.site_link(item.get("url")),
                         "address": _text(item.get("address")), "shipments": to_int(item.get("shipments")),
                         "shipments_last_12_months": to_int(item.get("shipments_12m")),
                         "shipments_months_13_to_24": to_int(item.get("shipments_12_24m")),
                         "yoy_change_percent": number(item.get("yoy")),
                         "is_internal": bool_or_none(item.get("internal"))}
                        for item in map(as_dict, as_list(data.get("notify_party_table")))],
        },
        "other_addresses": [{"address": _text(item.get("address")), "shipments": to_int(item.get("shipments")),
                             "other_companies": to_int(item.get("other_companies")),
                             "link": refs.site_link(item.get("company_address_url"))}
                            for item in map(as_dict, as_list(data.get("company_other_addresses")))],
        "product_tags": _tags(data.get("tags")),
        "trademarks": [{"name": _text(item.get("name")), "trademarks_count": to_int(item.get("trademarks_count")),
                        "link": _text(item.get("url"))}
                       for item in map(as_dict, as_list(data.get("trademarks")))],
        "mexico_profiles": [{"name": _text(item.get("name")), "shipments": to_int(item.get("shipments")),
                             "link": refs.site_link(item.get("url"))}
                            for item in map(as_dict, as_list(data.get("company_mx_data_matches")))],
        "confidentiality_periods": [{"start_date": _date(item.get("start")), "end_date": _date(item.get("end"))}
                                    for item in map(as_dict, as_list(data.get("manifest_confidentiality")))],
        "charts": {
            "imports_per_country": _text(data.get("importsPerCountryPng")),
            "top_relationships": _text(data.get("top10RelationshipsPng")),
            "shipment_history": _text(data.get("totalSeaShipmentsOverTimePng")),
            "product_breakdown": _text(data.get("productBreakdownPng")),
        },
        "monthly_shipments": _series(_referenced(data.get("company_time_series"), rows),
                                     (("china_shipments", "china_shipments"), ("china_weight", "china_weight_kg"),
                                      ("china_teu", "china_teu"))),
        "shipments": [_shipment(row, owner) for row in as_list(data.get("minimal_bol"))],
        # what the record carries and the page shows nowhere (api.py leaves these out unless
        # config.IMPORTYETI_UNSHOWN_FIELDS is on)
        "shipments_with_customs_value": [_valued_shipment(row) for row in as_list(data.get("cif_bol"))],
        "weekly_shipping_delays": [{"week_start": _date(week), "average_delay": number(delay)}
                                   for week, delay in as_dict(data.get("avg_shipping_delay_per_week")).items()],
        "recent_changes": {
            "new_shipments": to_int(bookmarks.get("new_shipments")),
            "new_partners": [{"name": _name(item.get("vendor_name")), "country": _text(item.get("country")),
                              "country_code": _text(item.get("country_code"))}
                             for item in map(as_dict, as_list(bookmarks.get("new_vendors")))],
            "new_addresses": [a for a in (_text(as_dict(item).get("address"))
                                          for item in as_list(bookmarks.get("new_addresses"))) if a],
            "new_carriers": [{"scac_code": _text(item.get("code")), "name": _text(item.get("name"))}
                             for item in map(as_dict, as_list(bookmarks.get("new_scac_codes")))],
            "new_container_types": [t for t in (_text(as_dict(item).get("type"))
                                                for item in as_list(bookmarks.get("new_containers"))) if t],
        } if bookmarks else None,
        "database_updated": _month_first_date(org.get("databaseUpdated")),
    }
    return record


# ---- an HS code page -----------------------------------------------------------------

def _aggregate(data, rows):
    """What an HS code page and a location page share: totals, the two tables, the newest
    shipments, the map."""
    hs_lookup = data.get("vendor_table_hs_codes")
    date_range = as_dict(data.get("date_range"))
    totals = as_dict(data.get("totals"))
    table = _map_table(data.get("map_table"))
    return {
        "total_shipments": to_int(data.get("total_shipments")),
        "total_weight_kg": number(totals.get("weight")),
        "total_teu": number(totals.get("teu")),
        "first_shipment_date": _date(date_range.get("start_date")),
        "last_shipment_date": _date(date_range.get("end_date")),
    }, {
        "entry_ports": _ports(table.get("entry_ports")),
        "exit_ports": _ports(table.get("exit_ports")),
        "port_pairs": _port_pairs(table.get("port_to_port_geographic")),
        "product_tags": _tags(data.get("tags")),
        "monthly_shipments": _series(data.get("time_series"),
                                     (("total_companies", "companies"), ("total_suppliers", "suppliers"))),
        "shipments": [_shipment(row) for row in as_list(data.get("minimal_bol"))],
    }, hs_lookup, table


def parse_hs_code(html):
    """An /hs-codes/... page -> the record. None when the page holds no HS code."""
    rows = flight.rows(html)
    data = _first(rows, "short_hs_code_data", "hs_code")
    if not data:
        return None
    wrapper = _first(rows, "codeTitle", "data") or {}
    head, tail, hs_lookup, table = _aggregate(data, rows)
    companies = [_party_row(row) for row in as_list(data.get("company_table"))]
    _name_bill_companies(tail["shipments"], companies)
    countries, continents = _countries(data.get("country_graph_legend"))
    code = _text(data.get("hs_code"))
    volumes = as_dict(table.get("shipments_by_country"))
    route = _route(rows)                    # ['hs-codes', '<digits>-<words>'] and, on a country's page, its slug
    on_country = len(route) >= 3 and route[0] == "hs-codes"
    return {
        "hs_code": code,
        "description": _text(data.get("short_hs_code_data")),
        "full_description": _text(data.get("exact_hs_code_data")),
        "link": f"{refs.SITE}/{'/'.join(route)}" if len(route) >= 2 and route[0] == "hs-codes" else None,
        "slug": route[1] if len(route) >= 2 and route[0] == "hs-codes" else None,
        "country": (countries[0]["country"] if countries else None) if on_country else None,
        "country_slug": route[2] if on_country else None,
        **head,
        "tariff_lines": [{"hs_code": _text(item.get("hs_code")), "description": _text(item.get("description")),
                          "tariff": _text(item.get("tariff"))}
                         for item in map(as_dict, as_list(data.get("hs_code_data")))],
        "companies": companies,
        "suppliers": [_party_row(row) for row in as_list(data.get("vendor_table"))],
        "party_hs_codes": _hs_code_index(hs_lookup),
        "supplier_countries": countries,
        "supplier_continents": continents,
        "country_pages": [{"country": _text(item.get("country")), "shipments": to_int(volumes.get(item.get("country"))),
                           "link": refs.site_link(item.get("url"))}
                          for item in map(as_dict, as_list(table.get("country_urls")))],
        "container_types": sorted(({"type": _text(kind), "containers": to_int(count)}
                                   for kind, count in as_dict(data.get("container_types")).items()),
                                  key=lambda row: -(row["containers"] or 0)),
        **tail,
        "database_updated": _month_first_date(wrapper.get("databaseUpdated")),
    }


# ---- a location page -----------------------------------------------------------------

def _places(value):
    return [{"name": _text(item.get("name")), "shipments": to_int(item.get("shipments")),
             "shipments_percent": number(item.get("shipments_perc")), "link": refs.site_link(item.get("url")),
             **({"is_current": True} if item.get("current") else {})}
            for item in map(as_dict, as_list(value))]


def parse_location(html):
    """A /location/... page -> the record. None when the page holds no location."""
    rows = flight.rows(html)
    top = _first(rows, "locationData")
    data = as_dict(top.get("locationData")) if top else {}
    if not data:
        return None
    head, tail, hs_lookup, _table = _aggregate(data, rows)
    parties = [_party_row(row) for row in as_list(data.get("vendor_table"))]
    _name_bill_companies(tail["shipments"], parties)
    path = _text(data.get("url")) or ""
    parts = [part for part in path.split("/") if part]
    kind = parts[1] if len(parts) > 2 and parts[1] in refs.KINDS else None
    return {
        "name": _text(data.get("name")),
        "type": _text(data.get("type")),
        "party_type": kind,
        "link": refs.site_link(path),
        "geo_code": _text(data.get("geo_code")),
        "country_code": (_text(data.get("country_code")) or "").upper() or None,
        "latitude": number(data.get("latitude")),
        "longitude": number(data.get("longitude")),
        "parents": [{"name": _text(item.get("name")), "type": _text(item.get("type")),
                     "link": refs.site_link(item.get("url"))}
                    for item in map(as_dict, as_list(data.get("geo_code_parents")))],
        **head,
        "parties": parties,
        "party_hs_codes": _hs_code_index(hs_lookup),
        "hs_codes": _hs_tree(data.get("hs_codes")),
        "trade_lanes": _lanes(data.get("lane_permutations")),
        "nearby_locations": _places(data.get("nearby_locations")),
        "area_locations": _places(data.get("area_locations")),
        **tail,
        "database_updated": _month_first_date(top.get("databaseUpdated")),
    }
