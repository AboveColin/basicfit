"""Record a real Contentful club response as a test fixture.

Run from the repository root when the club query or the Contentful schema
changes::

    uv run --no-project --with aiohttp python scripts/record_contentful_clubs.py

It sends the library's own ``SEARCH_CLUB_QUERY`` to the public, read-only
Contentful endpoint, so the fixture always has the shape that query gets back.
The tests never reach the network; this script is the only thing that does.

The three clubs cover the shapes the parser has to handle: an NL club open
24/7, a BE club with limited hours, and a temporarily closed NL club with a
reopen date and partial busyness data.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import aiohttp

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from basicfit.constants import CONTENTFUL_TOKEN, CONTENTFUL_URL  # noqa: E402
from basicfit.content import CLUB_LOCALE, SEARCH_CLUB_QUERY  # noqa: E402

RECORDED_KP_NUMBERS = ["1006", "2027", "1058"]
FIXTURE_PATH = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "contentful_clubs.json"


async def record() -> None:
    variables = {
        "loc": CLUB_LOCALE,
        "where": {"KpNumber_in": RECORDED_KP_NUMBERS},
        "limit": len(RECORDED_KP_NUMBERS),
        "skip": 0,
    }
    async with aiohttp.ClientSession() as session:
        async with session.post(
            CONTENTFUL_URL,
            headers={"Authorization": f"Bearer {CONTENTFUL_TOKEN}"},
            json={"query": SEARCH_CLUB_QUERY, "variables": variables},
        ) as response:
            payload = await response.json(content_type=None)
            if response.status != 200 or payload.get("errors"):
                raise SystemExit(f"HTTP {response.status}: {json.dumps(payload)[:500]}")
    payload["data"]["clubCollection"]["items"].sort(
        key=lambda club: RECORDED_KP_NUMBERS.index(club["kpNumber"])
    )
    FIXTURE_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"recorded {len(payload['data']['clubCollection']['items'])} clubs to {FIXTURE_PATH}")


if __name__ == "__main__":
    asyncio.run(record())
