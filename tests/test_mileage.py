"""Replay documented Tessie/TripIt shapes; booking rows are explicit extractions.

Shape evidence: https://developer.tessie.com/reference/get-drives (results,
started_at/ended_at, odometer_distance, tag) and
https://tripit.github.io/api/doc/v1/ (AirObject/Segment/StartDateTime).
Fixtures are synthetic; no live account, booking, vehicle or provider writes.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from support import (
    BRADBURY,
    READ_CHAT,
    RUSTLER,
    FakeTransport,
    inventory_payload,
    json_response,
    load_script,
    make_runtime,
)

mileage = load_script("tessie-ops", "tessie-mileage")

# Deliberately unrelated to the real places named by the display labels.
AIRPORT_LAT, AIRPORT_LON = 10.0, 20.0


def epoch(value):
    return int(datetime.fromisoformat(value).timestamp())


def segment(date, time, origin, destination, number, arrival_date, arrival_time, offset):
    return {
        "StartDateTime": {"date": date, "time": time, "utc_offset": offset},
        "EndDateTime": {"date": arrival_date, "time": arrival_time, "utc_offset": offset},
        "start_airport_code": origin,
        "end_airport_code": destination,
        "marketing_airline_code": "DL",
        "marketing_flight_number": number,
    }


def sources():
    return {
        "month": "2025-11",
        "timezone": "America/Chicago",
        "airport_centers": {"BNA": {"latitude": AIRPORT_LAT, "longitude": AIRPORT_LON}},
        "bookings": [
            {
                "purpose": 'Work, "Conference"',
                "flights": [
                    {
                        "date": "2025-11-01",
                        "from": "BNA",
                        "to": "SEA",
                        "airline": "DL",
                        "number": "123",
                    },
                    {
                        "date": "2025-11-05",
                        "from": "SEA",
                        "to": "BNA",
                        "airline": "DL",
                        "number": "321",
                    },
                ],
            }
        ],
        "tripit": {
            "AirObject": [
                {
                    "id": "1413",
                    "trip_id": "426",
                    "Segment": [
                        segment(
                            "2025-11-01",
                            "10:00:00",
                            "BNA",
                            "SEA",
                            "123",
                            "2025-11-01",
                            "14:00:00",
                            "-05:00",
                        ),
                        segment(
                            "2025-11-05",
                            "14:00:00",
                            "SEA",
                            "BNA",
                            "321",
                            "2025-11-05",
                            "18:00:00",
                            "-06:00",
                        ),
                    ],
                }
            ]
        },
    }


def drive(drive_id, begin, end, origin, destination, miles=12.345, tag=None):
    # odometer_distance is the documented API field, not the old distance stub.
    return {
        "id": drive_id,
        "started_at": epoch(begin),
        "ended_at": epoch(end),
        "starting_location": origin,
        "ending_location": destination,
        "starting_latitude": AIRPORT_LAT if origin == "Nashville International Airport" else 10.2,
        "starting_longitude": AIRPORT_LON,
        "ending_latitude": AIRPORT_LAT
        if destination == "Nashville International Airport"
        else 10.2,
        "ending_longitude": AIRPORT_LON,
        "odometer_distance": miles,
        "tag": tag,
    }


def round_trip():
    return [
        drive(
            10001,
            "2025-11-01T08:00:00-05:00",
            "2025-11-01T08:30:00-05:00",
            "Home, Nashville",
            "Nashville International Airport",
        ),
        drive(
            10002,
            "2025-11-05T19:00:00-06:00",
            "2025-11-05T19:30:00-06:00",
            "Nashville International Airport",
            "Home, Nashville",
            10.25,
        ),
    ]


def execute(tmp_path, data, drives, *, second=None, chat=None, include_location=True):
    transport = FakeTransport({("GET", "/vehicles"): json_response(inventory_payload())})
    for vin, rows in ((RUSTLER, drives), (BRADBURY, second or [])):
        transport.routes[("GET", f"/{vin}/status")] = json_response({"status": "asleep"})

        def queried_drives(rows=rows):
            query = transport.calls[-1]["query"]
            selected = [
                row for row in rows if int(query["from"]) <= row["started_at"] <= int(query["to"])
            ][: int(query.get("limit", len(rows)))]
            response = json_response({"results": selected})
            # NativeTessieNetwork caps every drives response at 1 MiB.
            if len(response.body) > 1024 * 1024:
                return json_response({"error": "response exceeds 1 MiB"}, 502)
            return response

        transport.routes[("GET", f"/{vin}/drives")] = queried_drives
    kwargs = {"chat": chat} if chat else {}
    rt, out, err = make_runtime(tmp_path, transport, **kwargs)
    path = tmp_path / "input.json"
    path.write_text(json.dumps(data))
    args = [str(path)] + (["--include-location"] if include_location else [])
    code = mileage.main(args, runtime=rt)
    return code, json.loads(out.getvalue()) if out.getvalue() else None, err.getvalue(), transport


def test_verified_replacement_excludes_superseded_return(tmp_path):
    data = sources()
    itinerary = data["tripit"]["AirObject"][0]["Segment"]
    replacement = segment(
        "2025-11-04",
        "14:00:00",
        "SEA",
        "BNA",
        "322",
        "2025-11-04",
        "18:00:00",
        "-06:00",
    )
    itinerary.append(replacement)
    data["bookings"][0]["flights"].pop()
    data["bookings"][0]["flights"].append(
        {"date": "2025-11-04", "from": "SEA", "to": "BNA", "airline": "DL", "number": "322"}
    )
    old_pickup = round_trip()[1]
    current_pickup = drive(
        10003,
        "2025-11-04T19:00:00-06:00",
        "2025-11-04T19:30:00-06:00",
        "Nashville International Airport",
        "Home, Nashville",
    )
    code, result, err, _ = execute(tmp_path, data, [old_pickup, current_pickup])
    assert code == 0 and not err and result is not None
    assert [row["drive_id"] for row in result["business"]] == [10003]


@pytest.mark.parametrize("tag", [None, "", "Business"])
def test_both_airport_legs_csv_and_cached_reads(tmp_path, tag):
    rows = round_trip()
    for row in rows:
        row["tag"] = tag
    code, result, err, transport = execute(tmp_path, sources(), rows + [rows[0]])
    assert code == 0 and not err and result is not None
    assert [row["drive_id"] for row in result["business"]] == [10001, 10002]
    assert result["ambiguous"] == []
    assert list(csv.reader(io.StringIO(result["csv"]))) == [
        ["date", "from", "to", "miles", "purpose", "vehicle"],
        [
            "2025-11-01",
            "Home, Nashville",
            "Nashville International Airport",
            "12.35",
            'Work, "Conference"',
            "The Rustler",
        ],
        [
            "2025-11-05",
            "Nashville International Airport",
            "Home, Nashville",
            "10.25",
            'Work, "Conference"',
            "The Rustler",
        ],
    ]
    assert result["summary"] == (
        "2025-11: 2 work drives, 22.60 miles; 0 drives need confirmation; "
        "Tessie tags not applied by this report."
    )
    assert all(call["method"] == "GET" for call in transport.calls)
    query = next(c["query"] for c in transport.calls if c["path"].endswith("/drives"))
    assert query == {
        "from": "0",
        "to": str(epoch("2025-12-01T06:00:00-06:00")),
        "limit": "100",
    }


def test_tripit_single_digit_utc_offset_keeps_both_legs(tmp_path):
    # TripIt v1 documents utc_offset values such as -8:00 (one-digit hour).
    data = sources()
    segments = data["tripit"]["AirObject"][0]["Segment"]
    for seg, offset in zip(segments, ("-5:00", "-6:00"), strict=True):
        for field in ("StartDateTime", "EndDateTime"):
            seg[field]["utc_offset"] = offset
    code, result, err, _ = execute(tmp_path, data, round_trip())
    assert code == 0 and not err and result is not None
    assert [row["drive_id"] for row in result["business"]] == [10001, 10002]
    assert result["ambiguous"] == []


@pytest.mark.parametrize("tag", [0, False, 1, True, [], {}, ["Business"], {"tag": "Business"}])
def test_malformed_drive_tag_fails_without_partial_csv_or_writes(tmp_path, tag):
    rows = round_trip()
    rows[1]["tag"] = tag
    code, result, err, transport = execute(tmp_path, sources(), rows)
    assert code == 1 and result is None
    assert "refresh complete TripIt/Tessie source data" in err
    assert all(call["method"] == "GET" for call in transport.calls)


def test_personal_and_uncertain_drives_wait_for_one_batch(tmp_path):
    rows = round_trip()
    rows[0]["tag"] = "Personal"
    del rows[1]["ending_latitude"]
    within = drive(
        10003, "2025-11-03T09:00:00-06:00", "2025-11-03T09:30:00-06:00", "Hotel", "Conference"
    )
    code, result, _, transport = execute(tmp_path, sources(), rows, second=[within])
    assert code == 0 and result is not None
    assert result["business"] == []
    assert [r["drive_id"] for r in result["ambiguous"]] == [10001, 10002]
    assert "existing tag" in result["ambiguous"][0]["reason"]
    assert "uncertain airport route" in result["ambiguous"][1]["reason"]
    assert len(list(csv.reader(io.StringIO(result["csv"])))) == 1
    assert all(call["method"] == "GET" for call in transport.calls)


def test_explicit_batch_decision_includes_personal_row_without_writing_tag(tmp_path):
    data = sources()
    rows = round_trip()
    rows[0]["tag"] = "Personal"
    data["confirmed"] = [
        {"vin_suffix": RUSTLER[-4:], "drive_id": 10001, "purpose": "Owner confirmed work trip"}
    ]
    code, result, _, transport = execute(tmp_path, data, rows)
    assert code == 0 and result is not None and result["ambiguous"] == []
    assert result["business"][0]["purpose"] == "Owner confirmed work trip"
    assert len(result["business"]) == 2
    assert all(c["method"] == "GET" for c in transport.calls)


def test_competing_airport_drives_across_vehicles_are_ambiguous(tmp_path):
    rows = round_trip()
    competitor = dict(
        rows[0],
        id=20001,
        starting_latitude=10.0184,
        ending_latitude=10.0179,
        odometer_distance=0.07,
    )
    code, result, _, transport = execute(tmp_path, sources(), rows, second=[competitor])
    assert code == 0 and result is not None
    assert [r["drive_id"] for r in result["business"]] == [10002]
    assert sorted(r["drive_id"] for r in result["ambiguous"]) == [10001, 20001]
    assert all("multiple drives" in r["reason"] for r in result["ambiguous"])
    assert all(call["method"] == "GET" for call in transport.calls)


@pytest.mark.parametrize(
    "case",
    [
        "control",
        "alternate label",
        "late departure",
        "parking move",
        "return from parking",
        "second car",
    ],
)
def test_synthetic_airport_transfer_replay(tmp_path, case):
    data, (drop_off, pickup) = sources(), round_trip()
    drives, second = [drop_off, pickup], []
    if case == "alternate label":
        drop_off.update(ending_location="Alternate terminal fixture", ending_latitude=10.015)
    elif case == "late departure":
        drop_off.update(
            started_at=epoch("2025-11-01T10:10:00-05:00"),
            ended_at=epoch("2025-11-01T10:40:00-05:00"),
        )
        data["actual_times"] = [
            dict(data["bookings"][0]["flights"][0], departed_at="2025-11-01T15:50:00+00:00")
        ]
    elif case == "parking move":
        drives.append(
            dict(
                drop_off,
                id=99901,
                started_at=epoch("2025-11-01T08:32:00-05:00"),
                ended_at=epoch("2025-11-01T08:33:00-05:00"),
                starting_location=drop_off["ending_location"],
                starting_latitude=AIRPORT_LAT,
                ending_location="Alternate parking fixture",
                ending_latitude=10.0001,
                odometer_distance=0.01,
            )
        )
    elif case == "return from parking":
        drives.append(
            dict(
                pickup,
                id=99903,
                started_at=epoch("2025-11-05T18:55:00-06:00"),
                ended_at=epoch("2025-11-05T18:56:00-06:00"),
                ending_location="Alternate parking fixture",
                ending_latitude=10.001,
                odometer_distance=0.07,
            )
        )
        pickup.update(starting_location="Alternate parking fixture", starting_latitude=10.001)
    elif case == "second car":
        second.append(
            drive(
                99902,
                "2025-11-03T12:00:00-06:00",
                "2025-11-03T12:20:00-06:00",
                "Fixture local origin",
                "Fixture local destination",
                6,
            )
        )
    code, result, err, transport = execute(tmp_path, data, drives, second=second)
    assert code == 0 and not err and result is not None
    assert [row["drive_id"] for row in result["business"]] == [10001, 10002]
    assert result["ambiguous"] == []
    assert len(list(csv.reader(io.StringIO(result["csv"])))) == 3
    assert {call["method"] for call in transport.calls} == {"GET"}
    assert "latitude" not in json.dumps(result) and "longitude" not in json.dumps(result)


def test_internal_hop_in_overlapping_radii_does_not_compete_with_transfer(tmp_path):
    data, rows = sources(), round_trip()
    data["airport_centers"]["XYZ"] = {"latitude": AIRPORT_LAT, "longitude": AIRPORT_LON + 0.025}
    hop = dict(
        rows[0],
        id=99901,
        starting_location="Terminal fixture",
        starting_latitude=AIRPORT_LAT,
        ending_location="Parking fixture",
        ending_longitude=AIRPORT_LON + 0.012,
    )
    code, result, err, transport = execute(tmp_path, data, rows + [hop])
    assert code == 0 and not err and result is not None
    assert [row["drive_id"] for row in result["business"]] == [10001, 10002]
    assert result["ambiguous"] == []
    assert [row[1:3] for row in list(csv.reader(io.StringIO(result["csv"])))[1:]] == [
        [drive["starting_location"], drive["ending_location"]] for drive in rows
    ]
    assert {call["method"] for call in transport.calls} == {"GET"}


@pytest.mark.parametrize(
    "evidence,business,review",
    [
        ("near radius", [10001, 10002], []),
        ("outside radius", [10002], []),
        ("unknown airport endpoint", [10002], []),
        ("invalid opposite endpoint", [10002], [10001]),
        ("overlapping airport endpoint", [], [10001, 10002]),
        ("overlapping opposite endpoint", [10002], [10001]),
    ],
)
def test_airport_gps_evidence_is_not_inferred_from_labels(tmp_path, evidence, business, review):
    data, rows = sources(), round_trip()
    centers = data["airport_centers"]
    if evidence == "near radius":
        rows[0]["ending_latitude"] += 0.0179
    elif evidence == "outside radius":
        rows[0]["ending_latitude"] += 0.0181
    elif evidence == "unknown airport endpoint":
        del rows[0]["ending_longitude"]
    elif evidence == "invalid opposite endpoint":
        rows[0]["starting_latitude"] = True
    elif evidence == "overlapping airport endpoint":
        centers["SEA"] = dict(centers["BNA"], longitude=20.005)
    else:
        centers["SEA"] = centers["LAX"] = {"latitude": 10.205, "longitude": AIRPORT_LON}
        rows[1]["ending_latitude"] = 10.5
    code, result, err, transport = execute(tmp_path, data, rows)
    assert code == 0 and not err and result is not None
    assert [row["drive_id"] for row in result["business"]] == business
    assert [row["drive_id"] for row in result["ambiguous"]] == review
    assert all(row["reason"] == "uncertain airport route" for row in result["ambiguous"])
    assert {call["method"] for call in transport.calls} == {"GET"}


def test_unresolved_route_competes_and_can_be_confirmed_by_exact_id(tmp_path):
    data, rows = sources(), round_trip()
    competitor = dict(rows[0], id=20001, starting_longitude=None)
    data["confirmed"] = [
        {"vin_suffix": BRADBURY[-4:], "drive_id": 20001, "purpose": "Owner verified drop-off"}
    ]
    code, result, err, transport = execute(tmp_path, data, rows, second=[competitor])
    assert code == 0 and not err and result is not None
    assert [row["drive_id"] for row in result["business"]] == [20001, 10002]
    assert result["business"][0]["purpose"] == "Owner verified drop-off"
    assert [row["drive_id"] for row in result["ambiguous"]] == [10001]
    assert result["ambiguous"][0]["reason"] == "multiple drives for the same work leg"
    assert {call["method"] for call in transport.calls} == {"GET"}


def test_drive_with_route_evidence_for_two_work_bookings_needs_confirmation(tmp_path):
    data, rows = sources(), round_trip()
    data["airport_centers"]["SEA"] = {"latitude": 11, "longitude": 21}
    booking = data["bookings"][0]
    data["bookings"].append(
        {"purpose": "Other verified booking", "flights": booking["flights"][:1]}
    )
    code, result, err, transport = execute(tmp_path, data, rows)
    assert code == 0 and not err and result is not None
    assert [row["drive_id"] for row in result["business"]] == [10002]
    assert [row["drive_id"] for row in result["ambiguous"]] == [10001]
    assert result["ambiguous"][0]["reason"] == "multiple work legs match the drive"
    assert {call["method"] for call in transport.calls} == {"GET"}


@pytest.mark.parametrize("direction", ["departure", "arrival"])
@pytest.mark.parametrize("delta,matches", [(-1, False), (0, True), (21600, True), (21601, False)])
def test_verified_actual_departure_and_arrival_use_only_their_six_hour_windows(
    tmp_path, direction, delta, matches
):
    data, rows = sources(), round_trip()
    departure = direction == "departure"
    leg = 0 if departure else 1
    field = "departed_at" if departure else "arrived_at"
    actual = "2025-11-01T17:00:00+00:00" if departure else "2025-11-06T04:00:00+00:00"
    data["actual_times"] = [dict(data["bookings"][0]["flights"][leg], **{field: actual})]
    boundary = epoch(actual)
    if departure:
        rows[0].update(started_at=boundary - delta - 900, ended_at=boundary - delta)
    else:
        rows[1].update(started_at=boundary + delta, ended_at=boundary + delta + 900)
    code, result, err, transport = execute(tmp_path, data, rows)
    assert code == 0 and not err and result is not None
    expected = [10001, 10002] if matches else [10002 if departure else 10001]
    assert [row["drive_id"] for row in result["business"]] == expected
    assert result["ambiguous"] == []
    assert {call["method"] for call in transport.calls} == {"GET"}


def test_scheduled_fallback_does_not_admit_a_late_departure(tmp_path):
    rows = round_trip()
    rows[0].update(
        started_at=epoch("2025-11-01T10:10:00-05:00"), ended_at=epoch("2025-11-01T10:40:00-05:00")
    )
    code, result, err, transport = execute(tmp_path, sources(), rows)
    assert code == 0 and not err and result is not None
    assert [row["drive_id"] for row in result["business"]] == [10002]
    assert result["ambiguous"] == []
    assert {call["method"] for call in transport.calls} == {"GET"}


@pytest.mark.parametrize("events", ["late first departure", "late connection"])
def test_verified_chronology_does_not_compare_against_unverified_schedule(tmp_path, events):
    data, rows = sources(), round_trip()
    first, last = data["bookings"][0]["flights"]
    if events == "late first departure":
        rows[0].update(
            started_at=epoch("2025-11-01T14:10:00-05:00"),
            ended_at=epoch("2025-11-01T14:40:00-05:00"),
        )
        data["actual_times"] = [dict(first, departed_at="2025-11-01T14:50:00-05:00")]
    else:
        data["actual_times"] = [
            dict(first, arrived_at="2025-11-05T15:00:00-06:00"),
            dict(last, arrived_at="2025-11-05T18:30:00-06:00"),
        ]
    code, result, err, transport = execute(tmp_path, data, rows)
    assert code == 0 and not err and result is not None
    assert [row["drive_id"] for row in result["business"]] == [10001, 10002]
    assert result["ambiguous"] == []
    assert {call["method"] for call in transport.calls} == {"GET"}


def test_actual_arrival_extends_history_but_drive_start_still_selects_month(tmp_path):
    data, rows = sources(), round_trip()
    booked_return = data["bookings"][0]["flights"][1]
    booked_return["date"] = "2025-11-30"
    itinerary = data["tripit"]["AirObject"][0]["Segment"][1]
    itinerary["StartDateTime"]["date"] = itinerary["EndDateTime"]["date"] = booked_return["date"]
    data["actual_times"] = [dict(booked_return, arrived_at="2025-12-01T05:00:00-06:00")]
    rows[1].update(
        started_at=epoch("2025-12-01T10:00:00-06:00"), ended_at=epoch("2025-12-01T10:30:00-06:00")
    )
    code, result, err, transport = execute(tmp_path, data, rows)
    assert code == 0 and not err and result is not None
    assert [row["drive_id"] for row in result["business"]] == [10001]
    assert result["ambiguous"] == []
    assert {call["method"] for call in transport.calls} == {"GET"}
    assert {
        int(call["query"]["to"]) for call in transport.calls if call["path"].endswith("/drives")
    } == {epoch("2025-12-01T11:00:00-06:00")}

    data["month"] = "2025-12"
    code, result, err, transport = execute(tmp_path, data, rows)
    assert code == 0 and not err and result is not None
    assert [(row["drive_id"], row["date"]) for row in result["business"]] == [(10002, "2025-12-01")]
    assert result["ambiguous"] == []
    assert {call["method"] for call in transport.calls} == {"GET"}


@pytest.mark.parametrize(
    "invalid", ["offset", "unknown flight", "duplicate", "reversed", "overlap", "empty"]
)
def test_invalid_actual_time_evidence_fails_before_vehicle_reads(tmp_path, invalid):
    data = sources()
    flight = data["bookings"][0]["flights"][0]
    actual = dict(flight, departed_at="2025-11-01T11:00:00-05:00")
    data["actual_times"] = [actual]
    if invalid == "offset":
        actual["departed_at"] = "2025-11-01T11:00:00"
    elif invalid == "unknown flight":
        actual["number"] = "999"
    elif invalid == "duplicate":
        data["actual_times"].append(dict(actual, departed_at="2025-11-01T12:00:00-05:00"))
    elif invalid == "reversed":
        actual["arrived_at"] = "2025-11-01T10:55:00-05:00"
    elif invalid == "overlap":
        actual["arrived_at"] = "2025-11-05T17:00:00-06:00"
        data["actual_times"].append(
            dict(data["bookings"][0]["flights"][1], departed_at="2025-11-05T16:00:00-06:00")
        )
    else:
        del actual["departed_at"]
    code, result, err, transport = execute(tmp_path, data, round_trip())
    assert code == 1 and result is None and "Check INPUT_JSON" in err
    assert transport.calls == []


def test_invalid_center_fails_before_vehicle_reads(tmp_path):
    data = sources()
    data["airport_centers"]["BNA"]["latitude"] = 91
    code, result, err, transport = execute(tmp_path, data, round_trip())
    assert code == 1 and result is None and "Check INPUT_JSON" in err
    assert transport.calls == []


@pytest.mark.parametrize("wrong_center", [False, True])
def test_missing_required_center_fails_without_csv_or_vehicle_reads(tmp_path, wrong_center):
    data = sources()
    center = data["airport_centers"].pop("BNA")
    if wrong_center:
        data["airport_centers"]["SEA"] = center
    code, result, err, transport = execute(tmp_path, data, round_trip())
    assert code == 1 and result is None and "missing verified airport centers: BNA" in err
    assert transport.calls == []


@pytest.mark.parametrize("month,expected", [("2025-10", 10001), ("2025-11", 10002)])
@pytest.mark.parametrize("leg", ["departure", "return"])
def test_competing_airport_drives_across_months_need_confirmation(tmp_path, month, expected, leg):
    data = sources()
    data["month"] = month
    segments = data["tripit"]["AirObject"][0]["Segment"]
    if leg == "departure":
        segments[0]["StartDateTime"]["time"] = "02:00:00"
        times = [
            ("2025-10-31T22:00:00-05:00", "2025-10-31T22:30:00-05:00"),
            ("2025-11-01T00:00:00-05:00", "2025-11-01T00:30:00-05:00"),
        ]
        origin, destination = "Home", "Nashville International Airport"
    else:
        data["bookings"][0]["flights"][0]["date"] = "2025-10-29"
        for field in ("StartDateTime", "EndDateTime"):
            segments[0][field]["date"] = "2025-10-29"
            segments[1][field]["date"] = "2025-10-31"
        data["bookings"][0]["flights"][1]["date"] = "2025-10-31"
        segments[1]["EndDateTime"]["time"] = "23:00:00"
        segments[1]["EndDateTime"]["utc_offset"] = "-05:00"
        times = [
            ("2025-10-31T23:15:00-05:00", "2025-10-31T23:45:00-05:00"),
            ("2025-11-01T00:30:00-05:00", "2025-11-01T01:00:00-05:00"),
        ]
        origin, destination = "Nashville International Airport", "Home"
    rows = [
        drive(10001 + i, begin, end, origin, destination) for i, (begin, end) in enumerate(times)
    ]
    code, result, err, transport = execute(tmp_path, data, rows[:1], second=rows[1:])
    assert code == 0 and not err and result is not None
    assert result["business"] == []
    assert [r["drive_id"] for r in result["ambiguous"]] == [expected]
    assert "multiple drives" in result["ambiguous"][0]["reason"]
    assert len(list(csv.reader(io.StringIO(result["csv"])))) == 1
    for call in transport.calls:
        if call["path"].endswith("/drives"):
            assert int(call["query"]["from"]) <= rows[0]["started_at"]
            assert int(call["query"]["to"]) > rows[1]["started_at"]


@pytest.mark.parametrize("with_air", [False, True])
def test_tripit_error_fails_without_partial_csv_or_vehicle_reads(tmp_path, with_air):
    data = sources()
    if not with_air:
        data["tripit"] = {}
    data["tripit"]["Error"] = {"code": "500", "description": "Unavailable"}
    code, result, err, transport = execute(tmp_path, data, round_trip())
    assert code == 1 and result is None
    assert "refresh complete TripIt/Tessie source data" in err
    assert transport.calls == []


@pytest.mark.parametrize("field", ["start_airport_code", "end_airport_code"])
@pytest.mark.parametrize("code", [None, "", "bna", "BNAA", 123, "missing"])
def test_invalid_airport_code_fails_before_personal_drive_can_match(tmp_path, field, code):
    data = sources()
    unbooked = segment(
        "2025-11-01", "10:00:00", "BNA", "SEA", "999", "2025-11-01", "14:00:00", "-05:00"
    )
    if code == "missing":
        del unbooked[field]
    else:
        unbooked[field] = code
    data["tripit"]["AirObject"][0]["Segment"].insert(0, unbooked)
    personal = drive(
        20001, "2025-11-01T06:00:00-05:00", "2025-11-01T06:30:00-05:00", "Home", "Friend's House"
    )
    status, result, err, transport = execute(tmp_path, data, [personal])
    assert status == 1 and result is None and "Cannot build mileage report" in err
    assert transport.calls == []


@pytest.mark.parametrize("competitor", [False, True])
def test_large_history_fits_broker_cap_and_preserves_old_competitors(tmp_path, competitor):
    rows = round_trip()
    history = []
    for i in range(4000):
        begin = datetime.fromisoformat("2010-01-01T09:00:00-06:00") + timedelta(days=i)
        history.append(
            drive(
                30000 + i,
                begin.isoformat(),
                (begin + timedelta(minutes=30)).isoformat(),
                "Home",
                "Personal errand",
            )
        )
    if competitor:
        history.append(
            drive(
                40001,
                "2010-01-01T10:00:00-06:00",
                "2025-11-01T08:15:00-05:00",
                "Home",
                "Nashville International Airport",
            )
        )
    assert len(json_response({"results": history + rows}).body) > 1024 * 1024
    code, result, err, transport = execute(tmp_path, sources(), history + rows)
    assert code == 0 and not err and result is not None
    assert [r["drive_id"] for r in result["business"]] == (
        [10002] if competitor else [10001, 10002]
    )
    assert [r["drive_id"] for r in result["ambiguous"]] == ([10001] if competitor else [])
    assert len(list(csv.reader(io.StringIO(result["csv"])))) == (2 if competitor else 3)
    assert all(c["method"] == "GET" for c in transport.calls)


def fleet_paths(transport):
    return [call["path"] for call in transport.calls]


def test_old_unrelated_drives_cost_history_reads_only(tmp_path):
    old = [
        drive(
            30000 + i,
            (datetime.fromisoformat("2015-01-01T09:00:00-06:00") + timedelta(days=i)).isoformat(),
            (datetime.fromisoformat("2015-01-01T09:30:00-06:00") + timedelta(days=i)).isoformat(),
            "Home",
            "Personal errand",
        )
        for i in range(200)
    ]
    code, result, err, transport = execute(tmp_path, sources(), old + round_trip())
    assert code == 0 and not err and result is not None
    assert [r["drive_id"] for r in result["business"]] == [10001, 10002]
    paths = fleet_paths(transport)
    assert not any(path.endswith("/status") for path in paths)
    assert len(paths) == 19, paths


def test_boundary_competitor_regression_makes_no_status_reads(tmp_path):
    data = sources()
    data["month"] = "2025-11"
    rows = [
        drive(
            10001,
            "2025-10-31T23:30:00-05:00",
            "2025-11-01T00:45:00-05:00",
            "Home",
            "Nashville International Airport",
        ),
        drive(
            10002,
            "2025-11-01T06:05:00-05:00",
            "2025-11-01T06:20:00-05:00",
            "Home",
            "Nashville International Airport",
        ),
    ]
    data["tripit"]["AirObject"][0]["Segment"][0]["StartDateTime"]["time"] = "06:30:00"
    code, result, err, transport = execute(tmp_path, data, rows[:1], second=rows[1:])
    assert code == 0 and not err and result is not None
    assert [r["drive_id"] for r in result["ambiguous"]] == [10002]
    # One inventory read plus one history read per vehicle; was five with status probes.
    assert len(fleet_paths(transport)) == 3


def test_month_with_no_trips_or_stays_makes_no_fleet_requests(tmp_path):
    data = sources()
    data.update(bookings=[], airport_centers={}, tripit={})
    code, result, err, transport = execute(tmp_path, data, round_trip())
    assert code == 0 and not err and result is not None
    assert result["business"] == [] and result["ambiguous"] == []
    assert transport.calls == []


def test_empty_month_on_native_path_makes_no_broker_requests(tmp_path):
    from tessie_cli import Runtime
    from tessie_core import TessieClient
    from tessie_native import NativeIPC, NativeTransport

    class RecordingIPC(NativeIPC):
        calls: list = []

        def call(self, payload, timeout):
            self.calls.append(payload)
            raise AssertionError("empty month must not reach the host broker")

    ipc = RecordingIPC()
    ipc.calls = []
    out = io.StringIO()
    rt = Runtime(client=TessieClient(NativeTransport(ipc)), out=out, err=io.StringIO())
    data = sources()
    data.update(bookings=[], airport_centers={}, tripit={})
    path = tmp_path / "input.json"
    path.write_text(json.dumps(data))
    assert mileage.main([str(path)], runtime=rt) == 0
    result = json.loads(out.getvalue())
    assert result["business"] == [] and result["ambiguous"] == []
    assert ipc.calls == []


def test_full_indivisible_history_window_fails_without_partial_csv(tmp_path):
    rows = [dict(round_trip()[0], id=50000 + i) for i in range(100)]
    code, result, err, _ = execute(tmp_path, sources(), rows)
    assert code == 1 and result is None and "Cannot build mileage report" in err


def test_later_history_window_failure_discards_partial_report(tmp_path):
    rows = [dict(round_trip()[0], id=50000 + i) for i in range(100)]
    inventory = inventory_payload()
    inventory["results"] = [row for row in inventory["results"] if row["vin"] == RUSTLER]
    transport = FakeTransport(
        {
            ("GET", "/vehicles"): json_response(inventory),
            ("GET", f"/{RUSTLER}/drives"): [
                json_response({"results": rows}),
                json_response({"results": []}),
                json_response({"error": "unavailable"}, 503),
            ],
        }
    )
    rt, out, err = make_runtime(tmp_path, transport)
    path = tmp_path / "input.json"
    path.write_text(json.dumps(sources()))
    assert mileage.main([str(path), "--include-location"], runtime=rt) == 1
    assert out.getvalue() == "" and "503" in err.getvalue()


@pytest.mark.parametrize("month,expected", [("2025-10", 10001), ("2025-11", 10002)])
@pytest.mark.parametrize(
    "departure,times",
    [
        (
            "00:15:00",
            [
                ("2025-10-31T17:45:00-05:00", "2025-10-31T18:15:00-05:00"),
                ("2025-11-01T00:01:00-05:00", "2025-11-01T00:10:00-05:00"),
            ],
        ),
        (
            "06:30:00",
            [
                ("2025-10-31T23:30:00-05:00", "2025-11-01T00:45:00-05:00"),
                ("2025-11-01T06:05:00-05:00", "2025-11-01T06:20:00-05:00"),
            ],
        ),
        (
            "06:30:00",
            [
                ("2025-10-30T23:30:00-05:00", "2025-11-01T00:45:00-05:00"),
                ("2025-11-01T06:05:00-05:00", "2025-11-01T06:20:00-05:00"),
            ],
        ),
    ],
)
def test_competitors_outside_fixed_month_window_need_confirmation(
    tmp_path, month, expected, departure, times
):
    data = sources()
    data["month"] = month
    data["tripit"]["AirObject"][0]["Segment"][0]["StartDateTime"]["time"] = departure
    rows = [
        drive(10001 + i, begin, end, "Home", "Nashville International Airport")
        for i, (begin, end) in enumerate(times)
    ]
    code, result, err, transport = execute(tmp_path, data, rows[:1], second=rows[1:])
    assert code == 0 and not err and result is not None
    assert result["business"] == []
    assert [r["drive_id"] for r in result["ambiguous"]] == [expected]
    assert "multiple drives" in result["ambiguous"][0]["reason"]
    assert len(list(csv.reader(io.StringIO(result["csv"])))) == 1
    assert all(call["method"] == "GET" for call in transport.calls)


def test_destination_alone_is_never_work(tmp_path):
    data = sources()
    data["bookings"] = []
    code, result, _, transport = execute(tmp_path, data, round_trip())
    assert code == 0 and result is not None and result["business"] == []
    assert all(c["method"] == "GET" for c in transport.calls)


def hotel_stay():
    return {
        "purpose": "Field workshop",
        "city": "Springfield",
        "timezone": "America/Chicago",
        "check_in": "2025-11-10T15:00:00-06:00",
        "check_out": "2025-11-12T11:00:00-06:00",
    }


def test_hotel_only_stay_uses_exact_city_and_local_endpoint_date(tmp_path):
    data = dict(sources(), bookings=[], tripit={}, airport_centers={}, hotel_stays=[hotel_stay()])
    arrive = drive(
        30001,
        "2025-11-09T23:55:00-06:00",
        "2025-11-10T00:25:00-06:00",
        "Home",
        "1 Main St, sPrInGfIeLd , IL 60000, USA",
        tag="Business",
    )
    depart = drive(
        30002,
        "2025-11-12T23:30:00-06:00",
        "2025-11-13T00:15:00-06:00",
        "Hotel fixture",
        "Home",
    )
    depart["starting_city"] = " Springfield "
    rows = [
        arrive,
        depart,
        dict(arrive, id=30003, ending_location="1 Main St, North Springfield, IL"),
        dict(arrive, id=30004, ending_city="Shelbyville"),
        dict(arrive, id=30005, ended_at=epoch("2025-11-09T23:59:00-06:00")),
        dict(depart, id=30006, started_at=epoch("2025-11-11T23:30:00-06:00")),
        dict(depart, id=30007, starting_city="Shelbyville", ending_city="Springfield"),
        dict(arrive, id=30008, starting_city="Springfield"),
        dict(depart, id=30009, ending_city="Springfield"),
    ]
    code, result, err, transport = execute(tmp_path, data, rows)
    assert code == 0 and not err and result is not None
    assert result["business"] == []
    assert [
        (row["drive_id"], row["date"], row["purpose"], row["reason"]) for row in result["ambiguous"]
    ] == [
        (30001, "2025-11-09", "Field workshop", "hotel stay requires owner confirmation"),
        (30002, "2025-11-12", "Field workshop", "hotel stay requires owner confirmation"),
    ]
    assert len(list(csv.reader(io.StringIO(result["csv"])))) == 1
    assert {call["method"] for call in transport.calls} == {"GET"}


@pytest.mark.parametrize("date_only", [False, True])
def test_louisville_hotel_dates_use_verified_zone_in_chicago_report(tmp_path, date_only):
    stay = dict(
        hotel_stay(),
        city="Louisville",
        timezone="America/Kentucky/Louisville",
        check_in="2025-11-01" if date_only else "2025-11-01T15:00:00-04:00",
        check_out="2025-11-03" if date_only else "2025-11-03T11:00:00-05:00",
    )
    data = dict(sources(), bookings=[], tripit={}, airport_centers={}, hotel_stays=[stay])
    arrive = drive(
        30001,
        "2025-11-01T21:45:00-05:00",
        "2025-11-01T23:30:00-04:00",
        "Home",
        "Hotel, Louisville, KY",
    )
    depart = drive(
        30002,
        "2025-11-03T23:30:00-05:00",
        "2025-11-04T01:30:00-06:00",
        "Hotel, Louisville, KY",
        "Home",
    )
    rows = [
        arrive,
        depart,
        dict(arrive, id=30003, ended_at=epoch("2025-11-02T00:15:00-04:00")),
        dict(depart, id=30004, started_at=epoch("2025-11-04T00:15:00-05:00")),
    ]
    code, result, err, transport = execute(tmp_path, data, rows)
    assert code == 0 and not err and result is not None
    assert result["business"] == []
    assert [row["drive_id"] for row in result["ambiguous"]] == [30001, 30002]
    assert {call["method"] for call in transport.calls} == {"GET"}


def test_next_month_hotel_check_in_matches_only_in_drive_start_month(tmp_path):
    stay = dict(
        hotel_stay(),
        city="Louisville",
        timezone="America/Kentucky/Louisville",
        check_in="2025-12-01T15:00:00-05:00",
        check_out="2025-12-02T11:00:00-05:00",
    )
    data = dict(sources(), bookings=[], tripit={}, airport_centers={}, hotel_stays=[stay])
    row = drive(
        30001,
        "2025-11-30T21:30:00-06:00",
        "2025-12-01T00:30:00-05:00",
        "Home",
        "Hotel, Louisville, KY",
        tag="Business",
    )
    code, result, err, transport = execute(tmp_path, data, [row])
    assert code == 0 and not err and result is not None
    assert result["business"] == []
    assert [(item["drive_id"], item["date"]) for item in result["ambiguous"]] == [
        (30001, "2025-11-30")
    ]
    assert {call["method"] for call in transport.calls} == {"GET"}
    assert {
        int(call["query"]["to"]) for call in transport.calls if call["path"].endswith("/drives")
    } == {epoch("2025-12-03T00:00:00-05:00")}

    confirmation = {
        "vin_suffix": RUSTLER[-4:],
        "drive_id": 30001,
        "purpose": "Owner verified visit",
    }
    code, result, err, transport = execute(tmp_path, dict(data, confirmed=[confirmation]), [row])
    assert code == 0 and not err and result is not None
    assert result["ambiguous"] == []
    assert [(item["drive_id"], item["purpose"]) for item in result["business"]] == [
        (30001, confirmation["purpose"])
    ]
    assert list(csv.reader(io.StringIO(result["csv"])))[1][0] == "2025-11-30"
    assert {call["method"] for call in transport.calls} == {"GET"}

    code, result, err, transport = execute(tmp_path, dict(data, month="2025-12"), [row])
    assert code == 0 and not err and result is not None
    assert result["business"] == result["ambiguous"] == []
    assert {call["method"] for call in transport.calls} == {"GET"}


def test_mixed_stay_competitors_across_cars_require_exact_confirmation(tmp_path):
    data, flights = sources(), round_trip()
    data["hotel_stays"] = [hotel_stay()]
    outbound = drive(
        30001,
        "2025-11-10T09:00:00-06:00",
        "2025-11-10T10:00:00-06:00",
        "Home",
        "Hotel fixture, Springfield, IL",
        50,
    )
    rival = dict(outbound, ending_location="Client site, Springfield, IL")
    code, result, err, transport = execute(tmp_path, data, flights + [outbound], second=[rival])
    assert code == 0 and not err and result is not None
    assert [row["drive_id"] for row in result["business"]] == [10001, 10002]
    assert {row["vehicle"]["vin_suffix"] for row in result["ambiguous"]} == {
        RUSTLER[-4:],
        BRADBURY[-4:],
    }
    assert all(
        row["reason"] == "multiple drives for the same work leg" for row in result["ambiguous"]
    )
    assert {call["method"] for call in transport.calls} == {"GET"}

    confirmation = {
        "vin_suffix": RUSTLER[-4:],
        "drive_id": 30001,
        "purpose": "Owner verified visit",
    }
    data["confirmed"] = [confirmation]
    code, result, err, transport = execute(tmp_path, data, flights + [outbound], second=[rival])
    assert code == 0 and not err and result is not None
    assert [(row["drive_id"], row["vehicle"]["vin_suffix"]) for row in result["business"]] == [
        (10001, RUSTLER[-4:]),
        (10002, RUSTLER[-4:]),
        (30001, RUSTLER[-4:]),
    ]
    assert [row["vehicle"]["vin_suffix"] for row in result["ambiguous"]] == [BRADBURY[-4:]]
    assert [row[:5] for row in list(csv.reader(io.StringIO(result["csv"])))[3:]] == [
        ["2025-11-10", "Home", "Hotel fixture, Springfield, IL", "50.00", "Owner verified visit"]
    ]
    assert {call["method"] for call in transport.calls} == {"GET"}

    confirmation["drive_id"] = 30001.0
    code, result, err, transport = execute(tmp_path, data, flights + [outbound], second=[rival])
    assert code == 1 and result is None and "Check INPUT_JSON" in err and not transport.calls


def test_drive_matching_both_airport_and_hotel_cannot_enter_csv_unconfirmed(tmp_path):
    data, rows = sources(), round_trip()
    data["hotel_stays"] = [dict(hotel_stay(), check_in="2025-11-01T15:00:00-05:00")]
    rows[0]["ending_city"] = "Springfield"
    code, result, err, transport = execute(tmp_path, data, rows)
    assert code == 0 and not err and result is not None
    assert [row["drive_id"] for row in result["business"]] == [10002]
    assert [(row["drive_id"], row["reason"]) for row in result["ambiguous"]] == [
        (10001, "multiple work legs match the drive")
    ]
    assert {call["method"] for call in transport.calls} == {"GET"}


def test_hotel_confirmation_cannot_select_between_identical_candidate_keys(tmp_path, monkeypatch):
    data = dict(sources(), bookings=[], tripit={}, airport_centers={}, hotel_stays=[hotel_stay()])
    row = drive(
        30001,
        "2025-11-10T08:00:00-06:00",
        "2025-11-10T10:00:00-06:00",
        "Home",
        "Hotel, Springfield, IL",
    )
    select_vehicle = mileage.select_vehicle
    monkeypatch.setattr(
        mileage,
        "select_vehicle",
        lambda *args: replace(select_vehicle(*args), vin_suffix=RUSTLER[-4:]),
    )
    data["confirmed"] = [
        {"vin_suffix": RUSTLER[-4:], "drive_id": 30001, "purpose": "Owner verified visit"}
    ]
    code, result, err, transport = execute(tmp_path, data, [row], second=[row])
    assert code == 1 and result is None and "Check INPUT_JSON" in err
    assert {call["method"] for call in transport.calls} == {"GET"}


def test_hotel_checkout_uses_local_date_before_fall_back(tmp_path):
    stay = dict(
        hotel_stay(),
        city="Louisville",
        timezone="America/Kentucky/Louisville",
        check_in="2025-11-01T15:00:00-04:00",
        check_out="2025-11-02T11:00:00-05:00",
    )
    data = dict(sources(), bookings=[], tripit={}, airport_centers={}, hotel_stays=[stay])
    row = drive(
        30001,
        "2025-11-02T00:30:00-04:00",
        "2025-11-02T02:00:00-05:00",
        "Hotel, Louisville, KY",
        "Home",
    )
    code, result, err, _ = execute(tmp_path, data, [row])
    assert code == 0 and result is not None and not err
    assert [r["drive_id"] for r in result["ambiguous"]] == [30001]


def test_same_day_hotel_accepts_ordered_local_instants(tmp_path):
    stay = hotel_stay() | {"check_out": "2025-11-10T17:00:00-06:00"}
    data = dict(sources(), bookings=[], tripit={}, airport_centers={}, hotel_stays=[stay])
    code, result, err, _ = execute(tmp_path, data, [])
    assert code == 0 and result is not None and not err


@pytest.mark.parametrize(
    "change",
    [
        "not array",
        "extra field",
        "blank city",
        "bad date",
        "reversed dates",
        "no offset",
        "reversed",
    ],
)
def test_invalid_hotel_stays_fail_before_vehicle_reads(tmp_path, change):
    stay = hotel_stay()
    data = dict(sources(), bookings=[], tripit={}, airport_centers={}, hotel_stays=[stay])
    if change == "not array":
        data["hotel_stays"] = stay
    elif change == "extra field":
        stay["reference"] = "fixture"
    elif change == "blank city":
        stay["city"] = " "
    elif change == "bad date":
        stay["check_in"] = "2025-11-32T15:00:00-06:00"
    elif change == "reversed dates":
        stay.update(check_in="2025-11-13", check_out="2025-11-12")
    elif change == "no offset":
        stay["check_out"] = "2025-11-12T11:00:00"
    else:
        stay["check_out"] = "2025-11-09T11:00:00-06:00"
    code, result, err, transport = execute(tmp_path, data, [])
    assert code == 1 and result is None and "Check INPUT_JSON" in err and not transport.calls


@pytest.mark.parametrize("field", ["number", "date", "from", "airline"])
def test_booking_missing_from_tripit_is_source_gap(tmp_path, field):
    data = sources()
    data["bookings"][0]["flights"][0][field] = "mismatch"
    code, result, err, transport = execute(tmp_path, data, round_trip())
    assert code == 1 and result is None
    assert "missing from TripIt" in err and "mismatch" in err
    assert not any(c["path"].endswith("/drives") for c in transport.calls)


def test_verified_segment_without_airline_code_reports_missing_evidence(tmp_path):
    # TripIt v1 AirObject may carry marketing_airline without marketing_airline_code.
    data = sources()
    unmatched = data["tripit"]["AirObject"][0]["Segment"][1]
    del unmatched["marketing_airline_code"]
    unmatched["marketing_airline"] = "Delta"
    code, result, err, transport = execute(tmp_path, data, round_trip())
    assert code == 1 and result is None and "missing from TripIt" in err
    assert transport.calls == []


def test_trip_crossing_month_boundary_retains_return_and_midnight_pickup(tmp_path):
    data = sources()
    data["bookings"][0]["flights"][0]["date"] = "2025-10-31"
    data["tripit"]["AirObject"][0]["Segment"][0]["StartDateTime"]["date"] = "2025-10-31"
    data["tripit"]["AirObject"][0]["Segment"][1]["EndDateTime"]["time"] = "23:30:00"
    row = drive(
        10002,
        "2025-11-06T00:30:00-06:00",
        "2025-11-06T01:00:00-06:00",
        "Nashville International Airport",
        "Home",
    )
    code, result, _, _ = execute(tmp_path, data, [row])
    assert code == 0 and result is not None
    assert result["business"][0]["date"] == "2025-11-06"


def test_singleton_tripit_and_csv_formula_escaping(tmp_path):
    data = sources()
    data["airport_centers"]["SEA"] = {"latitude": 11, "longitude": 21}
    data["bookings"][0]["purpose"] = '=HYPERLINK("https://example.invalid")'
    air = data["tripit"]["AirObject"][0]
    air["Segment"] = air["Segment"][0]
    data["bookings"][0]["flights"].pop()
    data["tripit"]["AirObject"] = air
    rows = round_trip()[:1]
    rows[0]["starting_location"] = "@formula\nsecond line"
    code, result, _, _ = execute(tmp_path, data, rows)
    assert code == 0 and result is not None
    csv_rows = list(csv.reader(io.StringIO(result["csv"])))
    assert csv_rows[1][1] == "'@formula\nsecond line"
    assert csv_rows[1][4].startswith("'=HYPERLINK")


@pytest.mark.parametrize(
    "change", ["distance", "nan", "duplicate", "unnormalized", "timezone", "confirmation"]
)
def test_bad_data_fails_without_partial_csv(tmp_path, change):
    data, rows = sources(), round_trip()
    if change == "distance":
        rows[1]["distance"] = rows[1].pop("odometer_distance")
    elif change == "nan":
        rows[1]["odometer_distance"] = float("nan")
    elif change == "duplicate":
        rows.append(dict(rows[0], odometer_distance=99))
    elif change == "unnormalized":
        data["bookings"][0]["source"] = "unverified"
    elif change == "timezone":
        data["timezone"] = "missing/timezone"
    else:
        data["confirmed"] = [{"vin_suffix": "unknown", "drive_id": 10001, "purpose": "work"}]
    code, result, err, transport = execute(tmp_path, data, rows)
    assert code == 1 and result is None
    assert "Check INPUT_JSON" in err
    assert all(call["method"] == "GET" for call in transport.calls)


@pytest.mark.parametrize("chat,flag", [(READ_CHAT, True), (None, False)])
def test_owner_location_authority_required_before_vehicle_reads(tmp_path, chat, flag):
    code, result, _, transport = execute(
        tmp_path, sources(), round_trip(), chat=chat, include_location=flag
    )
    assert code == 4 and result is None and transport.calls == []


def test_provider_failure_is_not_an_empty_report(tmp_path):
    transport = FakeTransport({("GET", "/vehicles"): json_response({"error": "unavailable"}, 503)})
    rt, out, err = make_runtime(tmp_path, transport)
    path = tmp_path / "input.json"
    path.write_text(json.dumps(sources()))
    assert mileage.main([str(path), "--include-location"], runtime=rt) == 1
    assert out.getvalue() == "" and "503" in err.getvalue()
    assert len(transport.calls) == 1


@pytest.mark.parametrize("provider_status,accepted", [(200, True), (200, False), (403, False)])
def test_report_ids_feed_existing_tag_flow_and_csv_survives_tag_failure(
    tmp_path, provider_status, accepted
):
    data, rows = sources(), round_trip()
    expected_id = 10002
    rows[0]["tag"] = "Personal"
    code, result, _, transport = execute(tmp_path, data, rows)
    assert code == 0 and result is not None
    original_csv = result["csv"]
    assert [r["drive_id"] for r in result["business"]] == [expected_id]
    assert {call["method"] for call in transport.calls} == {"GET"}
    transport.routes[("POST", f"/{RUSTLER}/drives/set_tag")] = json_response(
        {"result": accepted}, provider_status
    )
    rt, out, _ = make_runtime(tmp_path, transport)
    command = load_script("tessie-ops", "tessie-command")
    args = [
        "set_drive_tag",
        "--vehicle",
        result["business"][0]["vehicle"]["alias"],
        "--drives",
        str(result["business"][0]["drive_id"]),
        "--tag",
        "Business",
    ]
    assert command.main(args + ["--dry-run"], runtime=rt) == 0
    plan = json.loads(out.getvalue())
    out.seek(0)
    out.truncate()
    assert command.main(args + ["--confirm", plan["confirm_with"]], runtime=rt) == (
        0 if accepted else 1
    )
    writes = [c for c in transport.calls if c["method"] == "POST"]
    assert len(writes) == 1
    assert json.loads(writes[0]["body"]) == {"drives": str(expected_id), "tag": "Business"}
    assert result["csv"] == original_csv
    if provider_status == 200:
        assert json.loads(out.getvalue())["status"] == ("accepted" if accepted else "failed")


def test_in_trip_drive_is_exported_only_after_batch_confirmation(tmp_path):
    data = sources()
    row = drive(
        10003, "2025-11-03T09:00:00-06:00", "2025-11-03T09:30:00-06:00", "Hotel", "Conference"
    )
    data["confirmed"] = [
        {"vin_suffix": RUSTLER[-4:], "drive_id": 10003, "purpose": "Work conference local drive"}
    ]
    code, result, _, transport = execute(tmp_path, data, [row])
    assert code == 0 and result is not None
    assert result["ambiguous"] == []
    assert result["business"][0]["drive_id"] == 10003
    assert "Work conference local drive" in result["csv"]
    assert all(c["method"] == "GET" for c in transport.calls)


def test_empty_booking_is_not_a_complete_itinerary(tmp_path):
    data = sources()
    data["bookings"][0]["flights"] = []
    code, result, err, transport = execute(tmp_path, data, round_trip())
    assert code == 1 and result is None
    assert "refresh complete TripIt/Tessie source data" in err
    assert not transport.calls


def test_independent_bookings_stay_separate_in_shared_schedule_group():
    data = sources()
    outbound, back = data["bookings"][0]["flights"]
    data["bookings"] = [
        {"purpose": "Outbound engagement", "flights": [outbound]},
        {"purpose": "Return engagement", "flights": [back]},
    ]
    trips = mileage.work_trips(data)
    assert [trip["purpose"] for trip in trips] == ["Outbound engagement", "Return engagement"]
    assert not any(trip["closed"] for trip in trips)


def test_booking_spanning_schedule_groups_keeps_its_return(tmp_path):
    data = sources()
    air = data["tripit"]["AirObject"][0]
    outbound, back = air["Segment"]
    air["Segment"] = [outbound]
    data["tripit"]["AirObject"].append({**air, "trip_id": "other", "Segment": [back]})
    code, result, err, transport = execute(tmp_path, data, round_trip())
    assert code == 0 and not err and result is not None
    assert [row["drive_id"] for row in result["business"]] == [10001, 10002]
    assert not result["ambiguous"]
    assert all(c["method"] == "GET" for c in transport.calls)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("conflict", [False, True])
def test_duplicate_schedule_flight_requires_matching_times(tmp_path, reverse, conflict):
    data = sources()
    air = data["tripit"]["AirObject"][0]
    back = air["Segment"][1]
    duplicate = {**back, "EndDateTime": dict(back["EndDateTime"])}
    if conflict:
        duplicate["EndDateTime"]["time"] = "09:00:00"
    groups = [air, {**air, "trip_id": "other", "Segment": [duplicate]}]
    data["tripit"]["AirObject"] = list(reversed(groups)) if reverse else groups
    code, result, err, transport = execute(tmp_path, data, round_trip())
    if conflict:
        assert code == 1 and result is None
        assert "conflicting TripIt times" in err
        assert not transport.calls
    else:
        assert code == 0 and result is not None and not err
        assert [row["drive_id"] for row in result["business"]] == [10001, 10002]
