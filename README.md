![PyPI - Downloads](https://img.shields.io/pypi/dm/basicfit)
![PyPI - Downloads](https://img.shields.io/pypi/dd/basicfit)

# Unofficial Basic-Fit API Client

_Disclaimer: This is an unofficial Python client for the Basic-Fit app API. It is not affiliated with, endorsed by, or in any way connected to Basic-Fit N.V. Use it with your own account, at your own risk._

## Introduction
The Unofficial Basic-Fit API Client is an asynchronous Python library for the backend that powers the Basic-Fit mobile app. It lets you read your membership details, gym visit history, in-club body-composition measurements and achievement badges, and it exposes the public workout, recipe and club-finder content library. The client handles the OAuth2 token lifecycle — including Basic-Fit's rotating refresh tokens — so you can focus on the data.

## Features
- **Authentication Management:** Keeps a valid access token, refreshes automatically when it expires, and correctly persists the **rotating** refresh token Basic-Fit hands back on every refresh.
- **One-time browser login (PKCE):** A helper that builds the authorize URL and exchanges the returned code for tokens. The sign-in itself happens in a real browser because the login page is protected by a bot-challenge WAF.
- **Membership info:** Name, membership type, home club, card/membership number, add-ons and outstanding-debt flag.
- **Visit history:** Full activity feed with a convenience filter for physical gym check-ins.
- **Body measurements:** Weight, fat %, muscle, water and more from the in-club scales.
- **Badges:** Earned achievement badges.
- **Invoices:** Every invoice with its date, amount and lines, and the PDF itself.
- **Content library:** Search the workout catalog, the recipe catalog (with macros) and the club finder — all via the app's public Contentful endpoint.
- **Club busyness and opening hours:** Each club's typical weekly busyness profile and whether it is open at a given time. Needs no account.
- **Typed models:** Every response is parsed into a documented dataclass, with the raw payload kept on `.raw` for anything not yet modelled.

## Features to be Added
- **Workout progress / logging endpoints**

(feel free to PR if you manage to implement any of these features)

## Installation
Ensure you have Python 3.11 or higher installed. You can install the package using pip:

```bash
pip install basicfit
```

Or, from a checkout:

```bash
pip install -r requirements.txt
```

## Authentication

Basic-Fit uses OAuth2 Authorization Code + PKCE. The **login page** (`login.basic-fit.com`) sits behind an Imperva browser challenge, so it can't be automated headlessly — you sign in once in a normal browser. The **token endpoint** (`auth.basic-fit.com`) is not challenged, so all refreshes after that first login happen automatically in the background.

> **Refresh tokens rotate.** Every refresh returns a *new* refresh token and invalidates the old one. Always persist the token set after each call — use the `token_updated` callback below and you never have to think about it.

### One-time browser login

```python
import asyncio
import aiohttp
from basicfit import AuthManager, TokenSet, start_login, parse_redirect

async def login():
    challenge = start_login()
    print("Open this URL and sign in:\n", challenge.authorize_url)
    # Your browser will try to open a
    # com.basicfit.trainingapp:/oauthredirect?code=... URL — copy it from the
    # address bar and paste it here:
    redirect = input("Paste the redirect URL: ").strip()
    code = parse_redirect(redirect, expected_state=challenge.state)

    async with aiohttp.ClientSession() as session:
        tokens = await AuthManager.async_exchange_code(
            session, code, challenge.verifier
        )
    # Persist this — it's all you need next time.
    print(tokens.to_dict())

asyncio.run(login())
```

### Reusing a stored token

```python
import json
from basicfit import BasicFitClient, TokenSet

def save(tokens):  # called automatically after every rotation
    with open("tokens.json", "w") as fh:
        json.dump(tokens.to_dict(), fh)

with open("tokens.json") as fh:
    tokens = TokenSet.from_dict(json.load(fh))

client = BasicFitClient.create(tokens, token_updated=save)
```

Or, if you only have the raw refresh token string:

```python
client = BasicFitClient.from_refresh_token("<refresh-token>", token_updated=save)
```

## Usage

The client manages its own `aiohttp` session (pass your own via `session=` if you prefer) and works as an async context manager.

```python
import asyncio
from basicfit import BasicFitClient, TokenSet

async def main():
    async with BasicFitClient.from_refresh_token("<refresh-token>") as client:
        # Membership
        member = await client.get_member()
        print(member.name, member.membership_type, member.home_club)

        # Gym visits (last 30 days by default; accepts date ranges, max 365 days)
        visits = await client.get_visits()
        print(f"{len(visits)} visits")
        for v in visits[:5]:
            print(v.date, v.club)

        # Body composition (most recent first)
        for m in await client.get_body_measurements(limit=3):
            print(m.date, m.weight, "kg", m.fat, "% fat")

        # Achievement badges
        for b in await client.get_badges():
            print(b.name, b.earned_at)

asyncio.run(main())
```

### Invoices

```python
async with BasicFitClient.from_refresh_token("<refresh-token>") as client:
    invoices = await client.get_invoices()  # most recent first
    for invoice in invoices:
        print(invoice.date, invoice.amount, invoice.description)

    pdf = await client.get_invoice_pdf(invoices[0].invoice_id)
```

Invoices come from the member portal, `my.basic-fit.com`, because the app has no invoice endpoint. The client signs in there with the same access token, as the app does when it opens the payments page. The portal refuses clients whose TLS handshake does not look like a browser, so these two calls use [`curl_cffi`](https://github.com/lexiforest/curl_cffi) instead of `aiohttp`. If Basic-Fit answers with a challenge, the call fails with `BasicFitAPIError`; the client does not try to solve it.

Amounts are what you are charged: a normal invoice is positive, a correction line is negative. The portal does not reliably link a payment to its invoice, so an `Invoice` has no paid or unpaid status. Use `Member.has_debt` for that. A transaction without a PDF is not listed.

### Content library

The workout, recipe and club look-ups hit Basic-Fit's public content endpoint and don't require authentication (they work even before login):

```python
async with BasicFitClient.from_refresh_token("<refresh-token>") as client:
    workouts = await client.search_workouts("full body", limit=5)
    for w in workouts:
        print(w.name, w.duration_min, "min", w.body_parts)

    recipes = await client.search_recipes("protein", limit=5)
    for r in recipes:
        print(r.name, r.kcal, "kcal", r.protein_g, "g protein")

    clubs = await client.search_clubs(city="Amsterdam")
    for c in clubs:
        print(c.display_name, c.address, "closed" if c.closed else "open")
        print(client.club_image_url(c.kp_number))
```

### Without an account

`BasicFitContentClient` reaches the same content library without any login or token. `BasicFitClient` uses one internally, and exposes it as `client.content`.

```python
from basicfit import BasicFitContentClient

async with BasicFitContentClient() as content:
    clubs = await content.search_clubs(city="Amsterdam")
```

To read every match, use `search_clubs_page`. It also returns the total:

```python
page = await content.search_clubs_page(city="Brussels", limit=50)
clubs = list(page.clubs)
while page.next_skip is not None:
    page = await content.search_clubs_page(city="Brussels", limit=50, skip=page.next_skip)
    clubs += page.clubs
print(len(clubs), "of", page.total)
```

### Club busyness

Most clubs publish a weekly busyness profile: one number for every hour of every weekday. It is a typical week, not live occupancy. Basic-Fit does not document the unit, so compare values within one club or use the percentage of the club's weekly peak. A value of 0 usually means the club is closed or has no data for that hour. A club without a profile gives `None`. This works without an account.

The profiles change over time. [@Madumtv](https://github.com/Madumtv) followed 47 clubs in Brussels every six hours, and from 15 to 24 December 2026 most of them (41 or 42 a day) had a new profile in the 05:00 snapshot, and seldom in the others ([#8](https://github.com/AboveColin/basicfit/issues/8)). Reading a profile once a day is enough.

```python
from datetime import datetime
from zoneinfo import ZoneInfo
from basicfit import BasicFitContentClient

async with BasicFitContentClient() as content:
    club = await content.resolve_club("1006")  # club id, KP number or exact name
    busyness = club.busyness_profile if club else None
    if busyness:
        now = datetime.now(ZoneInfo("Europe/Amsterdam"))  # the club's local time
        print(busyness.value_at(now), "of a weekly peak of", busyness.weekly_peak)
        print(busyness.relative_at(now), "% of the weekly peak")
        print("busiest later today:", busyness.busiest_hour(now))
        print("quietest later today:", busyness.quietest_hour(now))
        print("open now:", club.is_open_at(now))
```

`get_club_busyness(club_id=..., kp_number=...)` returns the profile directly. `Member.home_club_id` holds the `homeClubId` the member API returns; which club identifier that is has not been verified, so pass it to `resolve_club`, which tries it as a club id, a KP number and a name.

## Quickstart script

`examples/quickstart.py` runs the whole flow end to end: it does the one-time browser login, stores the token in `tokens.json`, and prints your membership, recent visits, latest weight and badge count. On later runs it reuses (and silently rotates) the stored token.

```bash
python examples/quickstart.py
```

## Home Assistant

A companion Home Assistant integration built on this package lives at [HA-Basic-Fit](https://github.com/AboveColin/HA-Basic-Fit) — install it via HACS to get your visits, membership, weight and badges as sensors.

## Notes

- **Locales:** the content library uses Contentful locale codes (`en-US`, `nl`, `fr`, `es`, `de`) — note `nl`, not `nl-NL`. The client normalises unknown values to `en-US`.
- **Ranges:** the activities endpoint accepts spans up to 365 days; longer ranges are clamped.
- **Errors:** the package raises `BasicFitAuthError` (sign in again), `BasicFitAPIError` (bad response, carries `status_code`), `BasicFitNetworkError` (timeout/connection) and `BasicFitValidationError` (bad arguments) — all subclasses of `BasicFitError`.

## Supporting the project

This project is free and stays free. If it is useful to you, you can support its
development through [GitHub Sponsors](https://github.com/sponsors/AboveColin).
Sponsorship is voluntary and unlocks nothing: every feature, fix and security
update ships in the public release.

## License
MIT — see [LICENSE](LICENSE).
