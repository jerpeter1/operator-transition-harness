import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const built = fs.readFileSync(path.join(root, 'dist/server/index.js'), 'utf8');
const marker = 'const assets = ';
const start = built.indexOf(marker);
const end = built.indexOf(';\nexport default', start);
const assets = JSON.parse(built.slice(start + marker.length, end));
const review = JSON.parse(assets['/review.json'].body);
async function worker(nextAssets = assets) {
  const source = built.slice(0, start + marker.length) + JSON.stringify(nextAssets) + built.slice(end);
  return (await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'))).default;
}
function environment(initial) {
  const rows = new Map(initial ? [['status.json', JSON.stringify(initial)]] : []);
  return {rows, env: {STATUS_WRITE_TOKEN:'local-test-only', STATUS_STORE:{
    async get(key) { const value = rows.get(key); return value === undefined ? null : {text:async()=>value}; },
    async put(key, value) { rows.set(key, value); },
  }}};
}
const snapshot = milliseconds => ({schema_version:2, revision:'test-'+milliseconds,
  generated_at:new Date(milliseconds).toISOString(),host:{state:'stopped',observed_at:'2026-11-19T19:00:00Z'},
  tasks:[],operators:[],transitions:{total:15,completed:0}});
const request = data => new Request('https://local.invalid/api/status', {method:'PUT',
  headers:{Authorization:'Bearer local-test-only'},body:JSON.stringify(data)});
const get = async (app, env, url='/api/status') => {
  const response = await app.fetch(new Request('https://local.invalid'+url), env);
  assert.equal(response.status,200); return response.json();
};
test('packaged Worker matches reviewed source and every embedded text asset', () => {
  assert.equal(built.slice(0,start), fs.readFileSync(path.join(root,'worker/handler.mjs'),'utf8')+'\n');
  for (const [name, asset] of Object.entries(assets)) assert.equal(asset.body,fs.readFileSync(path.join(root,'dist',name),'utf8'),name);
  assert.equal(assets['/app.js'].body.includes('innerHTML'),false);
  assert.match(assets['/demo/index.html'].body,/SYNTHETIC/);
  assert.match(assets['/demo/index.html'].body,/RECORDED/);
  assert.equal(review.demo.source_revision,JSON.parse(assets['/demo/summary.json'].body).source_revision,'published demo must bind current reviewed source digest');
});
test('real built entrypoint protects reviewed milestone through old writer, two refreshes, deploy and rollback', async () => {
  const now = Date.now();
  const {env,rows} = environment(snapshot(now-10000));
  const app = await worker();
  const first = await get(app,env);
  assert.deepEqual(first.review, review);
  assert.equal((await app.fetch(request(snapshot(now-9000)),env)).status,409);
  for (const offset of [-8000,-7000]) {
    const candidate={...snapshot(now+offset),review:JSON.parse(JSON.stringify(review))};
    assert.equal((await app.fetch(request(candidate),env)).status,200);
    assert.deepEqual((await get(app,env)).review,review);
  }
  const next=structuredClone(assets);
  const updated={...review,revision:review.revision+1,status:review.status+' Updated reviewed milestone.'};
  next['/review.json']={...next['/review.json'],body:JSON.stringify(updated)};
  const deployed=await worker(next);
  assert.deepEqual((await get(deployed,env)).review,updated);
  // The newer deployment's client reads its effective record before upload.
  assert.equal((await deployed.fetch(request({...snapshot(now-5000),review:updated}),env)).status,200);
  assert.deepEqual((await get(app,env)).review,updated,'rollback must retain persisted newer review');
  assert.deepEqual(await get(app,env,'/review.json'),updated);
  assert.deepEqual((await get(app,env)).review.limitations,review.limitations);
  assert.equal((await get(app,env)).host.observed_at,'2026-11-19T19:00:00Z');
  assert.ok(rows.has('status.json'));
});

test('built Worker serves historical replay and engineering demo through collector refreshes', async () => {
  const now = Date.now();
  const {env}=environment(snapshot(now-10000));
  const app=await worker();
  const readText=async url=>{
    const res=await app.fetch(new Request('https://local.invalid'+url),env);
    assert.equal(res.status,200);
    assert.equal(await res.text(),assets[url].body);
  };
  assert.match(assets['/index.html'].body,/href="\/transition-replay\/index.html">Watch the operator transition/);
  for (const offset of [-9000,-8000]) {
    assert.equal((await app.fetch(request({...snapshot(now+offset),review}),env)).status,200);
    const replay=await get(app,env,'/transition-replay/scenes.json');
    assert.equal(replay.scenes.length,12);
    assert.equal(replay.scenes.reduce((sum,s)=>sum+s.duration_s,0),240);
    for (const url of ['/transition-replay/index.html','/transition-replay/app.js',
      '/transition-replay/style.css','/demo/index.html']) await readText(url);
    assert.deepEqual((await get(app,env)).review,review);
  }
});
