import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {handle, validReportUrl, validReview} from '../worker/handler.mjs';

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
const review = JSON.parse(fs.readFileSync(path.join(root, 'dist/review.json'), 'utf8'));
const reviewAssets = {...assets, '/review.json': {body: JSON.stringify(review), type: 'application/json'}};
const reviewedRecord = (generatedAt = new Date().toISOString()) => ({...record(generatedAt), review: structuredClone(review)});
const reversed = value => Array.isArray(value)
  ? value.map(reversed)
  : value && typeof value === 'object'
    ? Object.fromEntries(Object.keys(value).reverse().map(key => [key, reversed(value[key])]))
    : value;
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
test('repeated collector refresh preserves the effective reviewed record', async () => {
  const {env, stored} = makeEnv();
  const first = reviewedRecord(new Date(Date.now() - 2000).toISOString());
  const second = reviewedRecord(new Date(Date.now() - 1000).toISOString());
  const putFirst = await handle(putRequest(first), env, reviewAssets);
  const putSecond = await handle(putRequest(second), env, reviewAssets);
  assert.equal(putFirst.status, 200);
  assert.equal(putSecond.status, 200);

  const reviewResponse = await handle(new Request('https://site.example/review.json'), env, reviewAssets);
  const statusResponse = await handle(new Request('https://site.example/api/status'), env, reviewAssets);
  assert.deepEqual(await reviewResponse.json(), review);
  const status = await statusResponse.json();
  assert.deepEqual(status.review, review);
  assert.equal(status.generated_at, second.generated_at);
  assert.deepEqual(JSON.parse(stored()).review, review);
});

test('rejects old-schema, lossy, tampered, and unexpected-field writers', async () => {
  const current = reviewedRecord(new Date(Date.now() - 3000).toISOString());
  const {env, stored} = makeEnv(JSON.stringify(current));
  const lossy = record(new Date(Date.now() - 2000).toISOString());
  const tampered = reviewedRecord(new Date(Date.now() - 2000).toISOString());
  tampered.review.status = 'tampered';
  const unexpected = {...reviewedRecord(new Date(Date.now() - 2000).toISOString()), project: {old: true}};
  for (const [candidate, status] of [[lossy, 409], [tampered, 409], [unexpected, 400]]) {
    const response = await handle(putRequest(candidate), env, reviewAssets);
    assert.equal(response.status, status);
  }
  assert.deepEqual(JSON.parse(stored()).review, current.review);
});

test('newer bundled review beats older stored review and rollback retains newer stored review', async () => {
  const newer = structuredClone(review);
  newer.revision = review.revision + 1;
  newer.reviewed_at = '2026-11-24T15:00:00Z';
  const olderAssets = {...reviewAssets, '/review.json': {body: JSON.stringify(review), type: 'application/json'}};
  const newerAssets = {...reviewAssets, '/review.json': {body: JSON.stringify(newer), type: 'application/json'}};
  const olderStored = reviewedRecord(new Date(Date.now() - 3000).toISOString());
  const newerStored = {...reviewedRecord(new Date(Date.now() - 3000).toISOString()), review: newer};

  const deployed = makeEnv(JSON.stringify(olderStored));
  const deployedResponse = await handle(new Request('https://site.example/review.json'), deployed.env, newerAssets);
  assert.equal((await deployedResponse.json()).revision, review.revision + 1);

  const rollback = makeEnv(JSON.stringify(newerStored));
  const rollbackResponse = await handle(new Request('https://site.example/review.json'), rollback.env, olderAssets);
  assert.equal((await rollbackResponse.json()).revision, review.revision + 1);
  const statusResponse = await handle(new Request('https://site.example/status.json'), rollback.env, olderAssets);
  assert.equal((await statusResponse.json()).review.revision, review.revision + 1);
});

test('same-revision reordered review content is canonical and accepted', async () => {
  const {env, stored} = makeEnv();
  const candidate = reviewedRecord(new Date().toISOString());
  candidate.review = reversed(review);
  const response = await handle(putRequest(candidate), env, reviewAssets);
  assert.equal(response.status, 200);
  assert.deepEqual(JSON.parse(stored()).review, review);
});

test('legacy no-review context remains supported only without bundled or stored review', async () => {
  const {env} = makeEnv();
  const response = await handle(putRequest(record()), env, assets);
  assert.equal(response.status, 200);
  const missing = await handle(new Request('https://site.example/review.json'), env, assets);
  assert.equal(missing.status, 404);
});

test('review validation requires milestones and typed text lists', () => {
  const missing = structuredClone(review);
  delete missing.milestones;
  assert.equal(validReview(missing), false);
  const tooMany = structuredClone(review);
  tooMany.milestones = Array.from({length: 11}, () => structuredClone(review.milestones[0]));
  assert.equal(validReview(tooMany), false);
  const badText = structuredClone(review);
  badText.limitations = [1];
  assert.equal(validReview(badText), false);
  const badQuestion = structuredClone(review);
  badQuestion.feedback.questions = [null];
  assert.equal(validReview(badQuestion), false);
});


test('legacy report URL validation allows exact project paths and rejects untrusted hosts', () => {
  assert.equal(validReportUrl('https://github.com/jerpeter1/operator-transition-harness/blob/codex/operator-baseline-evidence/docs/gitops-qualification-results-20261111.md'), true);
  assert.equal(validReportUrl('https://github.com/other/project/blob/main/report.md'), false);
  assert.equal(validReportUrl('https://user:pass@example.com/report'), false);
});
