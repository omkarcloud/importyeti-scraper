"""Cache TTL per /importyeti/* endpoint (cache.py, keyed on the validated
params). ImportYeti reloads its customs data about once a week (every record
carries the date, `database_updated`), so a day of caching never serves a
stale record. The endpoints that slice one page share its cached parse: a
company's details and shipments cost one upstream page, and every upstream
page costs one of the 25 pageviews the site gives an address.
"""
from datetime import timedelta

# One row per company / supplier page: the parsed profile, shipments included.
PROFILE_CACHE = timedelta(hours=24)
# One row per HS code page (and per HS code + country page).
HS_CODE_CACHE = timedelta(hours=24)
# One row per location page.
LOCATION_CACHE = timedelta(hours=24)
# Search results reorder only when the weekly data lands.
SEARCH_CACHE = timedelta(hours=12)
HS_SEARCH_CACHE = timedelta(hours=24)
# The whole HS tree is one 973 KB answer whose codes do not change; only its shipment counts move.
HS_LIST_CACHE = timedelta(days=3)
# Suggestions follow the same weekly data.
SUGGESTIONS_CACHE = timedelta(hours=24)
