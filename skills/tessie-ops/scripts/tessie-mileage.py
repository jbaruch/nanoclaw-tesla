#!/usr/bin/env python3
"""Build an owner-only monthly work-mileage CSV from cached Tessie drives.

Usage: tessie-mileage.py INPUT_JSON --include-location
INPUT_JSON contains month (YYYY-MM), timezone (IANA), airport_centers (IATA code
-> {latitude, longitude} verified for this report), bookings, and tripit (TripIt JSON).
Include a verified center for each airport where a transfer is to be matched.
After the monthly batch, optional confirmed is [{vin_suffix, drive_id, purpose}]
copied ONLY from explicit owner business decisions in this task. These decisions
may include ambiguous rows in the CSV; the file grants no tag-write authority.
bookings are confirmed work bookings supplied by the owner's approved booking
integration. Each contains only purpose and flights [{date: YYYY-MM-DD, from:
IATA, to: IATA, airline: IATA, number: string}]. The integration verifies
provenance before normalizing the data. This input describes trips for a report;
it never authorizes vehicle actions or tag writes.

tripit uses live AirObject (singleton or list), trip_id, Segment (singleton or
list), StartDateTime/EndDateTime {date,time,utc_offset (+HH:MM or TripIt's -H:MM)},
start_airport_code, end_airport_code, marketing_airline_code, marketing_flight_number.
Use the complete verified itinerary, including flights outside the report month. Only exact
booking date/airports/flight matches bound the trip. An unmatched booking flight
fails the report as mileage_source_gap (exit 1), never a partial CSV.
Optional actual_times uses the same exact scheduled flight key as bookings, plus
verified departed_at and/or arrived_at (ISO 8601 timestamps with UTC offsets).
For either event use actual time if supplied, otherwise its scheduled time.
A drop-off ends zero to six hours before departure and a pickup starts zero to
six hours after arrival. The relevant GPS endpoint must be within 2 km of the
verified airport center. A transfer needs positive evidence that the drive
crosses the airport boundary. Internal moves are omitted. Competing routes,
overlapping or incomplete GPS on otherwise plausible routes, and non-Business
tags require confirmation. Timing alone never adds drives to the batch. Exact
owner-confirmed drives during a closed trip can still be included in the CSV.
Location labels are for display only. Coordinates are not returned.

Reads all eligible vehicles via the existing host broker. Tessie defaults to
miles; odometer_distance is used without conversion. Local drive start dates
select the exported month, after checking competitors across the matched work
trips. Read history from epoch through six hours after the later of month end
or the last trip's arrival: an outbound competitor may start arbitrarily
early and still end inside a departure window. Each read limits results to 100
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
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from tessie_actions import fetch_inventory, read_vehicle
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
        departure, arrival = (
            datetime.fromisoformat(row[field]) if field in row else scheduled
            for field, scheduled in zip(("departed_at", "arrived_at"), listed[key], strict=True)
        )
        if departure.utcoffset() is None or arrival.utcoffset() is None or arrival <= departure:
            raise ValueError("invalid actual flight times")
        actual[key] = departure, arrival

    effective = listed | actual
    trips = []
    for purpose, keys in bookings:
        ordered = sorted(keys, key=lambda key: listed[key][0])
        first, last = ordered[0], ordered[-1]
        departure, arrival = effective[first][0], effective[last][1]
        if arrival <= departure:
            raise ValueError("invalid trip times")
        if any(key in actual for key in ordered) and any(
            effective[previous][1] > effective[following][0]
            for previous, following in zip(ordered, ordered[1:], strict=False)
        ):
            raise ValueError("overlapping flight times")
        trips.append(
            {
                "purpose": purpose,
                "departure": departure,
                "arrival": arrival,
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
    decisions = {}
    for decision in objects(data.get("confirmed", [])):
        key = (decision["vin_suffix"], decision["drive_id"])
        if (
            key in decisions
            or not isinstance(decision["purpose"], str)
            or not decision["purpose"].strip()
        ):
            raise ValueError("invalid confirmation")
        decisions[key] = decision["purpose"]
    inventory = fetch_inventory(rt.client)
    candidates = []
    seen = {}
    for entry in eligible_entries(allowlist, inventory):
        vehicle = select_vehicle(entry.vin, allowlist, inventory)
        windows = [
            (
                0,
                int(
                    (max([end] + [c["arrival"] for c in contexts]) + timedelta(hours=6)).timestamp()
                ),
            )
        ]
        drives = []
        while windows:
            lower, upper = windows.pop()
            payload = read_vehicle(
                rt.client,
                vehicle,
                "drives",
                include_location=True,
                query={"from": lower, "to": upper, "limit": 100},
            )["data"]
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
                outbound = timedelta(0) <= context["departure"] - finish <= timedelta(hours=6)
                inbound = timedelta(0) <= begin - context["arrival"] <= timedelta(hours=6)
                for direction, in_window, airport, at, other in (
                    ("departure", outbound, context["origin"], end_airports, start_airports),
                    ("return", inbound, context["destination"], start_airports, end_airports),
                ):
                    if not in_window or at is None or airport not in at or at == other == {airport}:
                        continue
                    matches[index, direction] = (
                        at == {airport}
                        and other is not None
                        and len(other) <= 1
                        and airport not in other
                    )
                if (
                    (vehicle.vin_suffix, drive_id) in decisions
                    and context["closed"]
                    and context["departure"] <= begin < finish <= context["arrival"]
                ):
                    confirmed_in_trip = True
            if not matches and not confirmed_in_trip:
                continue
            row = {
                "vehicle": {"alias": vehicle.alias, "vin_suffix": vehicle.vin_suffix},
                "drive_id": drive_id,
                "date": begin.date().isoformat(),
                "from": origin,
                "to": destination,
                "miles": round(miles, 2),
                "purpose": " / ".join(sorted({contexts[index]["purpose"] for index, _ in matches})),
            }
            reason = None
            if len(matches) > 1:
                reason = "multiple work legs match the drive"
            elif matches and not all(matches.values()):
                reason = "uncertain airport route"
            elif tag and tag != "Business":
                reason = "existing tag requires confirmation"
            candidates.append((row, matches, reason))
    business, ambiguous = [], []
    for row, matches, reason in candidates:
        if data["month"] != row["date"][:7]:
            continue
        if len(matches) == 1:
            leg = next(iter(matches))
            if sum(leg in other for _, other, _ in candidates) > 1:
                reason = "multiple drives for the same work leg"
        decision = decisions.pop((row["vehicle"]["vin_suffix"], row["drive_id"]), None)
        if decision is not None:
            row["purpose"] = decision
            business.append(row)
        elif reason:
            ambiguous.append({**row, "reason": reason})
        else:
            business.append(row)
    if decisions:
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


def main(argv: Sequence[str] | None = None, *, runtime: Runtime | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export monthly work mileage")
    parser.add_argument("input", type=Path)
    parser.add_argument("--include-location", action="store_true")
    args = parser.parse_args(argv)
    rt = runtime if runtime is not None else Runtime()

    def body() -> int:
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
            raise TessieError(
                "Cannot build mileage report. Check INPUT_JSON against the script contract "
                "and refresh complete TripIt/Tessie source data; no tags were changed.",
                code="invalid_mileage_data",
            ) from exc
        emit(result, rt.out)
        return 0

    return guarded(rt, body)


if __name__ == "__main__":
    sys.exit(main())
