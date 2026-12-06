---
alwaysApply: true
description: Vehicle access follows protected host policy and fresh Tessie inventory
---

# Vehicle Selection

## Required Read

- Read `skills/tessie-ops/references/vehicle-inventory.md` in full before listing or selecting vehicles, checking the allowlist, explaining an admission or refusal, or relying on current admission for a vehicle read or control.
- Stop the affected operation if the reference is missing or unreadable.

## Host Authority

- Use only the host's current admission decision. Do not reconstruct or bypass it.
- Empty chat roles authorize nobody in either mode.
- The host owner maintains protected policy. Agent files and role variables grant nothing.

## Agent Selection

- Pick a vehicle using an alias or VIN returned by the host.
- Ask which vehicle when the script reports `selector_required`.
- Use the current exact alias/action confirmation printed by the plan.
- A renamed or archived vehicle requires a fresh authorized plan before any new effect.
- A denied vehicle exits 4. Report its diagnostic and stop.

## Discovery

- `tessie-vehicles.py` lists only currently admitted vehicles for an authorized chat.
- Historical completed receipts never grant a new effect or permit replay.
