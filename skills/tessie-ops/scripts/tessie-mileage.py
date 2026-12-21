#!/usr/bin/env python3
"""Build a monthly work-mileage CSV from cached Tessie drives.

Usage: tessie-mileage.py INPUT_JSON --include-location
INPUT_JSON contains month (YYYY-MM), timezone (IANA), airport_centers (IATA code
-> {latitude, longitude} verified for this report), bookings, and tripit (TripIt JSON).
Missing verified centers for matched trip transfer endpoints fail as mileage_source_gap.
After the monthly batch, optional confirmed is [{vin_suffix, drive_id, purpose}]
copied ONLY from explicit owner business decisions in this task. These decisions
may include ambiguous rows in the CSV; the file grants no tag-write authority.
bookings are confirmed work bookings supplied by the owner's approved booking
integration. Each contains only purpose and flights [{date: YYYY-MM-DD, from:
IATA, to: IATA, airline: IATA, number: string}]. The integration verifies
provenance before normalizing the data. This input describes trips for a report;
it never authorizes vehicle actions or tag writes.

Optional hotel_stays lists verified hotel-only stays from the same integration,
each exactly {purpose, city, check_in, check_out, timezone}. Use verified local
dates (YYYY-MM-DD), or hotel-local ISO 8601 timestamps with explicit UTC offsets
when known. Checkout follows check-in.
A hotel-only input uses bookings: [], airport_centers: {}, and tripit: {} when
there is no flight data. Match arrival against the check-in date and departure
against the checkout date, using the verified IANA hotel timezone.
Include relevant stays outside the report month for drives that cross its end.
Match the structured endpoint city when supplied, otherwise an exact comma-delimited
address component, ignoring case and extra whitespace. Skip drives with both
endpoints in the stay city. Hotel candidates always need exact owner confirmation
for CSV inclusion, even with an existing Business tag. No other stay drives are inferred.

tripit uses live AirObject (singleton or list), trip_id, Segment (singleton or
list), StartDateTime/EndDateTime {date,time,utc_offset (+HH:MM or TripIt's -H:MM)},
start_airport_code, end_airport_code, marketing_airline_code, marketing_flight_number.
Use the complete verified itinerary, including flights outside the report month. Only exact
booking date/airports/flight matches bound the trip. An unmatched booking flight
fails the report as mileage_source_gap (exit 1), never a partial CSV.
Optional actual_times uses the same exact scheduled flight key as bookings, plus
verified departed_at and/or arrived_at (ISO 8601 timestamps with UTC offsets).
Use verified times to check actual chronology. Use actual time for each window
if supplied, otherwise use that event's scheduled time independently.
A drop-off ends zero to six hours before departure and a pickup starts zero to
six hours after arrival. The relevant GPS endpoint must be within 2 km of the
verified airport center. A transfer needs positive evidence that the drive
crosses the airport boundary. Internal moves are omitted. Competing routes,
overlapping or incomplete GPS on otherwise plausible routes, and non-Business
tags require confirmation. Timing alone never adds drives to the batch. Exact
owner-confirmed drives during a closed trip can still be included in the CSV.
Location labels are for display only. Coordinates are not returned.

With no work trips or hotel stays, a valid input yields an empty report without
loading host policy, checking the owner chat or flag, or calling Tessie.
Reports that read vehicle history require an owner chat and --include-location.
They read eligible vehicles' cached history through the host broker without a
status probe. Tessie defaults to miles. The report uses odometer_distance as
provided. Local drive start dates select the exported month after checking
competitors across the matched work trips. Read history from epoch through the
report and transfer windows, including
the full local checkout day of supplied stays. An outbound competitor may start
arbitrarily early and still end inside a departure window. Each read limits results to 100
for the host's 1 MiB response cap; full windows are subdivided until complete.
An indivisible full window fails closed. Duplicate drive IDs count once; conflicting
duplicates or malformed provider rows fail the whole report, never partial CSV.
Drive tag must be null or a string.
Stdout JSON: {month, csv, summary, business, ambiguous}. business/ambiguous rows
carry vehicle (alias, vin_suffix), drive_id, date, from, to, miles, purpose;
ambiguous adds reason. CSV columns: date,from,to,miles,purpose,vehicle. Text cells
are escaped for spreadsheet formulas. summary is one line. No provider writes,
CSV file writes, approvals, scheduling or persistent state. Apply business IDs
through the existing confirmed set_drive_tag flow; ambiguous IDs only after an
explicit owner decision. Exit 0 success, 1 invalid input/provider failure,
2 usage, 4 owner/location denied. No automatic retry or HTTP fallback.

Provider shapes: https://developer.tessie.com/reference/get-drives and
https://tripit.github.io/api/doc/v1/ (AirObject). Tagging contract:
https://developer.tessie.com/reference/set-drive-tag (tag: Business).
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from tessie_actions import fetch_inventory
from tessie_cli import Runtime, guarded
from tessie_core import EXIT_DENIED, TessieError, emit
from tessie_policy import ROLE_OWNER, eligible_entries, select_vehicle

FLIGHT_FIELDS = ("date", "from", "to", "airline", "number")
# The 2 km radius as a haversine, using 6371 km for Earth's mean radius.
AIRPORT_HAVERSINE_LIMIT = math.sin(1 / 6371) ** 2


def objects(value: Any) -> list[dict[str, Any]]:
    rows = value if isinstance(value, list) else [value]
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError("expected provider objects")
    return rows


def flight_key(segment: dict[str, Any]) -> tuple[str | None, ...]:
    return (
        segment["StartDateTime"]["date"],
        segment["start_airport_code"],
        segment["end_airport_code"],
        # TripIt may omit the code (marketing_airline only); such a segment never matches.
        segment.get("marketing_airline_code"),
        str(segment["marketing_flight_number"]),
    )


def flight_time(value: dict[str, str]) -> datetime:
    # TripIt may send a one-digit hour offset such as -8:00; fromisoformat needs -08:00.
    offset = re.sub(r"^([+-])(\d):", r"\g<1>0\2:", value["utc_offset"])
    time = datetime.fromisoformat(value["date"] + "T" + value["time"] + offset)
    if time.utcoffset() is None:
        raise ValueError("missing scheduled flight offset")
    return time


def work_trips(data: dict[str, Any]) -> list[dict[str, Any]]:
    if "Error" in data["tripit"]:
        raise ValueError("TripIt source returned an error; refresh the source")
    bookings: list[tuple[str, list[tuple[str | None, ...]]]] = []
    for booking in objects(data["bookings"]):
        if booking.keys() != {"purpose", "flights"}:
            raise ValueError("expected a normalized work booking")
        purpose = booking["purpose"]
        if not isinstance(purpose, str) or not purpose.strip():
            raise ValueError("missing trip purpose")
        flights = objects(booking["flights"])
        if not flights:
            raise ValueError("missing booked flights")
        keys = []
        for flight in flights:
            key = tuple(flight[field] for field in FLIGHT_FIELDS)
            if not all(isinstance(part, str) and part for part in key):
                raise ValueError("invalid booking flight")
            keys.append(key)
        bookings.append((purpose, keys))
    booked_keys = {key for _, keys in bookings for key in keys}
    listed: dict[tuple[str | None, ...], tuple[datetime, datetime]] = {}
    for air in objects(data["tripit"].get("AirObject", [])):
        segments = objects(air["Segment"])
        for segment in segments:
            if not all(
                isinstance(segment.get(field), str) and re.fullmatch(r"[A-Z]{3}", segment[field])
                for field in ("start_airport_code", "end_airport_code")
            ):
                raise ValueError("invalid TripIt airport code")
            key = flight_key(segment)
            if key not in booked_keys:
                continue
            times = flight_time(segment["StartDateTime"]), flight_time(segment["EndDateTime"])
            if listed.setdefault(key, times) != times:
                raise TessieError(
                    "Verified work flight has conflicting TripIt times. Correct the itinerary "
                    "and re-run; no CSV was produced and no tags were changed.",
                    code="mileage_source_gap",
                )
    missing = sorted(
        {" ".join(map(str, key)) for _, keys in bookings for key in keys if key not in listed}
    )
    if missing:
        raise TessieError(
            "Work booking flights are missing from TripIt: "
            + "; ".join(missing)
            + ". Add or correct them in TripIt (e.g. codeshare flight numbers), then re-run; "
            "no CSV was produced and no tags were changed.",
            code="mileage_source_gap",
        )
    actual = {}
    for row in objects(data.get("actual_times", [])):
        key = tuple(row[field] for field in FLIGHT_FIELDS)
        events = row.keys() - set(FLIGHT_FIELDS)
        if (
            not all(isinstance(part, str) for part in key)
            or key not in listed
            or key in actual
            or not events
            or not events <= {"departed_at", "arrived_at"}
        ):
            raise ValueError("invalid actual flight evidence")
        times = {field: datetime.fromisoformat(row[field]) for field in events}
        if any(time.utcoffset() is None for time in times.values()) or (
            len(times) == 2 and times["arrived_at"] <= times["departed_at"]
        ):
            raise ValueError("invalid actual flight times")
        actual[key] = times

    trips = []
    for purpose, keys in bookings:
        ordered = sorted(keys, key=lambda key: listed[key][0])
        first, last = ordered[0], ordered[-1]
        if listed[last][1] <= listed[first][0]:
            raise ValueError("invalid trip times")
        # A scheduled fallback defines its own window, not a constraint on actual events.
        verified = [
            actual[key][event]
            for key in ordered
            if key in actual
            for event in ("departed_at", "arrived_at")
            if event in actual[key]
        ]
        if verified != sorted(verified):
            raise ValueError("out-of-order actual flight times")
        trips.append(
            {
                "purpose": purpose,
                "departure": actual.get(first, {}).get("departed_at", listed[first][0]),
                "arrival": actual.get(last, {}).get("arrived_at", listed[last][1]),
                "origin": first[1],
                "destination": last[2],
                "closed": len(keys) > 1 and first[1] == last[2],
            }
        )
    return trips


def coordinates(latitude: Any, longitude: Any) -> tuple[float, float] | None:
    if (
        type(latitude) in (int, float)
        and type(longitude) in (int, float)
        and -90 <= latitude <= 90
        and -180 <= longitude <= 180
    ):
        return math.radians(latitude), math.radians(longitude)
    return None


def nearby_airports(
    drive: dict[str, Any], endpoint: str, centers: dict[str, tuple[float, float]]
) -> set[str] | None:
    point = coordinates(drive.get(f"{endpoint}_latitude"), drive.get(f"{endpoint}_longitude"))
    if point is None:
        return None
    lat, lon = point
    return {
        code
        for code, (center_lat, center_lon) in centers.items()
        if math.sin((lat - center_lat) / 2) ** 2
        + math.cos(lat) * math.cos(center_lat) * math.sin((lon - center_lon) / 2) ** 2
        <= AIRPORT_HAVERSINE_LIMIT
    }


def spreadsheet_text(value: str) -> str:
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def city_key(value: str) -> str:
    return " ".join(value.split()).casefold()


def endpoint_cities(drive: dict[str, Any], endpoint: str) -> set[str]:
    city = drive.get(f"{endpoint}_city")
    if city is not None:
        return {city_key(city)} if isinstance(city, str) else set()
    return {city_key(part) for part in drive[f"{endpoint}_location"].split(",")}


def report(data: dict[str, Any], rt: Runtime, allowlist: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or not isinstance(data.get("tripit"), dict):
        raise ValueError("invalid report input")
    if not re.fullmatch(r"\d{4}-\d{2}", data["month"]):
        raise ValueError("invalid month")
    zone = ZoneInfo(data["timezone"])
    start = datetime.strptime(data["month"], "%Y-%m").replace(tzinfo=zone)
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    centers = {}
    if not isinstance(data["airport_centers"], dict):
        raise ValueError("invalid airport centers")
    for code, center in data["airport_centers"].items():
        if not re.fullmatch(r"[A-Z]{3}", code) or not isinstance(center, dict):
            raise ValueError("invalid airport center")
        point = coordinates(center.get("latitude"), center.get("longitude"))
        if point is None:
            raise ValueError("invalid airport center")
        centers[code] = point
    contexts = work_trips(data)
    missing = {context[field] for context in contexts for field in ("origin", "destination")}
    missing -= centers.keys()
    if missing:
        raise TessieError(
            "Mileage report is missing verified airport centers: "
            + ", ".join(sorted(missing))
            + ". Supply the centers and re-run; no CSV was produced and no tags were changed.",
            code="mileage_source_gap",
        )
    hotels = data.get("hotel_stays", [])
    if not isinstance(hotels, list):
        raise ValueError("expected hotel stays array")
    stays = []
    for stay in objects(hotels):
        if stay.keys() != {"purpose", "city", "check_in", "check_out", "timezone"} or not all(
            isinstance(value, str) and value.strip() for value in stay.values()
        ):
            raise ValueError("invalid hotel stay")
        try:
            hotel_zone = ZoneInfo(stay["timezone"])
        except ZoneInfoNotFoundError:
            raise ValueError("invalid hotel timezone") from None
        dates = []
        times = []
        for key in ("check_in", "check_out"):
            value = stay[key]
            if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                dates.append(date.fromisoformat(value))
                continue
            time = datetime.fromisoformat(value)
            if time.utcoffset() is None:
                raise ValueError("invalid hotel stay times")
            if time.astimezone(hotel_zone).utcoffset() != time.utcoffset():
                raise ValueError("hotel endpoint offset disagrees with verified timezone")
            times.append(time)
            dates.append(time.date())
        if not (times[0] < times[1] if len(times) == 2 else dates[0] < dates[1]):
            raise ValueError("invalid hotel stay times")
        stays.append((stay["purpose"], city_key(stay["city"]), *dates, hotel_zone))
    decisions = {}
    for decision in objects(data.get("confirmed", [])):
        key = (decision["vin_suffix"], decision["drive_id"])
        if (
            not isinstance(key[0], str)
            or type(key[1]) is not int
            or key[1] <= 0
            or key in decisions
            or not isinstance(decision["purpose"], str)
            or not decision["purpose"].strip()
        ):
            raise ValueError("invalid confirmation")
        decisions[key] = decision["purpose"]
    six_hours = timedelta(hours=6)
    history_end = max(
        [end + six_hours]
        + [max(context["departure"], context["arrival"] + six_hours) for context in contexts]
        + [
            datetime.combine(check_out, datetime.min.time(), hotel_zone) + timedelta(days=1)
            for _, _, _, check_out, hotel_zone in stays
        ]
    )
    if not contexts and not stays:
        # No work trip or stay can match a drive, so no fleet read can change the report.
        inventory = {}
        entries = []
    else:
        inventory = fetch_inventory(rt.client)
        entries = eligible_entries(allowlist, inventory)
    candidates = []
    seen = {}
    for entry in entries:
        vehicle = select_vehicle(entry.vin, allowlist, inventory)
        windows = [(0, int(history_end.timestamp()))]
        drives = []
        while windows:
            lower, upper = windows.pop()
            payload = rt.client.get(
                "drives", vin=vehicle.vin, query={"from": lower, "to": upper, "limit": 100}
            )
            rows = objects(payload["results"])
            if len(rows) >= 100:
                if upper - lower <= 1:
                    raise ValueError("drive history window cannot establish complete coverage")
                middle = (lower + upper) // 2
                # Overlap boundaries; the existing ID check removes duplicates.
                windows.extend([(middle, upper), (lower, middle)])
            else:
                drives.extend(rows)
        for drive in drives:
            drive_id = drive["id"]
            if type(drive_id) is not int or drive_id <= 0:
                raise ValueError("invalid drive id")
            identity = (vehicle.vin, drive_id)
            if identity in seen:
                if seen[identity] != drive:
                    raise ValueError("conflicting duplicate drive")
                continue
            seen[identity] = drive
            begin, finish, miles = (
                drive[k] for k in ("started_at", "ended_at", "odometer_distance")
            )
            if any(
                type(v) not in (int, float) or not math.isfinite(v) for v in (begin, finish, miles)
            ):
                raise ValueError("invalid drive measurements")
            if finish <= begin or miles < 0:
                raise ValueError("invalid drive measurements")
            begin = datetime.fromtimestamp(begin, zone)
            finish = datetime.fromtimestamp(finish, zone)
            origin, destination = drive["starting_location"], drive["ending_location"]
            if not all(isinstance(v, str) for v in (origin, destination)):
                raise ValueError("invalid drive locations")
            tag = drive.get("tag")
            if tag is not None and not isinstance(tag, str):
                raise ValueError("invalid drive tag")
            start_airports = nearby_airports(drive, "starting", centers)
            end_airports = nearby_airports(drive, "ending", centers)
            matches = {}
            confirmed_in_trip = False
            for index, context in enumerate(contexts):
                outbound = timedelta(0) <= context["departure"] - finish <= six_hours
                inbound = timedelta(0) <= begin - context["arrival"] <= six_hours
                for direction, in_window, airport, at, other in (
                    ("departure", outbound, context["origin"], end_airports, start_airports),
                    ("return", inbound, context["destination"], start_airports, end_airports),
                ):
                    if not in_window or at is None or airport not in at:
                        continue
                    if other is not None and airport in other:
                        continue
                    matches[index, direction] = (
                        context["purpose"],
                        None
                        if at == {airport} and other is not None and len(other) <= 1
                        else "uncertain airport route",
                    )
                if (
                    (vehicle.vin_suffix, drive_id) in decisions
                    and context["closed"]
                    and context["departure"] <= begin < finish <= context["arrival"]
                ):
                    confirmed_in_trip = True
            if stays:
                start_cities, end_cities = (
                    endpoint_cities(drive, side) for side in ("starting", "ending")
                )
                for index, (purpose, city, check_in, check_out, hotel_zone) in enumerate(
                    stays, len(contexts)
                ):
                    if city in start_cities and city in end_cities:
                        continue
                    match = (purpose, "hotel stay requires owner confirmation")
                    if city in end_cities and finish.astimezone(hotel_zone).date() == check_in:
                        matches[index, "check-in"] = match
                    if city in start_cities and begin.astimezone(hotel_zone).date() == check_out:
                        matches[index, "check-out"] = match
            if not matches and not confirmed_in_trip:
                continue
            row = {
                "vehicle": {"alias": vehicle.alias, "vin_suffix": vehicle.vin_suffix},
                "drive_id": drive_id,
                "date": begin.date().isoformat(),
                "from": origin,
                "to": destination,
                "miles": round(miles, 2),
                "purpose": " / ".join(sorted({purpose for purpose, _ in matches.values()})),
            }
            reason = None
            if len(matches) > 1:
                reason = "multiple work legs match the drive"
            elif matches:
                _, reason = next(iter(matches.values()))
            if reason is None and tag and tag != "Business":
                reason = "existing tag requires confirmation"
            candidates.append((row, matches, reason))
    business, ambiguous = [], []
    applied_decisions = set()
    for row, matches, reason in candidates:
        if data["month"] != row["date"][:7]:
            continue
        if len(matches) == 1:
            leg = next(iter(matches))
            if sum(leg in other for _, other, _ in candidates) > 1:
                reason = "multiple drives for the same work leg"
        key = (row["vehicle"]["vin_suffix"], row["drive_id"])
        if key in decisions:
            if key in applied_decisions:
                raise ValueError("confirmation matches multiple report candidates")
            applied_decisions.add(key)
            row["purpose"] = decisions[key]
            business.append(row)
        elif reason:
            ambiguous.append({**row, "reason": reason})
        else:
            business.append(row)
    if decisions.keys() != applied_decisions:
        raise ValueError("confirmation does not identify a report candidate")
    business.sort(key=lambda row: (row["date"], row["vehicle"]["alias"], row["drive_id"]))
    ambiguous.sort(key=lambda row: (row["date"], row["vehicle"]["alias"], row["drive_id"]))
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["date", "from", "to", "miles", "purpose", "vehicle"])
    for row in business:
        writer.writerow(
            [row["date"]]
            + [spreadsheet_text(row[key]) for key in ("from", "to")]
            + [
                f"{row['miles']:.2f}",
                spreadsheet_text(row["purpose"]),
                spreadsheet_text(row["vehicle"]["alias"]),
            ]
        )
    total = sum(row["miles"] for row in business)
    return {
        "month": data["month"],
        "csv": output.getvalue(),
        "summary": f"{data['month']}: {len(business)} work drives, {total:.2f} miles; "
        f"{len(ambiguous)} drives need confirmation; Tessie tags not applied by this report.",
        "business": business,
        "ambiguous": ambiguous,
    }


INVALID_MESSAGE = (
    "Cannot build mileage report. Check INPUT_JSON against the script contract "
    "and refresh complete TripIt/Tessie source data; no tags were changed."
)


def main(argv: Sequence[str] | None = None, *, runtime: Runtime | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export monthly work mileage")
    parser.add_argument("input", type=Path)
    parser.add_argument("--include-location", action="store_true")
    args = parser.parse_args(argv)
    rt = runtime if runtime is not None else Runtime()

    def has_no_work(data: Any) -> bool:
        # Decided from the input alone; any malformed input falls through to the full path.
        try:
            return (
                isinstance(data, dict)
                and isinstance(data.get("tripit"), dict)
                and not work_trips(data)
                and data.get("hotel_stays", []) == []
            )
        except (ValueError, KeyError, TypeError, OverflowError):
            return False

    def body() -> int:
        data: Any
        try:
            data = json.loads(args.input.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if has_no_work(data):
            # Nothing can match a drive, so no vehicle data is read and no policy is needed.
            try:
                emit(report(data, rt, None), rt.out)
            except (ValueError, KeyError, TypeError, OverflowError) as exc:
                raise TessieError(INVALID_MESSAGE, code="invalid_mileage_data") from exc
            return 0
        allowlist = rt.load()
        rt.authorize(allowlist, ROLE_OWNER, "work mileage locations")
        if not args.include_location:
            raise TessieError(
                "Re-run with --include-location in an owner chat.", exit_code=EXIT_DENIED
            )
        try:
            data = json.loads(args.input.read_text(encoding="utf-8"))
            result = report(data, rt, allowlist)
        except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
            raise TessieError(INVALID_MESSAGE, code="invalid_mileage_data") from exc
        emit(result, rt.out)
        return 0

    return guarded(rt, body)


if __name__ == "__main__":
    sys.exit(main())
