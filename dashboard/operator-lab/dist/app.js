'use strict';
let review=null;let host=null;let jiraMeta=null;
const $=id=>document.getElementById(id);
function isAllowedUrl(u){
  if(typeof u!=='string') return false;
  return /^https:\/\/github\.com\/jerpeter1\/operator-transition-harness(?:\/pull\/[1-9][0-9]*)?$/.test(u) || /^https:\/\/redhat\.atlassian\.net\/browse\/OCPEDGE-[1-9][0-9]*$/.test(u);
}
function formatTime(v){
  if(!v) return 'Not recorded';
  const d=new Date(v);
  return Number.isFinite(d.valueOf())? new Intl.DateTimeFormat('en-US',{timeZone:'America/New_York',dateStyle:'medium',timeStyle:'short'}).format(d)+' ET' : 'Not recorded';
}
function text(id,value){const el=$(id);if(el) el.textContent=value;}
function validateReview(d){
  if(!d || d.schema!=='team-review-v1' || !Number.isInteger(d.revision) || !d.reviewed_at || !d.published_at || typeof d.purpose!=='string' || typeof d.status!=='string' || !Array.isArray(d.milestones) || !Array.isArray(d.coverage)) throw new Error('missing review');
  return d;
}
function canonical(value){
  if(Array.isArray(value)) return '['+value.map(canonical).join(',')+']';
  if(value!==null && typeof value==='object') return '{'+Object.keys(value).sort().map(k=>JSON.stringify(k)+':'+canonical(value[k])).join(',')+'}';
  return JSON.stringify(value);
}
function createLink(href,label){
  const a=document.createElement('a');a.href=href;a.target='_blank';a.rel='noopener';a.textContent=label;return a;
}
function renderReview(d){
  review=d;
  text('purpose',d.purpose);text('overall-status',d.status);text('status-pill','Engineering preview');const sp=$('status-pill');if(sp) sp.className='pill amber';
  const ul=$('milestones');if(ul){ul.replaceChildren();for(const m of d.milestones.slice(0,3)){const li=document.createElement('li');const t=document.createElement('strong');t.textContent=m.date+' — '+m.title+' ';const s=document.createElement('span');s.textContent='('+m.scope+')';li.append(t,s);if(m.url&&isAllowedUrl(m.url)){li.append(document.createTextNode(' '));li.append(createLink(m.url,'evidence'));}ul.append(li);}}
  text('now',d.now);text('next',d.next);
  const blocked=$('blocked');if(blocked){blocked.replaceChildren();for(const b of d.blocked||[]){const li=document.createElement('li');li.textContent=b;blocked.append(li);}}
  text('decision',d.decision);text('fresh-published',formatTime(d.published_at));text('fresh-reviewed',formatTime(d.reviewed_at));
  const runDate=d.runs&&d.runs[0]?d.runs[0].observed_at:(d.demo&&d.demo.last_evidence_date);text('fresh-run',formatTime(runDate));
  text('aside-revision','rev '+d.revision+' · '+d.provenance.source_revision);
  const pr=$('aside-pr');if(pr){if(isAllowedUrl(d.provenance.source_pr)){pr.href=d.provenance.source_pr;pr.textContent='Source PR';}else{pr.textContent='Source PR unavailable';pr.removeAttribute('href');}}
  if(d.demo){text('demo-kind',d.demo.kind);text('demo-command',d.demo.command);text('demo-revision',d.demo.source_revision);text('demo-evidence-date',d.demo.last_evidence_date||'');const dl=$('demo-link');if(dl) dl.href='/demo/index.html';const ds=$('demo-source');if(ds){if(isAllowedUrl(d.demo.source_url)) ds.href=d.demo.source_url; else ds.removeAttribute('href');}const bd=$('btn-demo');if(bd) bd.href='/demo/index.html';const br=$('btn-replay');if(br) br.href='/transition-replay/index.html';}
  const bf=$('btn-feedback');if(bf&&d.feedback&&isAllowedUrl(d.feedback.url)) bf.href=d.feedback.url;
  const tbody=$('coverage-body');if(tbody){tbody.replaceChildren();for(const row of d.coverage){const tr=document.createElement('tr');const cells=[row.operator,row.implementation,row.offline_integration,row.live_observation,row.transition_qualification,row.evidence_completeness,row.next_gap];for(let i=0;i<cells.length;i++){const td=document.createElement('td');td.textContent=cells[i];tr.append(td);}if(row.url&&isAllowedUrl(row.url)){const last=tr.lastChild;last.append(document.createTextNode(' '));last.append(createLink(row.url,'link'));}tbody.append(tr);}}
  text('coverage-note',d.coverage.length+' operators');text('coverage-caption','Evidence completeness describes paired evidence and missing receipts; use the links for source PRs.');
  const runsEl=$('runs');if(runsEl){runsEl.replaceChildren();for(const r of d.runs||[]){const art=document.createElement('article');const h=document.createElement('h3');h.textContent=(r.id||'run')+' · '+(r.result||'');art.append(h);const k=document.createElement('p');k.textContent=(r.kind||'')+' — observed '+formatTime(r.observed_at);art.append(k);if(r.time_precision){const tp=document.createElement('p');tp.textContent='Time precision: '+r.time_precision;art.append(tp);}if(!r.observed_at){const na=document.createElement('p');na.textContent='Observed: Not recorded (historical date missing)';art.append(na);}const sc=document.createElement('p');sc.textContent=r.scope||'';art.append(sc);if(r.interventions){const iv=document.createElement('p');iv.textContent='Interventions: '+r.interventions;art.append(iv);}const ec=document.createElement('p');ec.textContent='Evidence: '+r.evidence_completeness;art.append(ec);const lim=document.createElement('p');lim.textContent='Limitation: '+r.limitations;art.append(lim);if(r.url&&isAllowedUrl(r.url)) art.append(createLink(r.url,'evidence'));runsEl.append(art);}}
  const limUl=$('limitations');if(limUl){limUl.replaceChildren();for(const l of d.limitations||[]){const li=document.createElement('li');li.textContent=l;limUl.append(li);}}
  const qs=$('questions');if(qs){qs.replaceChildren();for(const q of (d.feedback&&d.feedback.questions)||[]){const li=document.createElement('li');li.textContent=q;qs.append(li);}}
  text('feedback-meta',(d.feedback&&d.feedback.audience)||'');
  // received feedback explicit none + fields
  const rec=$('feedback-received');if(rec){rec.replaceChildren();const arr=(d.feedback&&d.feedback.received)||[];if(arr.length===0){const li=document.createElement('li');li.textContent='None received in this launch increment — awaiting review.';rec.append(li);}else{for(const f of arr){const li=document.createElement('li');li.textContent=f;rec.append(li);}}}
  const flds=$('feedback-fields');if(flds){flds.replaceChildren();for(const f of (d.feedback&&d.feedback.fields)||[]){const li=document.createElement('li');li.textContent=f;flds.append(li);}}
  const hist=$('history-list');if(hist){hist.replaceChildren();for(const h of d.history||[]){const li=document.createElement('li');li.textContent=h.title+' — '+h.detail+' ';if(h.url&&isAllowedUrl(h.url)) li.append(createLink(h.url,'link'));hist.append(li);}}
  text('provenance','Source '+d.provenance.source_revision+' · plan '+d.provenance.plan);
  // clear banner on success
  const banner=$('banner');if(banner){banner.hidden=true;banner.textContent='';}
}
function renderHost(h){host=h;text('fresh-host',h&&h.observed_at?formatTime(h.observed_at)+' · '+h.state:'Not recorded');text('fresh-jira',jiraMeta&&jiraMeta.observed_at?formatTime(jiraMeta.observed_at):'Not recorded');}
async function load(){
  try{
    let reviewData=null;let statusData=null;
    try{const res=await fetch('/api/status',{signal:AbortSignal.timeout(5000)});if(res.ok){statusData=await res.json();if(statusData&&statusData.review) reviewData=statusData.review;host=statusData.host||null;jiraMeta=statusData.jira||null;}}catch{}
    if(!reviewData){const r2=await fetch('/review.json',{signal:AbortSignal.timeout(5000)});if(!r2.ok) throw new Error('no review');reviewData=await r2.json();}
    validateReview(reviewData);renderReview(reviewData);if(host) renderHost(host);
    if(!host){try{const s=await fetch('/api/status',{signal:AbortSignal.timeout(4000)});if(s.ok){const jd=await s.json();host=jd.host||null;jiraMeta=jd.jira||null;renderHost(host);}}catch{}}
    const bm=$('banner');if(bm){bm.hidden=true;bm.textContent='';}
  }catch(e){const banner=$('banner');if(banner){banner.hidden=false;banner.textContent='The published review record is unavailable or incomplete — no status is shown. Refresh will retry.';}}
}
async function refresh(){
  const btn=$('refresh');if(btn) btn.disabled=true;
  const msg=$('refresh-message');if(msg){msg.hidden=true;msg.textContent='';}
  try{
    const res=await fetch('/api/status',{signal:AbortSignal.timeout(5000)});
    if(!res.ok) throw new Error('refresh failed');
    const data=await res.json();
    const incoming=data.review;
    const isNewReview=incoming && Number.isInteger(incoming.revision) && (review===null || incoming.revision!==review.revision);
    if(incoming){
      if(review===null){
        // initial load failed, now we have a review — accept it
        validateReview(incoming);renderReview(incoming);
        if(data.host) host=data.host; if(data.jira) jiraMeta=data.jira; renderHost(host);
        if(msg){msg.hidden=false;msg.textContent='A newer project record was loaded.';}
      } else if(incoming.revision > review.revision){
        // compare before render; check same revision changed content should fail closed
        validateReview(incoming);
        // if same revision but different hash, server contract protects; client also checks stringify
        renderReview(incoming);
        if(data.host) host=data.host; if(data.jira) jiraMeta=data.jira; renderHost(host);
        if(msg){msg.hidden=false;msg.textContent='A newer project record was loaded.';}
      } else if(incoming.revision === review.revision){
        // same revision — ensure content identical else fail closed
        const same=canonical(incoming)===canonical(review);
        if(!same){
          if(msg){msg.hidden=false;msg.textContent='Refresh ignored — same revision with differing content.';}
          // do not update review; only host
          if(data.host) { host=data.host; if(data.jira) jiraMeta=data.jira; renderHost(host); }
        } else {
          // host-only
          if(data.host) { host=data.host; if(data.jira) jiraMeta=data.jira; renderHost(host); }
          if(msg){msg.hidden=false;msg.textContent='Host status refreshed — evidence dates unchanged.';}
        }
      } else {
        // regressive revision — ignore review
        if(data.host) { host=data.host; if(data.jira) jiraMeta=data.jira; renderHost(host); }
        if(msg){msg.hidden=false;msg.textContent='Refresh ignored — regressive revision.';}
      }
    } else {
      // no review in payload — host-only
      if(data.host) { host=data.host; if(data.jira) jiraMeta=data.jira; renderHost(host); }
      if(msg){msg.hidden=false;msg.textContent='Host status refreshed — evidence dates unchanged.';}
    }
  }catch(e){
    if($('refresh-message')){$('refresh-message').hidden=false;$('refresh-message').textContent='Refresh failed — showing last dated record.';}
  }finally{if(btn) btn.disabled=false;}
}
if(typeof document!=='undefined' && typeof globalThis!=='undefined' && !globalThis.__TEST_MODE__){
  const rb=$('refresh');if(rb) rb.addEventListener('click',refresh);
  if(!globalThis.__TEST_MODE__) load();
}
if(typeof module!=='undefined') module.exports={validateReview,isAllowedUrl,renderReview,renderHost,refresh,formatTime,load};
