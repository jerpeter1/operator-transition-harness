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
  const record=JSON.parse(fs.readFileSync(path.join(root,'dist/status.json'),'utf8'));
  const p=page(async()=>response(record)); await settle();
  const date=p.nodes.get('updated').textContent;
  await p.refresh();
  assert.match(p.nodes.get('refresh-message').textContent,/No newer published project record/);
  assert.equal(p.nodes.get('updated').textContent,date);
  assert.equal(p.nodes.get('host-status').textContent,'stopped');
  assert.equal(p.nodes.get('http-result').textContent,'600 / 600');
  assert.equal(p.nodes.get('transition-count').textContent,'0 / 15');
  assert.equal(p.nodes.get('refresh').disabled,false);
});
test('new published revision rerenders the visible project status',async()=>{
  const record=JSON.parse(fs.readFileSync(path.join(root,'dist/status.json'),'utf8'));
  let data=record; const p=page(async()=>response(data)); await settle();
  data=structuredClone(record); data.revision='next'; data.host.state='running';
  await p.refresh();
  assert.match(p.nodes.get('refresh-message').textContent,/newer project record was loaded/);
  assert.equal(p.nodes.get('host-status').textContent,'running');
});
test('network failure or malformed response keeps prior facts and restores button',async()=>{
  const record=JSON.parse(fs.readFileSync(path.join(root,'dist/status.json'),'utf8'));
  let failure=false; const p=page(async()=>{if(failure)throw Error('offline');return response(record)}); await settle();
  failure=true; await p.refresh();
  assert.match(p.nodes.get('refresh-message').textContent,/last displayed record is retained/);
  assert.equal(p.nodes.get('host-status').textContent,'stopped');
  assert.equal(p.nodes.get('refresh').disabled,false);
  const revision=vm.runInContext('current.revision',p.context);
  p.context.fetch=async()=>response({schema_version:1}); await p.refresh();
  assert.equal(vm.runInContext('current.revision',p.context),revision);
});
