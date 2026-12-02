"""Tests for the typed models.

The API mixes numbers with numeric strings and empty strings, and nests the
interesting fields one or two levels down. Each case here is a shape the API
actually returns.
"""

from __future__ import annotations

import dataclasses
from datetime import datetime

import pytest

from basicfit import (
    Activity,
    Badge,
    BodyMeasurement,
    Club,
    ClubBusyness,
    Member,
    Recipe,
    Streak,
    TokenSet,
    Workout,
)

from .conftest import recorded_club_items

#: 2026-11-30 is a Monday and 2026-12-06 a Sunday.
MONDAY = datetime(2026, 11, 30)
SUNDAY = datetime(2026, 12, 6)


class TestTokenSet:
    """Token material has to survive a round trip through storage."""

    def test_a_round_trip_through_a_dict_preserves_everything(self) -> None:
        original = TokenSet(
            refresh_token="r",
            access_token="a",
            access_expires_at=1234,
            client_id="c",
            redirect_uri="app:/cb",
            obtained_at="2026-09-03T00:00:00Z",
        )
        assert TokenSet.from_dict(original.to_dict()) == original

    def test_only_the_refresh_token_is_required(self) -> None:
        rebuilt = TokenSet.from_dict({"refresh_token": "r"})
        assert rebuilt.refresh_token == "r"
        assert rebuilt.access_token is None


class TestMember:
    """The membership summary, which lives under a "member" key."""

    def test_reads_the_nested_member_object(self) -> None:
        member = Member.from_api(
            {"member": {"name": "Colin", "membershipType": "Premium", "homeClub": "Utrecht"}}
        )
        assert member.name == "Colin"
        assert member.membership_type == "Premium"
        assert member.home_club == "Utrecht"

    def test_an_empty_payload_does_not_raise(self) -> None:
        assert Member.from_api({}).name is None

    def test_the_raw_payload_is_kept_for_unmodelled_fields(self) -> None:
        member = Member.from_api({"member": {"name": "Colin", "somethingNew": 1}})
        assert member.raw["somethingNew"] == 1

    def test_add_ons_default_to_an_empty_list(self) -> None:
        assert Member.from_api({"member": {}}).add_ons == []


class TestActivity:
    """Visit history entries, only some of which are gym check-ins."""

    def test_a_gym_visit_is_recognised(self) -> None:
        entry = Activity.from_api("2026-09-01", {"type": "GYM_VISIT"})
        assert entry.is_gym_visit is True

    def test_anything_else_is_not_a_gym_visit(self) -> None:
        assert Activity.from_api("2026-09-01", {"type": "CLASS_BOOKING"}).is_gym_visit is False

    def test_a_missing_type_is_not_a_gym_visit(self) -> None:
        assert Activity.from_api("2026-09-01", {}).is_gym_visit is False

    def test_the_date_comes_from_the_feed_key_not_the_entry(self) -> None:
        # The activities feed is a map of date to entries, and the entry
        # itself carries only a time.
        entry = Activity.from_api("2026-09-01", {"startTime": "18:20"})
        assert entry.date == "2026-09-01"
        assert entry.start_time == "18:20"


class TestBodyMeasurement:
    """Scale readings, where numbers arrive as strings."""

    def test_a_numeric_string_becomes_a_float(self) -> None:
        assert BodyMeasurement.from_api({"weight": "72.5"}).weight == 72.5

    def test_an_empty_string_is_an_absence_not_a_zero(self) -> None:
        # A body-fat reading of 0.0 would be a plausible-looking wrong value.
        assert BodyMeasurement.from_api({"fat": ""}).fat is None

    def test_a_null_is_an_absence(self) -> None:
        assert BodyMeasurement.from_api({"muscle": None}).muscle is None

    def test_unparsable_text_is_an_absence(self) -> None:
        assert BodyMeasurement.from_api({"water": "n/a"}).water is None

    def test_a_real_number_passes_through(self) -> None:
        assert BodyMeasurement.from_api({"bone": 3.2}).bone == 3.2


class TestBadge:
    """Badges nest their name two levels down."""

    def test_reads_the_nested_name_and_type(self) -> None:
        badge = Badge.from_api(
            {
                "badge": {
                    "contentfulName": "50 visits",
                    "badgeType": {"contentfulName": "Milestone"},
                    "threshold": 50,
                },
                "createdAt": "2026-08-01T10:00:00Z",
            }
        )
        assert badge.name == "50 visits"
        assert badge.type == "Milestone"
        assert badge.threshold == 50
        assert badge.earned_at == "2026-08-01T10:00:00Z"

    def test_a_missing_badge_object_does_not_raise(self) -> None:
        assert Badge.from_api({}).name is None

    def test_a_missing_badge_type_does_not_raise(self) -> None:
        assert Badge.from_api({"badge": {"contentfulName": "x"}}).type is None


class TestStreak:
    """Streak progress, which must not turn junk into a number."""

    def test_reads_the_progress_and_next_threshold(self) -> None:
        streak = Streak.from_api(
            {"progress": 12, "possibleNextBadge": {"threshold": 25}, "lastIncrementDate": "2026-09-01"}
        )
        assert streak.weeks == 12
        assert streak.next_badge_at == 25
        assert streak.last_increment == "2026-09-01"

    def test_a_non_numeric_progress_is_an_absence(self) -> None:
        assert Streak.from_api({"progress": "many"}).weeks is None

    def test_an_empty_payload_does_not_raise(self) -> None:
        assert Streak.from_api({}).weeks is None


class TestWorkout:
    """Durations arrive in seconds and are reported in minutes."""

    def test_seconds_become_rounded_minutes(self) -> None:
        assert Workout.from_api({"duration": 1800}).duration_min == 30

    def test_rounding_goes_to_the_nearest_minute(self) -> None:
        assert Workout.from_api({"duration": 100}).duration_min == 2

    def test_a_zero_duration_is_an_absence_not_zero_minutes(self) -> None:
        assert Workout.from_api({"duration": 0}).duration_min is None

    def test_the_id_comes_from_the_contentful_sys_object(self) -> None:
        assert Workout.from_api({"sys": {"id": "abc"}}).id == "abc"

    def test_a_collection_becomes_a_list_of_names(self) -> None:
        workout = Workout.from_api(
            {"equipmentCollection": {"items": [{"name": "Dumbbell"}, {"name": "Bench"}]}}
        )
        assert workout.equipment == ["Dumbbell", "Bench"]

    def test_a_missing_collection_becomes_an_empty_list(self) -> None:
        assert Workout.from_api({}).body_parts == []

    def test_an_item_without_a_name_is_skipped(self) -> None:
        workout = Workout.from_api(
            {"focusBodyPartCollection": {"items": [{"name": "Legs"}, {}, None]}}
        )
        assert workout.body_parts == ["Legs"]


class TestRecipe:
    """Macros, and two more second-based durations."""

    def test_reads_the_macros(self) -> None:
        recipe = Recipe.from_api({"kcal": 520, "protein": "31", "carbs": 40, "fat": 22.5})
        assert recipe.kcal == 520
        assert recipe.protein_g == 31
        assert recipe.fat_g == 22.5

    def test_prep_and_total_time_convert_to_minutes(self) -> None:
        recipe = Recipe.from_api({"prepTime": 600, "totalTime": 1500})
        assert recipe.prep_min == 10
        assert recipe.total_min == 25

    def test_a_zero_prep_time_is_an_absence(self) -> None:
        assert Recipe.from_api({"prepTime": 0}).prep_min is None


class TestClub:
    """Clubs, where one field is spelled two ways."""

    def test_the_kp_number_is_read_from_the_capitalised_key(self) -> None:
        assert Club.from_api({"KpNumber": "1234"}).kp_number == "1234"

    def test_the_kp_number_is_also_read_from_the_lowercase_key(self) -> None:
        assert Club.from_api({"kpNumber": "1234"}).kp_number == "1234"

    def test_reads_the_address_fields(self) -> None:
        club = Club.from_api(
            {"name": "Utrecht", "city": "Utrecht", "postalCode": "3511", "closed": False}
        )
        assert club.city == "Utrecht"
        assert club.postal_code == "3511"
        assert club.closed is False

    def test_services_default_to_an_empty_list(self) -> None:
        assert Club.from_api({}).services == []


class TestMemberHomeClub:
    """Two home-club fields whose meaning is not verified, read side by side."""

    def test_home_club_id_is_read_from_its_own_key(self) -> None:
        member = Member.from_api(
            {"member": {"homeClub": "Utrecht", "homeClubId": "234D70B1-665D-49C8-92F1-8B82580B6E00"}}
        )
        assert member.home_club == "Utrecht"
        assert member.home_club_id == "234D70B1-665D-49C8-92F1-8B82580B6E00"

    def test_a_numeric_home_club_id_becomes_text(self) -> None:
        assert Member.from_api({"member": {"homeClubId": 1006}}).home_club_id == "1006"

    @pytest.mark.parametrize("missing", [None, ""])
    def test_a_missing_home_club_id_is_none(self, missing: object) -> None:
        assert Member.from_api({"member": {"homeClubId": missing}}).home_club_id is None


class TestRecordedClubs:
    """Club parsing against a real Contentful response."""

    def test_reads_the_location_and_identifiers(self) -> None:
        kadoelen = Club.from_api(recorded_club_items()[0])
        assert kadoelen.kp_number == "1006"
        assert kadoelen.club_id == "234D70B1-665D-49C8-92F1-8B82580B6E00"
        assert kadoelen.latitude == pytest.approx(52.41503)
        assert kadoelen.longitude == pytest.approx(4.91028)
        assert kadoelen.closed is False
        assert kadoelen.closure_type is None
        assert "24/7" in kadoelen.services

    def test_reads_the_closure_of_a_closed_club(self) -> None:
        arnhem = Club.from_api(recorded_club_items()[2])
        assert arnhem.closed is True
        assert arnhem.closure_type == "Temporarily Closed"
        assert arnhem.reopen_date == "2027-01-01T07:00:00.000Z"

    def test_keeps_the_raw_busyness_and_parses_the_profile(self) -> None:
        kadoelen = Club.from_api(recorded_club_items()[0])
        assert kadoelen.busyness == recorded_club_items()[0]["busynessData"]
        profile = kadoelen.busyness_profile
        assert profile is not None
        assert profile.weekly_peak == 81
        assert profile.value_at(MONDAY.replace(hour=20)) == 81

    def test_a_partial_profile_keeps_only_the_days_with_data(self) -> None:
        profile = Club.from_api(recorded_club_items()[2]).busyness_profile
        assert profile is not None
        assert sorted(profile.profile) == [0, 2, 3, 4]
        assert profile.day(1) == []

    def test_a_club_open_all_day_is_open_at_midnight_and_late(self) -> None:
        kadoelen = Club.from_api(recorded_club_items()[0])
        assert kadoelen.is_open_at(MONDAY) is True
        assert kadoelen.is_open_at(MONDAY.replace(hour=23, minute=59)) is True

    def test_limited_hours_are_respected(self) -> None:
        brussels = Club.from_api(recorded_club_items()[1])
        assert brussels.is_open_at(SUNDAY.replace(hour=8, minute=59)) is False
        assert brussels.is_open_at(SUNDAY.replace(hour=9)) is True
        assert brussels.is_open_at(SUNDAY.replace(hour=15, minute=59)) is True
        assert brussels.is_open_at(SUNDAY.replace(hour=16)) is False
        assert brussels.is_open_at(MONDAY.replace(hour=22, minute=29)) is True

    def test_a_closed_club_is_never_open(self) -> None:
        arnhem = Club.from_api(recorded_club_items()[2])
        assert arnhem.is_open_at(MONDAY.replace(hour=12)) is False


class TestClubOpeningHours:
    """Shapes of ``hours`` seen in the live data, plus broken ones."""

    @staticmethod
    def club_with_monday(intervals: object) -> Club:
        return Club.from_api({"closed": False, "hours": {"monday": {"openIntervals": intervals}}})

    @pytest.mark.parametrize("hours", [None, {}, "08:00-22:00"])
    def test_unknown_hours_give_no_answer(self, hours: object) -> None:
        club = Club.from_api({"closed": False, "hours": hours})
        assert club.is_open_at(MONDAY.replace(hour=12)) is None

    def test_a_day_missing_from_known_hours_is_closed(self) -> None:
        assert self.club_with_monday([]).is_open_at(SUNDAY.replace(hour=12)) is False

    @pytest.mark.parametrize(
        "interval",
        [
            {"start": "Closed", "end": "Closed"},
            {"start": None, "end": None},
            {"start": "12", "end": "13"},
            {"start": "25:00", "end": "26:00"},
            {"start": "10:75", "end": "13:00"},
            {"start": "14:00", "end": "10:00"},
            "08:00-22:00",
        ],
    )
    def test_an_unreadable_interval_counts_as_closed(self, interval: object) -> None:
        assert self.club_with_monday([interval]).is_open_at(MONDAY.replace(hour=12)) is False

    def test_a_non_list_interval_field_counts_as_closed(self) -> None:
        assert self.club_with_monday("all day").is_open_at(MONDAY.replace(hour=12)) is False

    def test_any_of_several_intervals_can_open_the_club(self) -> None:
        club = self.club_with_monday(
            [{"start": "07:00", "end": "10:00"}, {"start": "17:00", "end": "24:00"}]
        )
        assert club.is_open_at(MONDAY.replace(hour=12)) is False
        assert club.is_open_at(MONDAY.replace(hour=18)) is True

    def test_hours_that_are_not_a_dict_are_dropped(self) -> None:
        assert Club.from_api({"hours": ["monday"]}).hours is None


class TestClubBusyness:
    """The weekly profile and the questions asked of it."""

    @staticmethod
    def profile_for(**days: dict[str, object]) -> ClubBusyness:
        busyness = ClubBusyness.from_api(days)
        assert busyness is not None
        return busyness

    @pytest.mark.parametrize(
        "payload",
        [None, {}, [], "busy", {"monday": None}, {"monday": {}}, {"someday": {"1": 5}},
         {"monday": {"x": 5, "24": 5, "-1": 5, "1": "busy", "2": True}}],
    )
    def test_no_usable_data_gives_none(self, payload: object) -> None:
        assert ClubBusyness.from_api(payload) is None

    def test_weekday_names_map_to_python_weekdays(self) -> None:
        busyness = self.profile_for(monday={"9": 10}, sunday={"9": 20})
        assert busyness.profile == {0: {9: 10}, 6: {9: 20}}

    def test_non_numeric_values_are_skipped_and_floats_rounded(self) -> None:
        busyness = self.profile_for(monday={"8": "lots", "9": 10.6, "10": None})
        assert busyness.profile == {0: {9: 11}}

    def test_the_raw_payload_is_kept(self) -> None:
        payload = {"monday": {"9": 10}}
        assert ClubBusyness.from_api(payload).raw is payload  # type: ignore[union-attr]

    def test_it_is_frozen(self) -> None:
        busyness = self.profile_for(monday={"9": 10})
        with pytest.raises(dataclasses.FrozenInstanceError):
            busyness.weekly_peak = 1  # type: ignore[misc]

    def test_the_weekly_peak_is_the_maximum_of_the_week(self) -> None:
        assert self.profile_for(monday={"9": 10}, friday={"18": 125}).weekly_peak == 125

    def test_an_all_zero_week_has_a_zero_peak_and_no_relative_value(self) -> None:
        busyness = self.profile_for(monday={"9": 0})
        assert busyness.weekly_peak == 0
        assert busyness.relative_at(MONDAY.replace(hour=9)) is None

    def test_value_at_reads_weekday_and_hour_as_given(self) -> None:
        busyness = self.profile_for(monday={"9": 10})
        assert busyness.value_at(MONDAY.replace(hour=9, minute=59)) == 10
        assert busyness.value_at(MONDAY.replace(hour=10)) is None
        assert busyness.value_at(SUNDAY.replace(hour=9)) is None

    def test_relative_at_is_a_percentage_of_the_peak_to_one_decimal(self) -> None:
        busyness = self.profile_for(monday={"9": 1, "18": 3})
        assert busyness.relative_at(MONDAY.replace(hour=9)) == 33.3
        assert busyness.relative_at(MONDAY.replace(hour=18)) == 100.0
        assert busyness.relative_at(MONDAY.replace(hour=12)) is None

    def test_day_is_sorted_by_hour(self) -> None:
        busyness = self.profile_for(monday={"18": 3, "2": 1, "10": 2})
        assert busyness.day(0) == [(2, 1), (10, 2), (18, 3)]

    def test_busiest_and_quietest_look_only_at_the_rest_of_the_day(self) -> None:
        busyness = self.profile_for(monday={"8": 99, "9": 1, "12": 40, "17": 60, "22": 5})
        moment = MONDAY.replace(hour=10, minute=30)
        assert busyness.busiest_hour(moment) == 17
        assert busyness.quietest_hour(moment) == 22

    def test_the_current_hour_counts_as_remaining(self) -> None:
        busyness = self.profile_for(monday={"9": 100, "10": 5})
        assert busyness.busiest_hour(MONDAY.replace(hour=9, minute=59)) == 9

    def test_quietest_ignores_closed_hours(self) -> None:
        busyness = self.profile_for(monday={"10": 0, "11": 7, "12": 3, "23": 0})
        assert busyness.quietest_hour(MONDAY.replace(hour=10)) == 12

    def test_ties_resolve_to_the_earliest_hour(self) -> None:
        busyness = self.profile_for(monday={"10": 5, "11": 5, "12": 5})
        assert busyness.busiest_hour(MONDAY.replace(hour=10)) == 10
        assert busyness.quietest_hour(MONDAY.replace(hour=10)) == 10

    def test_nothing_left_in_the_day_gives_none(self) -> None:
        busyness = self.profile_for(monday={"9": 10, "23": 0})
        late = MONDAY.replace(hour=23)
        assert busyness.busiest_hour(late) == 23
        assert busyness.quietest_hour(late) is None
        assert busyness.busiest_hour(SUNDAY) is None
