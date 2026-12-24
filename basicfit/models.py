"""
Typed data models for the Basic-Fit API.

Each model exposes a ``from_api`` classmethod that maps the raw JSON returned by
the app API/Contentful into a stable, documented shape. The original payload is
kept on ``raw`` so callers can reach fields that aren't modelled yet.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date as Date
from datetime import datetime
from typing import Any, Optional

#: Contentful keys clubs use for days, in Python ``weekday()`` order (Monday=0).
WEEKDAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

#: Minutes in a day; the end of an interval that closes at ``24:00``.
MINUTES_PER_DAY = 24 * 60


def _num(value: Any) -> Optional[float]:
    """Best-effort float conversion; ``None``/`""` -> ``None``."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass
class TokenSet:
    """OAuth2 token material. ``refresh_token`` rotates on every refresh."""

    refresh_token: str
    access_token: Optional[str] = None
    access_expires_at: Optional[int] = None  # epoch seconds (JWT ``exp``)
    client_id: Optional[str] = None
    redirect_uri: Optional[str] = None
    obtained_at: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        """Serialise for persistent storage."""
        return {
            "refresh_token": self.refresh_token,
            "access_token": self.access_token,
            "access_expires_at": self.access_expires_at,
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "obtained_at": self.obtained_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TokenSet":
        """Rebuild from a previously stored dict."""
        return cls(
            refresh_token=data["refresh_token"],
            access_token=data.get("access_token"),
            access_expires_at=data.get("access_expires_at"),
            client_id=data.get("client_id"),
            redirect_uri=data.get("redirect_uri"),
            obtained_at=data.get("obtained_at"),
        )


@dataclass
class Member:
    """A Basic-Fit membership summary."""

    name: Optional[str]
    membership_type: Optional[str]
    membership_number: Optional[str]
    card_number: Optional[str]
    home_club: Optional[str]
    country: Optional[str]
    add_ons: list[Any] = field(default_factory=list)
    has_debt: Optional[bool] = None
    member_since: Optional[str] = None
    raw: dict[str, Any] = field(default_factory=dict)
    home_club_id: Optional[str] = None

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> "Member":
        """Build a :class:`Member` from the ``/member/info`` payload.

        ``home_club`` is ``homeClub`` and ``home_club_id`` is ``homeClubId``.
        Whether ``homeClubId`` is a Contentful club id, a KP number or another
        identifier is not verified; :meth:`BasicFitContentClient.resolve_club`
        accepts any of them.
        """
        member = (payload or {}).get("member") or {}
        return cls(
            name=member.get("name"),
            membership_type=member.get("membershipType"),
            membership_number=member.get("membershipnumber"),
            card_number=member.get("cardnumber"),
            home_club=member.get("homeClub"),
            country=member.get("country"),
            add_ons=member.get("addOns") or [],
            has_debt=member.get("hasDebt"),
            member_since=member.get("latestMembershipStartDate"),
            raw=member,
            home_club_id=_text(member.get("homeClubId")),
        )


@dataclass
class Activity:
    """A single activity from the visit history."""

    date: str
    type: Optional[str]
    status: Optional[str]
    start_time: Optional[str]
    club: Optional[str]
    club_id: Optional[Any] = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_gym_visit(self) -> bool:
        """True if this activity is a physical gym check-in."""
        return self.type == "GYM_VISIT"

    @classmethod
    def from_api(cls, date: str, payload: dict[str, Any]) -> "Activity":
        """Build an :class:`Activity` from one activities-feed entry."""
        return cls(
            date=date,
            type=payload.get("type"),
            status=payload.get("status"),
            start_time=payload.get("startTime"),
            club=payload.get("clubName"),
            club_id=payload.get("clubId"),
            raw=payload,
        )


@dataclass
class InvoiceLine:
    """One line of an invoice, such as the membership fee or a correction."""

    description: str
    amount: float


@dataclass
class Invoice:
    """A Basic-Fit invoice with a downloadable PDF.

    Amounts are what the member is charged, so a normal invoice is positive and
    a discount or correction line is negative. Older invoices have no lines;
    their description is in ``title``.
    """

    invoice_id: str
    date: Date
    amount: float
    title: str
    lines: list[InvoiceLine] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def description(self) -> str:
        """The line descriptions, or the title of an invoice without lines."""
        return ", ".join(line.description for line in self.lines) or self.title

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> "Invoice":
        """Build an :class:`Invoice` from one portal transaction.

        The portal reports charges as negative amounts, so the sign is flipped.
        """
        return cls(
            invoice_id=str(payload["invoiceId"]),
            date=_portal_date(payload["date"]),
            amount=_charged(payload["totalAmount"]),
            title=payload.get("title") or "",
            lines=[
                InvoiceLine(
                    description=line.get("description") or "",
                    amount=_charged(line["amount"]),
                )
                for line in payload.get("items") or []
            ],
            raw=payload,
        )


def _charged(portal_amount: float) -> float:
    """Return a portal amount as what the member is charged."""
    return 0.0 - float(portal_amount)


def _portal_date(text: str) -> Date:
    """Parse a portal date: ``14/12/2026``, or ISO as it was in September 2026."""
    if "/" in text:
        return datetime.strptime(text, "%d/%m/%Y").date()
    return Date.fromisoformat(text[:10])


@dataclass
class BodyMeasurement:
    """A body-composition measurement from an in-club scale / InBody."""

    date: Optional[str]
    weight: Optional[float]
    fat: Optional[float]
    muscle: Optional[float]
    bone: Optional[float]
    water: Optional[float]
    height: Optional[float]
    id: Optional[Any] = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> "BodyMeasurement":
        """Build a :class:`BodyMeasurement` from one measurement record."""
        return cls(
            date=payload.get("date"),
            weight=_num(payload.get("weight")),
            fat=_num(payload.get("fat")),
            muscle=_num(payload.get("muscle")),
            bone=_num(payload.get("bone")),
            water=_num(payload.get("water")),
            height=_num(payload.get("height")),
            id=payload.get("id"),
            raw=payload,
        )


@dataclass
class Badge:
    """An earned achievement badge."""

    name: Optional[str]
    type: Optional[str]
    threshold: Optional[Any]
    earned_at: Optional[str]
    read_at: Optional[str] = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> "Badge":
        """Build a :class:`Badge` from one badges-endpoint entry."""
        badge = (payload or {}).get("badge") or {}
        return cls(
            name=badge.get("contentfulName"),
            type=(badge.get("badgeType") or {}).get("contentfulName"),
            threshold=badge.get("threshold"),
            earned_at=payload.get("createdAt"),
            read_at=payload.get("readAt"),
            raw=payload,
        )


@dataclass
class Streak:
    """The member's current visit streak (consecutive weeks with a check-in)."""

    weeks: Optional[int]
    next_badge_at: Optional[int] = None
    last_increment: Optional[str] = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> "Streak":
        """Build a :class:`Streak` from the ``/badges/progress`` payload."""
        payload = payload or {}
        progress = payload.get("progress")
        nxt = (payload.get("possibleNextBadge") or {}).get("threshold")
        return cls(
            weeks=int(progress) if isinstance(progress, (int, float)) else None,
            next_badge_at=int(nxt) if isinstance(nxt, (int, float)) else None,
            last_increment=payload.get("lastIncrementDate"),
            raw=payload,
        )


@dataclass
class Workout:
    """A workout from the Basic-Fit content library."""

    id: Optional[str]
    name: Optional[str]
    description: Optional[str]
    duration_min: Optional[int]
    mets: Optional[float]
    format: Optional[str]
    body_parts: list[str] = field(default_factory=list)
    equipment: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> "Workout":
        """Build a :class:`Workout` from a Contentful workout item."""
        duration = payload.get("duration")
        return cls(
            id=(payload.get("sys") or {}).get("id"),
            name=payload.get("name"),
            description=payload.get("description"),
            duration_min=round(duration / 60) if duration else None,
            mets=_num(payload.get("mets")),
            format=(payload.get("format") or {}).get("name"),
            body_parts=_names(payload.get("focusBodyPartCollection")),
            equipment=_names(payload.get("equipmentCollection")),
            raw=payload,
        )


@dataclass
class Recipe:
    """A recipe (with macros) from the Basic-Fit content library."""

    id: Optional[str]
    name: Optional[str]
    description: Optional[str]
    kcal: Optional[float]
    protein_g: Optional[float]
    carbs_g: Optional[float]
    fat_g: Optional[float]
    serves: Optional[float]
    prep_min: Optional[int]
    total_min: Optional[int]
    difficulty: Optional[str]
    meal_types: list[str] = field(default_factory=list)
    diets: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> "Recipe":
        """Build a :class:`Recipe` from a Contentful recipe item."""
        prep = payload.get("prepTime")
        total = payload.get("totalTime")
        return cls(
            id=(payload.get("sys") or {}).get("id"),
            name=payload.get("name"),
            description=payload.get("description"),
            kcal=_num(payload.get("kcal")),
            protein_g=_num(payload.get("protein")),
            carbs_g=_num(payload.get("carbs")),
            fat_g=_num(payload.get("fat")),
            serves=_num(payload.get("serves")),
            prep_min=round(prep / 60) if prep else None,
            total_min=round(total / 60) if total else None,
            difficulty=payload.get("difficulty"),
            meal_types=_names(payload.get("mealTypeCollection")),
            diets=_names(payload.get("dietCollection")),
            raw=payload,
        )


@dataclass(frozen=True)
class ClubBusyness:
    """A club's typical busyness for each hour of the week.

    This is a fixed weekly profile published with the club, not live
    occupancy. Its unit is undocumented; compare values within one club, or use
    :meth:`relative_at`. A value of 0 usually means closed or no data.
    """

    profile: dict[int, dict[int, int]]
    weekly_peak: int
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_api(cls, busyness_data: Any) -> Optional["ClubBusyness"]:
        """Build from Contentful ``busynessData``; ``None`` when it holds nothing.

        The payload maps a weekday name to ``{"0": value, ..., "23": value}``.
        Unknown days, hours outside 0-23 and non-numeric values are skipped.
        """
        if not isinstance(busyness_data, dict):
            return None
        profile: dict[int, dict[int, int]] = {}
        for weekday, day_name in enumerate(WEEKDAY_NAMES):
            hours = _hourly_values(busyness_data.get(day_name))
            if hours:
                profile[weekday] = hours
        if not profile:
            return None
        weekly_peak = max(max(hours.values()) for hours in profile.values())
        return cls(profile=profile, weekly_peak=weekly_peak, raw=busyness_data)

    def value_at(self, moment: datetime) -> Optional[int]:
        """Return the value for ``moment``'s weekday and hour, as given."""
        return self.profile.get(moment.weekday(), {}).get(moment.hour)

    def relative_at(self, moment: datetime) -> Optional[float]:
        """Return the value at ``moment`` as a percentage of the weekly peak."""
        value = self.value_at(moment)
        if value is None or self.weekly_peak == 0:
            return None
        return round(value / self.weekly_peak * 100, 1)

    def day(self, weekday: int) -> list[tuple[int, int]]:
        """Return ``(hour, value)`` pairs for ``weekday`` (Monday=0), by hour."""
        return sorted(self.profile.get(weekday, {}).items())

    def busiest_hour(self, moment: datetime) -> Optional[int]:
        """Return the busiest hour from ``moment``'s hour to the end of its day."""
        remaining = self._remaining_hours(moment)
        if not remaining:
            return None
        return max(remaining, key=lambda hour_value: hour_value[1])[0]

    def quietest_hour(self, moment: datetime) -> Optional[int]:
        """Return the quietest hour from ``moment``'s hour on, skipping zeros."""
        remaining = [pair for pair in self._remaining_hours(moment) if pair[1] > 0]
        if not remaining:
            return None
        return min(remaining, key=lambda hour_value: hour_value[1])[0]

    def _remaining_hours(self, moment: datetime) -> list[tuple[int, int]]:
        return [pair for pair in self.day(moment.weekday()) if pair[0] >= moment.hour]


@dataclass
class Club:
    """A Basic-Fit club/location."""

    id: Optional[str]
    club_id: Optional[str]
    name: Optional[str]
    display_name: Optional[str]
    city: Optional[str]
    address: Optional[str]
    postal_code: Optional[str]
    country: Optional[str]
    closed: Optional[bool]
    kp_number: Optional[str] = None
    services: list[str] = field(default_factory=list)
    busyness: Optional[dict[str, Any]] = None
    raw: dict[str, Any] = field(default_factory=dict)
    hours: Optional[dict[str, Any]] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    closure_type: Optional[str] = None
    reopen_date: Optional[str] = None

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> "Club":
        """Build a :class:`Club` from a Contentful club item."""
        location = payload.get("location") or {}
        hours = payload.get("hours")
        return cls(
            id=(payload.get("sys") or {}).get("id"),
            club_id=payload.get("clubId"),
            name=payload.get("name"),
            display_name=payload.get("displayName"),
            city=payload.get("city"),
            address=payload.get("address"),
            postal_code=payload.get("postalCode"),
            country=payload.get("country"),
            closed=payload.get("closed"),
            kp_number=payload.get("kpNumber") or payload.get("KpNumber"),
            services=payload.get("servicesIndex") or [],
            busyness=payload.get("busynessData"),
            raw=payload,
            hours=hours if isinstance(hours, dict) else None,
            latitude=_num(location.get("lat")),
            longitude=_num(location.get("lon")),
            closure_type=payload.get("closureType"),
            reopen_date=payload.get("reopenDate"),
        )

    @property
    def busyness_profile(self) -> Optional[ClubBusyness]:
        """The parsed weekly busyness profile, or ``None`` without data."""
        return ClubBusyness.from_api(self.busyness)

    def is_open_at(self, moment: datetime) -> Optional[bool]:
        """Return whether the club is open at ``moment`` (club local time).

        ``None`` means the opening hours are unknown. A day without a readable
        interval counts as closed.
        """
        if self.closed:
            return False
        if not self.hours:
            return None
        day = self.hours.get(WEEKDAY_NAMES[moment.weekday()]) or {}
        minute_of_day = moment.hour * 60 + moment.minute
        return any(
            start <= minute_of_day < end
            for start, end in _open_intervals(day.get("openIntervals"))
        )


@dataclass
class ClubPage:
    """One page of a club search."""

    clubs: list[Club]
    #: Matching clubs on all pages together.
    total: int
    #: How many matching clubs come before this page.
    skip: int = 0

    @property
    def next_skip(self) -> Optional[int]:
        """The ``skip`` of the next page, or ``None`` on the last page."""
        shown = self.skip + len(self.clubs)
        return shown if self.clubs and shown < self.total else None


def _hourly_values(hours: Any) -> dict[int, int]:
    """Map ``{"0": 7, ...}`` to ``{0: 7, ...}``, dropping unusable entries."""
    if not isinstance(hours, dict):
        return {}
    values: dict[int, int] = {}
    for hour_text, value in hours.items():
        hour = _int(hour_text)
        if hour is None or not 0 <= hour <= 23:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        values[hour] = round(value)
    return values


def _open_intervals(intervals: Any) -> list[tuple[int, int]]:
    """Return ``(start, end)`` minutes for each readable ``openIntervals`` entry.

    Live data also holds ``{"start": "Closed", "end": "Closed"}`` and null
    times; those are not intervals and are dropped.
    """
    readable: list[tuple[int, int]] = []
    for interval in intervals if isinstance(intervals, list) else []:
        if not isinstance(interval, dict):
            continue
        start = _minute_of_day(interval.get("start"))
        end = _minute_of_day(interval.get("end"))
        if start is not None and end is not None and start < end:
            readable.append((start, end))
    return readable


def _minute_of_day(clock: Any) -> Optional[int]:
    """Parse ``"HH:MM"`` (``"24:00"`` included) into minutes since midnight."""
    hour_text, separator, minute_text = str(clock or "").partition(":")
    hour, minute = _int(hour_text), _int(minute_text)
    if not separator or hour is None or minute is None:
        return None
    minutes = hour * 60 + minute
    if not 0 <= minute <= 59 or not 0 <= minutes <= MINUTES_PER_DAY:
        return None
    return minutes


def _int(text: Any) -> Optional[int]:
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def _text(value: Any) -> Optional[str]:
    return None if value is None or value == "" else str(value)


def _names(collection: Any) -> list[str]:
    """Extract ``.name`` from a Contentful ``*Collection`` object."""
    items = (collection or {}).get("items") or []
    return [i.get("name") for i in items if i and i.get("name")]
