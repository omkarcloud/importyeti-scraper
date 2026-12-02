"""Configuration for the ImportYeti Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT               port the API listens on (default 8000)
    IMPORTYETI_PROXY   proxy URL for every request, e.g. http://user:pass@host:port
                       (default: none, requests go out from your own connection).
                       ImportYeti asks for a login after 25 page views per IP
                       address, so your own connection gives you about 20 pages.
                       For more, set a rotating datacenter proxy: the scraper
                       opens a new connection, and so takes a new IP, every 12
                       searches or pages (IMPORTYETI_CALLS_PER_EXIT below).
    CACHE              0 fetches anew on every call (default 1: an answer is kept in memory for
                       a while)

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

IMPORTYETI_PROXY = os.environ.get("IMPORTYETI_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
CACHE_ENABLED = os.environ.get("CACHE", "1").lower() not in ("0", "false", "no", "off")   # answers kept in memory for a while (cache.py)
IMPORTYETI_CALLS_PER_EXIT = 12
IMPORTYETI_EXIT = IMPORTYETI_PROXY      # the exit every session leaves through: your proxy, or direct
IMPORTYETI_MIN_VIEWS_LEFT = 5
IMPORTYETI_UNSHOWN_FIELDS = False
MAX_RETRIES = 3
RETRY_BACKOFF = 2
