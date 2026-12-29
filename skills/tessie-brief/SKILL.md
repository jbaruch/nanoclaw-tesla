---
name: tessie-brief
description: "Read a deterministic vehicle summary for the morning brief or an owner request: proven overnight unplugged observations, today's measured drive shortfall, positional tire warnings and supported current vehicle warnings. Triggers: 'vehicle morning brief', 'car issues today', 'Tesla brief', 'машины утром'. Cached reads only; no vehicle wake or controls."
---

# Vehicle Brief

Process steps in order. Do not skip ahead.

Resolve `TESSIE_BRIEF_ROOT` from the loaded `SKILL.md` of each corresponding `jbaruch/nanoclaw-tesla` skill in the same install channel. Replace each root placeholder with the verified absolute directory and retain the quotes. If a required skill or script is missing, report it and stop. Do not fall back to a copy from another channel.

## Step 1 — Read the source contract

Read the complete [host contract](references/host-contract.md) in this installed
provider before producing or using summary output. Its full text binds. If the
reference is missing or unreadable, stop.

It defines the supported evidence and missing coverage. Source publication is not
native deployment, health proof, enrollment or permission for a vehicle effect.
Proceed immediately to Step 2.

## Step 2 — Collect the summary

```bash
python3 "${TESSIE_BRIEF_ROOT}/scripts/tessie-brief.py"
```

No arguments. The docstring of `skills/tessie-brief/scripts/tessie-brief.py`
owns its input, output and exit contract. Exit 0 returns `wake_agent:false` and schema1 `data`
with deterministic `lines`, observed home day and separate incomplete coverage.
No poll, control, notice, task, vehicle wake or authority write occurs.
After valid successful output, proceed immediately to Step 3.

Exit 1 has fixed stderr and no stdout. Nonzero or invalid output: report the fixed diagnostic and stop. Never call a
vehicle wake, bypass the cache or run charging poll to complete this summary.

## Step 3 — Use only proved lines

Return each proved line once. Separately report partial coverage, unavailable
active firmware status (`firmware_active_status`) and each vehicle’s `unknown_checks`,
even with empty `lines`. Never infer an all-clear or an open alert from history or updates.

Give the owner both parts on direct requests. For morning runs, pass both to
the brief. Its format controls delivery and omits the vehicle section when
`lines` is empty. Send no separate notice. Finish here.
