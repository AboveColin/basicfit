"""
The Basic-Fit content library: workouts, recipes and clubs.

These hit the app's *public* Contentful delivery endpoint (read-only token in
:mod:`basicfit.constants`), so :class:`BasicFitContentClient` needs no account.

Example::

    async with BasicFitContentClient() as content:
        club = await content.resolve_club("1006")
        busyness = club.busyness_profile if club else None
"""

from __future__ import annotations

from typing import Any, Optional

import aiohttp

from .constants import (
    CLUB_IMAGE_TEMPLATE,
    CONTENTFUL_LOCALES,
    CONTENTFUL_TOKEN,
    CONTENTFUL_URL,
    DEFAULT_LOCALE,
    DEFAULT_TIMEOUT,
)
from .exceptions import BasicFitAPIError, BasicFitNetworkError, BasicFitValidationError
from .models import Club, ClubBusyness, ClubPage, Recipe, Workout

#: Clubs are published in Dutch first; the other locales mirror the same names.
CLUB_LOCALE = "nl"

WORKOUT_QUERY = """query($q:String,$l:Int,$loc:String!){
  workoutCollection(limit:$l, locale:$loc, where:{name_contains:$q, visible:true}, order:sys_firstPublishedAt_DESC){
    total
    items{ sys{id} name description duration mets gxr audioWorkout
      format{ name }
      focusBodyPartCollection(limit:6){ items{ name } }
      equipmentCollection(limit:10){ items{ name } } }
  }
}"""

RECIPE_QUERY = """query($q:String,$l:Int,$loc:String!){
  recipeCollection(limit:$l, locale:$loc, where:{name_contains:$q}, order:sys_firstPublishedAt_DESC){
    total
    items{ sys{id} name description kcal protein carbs fat serves prepTime cookingTime totalTime difficulty
      mealTypeCollection(limit:3){ items{ name } }
      dietCollection(limit:6){ items{ name } } }
  }
}"""

_CLUB_SUMMARY_FIELDS = (
    "sys{id} clubId name displayName city address postalCode country"
    " closed closureType reopenDate kpNumber location{lat lon}"
)

_CLUB_DETAIL_FIELDS = f"{_CLUB_SUMMARY_FIELDS} servicesIndex hours busynessData"

SEARCH_CLUB_QUERY = (
    "query($loc:String!,$where:ClubFilter!,$limit:Int,$skip:Int){"
    "  clubCollection(locale:$loc, where:$where, limit:$limit, skip:$skip){"
    f"    total items{{ {_CLUB_DETAIL_FIELDS} }}"
    "  }"
    "}"
)

CLUB_LOCATIONS_QUERY = (
    "query($limit:Int,$skip:Int){"
    "  clubCollection(limit:$limit, skip:$skip){"
    f"    total items{{ {_CLUB_SUMMARY_FIELDS} }}"
    "  }"
    "}"
)


def normalize_locale(locale: Any, default: str = DEFAULT_LOCALE) -> str:
    """Return a Contentful-valid locale, falling back to ``default``."""
    value = str(locale) if locale is not None else default
    return value if value in CONTENTFUL_LOCALES else default


def club_where(
    query: str | None = None,
    city: str | None = None,
    service: str | None = None,
    closed: bool | None = None,
) -> dict[str, Any]:
    """Build a Contentful ``ClubFilter`` from optional search terms."""
    where: dict[str, Any] = {}
    ors: list[dict[str, Any]] = []
    if query:
        ors += [
            {"name_contains": query},
            {"displayName_contains": query},
            {"city_contains": query},
            {"address_contains": query},
            {"postalCode_contains": query},
        ]
    if city:
        ors.append({"city_contains": city})
    if ors:
        where["OR"] = ors
    if service:
        where["servicesIndex_contains_all"] = [service]
    if closed is not None:
        where["closed"] = bool(closed)
    return where


def club_id_candidates(club_id: str) -> list[str]:
    """Return ``club_id`` and its upper-case form, without duplicates.

    Contentful stores club ids as upper-case GUIDs and matches them
    case-sensitively, while other Basic-Fit APIs may hand out lower case.
    """
    return list(dict.fromkeys([club_id, club_id.upper()]))


def _clamp(value: int, lowest: int, highest: int) -> int:
    return max(lowest, min(int(value), highest))


def _club_items(data: dict[str, Any]) -> list[dict[str, Any]]:
    return (data.get("clubCollection") or {}).get("items") or []


class BasicFitContentClient:
    """Async client for the public content library. Needs no account.

    It closes its ``aiohttp`` session only when it created that session.
    """

    def __init__(
        self,
        session: Optional[aiohttp.ClientSession] = None,
        *,
        locale: str = DEFAULT_LOCALE,
    ) -> None:
        self._owns_session = session is None
        self._session = session or aiohttp.ClientSession()
        self.locale = locale

    async def close(self) -> None:
        """Close the session if this client created it."""
        if self._owns_session and not self._session.closed:
            await self._session.close()

    async def __aenter__(self) -> "BasicFitContentClient":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.close()

    async def _query(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        """Run a Contentful GraphQL query and return its ``data`` object."""
        status: Optional[int] = None
        try:
            async with self._session.post(
                CONTENTFUL_URL,
                headers={
                    "Authorization": f"Bearer {CONTENTFUL_TOKEN}",
                    "Content-Type": "application/json",
                },
                json={"query": query, "variables": variables},
                timeout=aiohttp.ClientTimeout(total=DEFAULT_TIMEOUT),
            ) as response:
                status = response.status
                payload = await response.json(content_type=None)
        except aiohttp.ClientError as err:
            raise BasicFitNetworkError(f"Contentful request failed: {err}") from err
        except ValueError as err:
            raise BasicFitAPIError(f"Contentful returned non-JSON ({status})", status) from err
        if not isinstance(payload, dict):
            raise BasicFitAPIError("Contentful returned no data", status)
        if payload.get("errors"):
            message = payload["errors"][0].get("message", "unknown")
            raise BasicFitAPIError(f"Contentful error: {message}", status)
        data = payload.get("data")
        if data is None:
            raise BasicFitAPIError("Contentful returned no data", status)
        return data

    # -- workouts and recipes --------------------------------------------------

    async def search_workouts(
        self, query: str, limit: int = 8, locale: Optional[str] = None
    ) -> list[Workout]:
        """Search the workout catalog by name."""
        data = await self._query(WORKOUT_QUERY, self._catalog_variables(query, limit, locale))
        items = (data.get("workoutCollection") or {}).get("items") or []
        return [Workout.from_api(item) for item in items]

    async def search_recipes(
        self, query: str, limit: int = 8, locale: Optional[str] = None
    ) -> list[Recipe]:
        """Search the recipe catalog (with macros) by name."""
        data = await self._query(RECIPE_QUERY, self._catalog_variables(query, limit, locale))
        items = (data.get("recipeCollection") or {}).get("items") or []
        return [Recipe.from_api(item) for item in items]

    def _catalog_variables(
        self, query: str, limit: int, locale: Optional[str]
    ) -> dict[str, Any]:
        if not query or not query.strip():
            raise BasicFitValidationError("query is required")
        return {
            "q": query.strip(),
            "l": _clamp(limit, 1, 30),
            "loc": normalize_locale(locale or self.locale),
        }

    # -- clubs -----------------------------------------------------------------

    async def search_clubs(
        self,
        query: Optional[str] = None,
        *,
        city: Optional[str] = None,
        service: Optional[str] = None,
        closed: Optional[bool] = None,
        limit: int = 10,
        skip: int = 0,
        locale: Optional[str] = None,
    ) -> list[Club]:
        """Search clubs by name/city/postcode and optional service."""
        page = await self.search_clubs_page(
            query, city=city, service=service, closed=closed, limit=limit, skip=skip,
            locale=locale,
        )
        return page.clubs

    async def search_clubs_page(
        self,
        query: Optional[str] = None,
        *,
        city: Optional[str] = None,
        service: Optional[str] = None,
        closed: Optional[bool] = None,
        limit: int = 10,
        skip: int = 0,
        locale: Optional[str] = None,
    ) -> ClubPage:
        """Like :meth:`search_clubs`, with the total number of matching clubs.

        Pass ``page.next_skip`` as ``skip`` for the next page, until it is
        ``None``.
        """
        if not any([query, city, service]):
            raise BasicFitValidationError("provide query, city or service")
        return await self._find_club_page(
            club_where(query, city, service, closed),
            limit=_clamp(limit, 1, 50),
            skip=max(0, int(skip)),
            locale=locale,
        )

    async def get_club(
        self,
        club_id: Optional[str] = None,
        kp_number: Optional[str] = None,
        locale: Optional[str] = None,
    ) -> Optional[Club]:
        """Fetch a single club by ``club_id`` (exact) or ``kp_number``."""
        if not club_id and not kp_number:
            raise BasicFitValidationError("provide club_id or kp_number")
        # The filter spells the KP number ``KpNumber``; the field is ``kpNumber``.
        where = {"clubId": club_id} if club_id else {"KpNumber": kp_number}
        clubs = await self._find_clubs(where, limit=1, locale=locale)
        return clubs[0] if clubs else None

    async def get_club_busyness(
        self,
        club_id: Optional[str] = None,
        kp_number: Optional[str] = None,
    ) -> Optional[ClubBusyness]:
        """Return the weekly busyness profile of one club, if it has one."""
        club = await self.get_club(club_id=club_id, kp_number=kp_number)
        return club.busyness_profile if club else None

    async def resolve_club(self, reference: str) -> Optional[Club]:
        """Find the club that ``reference`` names, or ``None``.

        ``reference`` may be a club id (any letter case), a KP number, or a
        club's exact name or display name (case-insensitive).
        """
        reference = str(reference or "").strip()
        if not reference:
            return None
        by_club_id = await self._find_clubs(
            {"clubId_in": club_id_candidates(reference)}, limit=1
        )
        if by_club_id:
            return by_club_id[0]
        by_kp_number = await self.get_club(kp_number=reference)
        if by_kp_number:
            return by_kp_number
        wanted_name = reference.casefold()
        for club in await self.search_clubs(reference, limit=50):
            if wanted_name in {
                (club.name or "").casefold(),
                (club.display_name or "").casefold(),
            }:
                return club
        return None

    async def list_clubs(self, limit: int = 50, skip: int = 0) -> list[Club]:
        """Return a page of clubs without hours, services or busyness."""
        variables = {"limit": _clamp(limit, 1, 100), "skip": max(0, int(skip))}
        data = await self._query(CLUB_LOCATIONS_QUERY, variables)
        return [Club.from_api(item) for item in _club_items(data)]

    async def _find_clubs(
        self,
        where: dict[str, Any],
        *,
        limit: int,
        skip: int = 0,
        locale: Optional[str] = None,
    ) -> list[Club]:
        page = await self._find_club_page(where, limit=limit, skip=skip, locale=locale)
        return page.clubs

    async def _find_club_page(
        self,
        where: dict[str, Any],
        *,
        limit: int,
        skip: int = 0,
        locale: Optional[str] = None,
    ) -> ClubPage:
        variables = {
            "loc": normalize_locale(locale or CLUB_LOCALE),
            "where": where,
            "limit": limit,
            "skip": skip,
        }
        data = await self._query(SEARCH_CLUB_QUERY, variables)
        return ClubPage(
            clubs=[Club.from_api(item) for item in _club_items(data)],
            total=(data.get("clubCollection") or {}).get("total") or 0,
            skip=skip,
        )

    @staticmethod
    def club_image_url(kp_number: str, width: int = 800, height: int = 450) -> Optional[str]:
        """Build the public "front/outside" image URL for a club KP number."""
        kp = str(kp_number or "").strip()
        if not kp:
            return None
        return CLUB_IMAGE_TEMPLATE.format(
            kp=kp, width=_clamp(width, 100, 2000), height=_clamp(height, 100, 2000)
        )
