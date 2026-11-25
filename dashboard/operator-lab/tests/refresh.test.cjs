const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');
const root=path.resolve(__dirname,'..');
const fixture=JSON.parse(fs.readFileSync(path.join(root,'dist/review.json'),'utf8'));
function makePage(fetch){
  class Element {
    constructor(tag){this.tag=tag;this.textContent='';this.href='';this.hidden=false;this.children=[];this.disabled=false;}
    get lastChild(){return this.children.at(-1);}
    replaceChildren(...values){this.children=values;}
    append(...values){this.children.push(...values);}
    removeAttribute(name){delete this[name];}
    addEventListener(name,callback){this['on'+name]=callback;}
  }
  const nodes=new Map([...fs.readFileSync(path.join(root,'dist/index.html'),'utf8').matchAll(/id="([^"]+)"/g)].map(m=>[m[1],new Element('div')]));
  const document={getElementById:id=>nodes.get(id)||null,createElement:tag=>new Element(tag),createTextNode:text=>({textContent:text})};
  const context=vm.createContext({document,fetch,AbortSignal,Intl,Date,URL,console,__TEST_MODE__:true});
  vm.runInContext(fs.readFileSync(path.join(root,'dist/app.js'),'utf8'),context);
  return {nodes,run:code=>vm.runInContext(code,context),load:()=>vm.runInContext('load()',context),refresh:()=>vm.runInContext('refresh()',context)};
}
const response=data=>({ok:true,status:200,json:async()=>structuredClone(data)});
const status=(review=fixture)=>({review,host:{state:'stopped',observed_at:'2026-11-19T19:00:00Z'},jira:{observed_at:'2026-11-24T14:00:00Z'}});
const text=node=>[node?.textContent||'',...(node?.children||[]).map(text)].join(' ');
const pageWithUpdates=(initial,...updates)=>{let next=initial;const p=makePage(async()=>{if(next instanceof Error)throw next;return response(next)});return {p,advance(){next=updates.shift();}}};
test('complete first screen, five operators and primary links render',async()=>{
  const p=makePage(async()=>response(status()));await p.load();
  assert.equal(p.nodes.get('banner').hidden,true);
  assert.match(text(p.nodes.get('purpose')),/Can layered operators/);
  assert.match(text(p.nodes.get('overall-status')),/baseline incomplete/);
  assert.equal(p.nodes.get('milestones').children.length,3);
  assert.equal(p.nodes.get('coverage-body').children.length,5);
  assert.equal(p.nodes.get('btn-demo').href,'/demo/index.html');
  assert.equal(p.nodes.get('btn-feedback').href,'https://redhat.atlassian.net/browse/OCPEDGE-3270');
});
test('recorded scope, unknown time, precision, interventions and missing receipts are visible',async()=>{
  const p=makePage(async()=>response(status()));await p.load();const all=text(p.nodes.get('runs'));
  assert.match(all,/UNVERIFIABLE/);assert.match(all,/Recorded read-only/);
  assert.match(all,/Time precision:/);assert.match(all,/Interventions:/);assert.match(all,/Not recorded/);
  assert.match(text(p.nodes.get('limitations')),/Window15–18/);
});
test('feedback is explicitly not received and fields/questions are usable',async()=>{
  const p=makePage(async()=>response(status()));await p.load();
  assert.match(text(p.nodes.get('feedback-received')),/None received/);
  assert.equal(p.nodes.get('feedback-fields').children.length,fixture.feedback.fields.length);
  assert.equal(p.nodes.get('questions').children.length,3);
});
test('owner no-transfer decision and user-owned invitation are not presented as access or feedback',async()=>{
  const p=makePage(async()=>response(status()));await p.load();
  assert.match(text(p.nodes.get('blocked')),/personal-owned and private/);
  assert.match(text(p.nodes.get('blocked')),/no transfer or employee-wide access implemented/);
  assert.match(text(p.nodes.get('history-list')),/Owner declined repository transfer/);
  assert.match(text(p.nodes.get('feedback-meta')),/Geri sends Slack/);
  assert.match(text(p.nodes.get('feedback-meta')),/distribution unobserved/);
  assert.match(text(p.nodes.get('feedback-received')),/None received/);
  assert.match(text(p.nodes.get('history-list')),/OCPEDGE-3267–3270.*review and access are not inferred/);
});
test('text content and project URL allowlist prevent markup/link injection',async()=>{
  const evil=structuredClone(fixture);evil.purpose='<img src=x onerror=alert(1)>';evil.milestones[0].url='https://evil.invalid';
  const p=makePage(async()=>response(status(evil)));await p.load();
  assert.equal(p.nodes.get('purpose').textContent,evil.purpose);assert.equal(p.nodes.get('purpose').children.length,0);
  assert.equal(JSON.stringify(p.nodes.get('milestones')).includes('evil.invalid'),false);
  for(const u of ['https://user:pass@github.com/jerpeter1/operator-transition-harness/pull/6','https://github.com/jerpeter1/operator-transition-harness-other/pull/6','javascript:alert(1)','https://redhat.atlassian.net/browse/OCPEDGE-1/../../evil'])assert.equal(p.run(`isAllowedUrl(${JSON.stringify(u)})`),false,u);
});
test('missing review fails closed rather than showing stale collector narrative',async()=>{
  const p=makePage(async()=>({ok:false,status:404}));await p.load();
  assert.equal(p.nodes.get('banner').hidden,false);assert.match(p.nodes.get('banner').textContent,/unavailable/);
  assert.equal(p.nodes.get('overall-status').textContent,'');assert.equal(p.nodes.get('coverage-body').children.length,0);
});
test('host-only refresh preserves all reviewed and run evidence dates',async()=>{
  const next=status();next.host={state:'running',observed_at:'2026-11-24T15:00:00Z'};
  const {p,advance}=pageWithUpdates(status(),next);await p.load();
  const ids=['overall-status','fresh-published','fresh-reviewed','fresh-run'];const before=ids.map(id=>p.nodes.get(id).textContent);
  advance();await p.refresh();assert.deepEqual(ids.map(id=>p.nodes.get(id).textContent),before);
  assert.match(p.nodes.get('fresh-host').textContent,/running/);assert.match(p.nodes.get('refresh-message').textContent,/Host status refreshed/);
});
test('failed refresh retains dated review and host and re-enables control',async()=>{
  const {p,advance}=pageWithUpdates(status(),new Error('offline'));await p.load();const before=p.nodes.get('fresh-host').textContent;
  advance();await p.refresh();assert.equal(p.nodes.get('fresh-host').textContent,before);assert.match(p.nodes.get('refresh-message').textContent,/Refresh failed/);assert.equal(p.nodes.get('refresh').disabled,false);
});
test('new reviewed revision updates status AND published/reviewed timestamps',async()=>{
  const updated=structuredClone(fixture);updated.revision++;updated.status='Engineering preview — newer reviewed state';updated.published_at='2026-11-24T16:00:00Z';updated.reviewed_at='2026-11-24T15:59:00Z';
  const {p,advance}=pageWithUpdates(status(),status(updated));await p.load();const before=p.nodes.get('fresh-published').textContent;
  advance();await p.refresh();assert.equal(p.nodes.get('overall-status').textContent,updated.status);assert.notEqual(p.nodes.get('fresh-published').textContent,before);assert.match(p.nodes.get('refresh-message').textContent,/newer project record/);
});
test('regressive or same-revision tampering cannot replace accepted review',async()=>{
  const newer=structuredClone(fixture);newer.revision=fixture.revision+1;
  const tampered=structuredClone(newer);tampered.status='incorrect replacement';
  const {p,advance}=pageWithUpdates(status(newer),status(fixture),status(tampered));await p.load();
  advance();await p.refresh();assert.equal(p.nodes.get('overall-status').textContent,newer.status);assert.match(p.nodes.get('refresh-message').textContent,/regressive/);
  advance();await p.refresh();assert.equal(p.nodes.get('overall-status').textContent,newer.status);assert.match(p.nodes.get('refresh-message').textContent,/differing content/);
});
test('refresh recovers after initial missing review and clears unavailable banner',async()=>{
  let available=false;const p=makePage(async()=>available?response(status()):{ok:false,status:404});await p.load();assert.equal(p.nodes.get('banner').hidden,false);
  available=true;await p.refresh();assert.equal(p.nodes.get('banner').hidden,true);assert.equal(p.nodes.get('coverage-body').children.length,5);
});
test('same-review JSON key order does not block observational updates',async()=>{
  const reordered=Object.fromEntries(Object.entries(fixture).reverse());
  const {p,advance}=pageWithUpdates(status(),status(reordered));await p.load();advance();await p.refresh();assert.match(p.nodes.get('refresh-message').textContent,/Host status refreshed/);
});
test('demo date is distinct from publication and no arrow or markup APIs are introduced',async()=>{
  const p=makePage(async()=>response(status()));await p.load();assert.notEqual(p.nodes.get('fresh-published').textContent,p.nodes.get('demo-evidence-date').textContent);assert.match(p.nodes.get('demo-command').textContent,/team_review_demo/);
  for(const file of ['dist/app.js','dist/index.html']){const s=fs.readFileSync(path.join(root,file),'utf8');assert.equal(s.includes('↗'),false);assert.equal(s.includes('innerHTML'),false);}
});
