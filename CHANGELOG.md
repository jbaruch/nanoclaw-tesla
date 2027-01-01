# Changelog

## 0.5.43 — 2027-01-01

- Schedule the running-late poll and vehicle health alerts only in registered Main.

## 0.5.42 — 2026-12-30

- Refresh both Coding Policy publisher pins to 425b337.

## 0.5.41 — 2026-12-30

- ci(publish): gate publication on ACR skill lint

## 0.5.40 — 2026-12-29

- Remove the repeated matching-version release test. The parameterized CLI test still checks the release receipt.

## 0.5.39 — 2026-12-29

- Refresh both Coding Policy publisher pins to v0.10.144. Update PyYAML to 6.0.5 for tests.

## 0.5.38 — 2026-12-29

- Require the parallel suite to pass on the pushed commit before publishing.

## 0.5.37 — 2026-12-29

- fix(skills): clarify vehicle approval and brief coverage, and correct the watch setup link

## 0.5.35 — 2026-12-28

- ci(release): document Tesla version alignment and skip checklist-only pushes (#58)

## 0.5.34 — 2026-12-28

- test(ci): audit Tesla tests and parallelize pytest (#59)

## 0.5.33 — 2026-12-28

- fix(mileage): reject reversed scheduled legs before vehicle reads (#57)

## 0.5.32 — 2026-12-28

- test(charge): verify reminders for Travel-assigned cars (#56)

## 0.5.31 — 2026-12-28

- chore(deps): update non-major dependencies (#51)

## 0.5.30 — 2026-12-28

- fix(mileage): consume normalized flight schedules (#55)

## 0.5.29 — 2026-12-21

- docs(tessie-ops): scope the status-probe note to tessie-read (#54)

## 0.5.28 — 2026-12-21

- fix(mileage): cut wasted Tessie requests in the monthly export (#53)

## 0.5.27 — 2026-12-07

- Publish Tesla ACR v0.5.26 (#50)

## 0.5.26 — 2026-12-07

- ci: publish Tesla skills through ACR alongside Tessl (#48)

## 0.5.25 — 2026-12-07

- chore(deps): update jbaruch/coding-policy digest to 464ad35 (#49)

## 0.5.24 — 2026-12-06

- docs: retire redundant Tesla skill-root rule (#47)

## 0.5.23 — 2026-12-06

- docs(tessie): keep charge and late contracts in skill references (#46)

## 0.5.22 — 2026-12-06

- Reject missing installed running-late transport (#45)

## 0.5.21 — 2026-12-06

- docs(tessie): keep the vehicle brief contract with its skill (#44)

## 0.5.20 — 2026-12-06

- docs(tessie): load vehicle inventory details on demand (#43)

## 0.5.19 — 2026-12-06

- Keep the literal argv contract with the Tessie adapter (#42)

## 0.5.17 — 2026-12-03

- Declare explicit models for Tesla scheduled skills (#41)

## 0.5.16 — 2026-12-03

- fix(running-late): defer polling while the provider updates (#40)

## 0.5.15 — 2026-12-02

- fix(mileage): accept verified hotel-local dates (#39)

## 0.5.14 — 2026-12-02

- fix(mileage): match verified work transfers (#38)

## 0.5.13 — 2026-11-30

- chore(deps): update non-major dependencies (#37)

## 0.5.12 — 2026-11-30

- docs(tessie): use the skill for literal argument encoding (#36)

## 0.5.11 — 2026-11-24

- fix(running-late): admit the time-sensitive poll session (#35)

## 0.5.10 — 2026-11-23

- feat(tesla): log work-trip drives for expenses (#32)

## 0.5.9 — 2026-11-18

- chore(renovate): drop the major update approval gate (#33)

## 0.5.8 — 2026-11-17

- chore(deps): bump ruff to 0.17.4 in the dev lock (#30)

## 0.5.7 — 2026-11-17

- chore(deps): make Renovate the only dependency scanner (#28)

## 0.5.6 — 2026-11-15

- chore: refresh the Tessl-generated ignore block (#24)

## 0.5.3 — 2026-11-02

### Replace the brief's self-attesting loader with a plain import (#21)

`brief_ipc.py` checked inode, mode and owner, hashed the installed sources, checked rule text and ran the verified bytes through custom import hooks, all guarding files on a read-only mount. It now imports the plugin's charge transport normally and keeps the summary request and its validation and rendering: 554 lines down to about 200, and 669 test lines down to about 260. `call()` no longer takes `expected_source_hashes`.

## 0.5.1 — 2026-10-31

### Bind nested brief execution to the initial source capture (Admin #683)

Add the optional provider-owned expected-capture precondition for the fixed read-only brief call. Match all nine authority/code files before transport compilation and every existing fence; retain default CLI behavior, native identity checks, wire formats and no-effect boundaries.

## 0.5.0 — 2026-10-31

### Add cached vehicle observations to morning briefs (#4)

Add the fixed read-only native aggregate adapter and deterministic per-vehicle lines for stored overnight observations, today’s measured drive shortfall, positional tire warnings and documented current vehicle warnings. Keep generic active firmware coverage explicitly unavailable; no wake, control, notice, cadence or charging-state writes occur.

## 0.4.0 — 2026-10-29

### Align calendar charging with the native home clock (#2)

Describe native-home evening, tomorrow-drive and notice timing, with contract v2, home-bound enrollment/state/notice2, legacy1 charging holds and complete notice discovery before effects/day lookup. Keep policy3/wire1, retained bytes, native owner enrollment, missing-CAS acceptance and the separate live-control test gate. Install compatible readers before a new enrollment epoch and pin the explicit cadence to home. No cadence or policy activates from this documentation. The required marker/serialized-state compatibility change takes a 0.x minor. This doc-only v2 authority predecessor publishes before the compatible Core reader; all matching installations still precede a real writer.

## 0.3.0 — 2026-10-29

### Add native calendar-aware charge planning (#2)

Add the native-only charging consumer and reusable measured-energy estimates. The protected Core owner reads complete drive-engine Calendar metadata, current non-archived vehicles, measured battery capacity/consumption and routed distance. It retains the native daily baseline, raises only for next-day shortfalls, restores after actual cancellation or completed return home, and reserves one evening notice before sending. Observable manual changes and uncertain commands hold; cached data cannot provide provider compare-and-set or ABA protection. No cadence or enrollment activates from this source. Host authority and the compatible Core producer must be installed before owner enrollment and genuine vehicle/channel acceptance; issue2 remains open.

## 0.2.0 — 2026-10-28

### Add event-bound running-late delivery (#7)

Add a native-only three-minute consumer, owner-requested event approval cards and cancellation/status commands. The protected host rereads Calendar and cached navigation, uses a dedicated event-scoped Gmail grant, and reserves a hard shared two-message budget before each owner/recipient attempt. The host retains record2 native event identities; old unbound record1 state holds unchanged. Backup restores inactive gates without approval or slot reset. This source does not claim installed grants, actual route/cadence or outbound acceptance; issue7 remains open for native acceptance.

## 0.1.0 — 2026-10-26

### Add the script-first Tessie foundation (#1)

Ship the Tesla1 deterministic REST client, vehicle selection, protected chat/VIN policy, cached reads, common controls and quiet daily health precheck. Reuse the existing OneCLI gateway and vaulted Tessie API key; no additional credential, native actor or vault migration is required. The requested dynamic non-archived policy derives current active owner/shared vehicles from fresh inventory on each operation; no VIN snapshot or daemon substitutes for it. Production scripts call the native host broker, which derives registered source identity, validates fixed routes/parameters and filters non-owner location before replying. Agent-writable allowlists grant no control or location access.

Controls name the selected vehicle/action, persist a host intent before dispatch and require explicit confirmation. Tessie acceptance remains separate from matching post-dispatch state. Stale or failed confirmation preserves accepted receipts as unconfirmed; timeout/unknown outcomes never trigger automatic replay. Synthetic tests cover selection, permissions, transport errors, native IPC, command timing and acceptance preservation.

Package both skills, six rules, hashed development tools and real test CI. Enroll through the existing central GitHub review Apps, remove the unused per-repository PAT dispatcher, and opt into the canonical publisher's explicit out-of-credits carve-out. Threshold 85 and all non-credit failures remain required; every unreviewed skill is flagged and retried on the next publish. Source publication does not claim installed/native vehicle acceptance. Issue #1 stays open for that owner-authorized step; Tesla2–7 follow the foundation and Tesla8 stays held.

## 0.0.0 — 2026-10-26

### Added

- Establish the provider identity for reviewed Tesla overlay development, with a scoped namespace rule and central App enrollment.
- Add the pinned secret-scanning hook, generated-file exclusions and hook dependency renewal configuration.
