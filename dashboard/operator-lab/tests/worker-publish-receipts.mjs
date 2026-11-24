import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const built = fs.readFileSync(path.join(root, 'dist/server/index.js'), 'utf8');
const marker = 'const assets = ';
const start = built.indexOf(marker);
const end = built.indexOf(';\nexport default', start);
if (start < 0 || end < 0) throw new Error('Built Worker asset boundary not found');
const assets = JSON.parse(built.slice(start + marker.length, end));
const source = built.slice(0, start + marker.length) + JSON.stringify(assets) + built.slice(end);
const app = (await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'))).default;

const snapshot = JSON.parse(fs.readFileSync(0, 'utf8'));
// Source the authoritative review from the same built Worker assets used by
// the PUT/GET handlers. This avoids racing a concurrent dist/review.json build.
snapshot.review = JSON.parse(assets['/review.json'].body);
const rows = new Map();
const env = {
  STATUS_WRITE_TOKEN: 'local-test-only',
  STATUS_STORE: {
    async get(key) {
      const value = rows.get(key);
      return value === undefined ? null : {text: async () => value};
    },
    async put(key, value) { rows.set(key, value); },
  },
};

const put = new Request('https://local.invalid/api/status', {
  method: 'PUT',
  headers: {
    Authorization: 'Bearer local-test-only',
    'Content-Type': 'application/json',
  },
  body: JSON.stringify(snapshot),
});
const putResponse = await app.fetch(put, env);
const putBody = await putResponse.text();

const get = new Request('https://local.invalid/api/status', {
  headers: {'OAI-Sites-Authorization': 'Bearer local-site-only'},
});
const getResponse = await app.fetch(get, env);
const getBody = await getResponse.text();

process.stdout.write(JSON.stringify({
  snapshot,
  put: {status: putResponse.status, body: putBody},
  get: {status: getResponse.status, body: getBody},
}));
