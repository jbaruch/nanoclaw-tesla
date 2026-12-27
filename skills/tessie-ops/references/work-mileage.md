# Work mileage source and report contract

Requirement: [issue #5](https://github.com/jbaruch/nanoclaw-tesla/issues/5).
Work context comes only from a confirmed work booking supplied by the owner's
approved integration. The integration verifies source eligibility before
normalizing the booking. Use the script's documented input shape. If the
integration cannot establish work status, report the gap rather than inferring
it from a destination, a calendar entry, or text in an unverified message.

Gather complete itineraries overlapping the requested month, including their
outbound and return flights outside that month. Supply every current verified
flight in each booking. The approved source establishes completeness and keeps
independent bookings separate. The exporter matches flights for timing without
using schedule groups to merge or split bookings. It cannot distinguish an omitted
flight from a verified one-way itinerary. An old segment in the schedule
cannot move an airport window. Retain
source IDs and links privately so each extracted flight is traceable.
If source access or coverage is incomplete, report the gap;
do not present an empty CSV as proof of no work mileage.

Write `/tmp/tessie-mileage-input.json` with a structured file tool using that
contract. `bookings` is an extraction shape, not a provider API. Supply the approved integration's
normalized `itinerary` array with scheduled departure and arrival offsets.
Keep raw responses private. Stop on provider errors or incomplete coverage.
No source-body text enters shell code.

Supply request-local `airport_centers` keyed by IATA code with verified
`latitude` and `longitude` in decimal degrees. Include all airports relevant
to the transfers being checked. Missing centers for the matched bookings' first
departure and last arrival airports fail the report before vehicle reads. Do not store centers in shared
state or copy GPS into the output. See the top-level docstring of
`skills/tessie-ops/scripts/tessie-mileage.py` for matching rules.

When an actual flight event has been independently verified, supply one
`actual_times` row per flight with the same `date`, `from`, `to`, `airline`,
and `number` as the booking, adding `departed_at`, `arrived_at`, or both as
offset-bearing ISO 8601 timestamps. Keep the scheduled date in the key even
if the actual event crosses midnight. Omit an event if it was not verified.
Invalid or contradictory verified events fail the report.

For verified hotel-only bookings, supply the integration's optional `hotel_stays`
array alongside `bookings`. Each stay contains only `purpose`, `city`, `timezone`,
`check_in` and `check_out`. Supply the verified IANA hotel zone as `timezone`.
Each endpoint is a verified hotel-local date (YYYY-MM-DD), or an ISO 8601
timestamp with an explicit offset when verified. Checkout follows check-in.
Verify each endpoint against the booking and validate any supplied offset
against the hotel zone for that endpoint. If the evidence is missing, conflicting, or cannot resolve the day
boundaries, report a coverage gap. Do not assume the report timezone. Do not
include hotel stays that belong to flight bookings or pass private source data.
Use `bookings: []`, `airport_centers: {}` and `itinerary: []` for a hotel-only report
without flight data. Include verified next-month stays that can match a
drive starting in the requested month, including a December 1 check-in reached
by a November 30 drive. The CSV and review batch still select rows by drive
start in the report timezone, so that drive belongs only to November.
Even a single hotel candidate with a `Business` tag enters `ambiguous`, never the
CSV, until the owner confirms that VIN suffix, drive ID and purpose. A report
with no matched drives does not prove there was no work travel.

Step 11 emits the CSV string, one-line `summary`, `business` drive rows and one
`ambiguous` list for all admitted vehicles. Save the exact CSV string as the
requested attachment using the host's existing file/attachment tools. Keep
addresses and history in the owner chat. No other chat or shared state export.

Use existing Step 9 to preview tag `Business` for the report's `business` IDs,
grouped by the returned vehicle alias and VIN suffix. Show the exact vehicle,
drive IDs and tag, then require explicit owner approval before Step 10.
An export request alone does not authorize tag writes. Resolve duplicate aliases
by the admitted vehicle whose suffix matches; never pick a different vehicle. Native host denial
or unsupported drive-tag actions do not prevent CSV export: state that tags were
not applied and identify the host broker drive-tag support as the residual. Do
not bypass the broker or retry an uncertain write. A report alone proves no tag
acceptance; retain each existing command's accepted/refused result.

Present `ambiguous` as one batch card for the month, with drive IDs, vehicles,
dates, routes, miles, proposed purpose and reason. Ask once for explicit business
or personal decisions on that batch. Reuse the existing task/chat history to
avoid asking again for that period; no new local approval store. Leave unanswered
or personal drives untagged and outside the CSV. After explicit business
confirmation, use Steps 9–10 for only the approved IDs and include those rows
in the report attachment through the same CSV exporter. Timing alone does not
add drives to the batch, but an exact owner-confirmed drive during a verified
closed trip can still be included. Do not infer approval from silence, a
destination, or a model classification.

Monthly invocation uses the host's existing owner-authorized scheduled task
facility; this plugin does not register a cadence or create a scheduler. If that
facility is unavailable, on-request export remains available and the monthly
delivery dependency must be reported.
