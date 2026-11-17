const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
function page(fetch) {
  const nodes = new Map();
  function element() { return {textContent: '', value: 'all', style: {}, children: [], disabled: false,
    addEventListener(){}, replaceChildren(){this.children=[]}, append(...values){this.children.push(...values)}, click(){}}; }
  const document = {hidden: false, getElementById(id){if(!nodes.has(id)) nodes.set(id,element()); return nodes.get(id)},
    createElement: element, createTextNode: text => ({textContent: text})};
  const context = vm.createContext({document, location:{hostname:'example.chatgpt.site'}, fetch,
    AbortSignal, Intl, Date, setInterval(){}, setTimeout, URL, Blob, console});
  vm.runInContext(fs.readFileSync(path.join(root,'dist/app.js'),'utf8'),context);
  return {context,nodes,refresh:()=>vm.runInContext('refresh({manual:true})',context)};
}
const settle = () => new Promise(resolve=>setImmediate(resolve));
const response = data => ({ok:true,status:200,json:async()=>structuredClone(data)});

test('unchanged refresh visibly confirms check without changing evidence dates',async()=>{
  const record=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/historical-status.json'),'utf8'));
  const p=page(async()=>response(record)); await settle();
  const date=p.nodes.get('updated').textContent;
  await p.refresh();
  assert.match(p.nodes.get('refresh-message').textContent,/No newer published project record/);
  assert.equal(p.nodes.get('updated').textContent,date);
  assert.equal(p.nodes.get('host-status').textContent,'running');
  assert.equal(p.nodes.get('http-result').textContent,'600 / 600');
  assert.equal(p.nodes.get('transition-count').textContent,'Nov 11 historical snapshot · 2 observed · 1 incomplete');
  assert.equal(p.nodes.get('refresh').disabled,false);
});
test('new published revision rerenders the visible project status',async()=>{
  const record=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/historical-status.json'),'utf8'));
  let data=record; const p=page(async()=>response(data)); await settle();
  data=structuredClone(record); data.revision='next'; data.host.state='running';
  await p.refresh();
  assert.match(p.nodes.get('refresh-message').textContent,/newer project record was loaded/);
  assert.equal(p.nodes.get('host-status').textContent,'running');
});
test('LVMS renders in a separate card and labels partial resource evidence',async()=>{
  const record=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/historical-status.json'),'utf8'));
  record.lvms={schema:'lvms-dashboard-v1',run:'lvms-full-20261116-policy1',
    source_pr:'https://github.com/jerpeter1/operator-transition-harness/pull/4',
    observed_at:'2026-11-16T23:51:18.165599Z',stage:'Original IO observation in progress; final case verdict pending',
    next:'Wait for natural completion and finish the remaining LVMS cases.',timing_verdict:'Not graded',
    io_observation:{requested_seconds:10800,observed_seconds:5410,samples:5410,successful_samples:5410,
      failed_samples:0,missed_slots:0,natural_completion:false,full_ro_archive:false},
    ha_health:{expected_nodes:3,ready_nodes:3,expected_voters:3,healthy_voters:3},
    cases:{'01':{status:'In progress'},'02':{status:'Not run'},'03':{status:'Not run'}},
    resource_coverage:{coverage:'Partial',gap_seconds:5409.372585,
      note:'Continuous resource sampling began after a documented startup gap.',user_gap_accepted:false},
    operator_goal_complete:false};
  record.lvms_unavailable=true;
  const p=page(async()=>response(record)); await settle();
  assert.equal(p.nodes.get('lvms-panel').hidden,false);
  assert.match(p.nodes.get('lvms-resource').textContent,/Resource coverage: Partial · gap 5,409\.373 seconds/);
  assert.match(p.nodes.get('lvms-resource').textContent,/User gap acceptance not recorded/);
  assert.match(p.nodes.get('lvms-unavailable').textContent,/retained and marked unavailable, not successful/);
  assert.match(p.nodes.get('lvms-case-detail').textContent,/both added-node probes and unique volume handles/);
  assert.match(p.nodes.get('lvms-ha').textContent,/Dated recorded snapshot .* not current live health/);
  assert.match(p.nodes.get('lvms-cases').textContent,/LVMS-01 In progress · LVMS-02 Not run · LVMS-03 Not run/);
  assert.equal(p.nodes.get('transition-count').textContent,'Nov 11 historical snapshot · 2 observed · 1 incomplete');
  assert.doesNotMatch(p.nodes.get('lvms-stage').textContent,/UUID|\b(?:\d{1,3}\.){3}\d{1,3}\b|sha256:/i);
});
test('latest enrollment renders beside the separately dated historical fixture',async()=>{
  const record=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/historical-status.json'),'utf8'));
  record.enrollment={status:'Three control planes enrolled; cleanly parked',ready_controlplanes:3,etcd_voters:3,
    etcd_observed_at:'2026-11-11T18:53:19.509782+00:00',observed_at:'2026-11-11T18:56:33.797719+00:00',
    controlled_keys:4,controlled_csrs:4,protected_serving_approvals:2,manual_client_approvals:0,stop_start_cycles:2,
    http:{samples:675,successful_samples:675,availability:'Not graded',historical_fixture:{finished_at:'2026-11-05T12:00:00Z'}},
    topology:'SingleReplica · platform None; topology spec fields absent',transition_cases:'0 / 15 · Not run',
    boundary:'HA routing and topology transition remain unqualified.',
    next:'Qualify HA routing and DNS, then review the pinned topology schema.',
    http_historical:'Nov 5'};
  record.new_nodes=[{name:'master-1',state:'Enrolled · parked'},{name:'master-2',state:'Enrolled · parked'}];
  const p=page(async()=>response(record)); await settle();
  assert.equal(p.nodes.get('latest-enrollment').hidden,false);
  assert.equal(p.nodes.get('enrollment-ready').textContent,'3 / 3 Ready');
  assert.equal(p.nodes.get('enrollment-credentials').textContent,'4 keys · 4 CSRs');
  assert.equal(p.nodes.get('enrollment-http').textContent,'675 / 675 recorded');
  assert.match(p.nodes.get('enrollment-http-detail').textContent,/incomplete; availability Not graded/);
  assert.match(p.nodes.get('enrollment-topology').textContent,/0 \/ 15 · Not run/);
  assert.match(p.nodes.get('enrollment-stamp').textContent,/separate Nov 5 historical result/);
  assert.equal(p.nodes.get('new-node-1-state').textContent,'Enrolled · parked');
  assert.equal(p.nodes.get('http-result').textContent,'600 / 600');
});
test('latest qualification keeps behavior observations separate from the failed original case',async()=>{
  const record=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/historical-status.json'),'utf8'));
  record.latest_qualification={
    snapshot_at:'2026-11-11T22:08:46Z',version:'5.1.0-0.nightly-2026-11-04-060553',
    topology:'HighlyAvailable / HighlyAvailable',compute_state_at_snapshot_end:'stopped',
    compute_stop_observed_at:'2026-11-11T22:20:24Z',
    original_case:{verification_elapsed_seconds:3189, http:{samples:2389,failed_samples:32,missed_schedule_slots:11}},
    drift_case:{restoration_elapsed_seconds:9.607726,http:{samples:10,expected_slots:10}},
    ha_case:{redis_ready_replicas:3,redis_distinct_ready_hosts:3,haproxy_ready_replicas:3,
      http:{samples:296,expected_slots:296}},
    broader_http:{samples:4397,successful_samples:4363,failed_samples:34,missed_schedule_slots:20,
      requested_duration_seconds:10800},
    case_counts:{behavior_observations:2,incomplete:1,completed_transition_passes:0,other_matrix_cases_unrun:12},
    next:'Create a separate fresh SNO fixture.',
    report_url:'https://github.com/jerpeter1/operator-transition-harness/blob/codex/operator-baseline-evidence/docs/gitops-qualification-results-20261111.md'};
  record.transitions={completed:0,total:15,detail:'0 passes; 2 observations; 1 incomplete; 12 unrun.'};
  record.host.state='running';
  record.fresh_run={stage:'Fresh platform qualified; pinned GitOps installation started',recorded_at:'2026-11-11T23:27:54.630599+00:00',
    initial_guest_booted_at:'2026-11-11T22:51:02.890170+00:00',initial_guest_running:true,
    added_guests_created:0,installation_complete:true,gitops_baseline_qualified:false,
    continuous_transition_case_complete:false,
    next:'Finish the pinned GitOps installation and qualify the application, start continuous workload observations, then add the control-plane nodes and invoke the pinned topology transition.'};
  record.project.next=record.fresh_run.next;
  record.latest_qualification.next=record.fresh_run.next;
  const p=page(async()=>response(record)); await settle();
  assert.equal(p.nodes.get('latest-gitops').hidden,false);
  assert.match(p.nodes.get('latest-gitops-status').textContent,/stopped at 22:20 UTC/);
  assert.match(p.nodes.get('latest-gitops-snapshot').textContent,/later restarted for fresh-fixture preparation/);
  assert.match(p.nodes.get('host-current-note').textContent,/Current AWS host state: running/);
  assert.equal(p.nodes.get('fresh-run-progress').hidden,false);
  assert.equal(p.nodes.get('fresh-run-stage').textContent,'Fresh platform qualified; pinned GitOps installation started');
  assert.match(p.nodes.get('fresh-run-detail').textContent,/installation complete/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/GitOps baseline not qualified/);
  assert.match(p.nodes.get('fresh-run-status').textContent,/Platform installation complete/);
  assert.match(p.nodes.get('fresh-run-next').textContent,/Finish the pinned GitOps installation/);
  assert.match(p.nodes.get('latest-case01-detail').textContent,/1,800-second limit was missed/);
  assert.match(p.nodes.get('latest-case02').textContent,/9\.608 seconds/);
  assert.match(p.nodes.get('latest-case02-detail').textContent,/10\/10 expected/);
  assert.match(p.nodes.get('latest-case03').textContent,/3 Redis replicas on 3 hosts/);
  assert.match(p.nodes.get('latest-case03-detail').textContent,/296\/296 expected/);
  assert.match(p.nodes.get('latest-broader-http').textContent,/34 failed · 20 missed/);
  assert.match(p.nodes.get('latest-broader-http').textContent,/Not graded/);
  assert.match(p.nodes.get('latest-case-counts').textContent,/0 transition passes · 12 other matrix cases unrun/);
  assert.equal(p.nodes.get('transition-count').textContent,'Nov 11 historical snapshot · 2 observed · 1 incomplete');
  const gitopsCard=p.nodes.get('operator-cards').children.find(card=>card.children[0].textContent==='GitOps');
  assert.match(gitopsCard.children[3].textContent,/0 transition passes · 2 observations/);
  assert.match(p.nodes.get('qualification-note').textContent,/Nov 5 historical fixture/);
  const baseline=structuredClone(record);
  baseline.fresh_run.stage='Fresh GitOps baseline qualified; continuous observation active';
  baseline.fresh_run.gitops_baseline_qualified=true;
  baseline.fresh_run.next='Record the single-node workload baseline, add the two control-plane nodes under continuous observation, then invoke and evaluate the pinned topology transition.';
  baseline.project.next=baseline.fresh_run.next;
  baseline.latest_qualification.next=baseline.fresh_run.next;
  p.context.baselineRecord=baseline;
  vm.runInContext('render(baselineRecord)',p.context);
  assert.equal(p.nodes.get('fresh-run-eyebrow').textContent,'GITOPS BASELINE · CONTINUOUS OBSERVATION');
  assert.equal(p.nodes.get('fresh-run-status').textContent,'Baseline qualified · transition incomplete');
  assert.match(p.nodes.get('fresh-run-detail').textContent,/GitOps baseline qualified/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/full continuous GITOPS-01 incomplete/);
  const firstAdded=structuredClone(baseline);
  firstAdded.fresh_run.stage='First added control-plane guest installed; enrollment awaiting certificate verification';
  firstAdded.fresh_run.added_guests_created=1;
  firstAdded.fresh_run.next='Resolve the certificate-verification decision for the first new control-plane guest, then continue observed node enrollment and the pinned topology transition.';
  firstAdded.project.next=firstAdded.fresh_run.next;
  firstAdded.latest_qualification.next=firstAdded.fresh_run.next;
  p.context.firstAddedRecord=firstAdded;
  vm.runInContext('render(firstAddedRecord)',p.context);
  assert.equal(p.nodes.get('fresh-run-eyebrow').textContent,'FIRST CONTROL-PLANE GUEST · ENROLLMENT REVIEW');
  assert.equal(p.nodes.get('fresh-run-status').textContent,'Enrollment decision pending · no node registration claimed');
  assert.match(p.nodes.get('fresh-run-detail').textContent,/1 added control-plane VM installed/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/node registration not established/);
  assert.match(p.nodes.get('fresh-run-next').textContent,/Resolve the certificate-verification decision/);
  assert.doesNotMatch([p.nodes.get('fresh-run-status').textContent,p.nodes.get('fresh-run-detail').textContent,
    p.nodes.get('fresh-run-next').textContent].join(' '),/CSR|UUID|SPKI|\b(?:\d{1,3}\.){3}\d{1,3}\b/);
  const parked=structuredClone(firstAdded);
  parked.fresh_run.stage='Fresh run parked at certificate-verification gate';
  parked.fresh_run.initial_guest_running=false;
  parked.fresh_run.next='Choose the enrollment verification method, then resume the retained single-node fixture and repeat continuous observations before continuing node enrollment.';
  parked.project.next=parked.fresh_run.next;
  parked.latest_qualification.next=parked.fresh_run.next;
  p.context.parkedRecord=parked;
  vm.runInContext('render(parkedRecord)',p.context);
  assert.equal(p.nodes.get('fresh-run-eyebrow').textContent,'FRESH RUN PARKED · ENROLLMENT VERIFICATION');
  assert.equal(p.nodes.get('fresh-run-status').textContent,'Parked at verification gate · no enrollment exception approved');
  assert.match(p.nodes.get('fresh-run-detail').textContent,/initial guest parked/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/node registration not established/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/no certificate-approval exception recorded/);
  assert.match(p.nodes.get('fresh-run-next').textContent,/Choose the enrollment verification method/);
  const resumed=structuredClone(record);
  resumed.fresh_run={stage:'Resumed SNO qualified; standard enrollment authorized',
    enrollment_authorized:true,enrollment_scope:'Two fresh control-plane nodes',
    initial_guest_running:true,added_guests_created:1,installation_complete:true,
    gitops_baseline_qualified:true,continuous_transition_case_complete:false,
    resumed_sno_qualified_at:'2026-11-12T12:55:41.132412+00:00',resumed_etcd_health_at:'2026-11-12T12:55:42.217984+00:00',
    resumed_etcd_voters:1,continuous_observation_started_at:'2026-11-12T12:55:45.801077+00:00',
    continuous_observation_seconds:7200,first_baseline_samples_required:600,first_baseline_complete:false,
    first_added_guest_running:false,second_added_guest_created:false,new_nodes_registered:0,csr_approvals_issued:0,
    next:'Finish the first 600-sample HTTP baseline while the 7,200-second observation continues; then enroll the first authorized node, verify two-node health, and continue toward the second node and topology transition.'};
  p.context.resumedRecord=resumed;
  vm.runInContext('render(resumedRecord)',p.context);
  assert.equal(p.nodes.get('fresh-run-eyebrow').textContent,'RESUMED SNO · ENROLLMENT AUTHORIZED');
  assert.equal(p.nodes.get('fresh-run-status').textContent,'SNO qualified · 0 new nodes registered');
  assert.match(p.nodes.get('fresh-run-stage').textContent,/standard enrollment authorized/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/1 healthy etcd voter/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/first added guest remains off; second is not created/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/0 new nodes registered · 0 CSR approvals/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/first 600-sample baseline is pending/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/Full continuous GITOPS-01 remains incomplete/);
  assert.doesNotMatch(p.nodes.get('fresh-run-detail').textContent,/SPKI|CSR UUID|\b(?:\d{1,3}\.){3}\d{1,3}\b/);
  const threeNodes=structuredClone(resumed);
  threeNodes.fresh_run={stage:'Three control planes enrolled; topology confirmation pending',
    enrollment_authorized:true,enrollment_scope:'Two fresh control-plane nodes',
    initial_guest_running:true,added_guests_created:2,installation_complete:true,
    gitops_baseline_qualified:true,continuous_transition_case_complete:false,
    registered_ready_controlplanes:3,healthy_etcd_voters:3,native_client_approvals:2,
    native_serving_approvals:2,new_nodes_registered:2,topology_confirmation_pending:true,
    resumed_sno_qualified_at:'2026-11-12T13:35:00+00:00',
    latest_etcd_health_at:'2026-11-12T13:35:02+00:00',
    three_node_health_ready_at:'2026-11-12T13:35:03+00:00',
    serving_master_1_consumed_at:'2026-11-12T13:24:04.568264+00:00',
    serving_master_2_consumed_at:'2026-11-12T13:35:04+00:00',
    continuous_observation_started_at:'2026-11-12T12:55:43.818902+00:00',
    continuous_observation_seconds:7200,first_baseline_complete:true,
    next:'Preflight the pinned topology command and its confirmation effect; then invoke it and grade the original 1,800-second convergence deadline while the continuous workload observation continues.'};
  p.context.threeNodeRecord=threeNodes;
  vm.runInContext('render(threeNodeRecord)',p.context);
  assert.equal(p.nodes.get('fresh-run-eyebrow').textContent,'THREE CONTROL PLANES · TOPOLOGY PENDING');
  assert.equal(p.nodes.get('fresh-run-status').textContent,'3 / 3 Ready · 3 healthy etcd voters · topology confirmation pending');
  assert.match(p.nodes.get('fresh-run-stage').textContent,/topology confirmation pending/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/3 Ready control planes · 3 healthy etcd voters/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/2 client and 2 serving approvals verified/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/first 600-sample baseline accepted/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/original first-provisioning observation was interrupted by shutdown/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/Topology confirmation has not been invoked/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/full continuous GITOPS-01 remains incomplete/);
  assert.match(p.nodes.get('fresh-run-next').textContent,/Preflight the pinned topology command/);
  assert.equal(p.nodes.get('transition-count').textContent,'Nov 11 historical snapshot · 2 observed · 1 incomplete');
  assert.doesNotMatch(p.nodes.get('fresh-run-detail').textContent,/CSR UUID|\b(?:\d{1,3}\.){3}\d{1,3}\b/);
  const topologyInProgress=structuredClone(threeNodes);
  topologyInProgress.fresh_run.stage='Topology transition in progress';
  topologyInProgress.fresh_run.topology_confirmation_pending=false;
  topologyInProgress.fresh_run.topology_transition_in_progress=true;
  topologyInProgress.fresh_run.topology_confirmation_exit_code=0;
  topologyInProgress.fresh_run.topology_confirmed_at='2026-11-12T13:46:42.641212+00:00';
  topologyInProgress.fresh_run.topology_deadline_at='2026-11-12T14:16:42.641212+00:00';
  topologyInProgress.fresh_run.pre_transition_snapshot_at='2026-11-12T13:42:28.731198+00:00';
  topologyInProgress.fresh_run.next='Monitor topology convergence through the original 1,800-second deadline and capture the supported completion conditions; preserve the interrupted earlier provisioning interval as separate history.';
  p.context.topologyInProgressRecord=topologyInProgress;
  vm.runInContext('render(topologyInProgressRecord)',p.context);
  assert.equal(p.nodes.get('fresh-run-eyebrow').textContent,'TOPOLOGY CONFIRMED · CONVERGENCE IN PROGRESS');
  assert.match(p.nodes.get('fresh-run-status').textContent,/Confirmed .* original deadline/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/confirmation returned exit 0/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/original 1,800-second convergence deadline/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/dated snapshot does not establish current post-confirmation health/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/original first-provisioning observation was interrupted by shutdown/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/0 transition passes/);
  assert.match(p.nodes.get('fresh-run-detail').textContent,/Convergence and full continuous GITOPS-01 remain incomplete/);
  assert.match(p.nodes.get('fresh-run-next').textContent,/Monitor topology convergence/);
  assert.equal(p.nodes.get('transition-count').textContent,'Nov 11 historical snapshot · 2 observed · 1 incomplete');
});
test('network failure or malformed response keeps prior facts and restores button',async()=>{
  const record=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/historical-status.json'),'utf8'));
  let failure=false; const p=page(async()=>{if(failure)throw Error('offline');return response(record)}); await settle();
  failure=true; await p.refresh();
  assert.match(p.nodes.get('refresh-message').textContent,/last displayed record is retained/);
  assert.equal(p.nodes.get('host-status').textContent,'running');
  assert.equal(p.nodes.get('refresh').disabled,false);
  const revision=vm.runInContext('current.revision',p.context);
  p.context.fetch=async()=>response({schema_version:1}); await p.refresh();
  assert.equal(vm.runInContext('current.revision',p.context),revision);
});
test('automatic panel marks stale collection and keeps validated evidence counts',async()=>{
  const record=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/historical-status.json'),'utf8'));
  const collectedAt=new Date(Date.now()-10*60*1000).toISOString();
  record.mode='automatic-feed';
  record.automatic={collected_at:collectedAt,interval_seconds:120,invalid_sections:['topology'],observations:{
    topology:{observed_at:'2026-11-12T14:13:05Z',elapsed_seconds:1259},
    drift:{observed_at:'2026-11-12T14:15:52Z',elapsed_seconds:7.632},
    http:{observed_at:collectedAt,last_sample_at:collectedAt,samples:4756,
      successful_samples:4483,failed_samples:273,missed_slots:2,planned_window_complete:false}
  }};
  const p=page(async()=>response(record)); await settle();
  assert.equal(p.nodes.get('automatic-observations').hidden,false);
  assert.match(p.nodes.get('automatic-stamp').textContent,/Updates delayed · last collected/);
  assert.match(p.nodes.get('automatic-http').textContent,/4,483 successful · 273 failed · 2 missed/);
  assert.match(p.nodes.get('automatic-http-detail').textContent,/Planned window incomplete; availability not graded/);
  assert.match(p.nodes.get('automatic-http-detail').textContent,/Sampling receipt is stale/);
  assert.match(p.nodes.get('automatic-errors').textContent,/Invalid evidence retained its previous date: topology/);
  assert.match(p.nodes.get('notice').textContent,/Automatic updates delayed/);
});

test('current attempt and attached storage stay distinct from previous dated observations',async()=>{
  const record=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/historical-status.json'),'utf8'));
  record.mode='automatic-feed';
  record.host={...record.host,root_storage_gib:400,root_storage_encrypted:true,
    additional_storage_gib:200,additional_storage_encrypted:true,
    storage_observed_at:'2026-11-12T16:00:00Z'};
  record.active_attempt={run:'gitops-full-20261112',stage:'Fresh SNO installing',
    observed_at:'2026-11-12T16:00:00Z',deadline_at:'2026-11-12T19:45:00Z',
    added_node_provisioning_not_started:true,
    scope:'Initial SNO only; no full-case qualification claim.'};
  record.automatic={collected_at:new Date().toISOString(),interval_seconds:120,invalid_sections:[],observations:{
    topology:{origin_run:'gitops-resume-20261112',observed_at:'2026-11-12T14:13:05Z',elapsed_seconds:1259},
    drift:{origin_run:'gitops-resume-20261112',observed_at:'2026-11-12T14:15:52Z',elapsed_seconds:7.632},
    http:{origin_run:'gitops-resume-20261112',observed_at:'2026-11-12T14:55:43Z',last_sample_at:'2026-11-12T14:55:43Z',
      successful_samples:6925,failed_samples:273,missed_slots:2,planned_window_complete:false},
    ha:{origin_run:'gitops-resume-20261112',observed_at:'2026-11-12T14:48:31Z',redis_replicas:3,redis_hosts:3,proxy_replicas:3}
  }};
  const p=page(async()=>response(record)); await settle();
  assert.equal(p.nodes.get('current-attempt').hidden,false);
  assert.equal(p.nodes.get('current-attempt-stage').textContent,'Fresh SNO installing');
  assert.match(p.nodes.get('current-attempt-deadline').textContent,/ET/);
  assert.equal(p.nodes.get('current-attempt-addition').textContent,'Yes · not started');
  assert.match(p.nodes.get('current-attempt-scope').textContent,/no full-case qualification claim/);
  assert.match(p.nodes.get('host-storage-summary').textContent,/400 GiB encrypted gp3 root · 200 GiB encrypted qualification data disk/);
  for (const kind of ['topology','drift','http','ha'])
    assert.match(p.nodes.get('automatic-'+kind+'-origin').textContent,/Previous attempt · gitops-resume-20261112/);
  assert.equal(record.transitions.completed,0);
});

test('GitOps card dates old matrix counts and switches only after validated current results',async()=>{
  const record=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/historical-status.json'),'utf8'));
  record.mode='automatic-feed';
  record.active_attempt={run:'gitops-full-20261112-serial3h',stage:'Original observation pending',
    scope:'Current attempt stage only. Overall project baseline remains incomplete.',
    case_stages:{
      project_baseline_complete:false,
      gitops_02_original:{status:'Blocked'},
      gitops_02_freshness_v2:{status:'Observed',protocol:'gitops-02-causal-freshness-v2'},
      gitops_03:{status:'Observed',availability_verdict:'Not graded'},
      gitops_01_terminal:{status:'Pending',availability_verdict:'Not graded'}
    }};
  const p=page(async()=>response(record)); await settle();
  const gitopsCard=()=>p.nodes.get('operator-cards').children.find(card=>card.children[0].textContent==='GitOps');
  assert.match(gitopsCard().children[3].textContent,/Nov 11 historical snapshot: 0 transition passes/);
  assert.match(p.nodes.get('current-attempt-scope').textContent,/Overall project baseline remains incomplete/);
  const incompleteEvidence=structuredClone(record);
  incompleteEvidence.active_attempt.case_stages.gitops_01_terminal.status='Passed';
  incompleteEvidence.active_attempt.case_stages.gitops_03.status='Pending';
  p.context.incompleteEvidence=incompleteEvidence;
  vm.runInContext('render(incompleteEvidence)',p.context);
  assert.match(gitopsCard().children[3].textContent,/Nov 11 historical snapshot: 0 transition passes/);
  const passed=structuredClone(record);
  Object.assign(passed.active_attempt.case_stages.gitops_01_terminal,{status:'Passed',
    observed_at:'2026-11-13T00:34:16.074819+00:00',availability_verdict:'Not graded',
    outage_sla_claimed:false,http_samples:10800,http_issues:[]});
  passed.active_attempt.stage='Current GitOps qualification recorded: GITOPS-01 passed; 02 v2 and 03 observed';
  p.context.passedCurrentRun=passed;
  vm.runInContext('render(passedCurrentRun)',p.context);
  assert.match(p.nodes.get('current-attempt-stage').textContent,/GITOPS-01 passed/);
  assert.equal(p.nodes.get('current-attempt-status').textContent,'GITOPS-01 passed · verified');
  assert.match(gitopsCard().children[1].textContent,/Current · 1 transition pass · 2 observations/);
  assert.match(gitopsCard().children[2].textContent,/GITOPS-01 passed/);
  assert.match(gitopsCard().children[2].textContent,/original GITOPS-02 v1 remains Blocked/);
  assert.match(gitopsCard().children[2].textContent,/Availability is Not graded/);
  assert.match(gitopsCard().children[3].textContent,/Current run: 1 transition pass · 2 separate behavior observations/);
  assert.match(gitopsCard().children[3].textContent,/original GITOPS-02 v1 remains blocked/);
  assert.match(gitopsCard().children[3].textContent,/12 other matrix cases unrun/);
  assert.doesNotMatch(gitopsCard().children[3].textContent,/all 15|goal complete/i);
  assert.match(p.nodes.get('gitops-result').textContent,/1 transition pass · 2 separate behavior observations/);
  assert.match(p.nodes.get('transition-count').textContent,/1 transition pass · 2 separate behavior observations · 12 other matrix cases unrun/);
  assert.match(p.nodes.get('coverage-note').textContent,/Current GitOps: 1 pass/);
  assert.match(p.nodes.get('evidence-current-summary').textContent,/10,641 successful and 159 failed requests with 0 missing slots/);
  const case3188=p.nodes.get('tasks').children.find(row=>row.children[0].children[0].textContent.includes('OCPEDGE-3188'));
  assert.match(case3188.children[2].textContent,/GITOPS-01 full-window result Passed/);
  const case3185=p.nodes.get('tasks').children.find(row=>row.children[0].children[0].textContent.includes('OCPEDGE-3185'));
  assert.match(case3185.children[2].textContent,/Current run qualified GITOPS-01 and parked the host/);
  assert.match(case3185.children[2].textContent,/Other operator fixtures and 12 transition-matrix cases remain open/);
  const case3187=p.nodes.get('tasks').children.find(row=>row.children[0].children[0].textContent.includes('OCPEDGE-3187'));
  assert.match(case3187.children[2].textContent,/Current GitOps execution delivered/);
  assert.match(case3187.children[2].textContent,/Original GITOPS-02 v1 remains Blocked/);
});
