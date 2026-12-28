# Setup

See the [canonical setup reference](../skills/tessie-ops/references/setup.md) shipped with the `tessie-ops` skill.

## Charging for a shared schedule

For a household member's trip on the owner's primary calendar, assign the car
in Travel. For example, if the usual car is CarB and someone takes CarA to a
meeting, assign just that meeting to CarA. Changing the default would also
move unrelated drives.

1. Confirm the trip and car with the owner. Travel publishes the resolved alias
   in shared Calendar metadata visible to participants. Keep private trips off
   the shared schedule unless the driver has agreed to share them.
2. For an owner-approved change, use Travel's EV planning intake
   (`Skill(skill: "drive-engine")`, step 6). Preserve the full preference
   object and set `event_vehicles` for the source identity. For a meeting,
   use the original Calendar event ID. If `event_drivers` already links the
   trip to a driver, check that driver's `person_vehicles` entry for conflicts.
   A person entry alone assigns no trips.
3. After the normal Travel sweep, compare the intended alias with
   `extendedProperties.shared.tessie_vehicle` on each managed leg. Match
   the trip by `dengine_leg` and `dengine_kind` in `extendedProperties.private`.
   An old tag can survive a failed lookup. A missing tag can select the default.
4. Have the host operator check for a protected `event_vehicles` override
   keyed by each **drive block ID**. It takes precedence over Travel's tag
   on a block without `tessie_driver`. Travel publishes the car alone.
   An empty host `person_vehicles` map works for these blocks. An unknown
   or ambiguous selected alias holds planning. Keep protected policy private.

Use the existing evening run and next morning's brief for verification.
For a measured shortfall on an unplugged car, expect one owner reminder
naming that car across repeated polls. The brief should attribute any remaining
shortfall to the same car. A healthy trip can be silent. The `status` counts
alone cannot verify a trip assignment. A manual `poll` can change charge limits
and consume the evening notice slot. Wait for the scheduled run.

## Command and failure semantics

See [Command and failure semantics](../skills/tessie-ops/references/setup.md#command-and-failure-semantics).

## Recovery

See [Recovery](../skills/tessie-ops/references/setup.md#recovery).
