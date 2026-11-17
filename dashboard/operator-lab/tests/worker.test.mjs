import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {handle} from '../worker/handler.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

const TOKEN = 'test-write-token';
function makeEnv(initial = null) {
  let stored = initial;
  return {
    env: {
      SECRET_STATUS_WRITE_TOKEN: {async get() { return TOKEN; }},
      STATUS_STORE: {
        async get() { return stored === null ? null : {text: async () => stored}; },
        async put(_key, value) { stored = value; },
      },
    },
    stored: () => stored,
  };
}
const assets = {'/status.json': {body: '{"static":true}', type: 'application/json'}};
function record(generatedAt = new Date().toISOString()) {
  return {
    schema_version: 2, revision: 'rev-1', generated_at: generatedAt,
    host: {state: 'stopped'}, tasks: [], operators: [], transitions: {total: 15},
  };
}
function putRequest(data, token = TOKEN) {
  return new Request('https://site.example/api/status', {
    method: 'PUT', headers: token ? {Authorization: `Bearer ${token}`} : {},
    body: typeof data === 'string' ? data : JSON.stringify(data),
  });
}

test('rejects PUT from a visitor without the write token', async () => {
  const {env, stored} = makeEnv();
  const response = await handle(putRequest(record(), null), env, assets);
  assert.equal(response.status, 401);
  assert.equal(stored(), null);
});

test('stores a valid snapshot and serves the stored readback', async () => {
  const {env, stored} = makeEnv();
  const candidate = record();
  const put = await handle(putRequest(candidate), env, assets);
  assert.equal(put.status, 200);
  assert.deepEqual(await put.json(), {revision: candidate.revision});
  assert.equal(JSON.parse(stored()).revision, candidate.revision);

  const get = await handle(new Request('https://site.example/api/status'), env, assets);
  assert.equal(get.status, 200);
  assert.equal((await get.json()).revision, candidate.revision);
});

test('API storage accepts and returns the separate LVMS summary shape', async () => {
  const {env, stored} = makeEnv();
  const candidate = record();
  candidate.lvms = {
    schema: 'lvms-dashboard-v1', run: 'lvms-full-20261116-policy1',
    timing_verdict: 'Not graded', operator_goal_complete: false,
    cases: {'01': {status: 'In progress'}, '02': {status: 'Not run'}, '03': {status: 'Not run'}},
    resource_coverage: {coverage: 'Partial', gap_seconds: 5409.372585, user_gap_accepted: false},
  };
  const put = await handle(putRequest(candidate), env, assets);
  assert.equal(put.status, 200);
  assert.deepEqual(JSON.parse(stored()).lvms, candidate.lvms);
});

test('rejects a stale write after a newer snapshot is stored', async () => {
  const current = record(new Date(Date.now() - 1000).toISOString());
  const {env, stored} = makeEnv(JSON.stringify(current));
  const stale = record(new Date(Date.now() - 5000).toISOString());
  const response = await handle(putRequest(stale), env, assets);
  assert.equal(response.status, 409);
  assert.equal(JSON.parse(stored()).generated_at, current.generated_at);
});

test('rejects malformed snapshot JSON and invalid record shapes', async () => {
  const {env, stored} = makeEnv();
  const malformedJson = await handle(putRequest('{bad json'), env, assets);
  assert.equal(malformedJson.status, 400);
  const malformedRecord = await handle(putRequest({...record(), transitions: {}}), env, assets);
  assert.equal(malformedRecord.status, 400);
  assert.equal(stored(), null);
});

test('falls back to the bundled static snapshot when R2 has no record', async () => {
  const {env} = makeEnv();
  const response = await handle(new Request('https://site.example/status.json'), env, assets);
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), {static: true});
});

test('Worker package embeds the current app renderer byte for byte', () => {
  const bundle = fs.readFileSync(path.join(root, 'dist/server/index.js'), 'utf8');
  const marker = 'const assets = ';
  const start = bundle.indexOf(marker);
  const end = bundle.indexOf(';\nexport default', start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const assets = JSON.parse(bundle.slice(start + marker.length, end));
  const source = fs.readFileSync(path.join(root, 'dist/app.js'), 'utf8');
  assert.equal(assets['/app.js']?.body, source);
  assert.match(assets['/app.js'].body, /Current GitOps execution delivered/);
});
