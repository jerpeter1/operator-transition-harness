'use strict';
let current = null;
let refreshing = false;
const $ = id => document.getElementById(id);
const local = ['127.0.0.1', 'localhost'].includes(location.hostname);
const formatTime = (value, seconds = false) => {
  if (!value) return 'Not recorded';
  const date = new Date(value);
  return Number.isFinite(date.valueOf()) ? new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/New_York', dateStyle: 'medium', timeStyle: seconds ? 'medium' : 'short'
  }).format(date) + ' ET' : 'Not recorded';
};
const text = (id, value) => { $(id).textContent = value; };
function validate(data) {
  if (data?.schema_version !== 2 || !data.revision || !data.project?.observed_at ||
      typeof data.host?.state !== 'string' || !Array.isArray(data.tasks) ||
      !Array.isArray(data.operators) || !Number.isInteger(data.transitions?.total)) {
    throw new Error('The published record is incomplete or uses an older format.');
  }
  return data;
}
function validatedCurrentGitopsProgress(data) {
  const active = data?.active_attempt;
  const stages = active?.case_stages;
  const terminal = stages?.gitops_01_terminal;
  if (active?.run !== 'gitops-full-20261112-serial3h' ||
      stages?.project_baseline_complete !== false ||
      stages?.gitops_02_original?.status !== 'Blocked' ||
      stages?.gitops_02_freshness_v2?.status !== 'Observed' ||
      stages?.gitops_02_freshness_v2?.protocol !== 'gitops-02-causal-freshness-v2' ||
      stages?.gitops_03?.status !== 'Observed' ||
      stages?.gitops_03?.availability_verdict !== 'Not graded' ||
      terminal?.status !== 'Passed' || terminal?.availability_verdict !== 'Not graded' ||
      terminal?.outage_sla_claimed !== false || terminal?.http_samples !== 10800 ||
      !Array.isArray(terminal?.http_issues) || terminal.http_issues.length !== 0 ||
      !terminal.observed_at) return null;
  return {active, stages, terminal};
}
function tasksRender() {
  const filter = $('filter').value;
  const progress = validatedCurrentGitopsProgress(current);
  $('tasks').replaceChildren();
  for (const task of current?.tasks || []) {
    const done = ['Closed', 'Done'].includes(task.status);
    if (filter !== 'all' && filter !== (done ? 'done' : 'open')) continue;
    const row = document.createElement('tr');
    const name = document.createElement('td');
    const link = document.createElement('a');
    link.href = 'https://redhat.atlassian.net/browse/' + task.key;
    link.target = '_blank'; link.rel = 'noopener'; link.textContent = task.key + ' ↗';
    name.append(link, document.createTextNode(task.title));
    const status = document.createElement('td');
    const pill = document.createElement('span');
    pill.className = 'pill ' + (done ? 'done' : task.status === 'In Progress' ? 'blue' : '');
    pill.textContent = task.status; status.append(pill);
    const detail = document.createElement('td');
    detail.textContent = progress && task.key === 'OCPEDGE-3184'
      ? 'Current run: 1 GITOPS-01 transition pass, 2 separate behavior observations, and 12 other matrix cases unrun. Original GITOPS-02 v1 remains Blocked; project baseline is incomplete.'
      : progress && task.key === 'OCPEDGE-3185'
        ? 'Current run qualified GITOPS-01 and parked the host. Other operator fixtures and 12 transition-matrix cases remain open; the project baseline is incomplete.'
        : progress && task.key === 'OCPEDGE-3187'
          ? 'Current GitOps execution delivered: GITOPS-01 passed; GITOPS-02 v2 freshness and GITOPS-03 HA behavior were observed separately. Original GITOPS-02 v1 remains Blocked; broader integration and 12 other cases remain open. Availability is Not graded.'
          : progress && task.key === 'OCPEDGE-3188'
        ? 'Current GITOPS-01 full-window result Passed at ' + formatTime(progress.terminal.observed_at) +
          '. Separate GITOPS-02 v2 and GITOPS-03 behavior observations remain distinct; original GITOPS-02 v1 remains Blocked. 12 other matrix cases remain unrun.'
        : task.detail;
    row.append(name, status, detail); $('tasks').append(row);
  }
}
function operatorsRender() {
  $('operator-cards').replaceChildren();
  for (const operator of current.operators) {
    const card = document.createElement('article');
    const title = document.createElement('h3'); title.textContent = operator.name;
    const pill = document.createElement('span');
    const currentProgress = validatedCurrentGitopsProgress(current);
    const lvms = operator.name === 'LVMS' ? current.lvms : null;
    pill.className = 'pill ' + (operator.name === 'GitOps' && currentProgress ? 'blue' : operator.fixture_passed ? 'done' : 'amber');
    pill.textContent = lvms
      ? 'LVMS · ' + (lvms.operator_goal_complete ? 'operator goal complete' : 'qualification in progress')
      : operator.name === 'GitOps' && currentProgress
      ? 'Current · 1 transition pass · 2 observations'
      : operator.fixture_status;
    const detail = document.createElement('p');
    detail.textContent = lvms
      ? 'Separate LVMS record: cases 01/02/03 are ' + ['01', '02', '03'].map(id => lvms.cases[id].status).join(' / ') +
        '; timing is Not graded. LVMS does not change the historical GitOps transition count.'
      : operator.name === 'GitOps' && currentProgress
      ? 'GITOPS-01 passed. GITOPS-02 v2 freshness and GITOPS-03 HA behavior were observed separately; original GITOPS-02 v1 remains Blocked. Availability is Not graded; the broader project baseline remains incomplete.'
      : operator.detail;
    const count = document.createElement('div'); count.className = 'count';
    count.textContent = lvms
      ? 'LVMS cases observed: ' + ['01', '02', '03'].filter(id => lvms.cases[id].status === 'Observed').length + ' / 3 · project baseline remains incomplete'
      : operator.name === 'GitOps' && currentProgress
      ? 'Current run: 1 transition pass · 2 separate behavior observations · original GITOPS-02 v1 remains blocked · 12 other matrix cases unrun'
      : current.latest_qualification && operator.name === 'GitOps'
        ? 'Nov 11 historical snapshot: 0 transition passes · 2 observations · original case incomplete · 12 other cases unrun'
        : operator.cases_completed + ' / ' + operator.cases_total + ' transition cases';
    card.append(title, pill, detail, count); $('operator-cards').append(card);
  }
}
function renderLvms(data) {
  const panel = $('lvms-panel');
  if (!panel) return;
  const record = data.lvms;
  const unavailable = data.lvms_unavailable === true || data.automatic?.invalid_sections?.includes('lvms');
  panel.hidden = !record && !unavailable;
  if (!record) {
    text('lvms-status', 'Unavailable');
    text('lvms-stage', 'No validated LVMS summary is available.');
    text('lvms-unavailable', 'The LVMS section is unavailable; no success is inferred.');
    return;
  }
  const observedCount = ['01', '02', '03'].filter(id => record.cases[id].status === 'Observed').length;
  text('lvms-status', record.operator_goal_complete ? 'Operator goal complete' : observedCount + ' / 3 cases observed');
  text('lvms-stage', record.stage + ' · observed ' + formatTime(record.observed_at, true));
  text('lvms-cases', ['01', '02', '03'].map(id => 'LVMS-' + id + ' ' + record.cases[id].status).join(' · '));
  text('lvms-case-detail', 'Operator goal: ' + (record.operator_goal_complete ? 'complete' : 'incomplete') +
    ' · LVMS-02 requires both added-node probes and unique volume handles · timing verdict: Not graded.');
  const io = record.io_observation;
  text('lvms-io', io.observed_seconds.toLocaleString() + ' / 10,800 seconds');
  text('lvms-io-detail', io.samples.toLocaleString() + ' samples · ' + io.failed_samples + ' failed · ' +
    io.missed_slots + ' missed · natural completion ' + (io.natural_completion ? 'verified' : 'not verified') +
    ' · full read-only archive ' + (io.full_ro_archive ? 'verified' : 'not verified') + ' · timing Not graded.');
  const ha = record.ha_health;
  text('lvms-ha', 'Dated recorded snapshot · ' + ha.ready_nodes + ' / 3 Ready · ' +
    ha.healthy_voters + ' / 3 healthy voters · not current live health.');
  const resource = record.resource_coverage;
  text('lvms-resource', 'Resource coverage: ' + resource.coverage +
    (resource.coverage === 'Partial' ? ' · gap ' + resource.gap_seconds.toLocaleString() + ' seconds' : '') +
    '. ' + resource.note + (resource.user_gap_accepted ? ' User acceptance recorded.' : ' User gap acceptance not recorded.'));
  text('lvms-next', 'Next: ' + record.next + ' · ' + record.source_pr);
  text('lvms-unavailable', unavailable
    ? 'Current LVMS input was invalid; this dated prior record is retained and marked unavailable, not successful.'
    : 'Dated LVMS summary. Host and AWS observations are reported independently.');
}
function render(data) {
  current = validate(data);
  const currentProgress = validatedCurrentGitopsProgress(data);
  const live = data.mode === 'local-live';
  const automatic = data.mode === 'automatic-feed';
  text('mode', automatic ? 'Automatic evidence feed' : data.mode === 'imported-snapshot' ? 'Imported record' : live ? 'Local AWS feed + recorded results' : 'Published project record');
  $('mode').className = 'pill ' + (live ? 'done' : 'blue');
  text('updated', 'Project evidence: ' + formatTime(data.project.observed_at));
  text('published-stamp', 'Record generated: ' + formatTime(data.generated_at));
  text('host-status', data.host.state);
  text('host-detail', 'r7i.2xlarge · verified ' + formatTime(data.host.observed_at));
  text('host-observation', data.host.checks);
  const storageKnown = Number.isInteger(data.host.root_storage_gib) && Number.isInteger(data.host.additional_storage_gib);
  if (storageKnown) {
    const rootEncryption = data.host.root_storage_encrypted ? 'encrypted' : 'unencrypted';
    const extraEncryption = data.host.additional_storage_encrypted ? 'encrypted' : 'unencrypted';
    const extra = data.host.additional_storage_gib
      ? data.host.additional_storage_gib + ' GiB ' + extraEncryption + ' qualification data disk'
      : 'no additional attached data disk';
    text('host-storage-summary', data.host.root_storage_gib + ' GiB ' + rootEncryption + ' gp3 root · ' + extra +
      (data.host.storage_error ? ' · latest storage check failed; values observed ' + formatTime(data.host.storage_observed_at) : ' · verified ' + formatTime(data.host.storage_observed_at)));
  } else {
    text('host-storage-summary', '400 GiB encrypted gp3 root · attached qualification disk not verified');
  }
  text('host-current-note', data.host.error
    ? 'AWS could not confirm the current host state. The dated workload qualification is shown separately.'
    : 'Current AWS host state: ' + data.host.state + '. This infrastructure observation does not establish cluster health; qualification results retain their own dates.');
  text('sno-state', data.sno.state);
  text('sno-description', data.sno.detail);
  text('kvm', data.kvm);
  text('timer', data.autostop);
  text('cleanup', data.old_stack.state + ' · recorded ' + formatTime(data.old_stack.observed_at));
  text('next', currentProgress
    ? 'Current GitOps qualification is recorded: GITOPS-01 Passed with two separate behavior observations. 12 other transition-matrix cases remain unrun; the project baseline is incomplete.'
    : data.project.next);
  text('deployment-stamp', currentProgress
    ? 'Current GitOps result: GITOPS-01 Passed · ' + formatTime(currentProgress.terminal.observed_at)
    : 'Fixture milestone: ' + data.project.milestone + ' · ' + formatTime(data.project.observed_at));
  text('sno-result', data.qualification.status);
  text('sno-result-detail', data.qualification.detail);
  text('gitops-result', currentProgress
    ? '1 transition pass · 2 separate behavior observations · 12 other cases unrun'
    : data.gitops.status);
  text('gitops-result-detail', currentProgress
    ? 'GITOPS-01 Passed at ' + formatTime(currentProgress.terminal.observed_at, true) +
      '. GITOPS-02 v2 and GITOPS-03 behavior were observed separately; original GITOPS-02 v1 remains Blocked. 12 other matrix cases remain unrun. Availability is Not graded.'
    : data.gitops.detail);
  text('http-result', data.http.successful_samples + ' / ' + data.http.samples);
  text('http-result-detail', data.http.detail);
  text('qualification-note', 'Nov 5 historical fixture observed ' + formatTime(data.http.finished_at) + '. ' + data.project.scope);
  const latest = data.latest_qualification;
  const latestPanel = $('latest-gitops');
  if (latestPanel) latestPanel.hidden = !latest;
  if (latest) {
    text('latest-gitops-status', 'Dated snapshot · stopped at 22:20 UTC');
    text('latest-case01', 'Deadline failed · stable at ' + latest.original_case.verification_elapsed_seconds.toLocaleString() + ' seconds');
    text('latest-case01-detail', 'The 1,800-second limit was missed; stable completion followed assisted corrections. No continuous fresh one-node baseline through node enrollment was established. Separate 2,400-second HTTP window: ' + latest.original_case.http.samples + ' requests, ' + latest.original_case.http.failed_samples + ' failed, ' + latest.original_case.http.missed_schedule_slots + ' missed; coverage incomplete, availability Not graded.');
    text('latest-case02', latest.drift_case.restoration_elapsed_seconds.toFixed(3) + ' seconds to automatic restoration');
    text('latest-case02-detail', latest.drift_case.http.samples + '/' + latest.drift_case.http.expected_slots + ' expected HTTP samples during the full case interval; 0 failed, 0 missed. Availability Not graded.');
    text('latest-case03', latest.ha_case.redis_ready_replicas + ' Redis replicas on ' + latest.ha_case.redis_distinct_ready_hosts + ' hosts · ' + latest.ha_case.haproxy_ready_replicas + ' proxy replicas');
    text('latest-case03-detail', latest.ha_case.http.samples + '/' + latest.ha_case.http.expected_slots + ' expected HTTP samples during the full case interval; service endpoints owned, HA placement observed. Availability Not graded.');
    const broader = latest.broader_http;
    text('latest-broader-http', broader.samples.toLocaleString() + ' samples · ' + broader.successful_samples.toLocaleString() + ' successful · ' + broader.failed_samples + ' failed · ' + broader.missed_schedule_slots + ' missed. The requested ' + broader.requested_duration_seconds.toLocaleString() + '-second observation was interrupted before completion; availability is Not graded.');
    text('latest-case-counts', 'Nov 11 historical snapshot: ' + latest.case_counts.behavior_observations + ' behavior observations · ' + latest.case_counts.incomplete + ' original case incomplete · ' + latest.case_counts.completed_transition_passes + ' transition passes · ' + latest.case_counts.other_matrix_cases_unrun + ' other matrix cases unrun.');
    text('latest-gitops-snapshot', 'Platform snapshot: OpenShift ' + latest.version + ' · three Ready control planes · three healthy etcd voters · ' + latest.topology + '. Snapshot ' + formatTime(latest.snapshot_at) + '; host and guests cleanly stopped at ' + formatTime(latest.compute_stop_observed_at) + '. The host later restarted for fresh-fixture preparation; current host state is shown separately.');
    text('latest-gitops-next', latest.next);
    const reportLink = $('latest-gitops-report');
    if (reportLink) reportLink.href = latest.report_url;
  }
  const freshRun = data.fresh_run;
  const activeAttempt = data.active_attempt;
  const activeAttemptPanel = $('current-attempt');
  if (activeAttemptPanel) activeAttemptPanel.hidden = !activeAttempt;
  if (activeAttempt) {
    text('current-attempt-stage', activeAttempt.stage || 'Unknown · verification needed');
    text('current-attempt-status', currentProgress ? 'GITOPS-01 passed · verified' :
      activeAttempt.stage === 'Fresh SNO installing' ? 'In progress · verified' :
      activeAttempt.stage === 'SNO installed; qualification pending' ? 'Install complete · qualification pending' : 'Verification needed');
    text('current-attempt-observed', 'Actual observation ' + formatTime(activeAttempt.observed_at, true));
    text('current-attempt-deadline', formatTime(activeAttempt.deadline_at, true));
    text('current-attempt-addition', activeAttempt.added_node_provisioning_not_started === true ? 'Yes · not started' :
      activeAttempt.added_node_provisioning_not_started === false ? 'No · already started' : 'Not established');
    text('current-attempt-scope', activeAttempt.scope || 'Initial SNO only; no full-case qualification claim.');
  }
  const freshRunPanel = $('fresh-run-progress');
  if (freshRunPanel) freshRunPanel.hidden = !freshRun;
  if (freshRun) {
    text('fresh-run-eyebrow', freshRun.topology_transition_in_progress
      ? 'TOPOLOGY CONFIRMED · CONVERGENCE IN PROGRESS'
      : freshRun.topology_confirmation_pending
        ? 'THREE CONTROL PLANES · TOPOLOGY PENDING'
      : freshRun.enrollment_authorized
        ? 'RESUMED SNO · ENROLLMENT AUTHORIZED'
      : !freshRun.initial_guest_running
        ? 'FRESH RUN PARKED · ENROLLMENT VERIFICATION'
        : freshRun.added_guests_created === 1
          ? 'FIRST CONTROL-PLANE GUEST · ENROLLMENT REVIEW'
          : freshRun.gitops_baseline_qualified ? 'GITOPS BASELINE · CONTINUOUS OBSERVATION'
            : freshRun.installation_complete ? 'FRESH SNO PLATFORM · GITOPS INSTALLATION'
              : 'FRESH SNO FIXTURE · INSTALLATION IN PROGRESS');
    text('fresh-run-status', freshRun.topology_transition_in_progress
      ? 'Confirmed ' + formatTime(freshRun.topology_confirmed_at, true) + ' · original deadline ' + formatTime(freshRun.topology_deadline_at, true)
      : freshRun.topology_confirmation_pending
        ? '3 / 3 Ready · 3 healthy etcd voters · topology confirmation pending'
      : freshRun.enrollment_authorized
        ? 'SNO qualified · 0 new nodes registered'
      : !freshRun.initial_guest_running
        ? 'Parked at verification gate · no enrollment exception approved'
        : freshRun.added_guests_created === 1
          ? 'Enrollment decision pending · no node registration claimed'
          : freshRun.gitops_baseline_qualified ? 'Baseline qualified · transition incomplete'
            : freshRun.installation_complete
              ? 'Platform installation complete · GitOps baseline not qualified'
              : 'Installation in progress · no API health inferred');
    text('fresh-run-stage', freshRun.stage);
    text('fresh-run-detail', freshRun.topology_transition_in_progress
      ? 'Topology command confirmation returned exit 0 at ' + formatTime(freshRun.topology_confirmed_at, true) + ' · the original 1,800-second convergence deadline is ' + formatTime(freshRun.topology_deadline_at, true) + ' and has not been reset. Pre-transition snapshot at ' + formatTime(freshRun.pre_transition_snapshot_at, true) + ' recorded 3 Ready control planes and 3 healthy etcd voters; that dated snapshot does not establish current post-confirmation health. Two new nodes were enrolled under the scoped authorization with 2 client and 2 serving approvals. The 7,200-second HTTP observation started ' + formatTime(freshRun.continuous_observation_started_at, true) + ' and remains incomplete. The original first-provisioning observation was interrupted by shutdown and remains separate. Historical matrix: 0 transition passes, two separate behavior observations, one incomplete case, and 12 unrun cases. Convergence and full continuous GITOPS-01 remain incomplete.'
      : freshRun.topology_confirmation_pending
        ? 'Fresh platform prerequisite snapshot passed at ' + formatTime(freshRun.resumed_sno_qualified_at, true) + ' · ' + freshRun.registered_ready_controlplanes + ' Ready control planes · ' + freshRun.healthy_etcd_voters + ' healthy etcd voters · two new control-plane nodes enrolled under the scoped authorization · ' + freshRun.native_client_approvals + ' client and ' + freshRun.native_serving_approvals + ' serving approvals verified, with both serving certificates consumed · first 600-sample baseline accepted. The 7,200-second HTTP observation started ' + formatTime(freshRun.continuous_observation_started_at, true) + ' and remains incomplete. The original first-provisioning observation was interrupted by shutdown and remains separate. The historical matrix still has 0 transition passes, two separate behavior observations, one incomplete case, and 12 unrun cases. Topology confirmation has not been invoked; full continuous GITOPS-01 remains incomplete.'
      : freshRun.enrollment_authorized
        ? 'Resumed SNO prerequisites passed at ' + formatTime(freshRun.resumed_sno_qualified_at, true) + ' · 1 healthy etcd voter · enrollment authorized for two fresh control-plane nodes · first added guest remains off; second is not created · 0 new nodes registered · 0 CSR approvals. The 7,200-second HTTP observation started ' + formatTime(freshRun.continuous_observation_started_at, true) + '; first 600-sample baseline is pending. Full continuous GITOPS-01 remains incomplete.'
      : 'Fresh SNO installation ' + (freshRun.installation_complete ? 'complete' : 'in progress') + ' · initial guest ' + (freshRun.initial_guest_running ? 'running' : 'parked') + ' · ' + freshRun.added_guests_created + (freshRun.added_guests_created === 1 ? ' added control-plane VM installed' : ' added control-plane VMs') + ' · GitOps baseline ' + (freshRun.gitops_baseline_qualified ? 'qualified' : 'not qualified') + (freshRun.added_guests_created === 1 ? ' · node registration not established' : '') + (!freshRun.initial_guest_running ? ' · no certificate-approval exception recorded' : '') + ' · full continuous GITOPS-01 incomplete.');
    text('fresh-run-booted', formatTime(freshRun.initial_guest_booted_at, true));
    text('fresh-run-recorded', 'Status recorded ' + formatTime(freshRun.recorded_at, true));
    text('fresh-run-next', freshRun.next);
  }
  const enrollment = data.enrollment;
  const enrollmentPanel = $('latest-enrollment');
  if (enrollmentPanel) enrollmentPanel.hidden = !enrollment;
  if (enrollment) {
    text('enrollment-heading', enrollment.status);
    text('enrollment-status', 'Historical enrollment');
    text('enrollment-ready', enrollment.ready_controlplanes + ' / 3 Ready');
    text('enrollment-etcd', enrollment.etcd_voters + ' healthy etcd voters · observed ' + formatTime(enrollment.etcd_observed_at));
    text('enrollment-credentials', enrollment.controlled_keys + ' keys · ' + enrollment.controlled_csrs + ' CSRs');
    text('enrollment-credential-detail', enrollment.protected_serving_approvals + ' protected serving approvals · ' + enrollment.manual_client_approvals + ' manual client approvals · ' + enrollment.stop_start_cycles + ' stop/start cycles');
    text('enrollment-http', enrollment.http.successful_samples + ' / ' + enrollment.http.samples + ' recorded');
    text('enrollment-http-detail', '0 failures · 0 missed slots. Planned 2,700-second window incomplete; availability ' + enrollment.http.availability + '.');
    text('enrollment-topology', 'Observed topology: ' + enrollment.topology + '. Transition cases: ' + enrollment.transition_cases + '.');
    text('enrollment-boundary', enrollment.boundary);
    text('enrollment-next', 'Next: ' + enrollment.next);
    text('enrollment-stamp', 'Enrollment snapshot completed ' + formatTime(enrollment.observed_at) + '. ' + (enrollment.http.historical_fixture ? 'The 600/600 fixture card above remains the separate Nov 5 historical result.' : ''));
  }
  text('transition-count', currentProgress
    ? '1 transition pass · 2 separate behavior observations · 12 other matrix cases unrun'
    : latest ? 'Nov 11 historical snapshot · ' + latest.case_counts.behavior_observations + ' observed · ' + latest.case_counts.incomplete + ' incomplete'
      : data.transitions.completed + ' / ' + data.transitions.total);
  text('transition-detail', currentProgress
    ? 'Current GitOps run: GITOPS-01 Passed; GITOPS-02 v2 and GITOPS-03 observed separately; original GITOPS-02 v1 remains Blocked. The other 12 transition-matrix cases are unrun. The 10,800-second HTTP observation is complete; availability is Not graded.'
    : data.transitions.detail);
  const preparation = data.preparation;
  const preparationPanel = document.getElementById('transition-preparation');
  if (preparationPanel) preparationPanel.hidden = !preparation;
  if (preparation) {
    text('preparation-eyebrow', preparation.diagnostics ? 'GITOPS-01 / TRUSTED DIAGNOSTICS' : preparation.staging ? 'GITOPS-01 / BOOT STAGING' : 'GITOPS-01 / NEXT MILESTONE');
    text('preparation-heading', preparation.diagnostics ? 'Certificate recovery blocker' : preparation.staging ? 'Boot staging checkpoint' : 'Transition preparation');
    text('preparation-status', preparation.status);
    text('preparation-contract', preparation.contract);
    text('preparation-capacity', preparation.capacity);
    text('preparation-blockers', preparation.blockers.join(' · '));
    text('preparation-boundary', preparation.boundary);
    text('preparation-outcome', preparation.detail || '');
    const preparationLink = $('preparation-link');
    if (preparationLink) {
      preparationLink.href = 'https://github.com/jerpeter1/operator-transition-harness/blob/codex/operator-baseline-evidence/docs/' + (preparation.diagnostics ? 'gitops-01-diagnostics-20261105.md' : preparation.staging ? 'gitops-01-boot-staging-20261105.md' : 'gitops-01-readiness.md');
      preparationLink.textContent = preparation.diagnostics ? 'Read private diagnostic report ↗' : preparation.staging ? 'Read private boot-stage report ↗' : 'Read private preparation and procedure ↗';
    }
    text('preparation-stamp', (preparation.diagnostics ? 'Diagnostic evidence observed ' : preparation.staging ? 'Boot-stage evidence observed ' : 'Host inventory observed ') + formatTime(preparation.observed_at) + '. Dated evidence does not establish current cluster health.');
  }
  for (let index = 0; index < 2; index++) text('new-node-' + (index + 1) + '-state', data.new_nodes?.[index]?.state || 'Planned');
  const done = data.tasks.filter(task => ['Closed', 'Done'].includes(task.status)).length;
  text('delivery-count', done + ' / ' + data.tasks.length);
  $('delivery-progress').style.width = (100 * done / Math.max(1, data.tasks.length)) + '%';
  text('jira-stamp', (data.jira.error ? 'Jira refresh unavailable. Last verified ' : 'Jira statuses verified ') + formatTime(data.jira.observed_at) + '. Issue statuses are separate from completed project milestones.');
  text('coverage-note', currentProgress
    ? 'Current GitOps: 1 pass · 2 observations · 12 other cases unrun'
    : latest ? 'Nov 11 historical: 2 behavior observations · original case incomplete'
      : (data.operators.find(operator => operator.name === 'GitOps')?.fixture_passed ? 'GitOps fixture passed · ' : 'GitOps fixture pending · ') + data.transitions.completed + '/' + data.transitions.total + ' transition cases');
  text('evidence-current-summary', currentProgress
    ? 'Current run: GITOPS-01 Passed; GITOPS-02 v2 and GITOPS-03 were observed separately; original GITOPS-02 v1 remains Blocked. 12 other matrix cases remain unrun. The 10,800-second HTTP window recorded 10,641 successful and 159 failed requests with 0 missing slots; availability is Not graded.'
    : 'Nov 11 historical qualification: two separate behavior observations, one incomplete original case, zero transition passes, and 12 other matrix cases unrun. Broader HTTP availability is not graded.');
  text('payload', data.platform.version); text('payload-digest', data.platform.digest);
  text('provenance-note', data.gitops.compatibility);
  tasksRender(); operatorsRender(); renderLvms(data);
  const age = Date.now() - new Date(data.host.observed_at).valueOf();
  text('notice', data.host.error ? 'AWS could not be checked. The dated last observation is retained.' :
    live && age > 5 * 60 * 1000 ? 'Local AWS observation is stale.' :
    live ? 'AWS only is live. Workload results are dated evidence.' : 'Recorded results, not live cluster health.');
  renderAutomatic(data);
}
function renderAutomatic(data) {
  const panel = $('automatic-observations');
  if (!panel) return;
  panel.hidden = !data.automatic;
  if (!data.automatic) return;
  const {observations: o, collected_at: at, invalid_sections: errors} = data.automatic;
  const activeRun = data.active_attempt?.run;
  for (const kind of ['topology', 'drift', 'http', 'ha']) {
    const observation = o[kind];
    text('automatic-' + kind + '-origin', observation
      ? observation.origin_run === activeRun ? 'Current attempt' : 'Previous attempt · ' + (observation.origin_run || 'gitops-resume-20261112')
      : 'No receipt');
  }
  const stale = Date.now() - new Date(at).valueOf() > 5 * 60 * 1000;
  text('automatic-stamp', (stale ? 'Updates delayed · last collected ' : 'Collected ') + formatTime(at, true) +
    '. Collector runs every two minutes while the project computer is awake; this page checks every minute.');
  text('automatic-topology', o.topology ? 'HA convergence observed in ' + (o.topology.elapsed_seconds / 60).toFixed(2) + ' minutes' : 'No verified completion receipt');
  text('automatic-topology-detail', o.topology ? 'Verified ' + formatTime(o.topology.observed_at, true) +
    ' within the original 30-minute limit. Earlier interrupted provisioning coverage remains unproven; full GITOPS-01 is not established.' : 'No transition verdict inferred.');
  text('automatic-drift', o.drift ? o.drift.elapsed_seconds.toFixed(3) + ' seconds to automatic restoration' : 'No new verified drift receipt');
  text('automatic-drift-detail', o.drift ? 'Observed ' + formatTime(o.drift.observed_at, true) + '. Separate behavior observation; no availability SLA.' : 'Earlier observations remain dated below.');
  text('automatic-http', o.http ? o.http.successful_samples.toLocaleString() + ' successful · ' + o.http.failed_samples + ' failed · ' + o.http.missed_slots + ' missed' : 'No current HTTP summary');
  text('automatic-http-detail', o.http ? 'Last sample ' + formatTime(o.http.last_sample_at, true) + '. Planned window ' +
    (o.http.planned_window_complete ? 'complete' : 'incomplete') + '; availability not graded. ' +
    (Date.now() - new Date(o.http.last_sample_at).valueOf() > 5 * 60 * 1000 ? 'Sampling receipt is stale; no running-probe claim.' : '') : 'Sampling health is not inferred from the host state.');
  text('automatic-ha', o.ha ? 'Three Redis hosts · three ready proxies' : 'No new verified GitOps HA receipt');
  text('automatic-ha-detail', o.ha ? 'Observed ' + formatTime(o.ha.observed_at, true) + '. Separate HA behavior observation.' : 'Pending or not established; earlier HA evidence remains historical.');
  text('automatic-errors', errors.length ? 'Invalid evidence retained its previous date: ' + errors.join(', ') + '.' : 'Only validated summaries are copied. Test verdicts, historical coverage and narrative conclusions remain separately reviewed.');
  if (stale) text('notice', 'Automatic updates delayed. All observation dates are retained.');
  if (o.topology && data.fresh_run) {
    text('fresh-run-status', 'Historical pre-completion checkpoint');
    text('fresh-run-eyebrow', 'EARLIER CHECKPOINT · SUPERSEDED BY RECEIPTS ABOVE');
    text('fresh-run-stage', 'Topology command had been confirmed');
    text('fresh-run-next', 'See the automatic observations above for subsequently verified results.');
  }
}
async function refresh({manual = false} = {}) {
  if (refreshing) return;
  refreshing = true;
  const button = $('refresh'); button.disabled = true; button.textContent = 'Checking…';
  const previous = current?.revision;
  try {
    const url = local ? '/api/status' : 'status.json';
    let response = await fetch(url + '?checked=' + Date.now() + (manual && local ? '&force=1' : ''), {
      cache: 'no-store', signal: AbortSignal.timeout(12000)
    });
    // A plain static local preview has no AWS monitor endpoint.
    if (local && response.status === 404) response = await fetch('status.json?checked=' + Date.now(), {cache: 'no-store', signal: AbortSignal.timeout(12000)});
    if (!response.ok) throw new Error('Status request failed.');
    const data = validate(await response.json());
    render(data);
    const result = previous === data.revision ? 'No newer published project record.' : previous ? 'A newer project record was loaded.' : 'Project record loaded.';
    text('refresh-message', 'Checked ' + formatTime(new Date().toISOString(), true) + '. ' + result +
      (data.mode === 'automatic-feed' ? ' Background observations refresh independently every two minutes while the project computer is awake.' : data.mode === 'local-live' ? ' Local AWS observation refreshed.' : ' Refresh reloads published data; it does not query AWS or the stopped cluster.'));
  } catch {
    text('refresh-message', 'Could not check for updates. ' + (current ? 'The last displayed record is retained; its observation dates have not changed.' : 'No status record is available. Try again.'));
    text('notice', 'Update unavailable · no new health claim.');
  } finally {
    refreshing = false; button.disabled = false; button.textContent = '↻ Refresh status';
  }
}
$('refresh').addEventListener('click', () => refresh({manual: true}));
$('filter').addEventListener('change', tasksRender);
$('hours').addEventListener('input', () => {
  const hours = Number($('hours').value);
  text('hours-label', hours + ' hour' + (hours === 1 ? '' : 's'));
  text('estimate', '$' + (hours * .6444).toFixed(2));
  text('old-cost', '$' + (hours * 4.666).toFixed(2));
  text('saving', '$' + (hours * (4.666 - .6444)).toFixed(2));
});
$('export').addEventListener('click', () => {
  if (!current) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(current, null, 2)], {type: 'application/json'}));
  const link = document.createElement('a'); link.href = url; link.download = 'operator-lab-status.json'; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
$('import').addEventListener('change', async event => {
  try {
    const file = event.target.files[0]; if (!file || file.size > 100000) throw new Error();
    const data = validate(JSON.parse(await file.text())); data.mode = 'imported-snapshot'; render(data);
    text('import-message', 'Imported record displayed for this visit. Refresh restores the published record.');
  } catch { text('import-message', 'Invalid or older status format. Choose a current dashboard status JSON.'); }
});
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 60000);
