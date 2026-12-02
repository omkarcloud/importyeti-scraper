"""Offline tests for the ImportYeti transport: how an answer is classified,
and when a session's address is left for a fresh one. No request leaves.

    python -m pytest importyeti/test_fetch.py -q
"""
import gzip
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from importyeti import fetch  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def body(name):
    path = os.path.join(FIXTURES, name)
    if name.endswith(".gz"):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return f.read()
    with open(path, encoding="utf-8") as f:
        return f.read()


class Response:
    def __init__(self, status, text, headers=None):
        self.status_code, self.text, self.headers = status, text, headers or {}


class Session:
    """Answers the queued responses in order and records what was asked."""

    def __init__(self, *responses):
        self.responses, self.calls, self.closed = list(responses), [], False

    def get(self, url, headers=None, timeout=None):
        self.calls.append((url, headers))
        answer = self.responses.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self):
        self.closed = True


@pytest.fixture
def sessions(monkeypatch):
    """Every new session the transport builds comes from this list, in order."""
    built = []
    queue = []

    def build(exit_name, impersonate="chrome"):
        assert exit_name == config.IMPORTYETI_EXIT and impersonate == "chrome"
        session = queue.pop(0)
        built.append(session)
        return session
    monkeypatch.setattr(fetch.egress, "exit_session", build)
    monkeypatch.setattr(config, "RETRY_BACKOFF", 0)
    fetch._drop_session()
    yield queue, built
    fetch._drop_session()


SEARCH = body("search_apple.json")


def test_search_is_sent_as_the_page_sends_it(sessions):
    queue, _built = sessions
    session = Session(Response(200, SEARCH))
    queue.append(session)
    payload = fetch.fetch_search("apple tree", kind="supplier", months=12, min_shipments=500, include_related=True, page=2)
    assert len(payload["searchResults"]) == 10
    url, headers = session.calls[0]
    assert url == ("https://www.importyeti.com/api/search?q=apple+tree&type=supplier&mostrecentshipment=12mo"
                   "&shipmentstotal=500&includetrademarks=true&page=2")
    assert headers["api_auth"] == "true" and headers["accept"] == "application/json, text/plain, */*"
    assert headers["referer"] == "https://www.importyeti.com/search?q=apple+tree"
    assert headers["sec-fetch-site"] == "same-origin" and "user-agent" not in headers and "accept-language" not in headers


def test_search_params_leave_out_what_is_not_asked():
    assert fetch.search_params("apple") == {"q": "apple"}                       # no type=any, no page=1
    assert fetch.search_params("apple", page=1) == {"q": "apple"}
    assert fetch.search_params("apple", months=6)["mostrecentshipment"] == "6mo"


def test_the_other_json_calls(sessions):
    queue, _built = sessions
    session = Session(Response(200, body("search_addresses_apple.json")), Response(200, body("hs_search_coffee.json")),
                      Response(200, body("suggestions_apple.json")), Response(200, body("suggestions_hs_coffee.json")))
    queue.append(session)
    assert len(fetch.fetch_address_search("apple", kind="company", page=3)["searchResults"]) == 10
    assert len(fetch.fetch_hs_search("coffee")["searchResults"]) == 10
    assert len(fetch.fetch_suggestions("apple/ tree international trading")) == 5
    assert len(fetch.fetch_suggestions("coffee", hs_codes=True)) == 10
    urls = [url for url, _headers in session.calls]
    assert urls == ["https://www.importyeti.com/api/search/addresses?q=apple&type=company&page=3",
                    "https://www.importyeti.com/api/search/hs-codes?q=coffee",
                    "https://www.importyeti.com/api/autocomplete/apple%20tree%20inte",      # no "/", 15 characters
                    "https://www.importyeti.com/api/autocomplete-hs-codes/coffee"]
    assert session.calls[0][1]["referer"] == "https://www.importyeti.com/search/addresses?q=apple"


def test_a_page_is_sent_as_a_browser_opens_it(sessions):
    queue, _built = sessions
    session = Session(Response(200, body("company_apple.html.gz")))
    queue.append(session)
    html = fetch.fetch_profile("company", "apple")
    assert "companySlug" in html
    url, headers = session.calls[0]
    assert url == "https://www.importyeti.com/company/apple"
    assert headers["sec-fetch-mode"] == "navigate" and headers["upgrade-insecure-requests"] == "1"
    assert "api_auth" not in headers


def test_not_found_is_final(sessions):
    queue, built = sessions
    queue.append(Session(Response(404, body("company_not_found.html.gz"))))
    with pytest.raises(fetch.ImportyetiNotFound):
        fetch.fetch_profile("company", "zzqqxxyy")
    assert len(built) == 1 and len(built[0].calls) == 1          # no retry


@pytest.mark.parametrize("refusal", [
    Response(429, body("limit_429.json")),                        # the JSON calls' refusal
    Response(429, body("challenge_429.html.gz")),                 # the check page
    Response(403, "<html>Just a moment...</html>"),
    Response(200, "<html>Just a moment...</html>", {"cf-mitigated": "challenge"}),
])
def test_a_refused_search_moves_to_a_fresh_exit(sessions, refusal):
    queue, built = sessions
    queue.extend([Session(refusal), Session(Response(200, SEARCH))])
    assert len(fetch.fetch_search("apple")["searchResults"]) == 10
    assert len(built) == 2 and built[0].closed and not built[1].closed


def test_the_sign_up_wall_is_a_refusal_although_it_answers_200(sessions):
    queue, built = sessions
    queue.extend([Session(Response(200, body("limit_wall.html.gz"))), Session(Response(200, body("company_apple.html.gz")))])
    assert "companySlug" in fetch.fetch_profile("company", "apple")
    assert len(built) == 2 and built[0].closed


def test_a_refusal_on_every_exit_surfaces_as_blocked(sessions):
    queue, built = sessions
    queue.extend(Session(Response(429, body("limit_429.json"))) for _ in range(config.MAX_RETRIES))
    with pytest.raises(fetch.ImportyetiBlocked):
        fetch.fetch_search("apple")
    assert len(built) == config.MAX_RETRIES and all(session.closed for session in built)


def test_origin_error_and_transport_failure_are_retried(sessions):
    queue, built = sessions
    queue.extend([Session(Response(502, body("bad_gateway_502.json"))), Session(ConnectionError("reset")),
                  Session(Response(200, body("suggestions_apple.json")))])
    assert len(fetch.fetch_suggestions("apple")) == 5
    assert len(built) == 3


def test_a_page_where_json_was_expected_is_a_refusal(sessions):
    queue, _built = sessions
    queue.extend(Session(Response(200, "<html>Sign up</html>")) for _ in range(config.MAX_RETRIES))
    with pytest.raises(fetch.ImportyetiBlocked):
        fetch.fetch_search("apple")


def test_bad_request_is_final(sessions):
    queue, built = sessions
    queue.append(Session(Response(400, "bad")))
    with pytest.raises(fetch.ImportyetiBadRequest):
        fetch.fetch_search("apple")
    assert len(built[0].calls) == 1


def test_an_address_is_left_after_its_share_of_calls(sessions, monkeypatch):
    queue, built = sessions
    monkeypatch.setattr(config, "IMPORTYETI_CALLS_PER_EXIT", 3)
    answer = '{"searchResults": [], "totalPages": 0, "requestLimitRemaining": 20}'
    queue.extend([Session(*[Response(200, answer)] * 3), Session(*[Response(200, answer)] * 3)])
    for _ in range(5):
        fetch.fetch_search("apple")
    assert [len(session.calls) for session in built] == [3, 2] and built[0].closed


def test_an_address_is_left_when_its_own_count_runs_low(sessions, monkeypatch):
    queue, built = sessions
    monkeypatch.setattr(config, "IMPORTYETI_CALLS_PER_EXIT", 12)
    monkeypatch.setattr(config, "IMPORTYETI_MIN_VIEWS_LEFT", 5)
    low = '{"searchResults": [], "totalPages": 0, "requestLimitRemaining": 5}'
    fine = '{"searchResults": [], "totalPages": 0, "requestLimitRemaining": 24}'
    queue.extend([Session(Response(200, fine), Response(200, low)), Session(Response(200, fine))])
    for _ in range(3):
        fetch.fetch_search("apple")
    assert [len(session.calls) for session in built] == [2, 1]


def test_suggestions_and_the_hs_list_do_not_count(sessions, monkeypatch):
    queue, built = sessions
    monkeypatch.setattr(config, "IMPORTYETI_CALLS_PER_EXIT", 2)
    queue.append(Session(*[Response(200, "[]")] * 6))
    for _ in range(6):
        fetch.fetch_suggestions("apple")
    assert len(built) == 1 and len(built[0].calls) == 6


def test_page_paths(sessions):
    queue, _built = sessions
    session = Session(Response(200, body("hs_code_851762.html.gz")), Response(200, body("location_supplier_china.html.gz")),
                      Response(200, body("supplier_sparse.html.gz")))
    queue.append(session)
    fetch.fetch_hs_code("/hs-codes/851762")
    fetch.fetch_location("/location/supplier/china/country")
    fetch.fetch_profile("supplier", "doneld-phillip")
    assert [url for url, _headers in session.calls] == [
        "https://www.importyeti.com/hs-codes/851762", "https://www.importyeti.com/location/supplier/china/country",
        "https://www.importyeti.com/supplier/doneld-phillip"]
