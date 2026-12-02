"""ImportYeti transport: plain curl_cffi with chrome TLS. No browser, no
login, no cookie and no token: every surface answers a fresh visitor.

The site counts pageviews per IP address and asks for a login after 25
("We now require a login after 25 pageviews per IP address"). So every
thread's session rides an exit of its own (config.IMPORTYETI_EXIT, a clean
exit pool: a new address per session) and is replaced after
config.IMPORTYETI_CALLS_PER_EXIT calls, or sooner when an answer's own
`requestLimitRemaining` falls to config.IMPORTYETI_MIN_VIEWS_LEFT. A
retryable failure drops the session too, so the retry rides a fresh exit.

Upstream surfaces, all on www.importyeti.com:

  JSON calls the site's own pages make (header `api_auth: true`)
    /api/search?q=            companies and suppliers by name, 10 a page.
                              Filters, all lower-case (the page's own
                              camelCase names are ignored by this call):
                              type=company|supplier, mostrecentshipment=<N>mo,
                              shipmentstotal=<N>, includetrademarks=true, page.
                              Signed out, pages 1-14 answer; page 15 is empty.
    /api/search/addresses?q=  the same rows found by words of an address;
                              type, mostrecentshipment, shipmentstotal, page.
    /api/search/hs-codes?q=   HS codes by a 6-digit code or a word, 10 a page.
    /api/hscodes-list         the whole HS tree in one answer, packed
                              (scraper_utils.compress_json). Not counted as a
                              pageview.
    /api/autocomplete/<q>, /api/autocomplete-hs-codes/<q>
                              5 name suggestions / up to 10 code suggestions.
                              Not counted as a pageview.

  Pages (the record sits in the page's flight data, scraper_utils.flight)
    /company/<slug>, /supplier/<slug>     a profile, 170-810 KB
    /hs-codes/<digits>                    an HS code; /hs-codes/<slug>/<country>
                                          the same for one supplier country
                                          (the full slug is needed there)
    /location/<supplier|company>/<country>/country, and deeper links

How the site says no:
    HTTP 404                 an unknown company / supplier / code / location
    HTTP 429 + JSON          {"message": "...25 pageviews per IP address", "error": true}
    HTTP 429 + a check page  the same limit on a page
    HTTP 200, no record      the sign-up wall in place of the page (61 KB)
    HTTP 502 + JSON          the origin failed; the next try answers

Failure taxonomy (scraper_errors, mapped to HTTP by route_glue):
  ImportyetiUpstreamError  transport failure / 5xx / unexpected body   retryable
  ImportyetiBlocked        401 / 403 / 429 / the sign-up wall          retryable
  ImportyetiBadRequest     the site rejected the parameters (400)      never retried
  ImportyetiNotFound       unknown company / supplier / code / place   never retried
"""
import json
import threading
from urllib.parse import quote, urlencode

import config
import egress
from importyeti.refs import SITE
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from scraper_utils import retry, sessions
from scraper_utils.pages import is_challenged

IMPERSONATE = "chrome"
API = SITE + "/api"
API_TIMEOUT = 20
LIST_TIMEOUT = 40      # the HS tree is 973 KB
PAGE_TIMEOUT = 40      # a profile page is up to 810 KB

# The headers of the site's own calls (samples/calls/p1-02-www_api_search.request.json and the page
# request next to samples/pages/2-company_apple_*.html). The session adds its own user-agent, client
# hints, accept-encoding and the Accept-Language of its exit.
API_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "api_auth": "true",
    "priority": "u=1, i",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}
PAGE_HEADERS = {
    "accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,image/webp,"
               "image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"),
    "priority": "u=0, i",
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
}

# What a real page of each kind holds, as its HTML writes it. The sign-up wall the site serves with
# HTTP 200 once an address has used its pageviews holds none of them.
PROFILE_MARKER = "companySlug"
HS_CODE_MARKER = "short_hs_code_data"
LOCATION_MARKER = "locationData"
SUGGESTION_LENGTH = 15      # the site's search box sends the first 15 characters of what was typed


class ImportyetiUpstreamError(UpstreamError):
    """Transport failure, 5xx or an unexpected payload — retryable."""


class ImportyetiBlocked(ImportyetiUpstreamError, Blocked):
    """401 / 403 / 429, a check page, or the sign-up wall in place of a page — retryable on a new exit."""


class ImportyetiBadRequest(BadRequest):
    """The site rejected the parameters (HTTP 400) — never retried."""


class ImportyetiNotFound(NotFound):
    """No such company, supplier, HS code or location — never retried."""


# ---- sessions ------------------------------------------------------------------------

# One curl session per request thread (a curl handle must not be shared across threads), each on
# an exit of its own. `_local.calls` counts the calls the session's address has served.
_local = threading.local()


def _session():
    return sessions.thread_session(
        _local, lambda: egress.exit_session(config.IMPORTYETI_EXIT, impersonate=IMPERSONATE))


def _drop_session():
    """Close the thread's session: the next call rides a fresh exit with all its pageviews."""
    sessions.drop(_local)
    _local.calls = 0


def _retrying(fn):
    """fn() under the shared retry policy: only ImportyetiUpstreamError (Blocked included) is
    retried; NotFound and BadRequest surface at once."""
    return retry.run(fn, config, ImportyetiUpstreamError, lambda e: _drop_session())


def _charge():
    """Count one call against the session's address; an address that has served its share is left
    before the site refuses it."""
    if getattr(_local, "calls", 0) >= config.IMPORTYETI_CALLS_PER_EXIT:
        _drop_session()
    _local.calls = getattr(_local, "calls", 0) + 1


def _note_views_left(left):
    """What an answer says its address has left (`requestLimitRemaining`): at the floor, the next
    call takes a new exit."""
    if isinstance(left, int) and not isinstance(left, bool) and left <= config.IMPORTYETI_MIN_VIEWS_LEFT:
        _local.calls = config.IMPORTYETI_CALLS_PER_EXIT


# ---- one request ---------------------------------------------------------------------

def _get(url, headers, timeout, label, counted=True):
    """One GET -> the response of a 200. Everything else raises the site's own error."""
    if counted:
        _charge()
    try:
        resp = _session().get(url, headers=headers, timeout=timeout)
    except Exception as e:
        raise ImportyetiUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")
    status = resp.status_code
    if status == 200:
        return resp
    if status == 404:
        raise ImportyetiNotFound(f"{label} not found")
    if status == 400:
        raise ImportyetiBadRequest(f"the site rejected {label}: {resp.text[:160]!r}")
    if status == 429:
        raise ImportyetiBlocked(f"this address has used its pageviews ({label}, HTTP 429)")
    if status in (401, 403) or is_challenged(status, resp.headers, resp.text):
        raise ImportyetiBlocked(f"refused ({label}, HTTP {status})")
    raise ImportyetiUpstreamError(f"HTTP {status} for {label}: {resp.text[:120]!r}")


def _get_json(path, params, referer, label, timeout=API_TIMEOUT, counted=True):
    url = API + path + ("?" + urlencode(params) if params else "")
    headers = dict(API_HEADERS, referer=SITE + referer)

    def once():
        resp = _get(url, headers, timeout, label, counted)
        try:
            payload = json.loads(resp.text)
        except ValueError:
            raise ImportyetiBlocked(f"a page where JSON was expected ({label}): {resp.text[:120]!r}")
        if isinstance(payload, dict):
            if payload.get("error") is True:
                raise ImportyetiBlocked(f"the site refused {label}: {str(payload.get('message'))[:160]}")
            _note_views_left(payload.get("requestLimitRemaining"))
        return payload
    return _retrying(once)


def _get_page(path, marker, label):
    def once():
        resp = _get(SITE + path, PAGE_HEADERS, PAGE_TIMEOUT, label)
        text = resp.text
        if is_challenged(resp.status_code, resp.headers, text):
            raise ImportyetiBlocked(f"a check page in place of {label}")
        if marker not in text:
            # HTTP 200 without the record: the sign-up wall of an address that has used its pageviews
            raise ImportyetiBlocked(f"the sign-up wall in place of {label}")
        return text
    return _retrying(once)


# ---- the JSON calls ------------------------------------------------------------------

def search_params(query, kind=None, months=None, min_shipments=None, include_related=False, page=1):
    """The query of a search call, with the names and values the site's API reads."""
    params = {"q": query}
    if kind:
        params["type"] = kind
    if months:
        params["mostrecentshipment"] = f"{months}mo"
    if min_shipments:
        params["shipmentstotal"] = str(min_shipments)
    if include_related:
        params["includetrademarks"] = "true"
    if page and page > 1:
        params["page"] = str(page)
    return params


def fetch_search(query, kind=None, months=None, min_shipments=None, include_related=False, page=1):
    """GET /api/search -> {searchResults, totalPages, totalHits, totalShipments, ...} (10 rows)."""
    params = search_params(query, kind, months, min_shipments, include_related, page)
    return _expect_dict(_get_json("/search", params, "/search?" + urlencode({"q": query}), "search"), "search")


def fetch_address_search(query, kind=None, months=None, min_shipments=None, page=1):
    """GET /api/search/addresses -> {searchResults, totalPages} (10 rows; no hit count)."""
    params = search_params(query, kind, months, min_shipments, False, page)
    return _expect_dict(_get_json("/search/addresses", params, "/search/addresses?" + urlencode({"q": query}),
                                  "address search"), "address search")


def fetch_hs_search(query, page=1):
    """GET /api/search/hs-codes -> {searchResults, totalPages} (10 rows)."""
    params = search_params(query, page=page)
    return _expect_dict(_get_json("/search/hs-codes", params, "/search/hs-codes?" + urlencode({"q": query}),
                                  "HS code search"), "HS code search")


def fetch_hs_list():
    """GET /api/hscodes-list -> {"data": <the whole HS tree, packed>}."""
    return _expect_dict(_get_json("/hscodes-list", None, "/search/hs-codes", "HS code list",
                                  timeout=LIST_TIMEOUT, counted=False), "HS code list")


def suggestion_term(query):
    """What the site's search box sends for what was typed: no "/", the first 15 characters."""
    return query.replace("/", "")[:SUGGESTION_LENGTH].strip()


def fetch_suggestions(query, hs_codes=False):
    """GET /api/autocomplete/<q> (names) or /api/autocomplete-hs-codes/<q> -> [{suggestion, type}]."""
    path = "/autocomplete-hs-codes/" if hs_codes else "/autocomplete/"
    payload = _get_json(path + quote(suggestion_term(query), safe=""), None, "/", "suggestions", counted=False)
    if not isinstance(payload, list):
        raise ImportyetiUpstreamError(f"unexpected suggestions payload: {str(payload)[:120]!r}")
    return payload


def _expect_dict(payload, label):
    if not isinstance(payload, dict):
        raise ImportyetiUpstreamError(f"unexpected {label} payload: {str(payload)[:120]!r}")
    return payload


# ---- the pages -----------------------------------------------------------------------

def fetch_profile(kind, slug):
    """GET /company/<slug> or /supplier/<slug> -> the page HTML."""
    return _get_page(f"/{kind}/{slug}", PROFILE_MARKER, f"{kind} {slug}")


def fetch_hs_code(path):
    """GET an HS code page by its path ('/hs-codes/851762', or the full slug with a country)."""
    return _get_page(path, HS_CODE_MARKER, f"HS code page {path}")


def fetch_location(path):
    """GET a location page by its path ('/location/supplier/china/country')."""
    return _get_page(path, LOCATION_MARKER, f"location {path}")
