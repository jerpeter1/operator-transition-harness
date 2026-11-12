# Operator lab dashboard

The hosted dashboard is a sanitized, dated project record. It separates current
observed AWS state, completed qualification evidence, Jira issue status, and
transition-case execution. It contains no AWS, RHSM, GitHub or cluster credentials.

## Refresh behavior

**Refresh status** fetches the latest published `dist/status.json` with browser
caching disabled. It visibly reports the check time (Eastern Time, with seconds),
whether a newer record was loaded, or whether the existing record is unchanged.
A failed or malformed response keeps the displayed facts and their original
observation dates, shows an error, and restores the button. The open page also
checks for published updates every minute. These checks do not contact AWS, run
cluster commands, start compute, or regenerate project evidence.

The optional loopback monitor adds a read-only AWS feed:

```sh
python3 monitor.py --port 8765
```

It uses the existing `microshift-dev` CLI profile and caches automatic AWS reads
for 55 seconds. A manual refresh bypasses that cache. Only successful AWS calls
advance the **host** observation time; project results and Jira dates do not get
redated. The old private installer log/checkpoint cannot override qualification.

## Update at a project milestone

1. Update the reviewable harness qualification binding and project checkpoint
   after collecting actual evidence. GITOPS-01 preparation additionally reads the
   sanitized `lab/gitops-01-readiness.json` controller binding, whose matching
   review copy is delivered in the private readiness PR. Only a blocked, unrun
   preparation is supported; runtime case evaluation requires another schema.
   The latest enrollment milestone additionally reads the allowlisted summaries
   `lab/staged-node-enrollment-psi-results.json` and
   `lab/remaining-control-plane-enrollment-results.json`. It validates the
   three-voter, controlled-CSR, incomplete-HTTP, topology, and transition-case
   boundaries before showing the latest dated snapshot. Keep observed results
   separate from live runtime health; a later host-state change does not erase a
   passed historical observation. The allowlisted `lab/gitops-qualification-results.json`
   adds the Nov 11 platform snapshot, two separate behavior observations, the
   incomplete original GITOPS-01 result, and the interrupted broader HTTP counts.
   It rejects pass/goal-complete inflation and inconsistent per-case placement or
   probe totals; only summarized fields reach the status record. When present,
   `lab/gitops-fresh-run.json` adds a separate allowlisted installation-stage,
   boot-time, and next-step card. It does not infer API health or update the
   prior HA qualification.
2. Generate the dashboard record from the project workspace:

   ```sh
   python3 monitor.py --snapshot --project-root '/Volumes/Projects/Layered Operators Topology Testing'
   ```

   This reads allowlists from
   `repos/operator-transition-harness/fixtures/gitops-http/binding.json`, the
   enrollment bindings above, and the latest qualification summary; checks AWS
   without changing it, and reads public Jira issue statuses. It never copies raw
   captures, inventories, kubeconfigs, Secret objects or credentials. Failed AWS
   or Jira reads retain the last observation and mark that section unavailable.
   Inconsistent passing HTTP evidence stops generation before replacing the file.
3. Check the result, especially the stopped/running state, evidence dates, fixture
   versus transition counts, remaining blockers, and Jira states. The Nov 5 SNO +
   exploratory GitOps fixture and enrollment evidence remain dated historical
   provenance. The Nov 11 platform snapshot is qualified; its clean shutdown at
   22:20 UTC is historical, and the host later restarted for fresh-fixture
   preparation. GITOPS-02
   drift restoration and GITOPS-03 HA placement are separate behavior observations;
   neither is a transition pass or an availability SLA. The original GITOPS-01
   1,800-second deadline failed, and assisted stability at 3,189 seconds does not
   establish the missing continuous fresh one-node baseline through enrollment.
   Of the 15-case matrix, zero transition passes are recorded, one original case
   is incomplete, and 12 other matrix cases remain unrun. The broader 10,800-second
   HTTP observation has 4,397 samples, 34 failures and 20 missed slots, was
   interrupted, and is Not graded. Keep these facts visible alongside successful
   case-interval HTTP counts; never infer a full GITOPS-01 pass from a topology
   segment or a separate behavior observation.
4. Run the focused checks, review source through a private GitHub PR linked from
   Jira, and publish through the existing Site's source workflow. Preserve the
   `.openai/hosting.json` Site ID and audience. A local JSON change alone does not
   update the hosted page. Do not upload source ZIPs or private evidence to Jira.

## Automatic updates

`auto_update.py` runs without an AI agent every two minutes through this user's
macOS LaunchAgent (`com.operator-lab.dashboard-updater`). The computer must be
awake, logged in, and able to reach the lab and Site. The hosted page checks the
stored feed every minute while visible. Routine data updates do not republish
source. A five-minute delay is visibly labeled; observation dates never advance
just because the page reloads.

The collector refreshes read-only AWS host state, Jira issue states (at most every
15 minutes after a successful Jira observation), and allowlisted local test
receipts. The optional owned HTTP-probe summarizer updates its local receipt
while the existing probe is running; it never restarts a stopped probe or lab.
Completed topology, drift, and HA observations retain their evidence dates.
Invalid or temporarily missing receipts retain the last valid observation.
The older reviewed checkpoint remains historical; it is not regenerated from
newer private files or redated. Narrative milestones, acceptance criteria,
original coverage gaps, and final project verdicts still require review.

`worker/handler.mjs` serves the existing assets plus `/api/status` and
`/status.json`. Sanitized snapshots persist in the `STATUS_STORE` R2 binding.
Reads keep the existing Site audience. PUT requires both platform Site access
and the separate secret `STATUS_WRITE_TOKEN`. Workspace visitors cannot write.
Secrets stay in hosted runtime settings and an ignored mode-0600 configuration
under `lab/private/dashboard-updater`; they never enter source or the browser.
The publisher refuses redirects and reads back the exact revision after writing.
It rejects older snapshots and preserves the displayed record after errors.

Install or inspect the collector:

```sh
python3 scripts/install-updater.py --project-root '/Volumes/Projects/Layered Operators Topology Testing' --config '/Volumes/Projects/Layered Operators Topology Testing/lab/private/dashboard-updater/credentials.json'
launchctl print gui/$(id -u)/com.operator-lab.dashboard-updater
```

Stop it with `launchctl bootout gui/$(id -u)/com.operator-lab.dashboard-updater`.
The plist is in `~/Library/LaunchAgents`; remove it to prevent future logins from
starting the updater. Status and non-sensitive failure messages are under
`lab/private/dashboard-updater`. Restarting the job does not start lab compute.
A credential expiry is a failed update, never an invitation to change access.

For a new run, explicitly update the ignored config's `run_directory` and ensure
its receipts match the evaluator schemas. The current run is
`lab/private/gitops-resume-20261112`. New case types require a reviewed allowlist.
Build the Worker with `python3 scripts/build-worker.py` before packaging through
the existing Sites workflow. Site publication is required only for code or
reviewed narrative changes, not routine observations.

## Validate / preview

```sh
python3 -m unittest discover -s tests -p 'test_*.py'
node --test tests/refresh.test.cjs
node --check dist/app.js
python3 -m http.server 8766 --bind 127.0.0.1 --directory dist
```

The static preview falls back to the published JSON when `/api/status` is absent.
All relevant status labels, task rows and operator cards render from that one
record. Jira issue states are verified independently of completed milestones;
an issue may remain In Progress alongside dated evidence, and its Jira status does
not signal a transition pass.
The 15-case matrix is a historical plan, not a record that all cases ran or passed.
Planning artifacts retain their historical context. The latest qualification
report is linked from private GitHub; raw results stay private. Cost rates are dated
illustrations, not billing telemetry or measured savings.


Boot-staging milestones additionally read the sanitized `lab/gitops-01-staging.json`
binding. It records guest creation/parked states separately from cluster node
registration, CSR approval commands and topology confirmation. The generator never
counts boot staging as one of the 15 transition cases, never redates the historical
600/600 fixture result, and rejects a staging record that implies CSR approvals
or topology confirmation. Only allowlisted summary fields reach the hosted record;
raw guest identity, keys, serial logs and captures remain private.
