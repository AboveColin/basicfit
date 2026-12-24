"""Tests for the account-less content client.

The club queries once asked Contentful for fields that do not exist, and the
loopback fake answered anyway, so the suite stayed green while every live club
request failed. The checks against ``tests/fixtures/contentful_clubs.json``, a
recorded live response, close that gap: a field the query names has to appear
in what Contentful actually sent back.
"""

from __future__ import annotations

import re
from typing import Any

import pytest
from aiohttp import ClientSession, web

from basicfit import (
    BasicFitAPIError,
    BasicFitClient,
    BasicFitContentClient,
    BasicFitValidationError,
)
from basicfit.content import CLUB_LOCATIONS_QUERY, SEARCH_CLUB_QUERY, club_id_candidates

from .conftest import FakeBasicFit, recorded_club_items, recorded_clubs_response

GRAPHQL = "/graphql"
KADOELEN_CLUB_ID = "234D70B1-665D-49C8-92F1-8B82580B6E00"


def selected_item_fields(query: str) -> dict[str, dict]:
    """Return the nested field selection inside a query's ``items{ ... }``."""
    selection = query[query.index("items{") + len("items{"):]
    root: dict[str, dict] = {}
    open_selections = [root]
    last_field = ""
    for token in re.findall(r"[A-Za-z_]\w*|[{}]", selection):
        if token == "{":
            open_selections.append(open_selections[-1][last_field])
        elif token == "}":
            open_selections.pop()
            if not open_selections:
                break
        else:
            open_selections[-1][token] = {}
            last_field = token
    return root


def missing_fields(selection: dict[str, dict], item: dict[str, Any], prefix: str = "") -> list[str]:
    """Return every selected field path that ``item`` does not carry."""
    missing: list[str] = []
    for name, subselection in selection.items():
        path = f"{prefix}{name}"
        if name not in item:
            missing.append(path)
        elif subselection and isinstance(item[name], dict):
            missing += missing_fields(subselection, item[name], f"{path}.")
    return missing


def answer_clubs_where(api: FakeBasicFit, matches: Any) -> None:
    """Answer each club query with the recorded clubs ``matches(where, club)`` accepts."""

    async def handler(request: web.Request) -> web.Response:
        where = (await request.json())["variables"].get("where", {})
        items = [club for club in recorded_club_items() if matches(where, club)]
        return web.json_response({"data": {"clubCollection": {"total": len(items), "items": items}}})

    api.handle(GRAPHQL, handler)


def contentful_filter(where: dict[str, Any], club: dict[str, Any]) -> bool:
    """The subset of Contentful's ClubFilter that resolve_club uses.

    ``_contains`` ignores letter case in Contentful, so it does here too.
    """
    if "clubId_in" in where:
        return club["clubId"] in where["clubId_in"]
    if "KpNumber" in where:
        return club["kpNumber"] == where["KpNumber"]
    terms = [next(iter(alternative.values())).casefold() for alternative in where.get("OR", [])]
    names = [club[field].casefold() for field in ("name", "displayName", "city")]
    return any(term in name for term in terms for name in names)


class TestQueriesMatchTheRecordedSchema:
    """Every field the club queries ask for exists in a real response."""

    def test_the_recording_is_a_real_successful_response(self) -> None:
        response = recorded_clubs_response()
        assert "errors" not in response
        assert len(response["data"]["clubCollection"]["items"]) == 3

    @pytest.mark.parametrize("query", [SEARCH_CLUB_QUERY, CLUB_LOCATIONS_QUERY])
    def test_every_selected_field_is_in_the_recording(self, query: str) -> None:
        selection = selected_item_fields(query)
        assert "kpNumber" in selection
        for item in recorded_club_items():
            assert missing_fields(selection, item) == []

    def test_a_renamed_field_is_caught(self) -> None:
        renamed = SEARCH_CLUB_QUERY.replace("kpNumber", "KpNumber")
        assert missing_fields(selected_item_fields(renamed), recorded_club_items()[0]) == ["KpNumber"]

    def test_a_renamed_nested_field_is_caught(self) -> None:
        renamed = SEARCH_CLUB_QUERY.replace("location{lat lon}", "location{latitude lon}")
        assert missing_fields(selected_item_fields(renamed), recorded_club_items()[0]) == [
            "location.latitude"
        ]


class TestSessionOwnership:
    """The client closes only a session it created."""

    async def test_a_created_session_is_closed(self) -> None:
        async with BasicFitContentClient() as content:
            session = content._session
        assert session.closed

    async def test_a_supplied_session_is_left_open(self, session: ClientSession) -> None:
        async with BasicFitContentClient(session):
            pass
        assert not session.closed

    async def test_the_full_client_shares_its_session(
        self, client: BasicFitClient, session: ClientSession
    ) -> None:
        assert client.content._session is session


class TestClubLookups:
    """Club look-ups against the recorded response."""

    async def test_search_parses_the_recorded_clubs(
        self, content_client: BasicFitContentClient, api: FakeBasicFit
    ) -> None:
        api.json(GRAPHQL, recorded_clubs_response())
        clubs = await content_client.search_clubs("Basic-Fit")
        assert [club.kp_number for club in clubs] == ["1006", "2027", "1058"]
        assert [club.country for club in clubs] == ["NL", "BE", "NL"]
        assert all(club.busyness_profile is not None for club in clubs)

    async def test_a_page_knows_the_total_and_the_next_page(
        self, content_client: BasicFitContentClient, api: FakeBasicFit
    ) -> None:
        items = recorded_club_items()
        api.json(GRAPHQL, {"data": {"clubCollection": {"total": 5, "items": items[:3]}}})
        page = await content_client.search_clubs_page(city="Brussels", limit=3)
        assert (len(page.clubs), page.total, page.next_skip) == (3, 5, 3)

        api.json(GRAPHQL, {"data": {"clubCollection": {"total": 5, "items": items[:2]}}})
        page = await content_client.search_clubs_page(city="Brussels", limit=3, skip=3)
        assert api.bodies[-1]["variables"]["skip"] == 3
        assert (page.total, page.next_skip) == (5, None)

    async def test_a_page_past_the_end_is_the_last_one(
        self, content_client: BasicFitContentClient, api: FakeBasicFit
    ) -> None:
        api.json(GRAPHQL, {"data": {"clubCollection": {"total": 5, "items": []}}})
        page = await content_client.search_clubs_page(city="Brussels", skip=50)
        assert (page.clubs, page.next_skip) == ([], None)

    async def test_get_club_by_kp_number_uses_the_capitalised_filter(
        self, content_client: BasicFitContentClient, api: FakeBasicFit
    ) -> None:
        # The field is kpNumber, but ClubFilter only knows KpNumber (live, 2026-12-02).
        answer_clubs_where(api, contentful_filter)
        club = await content_client.get_club(kp_number="2027")
        assert api.bodies[-1]["variables"]["where"] == {"KpNumber": "2027"}
        assert club is not None
        assert club.kp_number == "2027"
        assert club.country == "BE"

    async def test_get_club_by_club_id_matches_exactly(
        self, content_client: BasicFitContentClient, api: FakeBasicFit
    ) -> None:
        api.json(GRAPHQL, {"data": {"clubCollection": {"items": recorded_club_items()[:1]}}})
        club = await content_client.get_club(club_id=KADOELEN_CLUB_ID)
        assert api.bodies[-1]["variables"]["where"] == {"clubId": KADOELEN_CLUB_ID}
        assert club is not None
        assert club.kp_number == "1006"

    async def test_get_club_busyness_returns_the_profile(
        self, content_client: BasicFitContentClient, api: FakeBasicFit
    ) -> None:
        answer_clubs_where(api, contentful_filter)
        busyness = await content_client.get_club_busyness(kp_number="2027")
        assert busyness is not None
        assert busyness.weekly_peak == 89

    async def test_get_club_busyness_of_an_unknown_club_is_none(
        self, content_client: BasicFitContentClient, api: FakeBasicFit
    ) -> None:
        answer_clubs_where(api, contentful_filter)
        assert await content_client.get_club_busyness(kp_number="9999") is None

    async def test_get_club_busyness_needs_an_identifier(
        self, content_client: BasicFitContentClient, api: FakeBasicFit
    ) -> None:
        with pytest.raises(BasicFitValidationError, match="club_id or kp_number"):
            await content_client.get_club_busyness()
        assert api.requests == []

    async def test_list_clubs_parses_the_location(
        self, content_client: BasicFitContentClient, api: FakeBasicFit
    ) -> None:
        api.json(GRAPHQL, recorded_clubs_response())
        clubs = await content_client.list_clubs(limit=3)
        assert clubs[0].latitude == pytest.approx(52.41503)
        assert "loc" not in api.bodies[-1]["variables"]


class TestResolveClub:
    """One reference, tried as club id, then KP number, then exact name."""

    @pytest.mark.parametrize(
        "reference",
        [
            KADOELEN_CLUB_ID,
            KADOELEN_CLUB_ID.lower(),
            "1006",
            " 1006 ",
            "Sportpark Kadoelen 24/7",
            "basic-fit amsterdam sportpark kadoelen 24/7",
        ],
    )
    async def test_each_kind_of_reference_finds_the_club(
        self, content_client: BasicFitContentClient, api: FakeBasicFit, reference: str
    ) -> None:
        answer_clubs_where(api, contentful_filter)
        club = await content_client.resolve_club(reference)
        assert club is not None
        assert club.kp_number == "1006"

    async def test_the_lookups_run_in_order_and_stop_at_a_match(
        self, content_client: BasicFitContentClient, api: FakeBasicFit
    ) -> None:
        answer_clubs_where(api, contentful_filter)
        await content_client.resolve_club("1006")
        wheres = [body["variables"]["where"] for body in api.bodies]
        assert wheres == [{"clubId_in": ["1006"]}, {"KpNumber": "1006"}]

    async def test_a_partial_name_is_not_a_match(
        self, content_client: BasicFitContentClient, api: FakeBasicFit
    ) -> None:
        answer_clubs_where(api, contentful_filter)
        assert await content_client.resolve_club("Kadoelen") is None
        assert len(api.bodies) == 3

    @pytest.mark.parametrize("reference", ["", "   "])
    async def test_an_empty_reference_sends_nothing(
        self, content_client: BasicFitContentClient, api: FakeBasicFit, reference: str
    ) -> None:
        assert await content_client.resolve_club(reference) is None
        assert api.requests == []

    def test_club_id_candidates_add_the_upper_case_form_once(self) -> None:
        assert club_id_candidates("abc") == ["abc", "ABC"]
        assert club_id_candidates("ABC") == ["ABC"]


class TestContentfulFailures:
    """Contentful answers that are not data."""

    async def test_a_graphql_error_carries_the_http_status(
        self, content_client: BasicFitContentClient, api: FakeBasicFit
    ) -> None:
        # The exact answer Contentful gave the old query on 2026-12-02.
        api.json(
            GRAPHQL,
            {"errors": [{"message": 'Cannot query field "KpNumber" on type "Club". Did you mean "kpNumber"?'}]},
            status=400,
        )
        with pytest.raises(BasicFitAPIError, match="Did you mean") as caught:
            await content_client.get_club(kp_number="1006")
        assert caught.value.status_code == 400

    async def test_a_non_json_answer_is_an_api_error(
        self, content_client: BasicFitContentClient, api: FakeBasicFit
    ) -> None:
        api.text(GRAPHQL, "<html>bad gateway</html>", status=502)
        with pytest.raises(BasicFitAPIError, match="non-JSON") as caught:
            await content_client.list_clubs()
        assert caught.value.status_code == 502

    async def test_a_json_answer_that_is_not_an_object_is_an_api_error(
        self, content_client: BasicFitContentClient, api: FakeBasicFit
    ) -> None:
        api.json(GRAPHQL, [])
        with pytest.raises(BasicFitAPIError, match="no data"):
            await content_client.list_clubs()


class TestStandaloneCatalog:
    """Workouts and recipes work without an account and use the client locale."""

    async def test_the_client_locale_is_used_by_default(
        self, session: ClientSession, api: FakeBasicFit
    ) -> None:
        api.json(GRAPHQL, {"data": {"workoutCollection": {"items": []}}})
        content = BasicFitContentClient(session, locale="de")
        await content.search_workouts("legs")
        assert api.bodies[-1]["variables"]["loc"] == "de"

    async def test_the_full_client_passes_its_own_locale(
        self, client: BasicFitClient, api: FakeBasicFit
    ) -> None:
        api.json(GRAPHQL, {"data": {"recipeCollection": {"items": []}}})
        client.locale = "fr"
        await client.search_recipes("rice")
        assert api.bodies[-1]["variables"]["loc"] == "fr"

    def test_the_image_url_is_the_same_on_both_clients(self) -> None:
        assert BasicFitClient.club_image_url("1006") == BasicFitContentClient.club_image_url("1006")
