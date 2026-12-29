---
name: tessie-ops
description: "Reads and controls the owner's Tesla vehicles through the Tessie REST API using deterministic scripts: list vehicles, check the allowlist, read battery/charging/climate/locks/tires/firmware/drives and authorized drivers from cache without waking the car, send confirmed controls, and export monthly work-trip mileage CSVs. Triggers: 'work mileage', 'mileage expense report', 'is the car locked', 'where is the car', 'who can drive the car', 'list Tesla drivers', 'tesla battery', 'tire pressure', 'lock the tesla', 'unlock the tesla', 'start climate', 'charge limit', 'send address to the car', 'tag my drives', 'tessie', 'my vehicles'."
---

# Tessie Ops

This skill is an action router — pick the step that matches the user's intent and execute only that step. Do not run other steps; do not parallelize.

Resolve `TESSIE_OPS_ROOT` from the loaded `SKILL.md` of each corresponding `jbaruch/nanoclaw-tesla` skill in the same install channel. Replace each root placeholder with the verified absolute directory and retain the quotes. If a required skill or script is missing, report it and stop. Do not fall back to a copy from another channel.

Dynamic arguments use the co-shipped `scripts/tessie-argv.py` encoded input contract.
Use a structured file-write tool to write each step's JSON `{script, argv}` to
`/tmp/tessie-argv-input.json` in this chat's container. Run the co-shipped encoder
below and use its JSON `base64url` field as `<BASE64URL>`. Only `[A-Za-z0-9_-]`
enters the execution command;
never insert raw aliases, destinations, tags or confirmation text into shell source.
The adapter preserves the selected CLI's output and exit contract.

Every Tessie call is one of the scripts below. Their docstrings own arguments, output shape and exit codes; this skill names which script serves which intent. Production scripts use the version-1 native host broker; missing authority denies without HTTP fallback. Protected host policy grants vehicle/chat access. The existing OneCLI gateway injects the vaulted key; never ask for or print a token (`rules/tessie-credentials.md`).

On exit 4 with stdout JSON `reason: "selector_required"`, ask the user to choose one of the returned `aliases` and finish here. On their choice, start a fresh read or preview with that alias. For every other exit 4, including no addressable vehicle, report the diagnostic and finish here. Never replay a command. Use Step 7 for control results. On other failures, report stderr and stop.

Before listing or selecting vehicles, checking or explaining the allowlist, or
relying on current admission for a read or control, read
`references/vehicle-inventory.md` in full from this skill's installed root.
Follow the Required Read in `rules/vehicle-allowlist.md`.

## Step 1 — List Vehicles

Use when the user asks which vehicles are available. Finish here.

```bash
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-vehicles.py"
```

The host returns admitted vehicles only. An owner may add `--include-denied` for client-side explanations within that projection. Contract: `scripts/tessie-vehicles.py` docstring.

## Step 2 — Check The Allowlist

Use when the user asks about the setup or why a vehicle is refused. Finish here.

```bash
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-allowlist.py" show
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" --encode /tmp/tessie-argv-input.json
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" <BASE64URL>
```

Encoded input: `script: "tessie-allowlist"`, `argv: ["resolve", "--vehicle", alias]`. Every argv value is a string.

Only the host owner edits the protected policy ([setup reference](references/setup.md)). Agent state and role variables grant nothing.

## Step 3 — Read Vehicle State

Use for battery, charging, climate, locks, tires, firmware alerts, idle drain or drive history. Finish here.

```bash
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" --encode /tmp/tessie-argv-input.json
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" <BASE64URL>
```

Encoded input: `script: "tessie-read"`, `argv: [kind, "--vehicle", alias]`. Every argv value is a string.

`<kind>` is `status`, `state`, `battery`, `tire_pressure`, `firmware_alerts`, `consumption_since_charge`, `last_idle_state` or `drives`. The read uses Tessie's cache and never wakes the car; if `vehicle_status` is not `awake`, say the data comes from cache. Omit `--vehicle` to use the default vehicle.

## Step 4 — Read Location

Use only in an owner chat and only when the user asks where the car is. Finish here.

```bash
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" --encode /tmp/tessie-argv-input.json
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" <BASE64URL>
```

Encoded input: `script: "tessie-read"`, `argv: ["location", "--include-location", "--vehicle", alias]`. Every argv value is a string.

Follow `rules/location-privacy.md`: never repeat coordinates or addresses outside an owner chat. A denied location read is final; do not look for the position in other output.

## Step 5 — List Authorized Drivers

Use when an owner asks who can drive the vehicle. Finish here.

```bash
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" --encode /tmp/tessie-argv-input.json
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" <BASE64URL>
```

Encoded input: `script: "tessie-read"`, `argv: ["drivers", "--vehicle", alias]`. Every argv value is a string.

Drivers are owner-only. Apply the vehicle selection and denial rules above.

## Step 6 — Preview A Control

Use for every control request, before Step 7. Show the user the plan.

```bash
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" --encode /tmp/tessie-argv-input.json
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" <BASE64URL>
```

Encoded input: `script: "tessie-command"`, `argv: [action, "--vehicle", alias, "--dry-run"] plus the action parameters`. Every argv value is a string.

`<action>` is `lock`, `unlock`, `start_climate`, `stop_climate`, `set_temperatures` (`--temperature`), `start_charging`, `stop_charging`, `set_charge_limit` (`--percent`), `share` (`--value`) or `flash`. Show the alias, VIN suffix, action and parameters. Destination sharing also requires an owner chat; the script refuses other chats before a plan or effect. Proceed immediately to Step 7 only when the user specified the vehicle, action and parameters or approved that exact preview. Otherwise ask for approval of the preview, including any default vehicle, and wait before Step 7. Stop on refusal.

## Step 7 — Run A Control

```bash
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" --encode /tmp/tessie-argv-input.json
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" <BASE64URL>
```

Encoded input: `script: "tessie-command"`, `argv: [action, "--vehicle", alias, "--confirm", confirm_with] plus the same action parameters`. Every argv value is a string.

Pass the same parameters as Step 6 and the `confirm_with` phrase the plan printed. Report the `status` field:

- `confirmed` — Tessie accepted it and a fresh state read shows the change
- `accepted` — Tessie accepted it; the action has no state field to check (flash, share)
- `unconfirmed` (exit 3) — Tessie accepted it, the state did not confirm it; say it is not verified
- `failed` (exit 1) — Tessie refused it

Never retry on your own. Finish here.

## Step 8 — Confirm Vehicle State

Use when the user asks whether an earlier control took effect. Finish here.

```bash
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" --encode /tmp/tessie-argv-input.json
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" <BASE64URL>
```

Encoded input: `script: "tessie-confirm"`, `argv: [action, "--since", sent_at_epoch, "--vehicle", alias] plus any required temperature/percent`. Every argv value is a string.

Pass the earlier control's `sent_at_epoch` (unix seconds), plus `--temperature` or `--percent` when the action took one. Missing or failed confirmation retains known acceptance; never resend it automatically.

## Step 9 — Preview Drive Tags

Use when the user asks to tag drives for later reporting. Show the plan's
vehicle, drive IDs and tag to the user. Proceed immediately to Step 10 when the
original request already authorizes those drive IDs, tag and vehicle. Otherwise
ask for approval of the exact plan and wait. On approval, resume at Step 10. On refusal, stop.

```bash
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" --encode /tmp/tessie-argv-input.json
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" <BASE64URL>
```

Encoded input: `script: "tessie-command"`, `argv: ["set_drive_tag", "--drives", ids, "--tag", tag, "--vehicle", alias, "--dry-run"]`. Every argv value is a string.

## Step 10 — Apply Drive Tags

Use only when the original request or approval of the Step 9 preview covers
those exact drive IDs, tag and vehicle. Pass the exact `confirm_with` phrase from the plan.

```bash
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" --encode /tmp/tessie-argv-input.json
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-argv.py" <BASE64URL>
```

Encoded input: `script: "tessie-command"`, `argv: ["set_drive_tag", "--drives", ids, "--tag", tag, "--vehicle", alias, "--confirm", confirm_with]`. Every argv value is a string.

Report the accepted/refused result and finish here. Never replay uncertainty.

## Step 11 — Export Work Mileage

Use only in an owner chat, on request or from an owner-authorized monthly task. Elsewhere, direct the requester to the owner chat and stop before gathering data. Read
`references/work-mileage.md` for source gathering, the report input contract and
the single monthly ambiguity batch. This step may use Steps 9–10 for tagging.

```bash
python3 "${TESSIE_OPS_ROOT}/scripts/tessie-mileage.py" /tmp/tessie-mileage-input.json --include-location
```

Keep the returned CSV and summary in the owner chat. Report tag outcomes
separately from exported mileage. Finish here.
