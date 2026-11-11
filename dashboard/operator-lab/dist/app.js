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
function tasksRender() {
  const filter = $('filter').value;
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
    const detail = document.createElement('td'); detail.textContent = task.detail;
    row.append(name, status, detail); $('tasks').append(row);
  }
}
function operatorsRender() {
  $('operator-cards').replaceChildren();
  for (const operator of current.operators) {
    const card = document.createElement('article');
    const title = document.createElement('h3'); title.textContent = operator.name;
    const pill = document.createElement('span');
    pill.className = 'pill ' + (operator.fixture_passed ? 'done' : 'amber');
    pill.textContent = operator.fixture_status;
    const detail = document.createElement('p'); detail.textContent = operator.detail;
    const count = document.createElement('div'); count.className = 'count';
    count.textContent = operator.cases_completed + ' / ' + operator.cases_total + ' transition cases';
    card.append(title, pill, detail, count); $('operator-cards').append(card);
  }
}
function render(data) {
  current = validate(data);
  const live = data.mode === 'local-live';
  text('mode', data.mode === 'imported-snapshot' ? 'Imported record' : live ? 'Local AWS feed + recorded results' : 'Published project record');
  $('mode').className = 'pill ' + (live ? 'done' : 'blue');
  text('updated', 'Project evidence: ' + formatTime(data.project.observed_at));
  text('published-stamp', 'Record generated: ' + formatTime(data.generated_at));
  text('host-status', data.host.state);
  text('host-detail', 'r7i.2xlarge · verified ' + formatTime(data.host.observed_at));
  text('host-observation', data.host.checks);
  text('host-current-note', data.host.state === 'stopped' ? 'Lab parked to avoid idle compute. The cluster is offline; each health result retains its own observation date.' : 'Infrastructure state and recorded qualification results have separate observation times.');
  text('sno-state', data.sno.state);
  text('sno-description', data.sno.detail);
  text('kvm', data.kvm);
  text('timer', data.autostop);
  text('cleanup', data.old_stack.state + ' · recorded ' + formatTime(data.old_stack.observed_at));
  text('next', data.project.next);
  text('deployment-stamp', 'Fixture milestone: ' + data.project.milestone + ' · ' + formatTime(data.project.observed_at));
  text('sno-result', data.qualification.status);
  text('sno-result-detail', data.qualification.detail);
  text('gitops-result', data.gitops.status);
  text('gitops-result-detail', data.gitops.detail);
  text('http-result', data.http.successful_samples + ' / ' + data.http.samples);
  text('http-result-detail', data.http.detail);
  text('qualification-note', 'Historical fixture observed ' + formatTime(data.http.finished_at) + '. ' + data.project.scope);
  const enrollment = data.enrollment;
  const enrollmentPanel = $('latest-enrollment');
  if (enrollmentPanel) enrollmentPanel.hidden = !enrollment;
  if (enrollment) {
    text('enrollment-heading', enrollment.status);
    text('enrollment-status', 'Passed snapshot · parked');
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
  text('transition-count', data.transitions.completed + ' / ' + data.transitions.total);
  text('transition-detail', data.transitions.detail);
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
  text('coverage-note', (data.operators.find(operator => operator.name === 'GitOps')?.fixture_passed ? 'GitOps fixture passed · ' : 'GitOps fixture pending · ') + data.transitions.completed + '/' + data.transitions.total + ' transition cases');
  text('payload', data.platform.version); text('payload-digest', data.platform.digest);
  text('provenance-note', data.gitops.compatibility);
  tasksRender(); operatorsRender();
  const age = Date.now() - new Date(data.host.observed_at).valueOf();
  text('notice', data.host.error ? 'AWS could not be checked. The dated last observation is retained.' :
    live && age > 5 * 60 * 1000 ? 'Local AWS observation is stale.' :
    live ? 'AWS only is live. Workload results are dated evidence.' : 'Recorded results, not live cluster health.');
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
      (data.mode === 'local-live' ? ' Local AWS observation refreshed.' : ' Refresh reloads published data; it does not query AWS or the stopped cluster.'));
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
