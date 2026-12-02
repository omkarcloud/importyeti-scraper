"""Reference resolvers and the country table for /importyeti/*.

ONE param per input: each accepts the record's own id OR its importyeti.com
link. Resolvers raise ValueError with a message for the caller (RefField
turns it into a 400).

    company    a slug ("apple", "wal-mart") or a /company/<slug> link
    supplier   a slug ("hon-hai-precision-industrial") or a /supplier/<slug> link
    hs_code    2, 4 or 6 digits ("85", "8517", "8517.62", "851762") or a
               /hs-codes/<digits>-<words> link
    location   a country name or slug ("China", "united-states-of-america")
               or any /location/... link (a state, a county, a city)

The site names a company and a supplier by a slug of its name. The same slug
can be both: /company/apple and /supplier/apple are two different records.
A slug in upper case answers the same page, so slugs are lower-cased here.

COUNTRY_SLUGS is the site's own country directory: the 250 country links a
country page lists (captured 2026-11-28). A country's slug is its ASCII name,
lower-cased, every run of other characters a hyphen.
"""
import re
from urllib.parse import unquote, urlparse

SITE = "https://www.importyeti.com"

COMPANY = "company"
SUPPLIER = "supplier"
KINDS = (COMPANY, SUPPLIER)

# The first path segment of the pages these resolvers read: a bare value that starts with one is a
# site path ("company/apple"); any other text with a "/" in it is a name ("Apple Industries / Faceplace").
_SITE_SECTIONS = ("company", "supplier", "hs-codes", "location")
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_HS_DIGITS_RE = re.compile(r"^\d{2}(?:\d{2}(?:\d{2})?)?$")

# The site's country directory (slugs), captured 2026-11-28 from the country list of a location page.
COUNTRY_SLUGS = frozenset("""
afghanistan aland albania algeria american-samoa andorra angola anguilla antarctica antigua-and-barbuda
argentina armenia aruba australia austria azerbaijan bahrain bangladesh barbados belarus belgium belize benin
bermuda bhutan bolivia bonaire-sint-eustatius-and-saba bosnia-and-herzegovina botswana bouvet-island brazil
british-indian-ocean-territory british-virgin-islands brunei bulgaria burkina-faso burundi cambodia cameroon
canada cape-verde cayman-islands central-african-republic chad chile china christmas-island
cocos-keeling-islands colombia comoros cook-islands costa-rica cote-d-ivoire croatia cuba cura-ao cyprus
czech-republic democratic-republic-of-the-congo denmark djibouti dominica dominican-republic ecuador egypt
el-salvador equatorial-guinea eritrea estonia eswatini ethiopia falkland-islands faroe-islands
federated-states-of-micronesia fiji finland france french-guiana french-polynesia french-southern-territories
gabon georgia germany ghana gibraltar greece greenland grenada guadeloupe guam guatemala guernsey guinea
guinea-bissau guyana haiti heard-island-and-mcdonald-islands honduras hong-kong hungary iceland india
indonesia iran iraq ireland isle-of-man israel italy jamaica japan jersey jordan kazakhstan kenya kiribati
kosovo kuwait kyrgyzstan laos latvia lebanon lesotho liberia libya liechtenstein lithuania luxembourg
macau-s-a-r madagascar malawi malaysia maldives mali malta marshall-islands martinique mauritania mauritius
mayotte mexico moldova monaco mongolia montenegro montserrat morocco mozambique myanmar namibia nauru nepal
netherland-antilles netherlands new-caledonia new-zealand nicaragua niger nigeria niue norfolk-island
north-korea north-macedonia northern-mariana-islands norway oman pakistan palau palestine panama
papua-new-guinea paraguay peru philippines pitcairn-islands poland portugal puerto-rico qatar r-union
republic-of-korea republic-of-the-congo romania russia rwanda s-o-tom-and-pr-ncipe saint-barthelemy
saint-helena saint-kitts-and-nevis saint-lucia saint-martin saint-pierre-and-miquelon
saint-vincent-and-the-grenadines samoa san-marino saudi-arabia senegal serbia seychelles sierra-leone
singapore sint-maarten slovakia slovenia solomon-islands somalia south-africa
south-georgia-and-the-south-sandwich-islands south-sudan spain sri-lanka suriname svalbard-and-jan-mayen
sweden switzerland syria taiwan tajikistan tanzania thailand the-bahamas the-gambia timor-leste togo tokelau
tonga trinidad-and-tobago tunisia turkey turkmenistan turks-and-caicos-islands tuvalu
u-s-minor-outlying-islands u-s-virgin-islands uganda ukraine united-arab-emirates united-kingdom
united-states-of-america uruguay uzbekistan vanuatu vatican-city venezuela vietnam wallis-and-futuna
western-sahara yemen zambia zimbabwe
""".split())

# What people type for a country the site names another way.
COUNTRY_ALIASES = {
    "usa": "united-states-of-america", "us": "united-states-of-america",
    "united-states": "united-states-of-america", "america": "united-states-of-america",
    "uk": "united-kingdom", "great-britain": "united-kingdom", "britain": "united-kingdom",
    "south-korea": "republic-of-korea", "korea": "republic-of-korea",
    "uae": "united-arab-emirates", "bahamas": "the-bahamas", "gambia": "the-gambia",
    "macau": "macau-s-a-r", "macao": "macau-s-a-r", "ivory-coast": "cote-d-ivoire",
    "curacao": "cura-ao", "reunion": "r-union", "czechia": "czech-republic", "viet-nam": "vietnam",
    "turkiye": "turkey", "burma": "myanmar", "swaziland": "eswatini", "east-timor": "timor-leste",
    "congo": "republic-of-the-congo", "dr-congo": "democratic-republic-of-the-congo",
    "micronesia": "federated-states-of-micronesia", "sao-tome-and-principe": "s-o-tom-and-pr-ncipe",
    "us-virgin-islands": "u-s-virgin-islands", "holland": "netherlands",
}


def slugify(text):
    """'Hon Hai Precision Industrial' -> 'hon-hai-precision-industrial'; '' when nothing is left."""
    return re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")


def _site_path(value):
    """The path of an importyeti.com link ('/company/apple'), or of a bare site path ('company/apple',
    as the site's own search rows write it). None when `value` is neither. Raises ValueError for a
    link to another site. The scheme and the host are read in any case ("Https://Www.ImportYeti.com/...")."""
    lowered = value.lower()
    if lowered.startswith(("http://", "https://", "//")):
        parsed = urlparse(value if not value.startswith("//") else "https:" + value)
        host = (parsed.hostname or "").lower()
        if host != "importyeti.com" and not host.endswith(".importyeti.com"):
            raise ValueError("Must be an importyeti.com link.")
        return unquote(parsed.path)
    if lowered.startswith("www.importyeti.com/") or lowered.startswith("importyeti.com/"):
        return unquote(urlparse("https://" + value).path)
    first = value.lstrip("/").split("/")[0].lower()
    if "/" in value and first in _SITE_SECTIONS:
        return "/" + unquote(value.split("?")[0].split("#")[0]).lstrip("/")
    return None


def _profile_slug(value, kind):
    """A slug, a name or a link of a `kind` profile -> the slug."""
    other = SUPPLIER if kind == COMPANY else COMPANY
    value = (value or "").strip()
    path = _site_path(value)
    if path is None:
        slug = slugify(value)
        if not slug:
            raise ValueError(f"Must be a {kind} slug (as in importyeti.com/{kind}/<slug>) or an importyeti.com "
                             f"{kind} link.")
        return slug
    parts = [part for part in path.split("/") if part]
    if len(parts) >= 2 and parts[0] == kind:
        slug = parts[1].lower()
        if _SLUG_RE.match(slug):
            return slug
    if len(parts) >= 2 and parts[0] == other:
        raise ValueError(f"That is a {other} link: send it to /importyeti/"
                         f"{'suppliers' if other == SUPPLIER else 'companies'}/details.")
    raise ValueError(f"Must be an importyeti.com {kind} link ({SITE}/{kind}/<slug>).")


def resolve_company(value):
    """A company slug ('apple'), its name ('Wal Mart' -> 'wal-mart') or a /company/<slug> link -> the slug."""
    return _profile_slug(value, COMPANY)


def resolve_supplier(value):
    """A supplier slug, its name or a /supplier/<slug> link -> the slug."""
    return _profile_slug(value, SUPPLIER)


def resolve_hs_code(value):
    """'85' / '8517' / '8517.62' / '851762' / an /hs-codes/<digits>-<words> link -> the digits (2, 4 or 6).
    A longer tariff code ('8517.62.0090') is cut to its first 6 digits, the level the site keeps pages for."""
    value = (value or "").strip()
    path = _site_path(value)
    if path is not None:
        parts = [part for part in path.split("/") if part]
        if len(parts) >= 2 and parts[0] == "hs-codes":
            value = parts[1].split("-")[0]
        else:
            raise ValueError(f"Must be an importyeti.com HS code link ({SITE}/hs-codes/<code>-<name>).")
    digits = re.sub(r"[.\s]", "", value)
    if digits.isdigit() and len(digits) in (8, 10):
        digits = digits[:6]
    if not _HS_DIGITS_RE.match(digits):
        raise ValueError("Must be an HS code of 2, 4 or 6 digits (85, 8517, 8517.62) or an importyeti.com "
                         "HS code link.")
    return digits


def hs_code_dotted(digits):
    """'851762' -> '8517.62' (how the site writes a 6-digit code); 2 and 4 digits stay as they are."""
    digits = str(digits or "")
    return f"{digits[:4]}.{digits[4:]}" if len(digits) == 6 else digits


def country_slug(value):
    """A country name, slug or alias -> the site's slug ('South Korea' -> 'republic-of-korea'); None
    when the site has no such country."""
    slug = slugify(value)
    slug = COUNTRY_ALIASES.get(slug, slug)
    return slug if slug in COUNTRY_SLUGS else None


def resolve_location(value):
    """A country ('China', 'usa') -> its slug ('china'); a /location/... link -> its path
    ('/location/supplier/china/1796231-shanghai-shi'). The path starts with '/', the slug does not.
    A link names its place after the country ('country', or a state / county / city): the site
    answers /location/supplier/vietnam with HTTP 200 and an empty page (2026-11-28), which the
    transport reads as a refusal, so such a link is refused here."""
    value = (value or "").strip()
    path = _site_path(value)
    if path is not None:
        parts = [part for part in path.split("/") if part]
        if len(parts) >= 4 and parts[0] == "location" and parts[1] in KINDS:
            return "/" + "/".join(part.lower() for part in parts)
        raise ValueError(f"Must be an importyeti.com location link ({SITE}/location/supplier/china/country).")
    slug = country_slug(value)
    if not slug:
        raise ValueError("Must be a country as the site names it (China, Vietnam, United States of America) "
                         "or an importyeti.com location link; a state, county or city is named by its link.")
    return slug


def location_path(location, kind):
    """The page path of a resolved location for `kind` (supplier / company). A link keeps its own
    kind unless `kind` is given."""
    if location.startswith("/"):
        parts = location.strip("/").split("/")
        if kind:
            parts[1] = kind
        return "/" + "/".join(parts)
    return f"/location/{kind or SUPPLIER}/{location}/country"


def hs_country_slug(value):
    """A country as the caller wrote it -> the slug form the site's HS-code country links use."""
    slug = slugify(value)
    return COUNTRY_ALIASES.get(slug, slug)


def site_link(path):
    """'/company/apple' or 'company/apple' -> the full link; a full link stays; None for nothing."""
    if not path or not isinstance(path, str):
        return None
    if path.startswith(("http://", "https://")):
        return path
    return SITE + "/" + path.lstrip("/")


def slug_of(path):
    """'/supplier/hon-hai' -> 'hon-hai'; None when the path is not a company or supplier page."""
    parts = [part for part in str(path or "").split("?")[0].split("/") if part]
    if len(parts) >= 2 and parts[-2] in KINDS:
        return parts[-1]
    return None


def kind_of(path):
    """'/supplier/hon-hai' -> 'supplier'; None when the path is not a company or supplier page."""
    parts = [part for part in str(path or "").split("?")[0].split("/") if part]
    if len(parts) >= 2 and parts[-2] in KINDS:
        return parts[-2]
    return None
