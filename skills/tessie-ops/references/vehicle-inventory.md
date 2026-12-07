# Vehicle Inventory

Read this reference when an operation depends on the host's current vehicle
admission or when explaining why a vehicle is available or refused. Follow
`rules/vehicle-allowlist.md` for selection, confirmation and denial handling.
These predicates describe the host's decision. Do not evaluate them from raw
provider data or use them to override the host.

## Protected selection modes

The host owner chooses `non_archived` or `explicit` in the protected
`DATA_DIR/tessie-authority/policy.json`. Both modes require an authorized chat.
See the [setup reference](setup.md) for owner setup.

- In `non_archived` mode the owner opts in to current and future vehicles with
  `is_active: true` and native `OWNER` or `DRIVER` access. The host derives
  admission from fresh inventory for each new operation. Archived vehicles and
  rows with missing or unrecognized access grant no dynamic access.
- In `explicit` mode a VIN needs a protected entry and current `OWNER` access
  with `is_active: true`. If the protected entry has `shared: true`, the vehicle
  must still be present in current inventory, but that entry does not require
  current `OWNER` access or active status.

## Selectors and receipts

- Dynamic aliases use current native display names. Unnamed vehicles get a
  stable VIN-based alias and duplicate names get deterministic disambiguation.
  Use the alias the host returns. Do not construct an alias or publish vehicle
  identifiers in public examples.
- A completed receipt is historical readback, not evidence of current
  admission. It grants no new effect or replay.
