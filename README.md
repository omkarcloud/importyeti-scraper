# 🚀 ImportYeti Scraper

ImportYeti Scraper is a **free and open-source** scraper that gets you **unlimited** detailed ImportYeti data for free.

## ✨ What Can I Get?

- 🏭 **The top 50 suppliers of any US importer** — website, addresses, shipment totals, HS codes, carriers, trade lanes, containers & monthly history since 2015
- 🚢 **Bills of lading from 153M+ US sea shipments since 2015** — date, supplier, customer, product, weight, containers & estimated freight cost
- 📦 **7,700+ HS codes** — the top 50 importers & suppliers of each, tariff lines, ports, supplier countries & monthly volumes
- 🌍 **250 countries, down to states & cities** — the top suppliers or importers of any place, with its shipments, HS codes, ports & trade lanes

## 🏭 Example: A Full ImportYeti Company

```json
{
  "slug": "apple",
  "name": "Apple",
  "type": "company",
  "link": "https://www.importyeti.com/company/apple",
  "also_known_as": ["Apple Aps", "Apple Canada", "Apple Inc"],
  "website": "apple.com",
  "address": { "text": "568 Aldi Blvd, Mount Juliet, Tn 37122, Us", "country_code": "US" },
  "total_shipments": 2611,
  "first_shipment_date": "2015-02-22",
  "last_shipment_date": "2026-11-22",
  "estimated_shipping_cost_usd": 2053818.47,
  "top_hs_chapters": [{ "chapter": "85", "description": "Electric motors/Appliances", "shipments": 1328 }],
  "suppliers": [
    { "name": "Hon Hai Precision Industrial", "country": "China", "shipments": 935, "teu": 1627, "hs_codes": ["8504.40", "8517.62", "8471.30"] },
    { "name": "Tech Com Shanghai Computer", "country": "China", "shipments": 221, "teu": 391 }
  ],
  "supplier_countries": [{ "country": "China", "shipments": 2431 }, { "country": "Vietnam", "shipments": 36 }],
  "carriers": [{ "scac_code": "FTNV", "name": "Fedex Trade Networks Transport & Brokerage", "shipments": 1767 }],
  "trade_lanes": [{ "exit_port": "Hong Kong", "entry_port": "Los Angeles, California", "shipments": 620, "teu": 1047 }],
  "container_loads": [{ "load_type": "FCL", "shipments": 2419, "percent": 92.65 }],
  "monthly_shipments": [{ "month": "2026-11", "shipments": 12, "weight_kg": 209129, "teu": 59 }],
  "suppliers_count": 50,
  "database_updated": "2026-11-18"
}
```

*Trimmed for readability.*

## 🚀 Unlimited Free ImportYeti Data — Get It in 60 Seconds

1️⃣ Clone and install:
```bash
git clone https://github.com/omkarcloud/importyeti-scraper
cd importyeti-scraper
python -m pip install -r requirements.txt
```

2️⃣ Start the API:
```bash
python run.py
```

No browser needed, and your own connection is all it takes to start. ImportYeti asks for a login after 25 page views per IP address, so one IP gets you about 20 pages.

Need more? Set `IMPORTYETI_PROXY=http://user:pass@host:port` to a rotating datacenter proxy and keep going: the scraper takes a new IP every 12 searches or pages.

3️⃣ Get your first data:
```bash
curl "http://localhost:8000/companies/details?company=apple"
```

```json
{
  "slug": "apple",
  "name": "Apple",
  "type": "company",
  "link": "https://www.importyeti.com/company/apple",
  "website": "apple.com",
  "country_code": "US",
  "address": { "text": "568 Aldi Blvd, Mount Juliet, Tn 37122, Us", "country_code": "US" },
  "total_shipments": 2611,
  "shipments_last_12_months": 21,
  "first_shipment_date": "2015-02-22",
  "last_shipment_date": "2026-11-22",
  "estimated_shipping_cost_usd": 2053818.47,
  "suppliers": [
    { "name": "Hon Hai Precision Industrial", "country": "China", "shipments": 935 },
    { "name": "Tech Com Shanghai Computer", "country": "China", "shipments": 221 }
  ],
  "suppliers_count": 50,
  "database_updated": "2026-11-18"
}
```

All 10 endpoints are now live at `http://localhost:8000`.

## 📚 Endpoints

10 endpoints cover everything you need.

| Endpoint | Path | Returns |
|---|---|---|
| Company Details | `/companies/details` | A US importer's whole profile in a single call (website contacts: hosted API only) |
| Company Suggestions | `/companies/suggestions` | What ImportYeti's search box suggests: company names or HS codes |
| Search Companies | `/companies/search` | US importers and foreign suppliers by name, domain or address |
| Company Shipments | `/companies/shipments` | A company's 50 newest bills of lading |
| Supplier Details | `/suppliers/details` | A foreign supplier's whole profile with its top 50 US customers (website contacts: hosted API only) |
| Supplier Shipments | `/suppliers/shipments` | A supplier's 50 newest bills of lading |
| Search HS Codes | `/hs-codes/search` | HS codes for any product word or 6-digit code |
| HS Code Details | `/hs-codes/details` | An HS code's top importers, suppliers, tariffs, ports and newest shipments |
| HS Codes | `/hs-codes/list` | The whole HS code tree with shipments for every code |
| Location Details | `/locations/details` | The top suppliers or importers of any country, state or city |

## 🔍 Exploring Parameters

The same API is published on RapidAPI, and its playground is the easiest place to try parameters and see raw responses. Once a request looks right, run it locally for **unlimited free** data.

1. [Subscribe to the free plan](https://rapidapi.com/OmkarCloud/api/best-importyeti-scraper-free-1000-calls/pricing) — 1,000 calls/month, no credit card.
2. [Try the endpoints in the playground](https://rapidapi.com/OmkarCloud/api/best-importyeti-scraper-free-1000-calls/playground) — every param is pre-filled, so you see real data in one click.
3. Copy the generated code and replace `https://best-importyeti-scraper-free-1000-calls.p.rapidapi.com` with `http://localhost:8000`. It will now run against your local API.

```python
import requests

# generated by the playground, host swapped for the local API
response = requests.get(
    "http://localhost:8000/companies/details",
    params={"company": "apple"},
)
print(response.json())
```

## 💬 Have Questions? We Have Answers.

You're a developer — we know how hard completing a project can be. So we offer full support: just message us and we'll reply ✅ with a solution within 1 working day.

[![Message Us on WhatsApp about ImportYeti Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/whatsapp-us.png)](https://www.omkar.cloud/l/importyeti-scraper-github-whatsapp)

[![Ask Us by Email about ImportYeti Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/ask-on-email.png)](mailto:happy.to.help@omkar.cloud?subject=Help%20with%20ImportYeti%20Scraper%20API&body=I%20need%20help%20using%20the%20ImportYeti%20Scraper%20API.)

## ⚡ Popular Scrapers by Omkar Cloud

- [**Google Maps Scraper (3,100+ GitHub Stars)**](https://github.com/omkarcloud/google-maps-scraper) — type "dentists in New York", get every business as a ready-to-call lead list: phones, emails, websites & reviews. Up to 100K free leads/month.
- [**G2 Scraper**](https://www.omkar.cloud/tools/g2-scraper) — G2 product details, ratings & AI-found contacts
- [**Website Email Contact Scraper**](https://www.omkar.cloud/tools/website-email-contact-scraper) — emails, phones & socials from any website
- [**AliExpress Scraper**](https://www.omkar.cloud/tools/aliexpress-scraper-api) — live product details, SKU variants, stock & shipping
- [**Booking Scraper**](https://www.omkar.cloud/tools/booking-scraper) — Booking.com hotels: prices, ratings, rooms & amenities
- [**Etsy Scraper**](https://www.omkar.cloud/tools/etsy-scraper) — Etsy products: prices, discounts, shops & variations

## ⭐ Love It? [Star It ⭐!](https://github.com/omkarcloud/importyeti-scraper)

Star the repo ⭐ and become my star hero!

It's just 1 click, but it means the world to me.

[![Star us on GitHub](https://raw.githubusercontent.com/omkarcloud/google-maps-scraper/master/screenshots/star-us.png)](https://github.com/omkarcloud/importyeti-scraper)
